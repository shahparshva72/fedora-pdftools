import math
import threading
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Poppler", "0.18")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Graphene, Gtk, Poppler  # noqa: E402

from . import APP_ID, APP_NAME  # noqa: E402
from .backend import Cancelled, Job, ToolError, human_size, run_batch  # noqa: E402
from .pages import PageRangeError  # noqa: E402
from .tools import CATEGORIES, PACKAGES, missing_packages  # noqa: E402

CSS = """
.tool-card { padding: 18px; }
.tool-card image { margin-bottom: 6px; }
.run { padding: 10px 32px; }
.page-grid { padding: 12px; }
.page-grid > flowboxchild { padding: 8px; border-radius: 12px; }
"""


def clamp(child):
    scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
    scroller.set_child(Adw.Clamp(child=child, maximum_size=860, margin_top=24, margin_bottom=24,
                                 margin_start=12, margin_end=12))
    return scroller


def page(title, child, top=None, start=None, end=None, bottom=None):
    view = Adw.ToolbarView(content=child)
    header = Adw.HeaderBar()
    if start:
        header.pack_start(start)
    if end:
        header.pack_end(end)
    view.add_top_bar(header)
    if top:
        view.add_top_bar(top)
    if bottom:
        view.add_bottom_bar(bottom)
    return Adw.NavigationPage(title=title, child=view)


def kinds(tool):
    """The tool's input type as it reads mid-sentence: "PDF documents", "images"."""
    name = tool.accepts[0]
    return name if name.startswith("PDF") else name.lower()


def file_drop_target(add_files):
    target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
    target.connect("drop", lambda _t, value, _x, _y: add_files([f.get_path() for f in value.get_files()]) or True)
    return target


def file_dialog_filter(tool):
    name, mimes, extensions = tool.accepts
    file_filter = Gtk.FileFilter(name=name)
    for mime in mimes:
        file_filter.add_mime_type(mime)
    for ext in extensions:
        file_filter.add_suffix(ext)
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(file_filter)
    return Gtk.FileDialog(title=f"Choose {kinds(tool)}", filters=filters, default_filter=file_filter)


class Runner:
    """Shared by the tool pages: runs backend work off the main thread and reports how it went.

    Expects ``window``, ``tool``, ``run_button`` and gives back ``busy``, a box to place in the page.
    """

    def init_runner(self):
        self.job = None
        self.status = Gtk.Label(wrap=True)
        cancel = Gtk.Button(label="Cancel", valign=Gtk.Align.CENTER)
        cancel.connect("clicked", lambda *_: self.job and self.job.cancel())
        self.busy = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, visible=False)
        for widget in (Adw.Spinner(), self.status, cancel):
            self.busy.append(widget)

    def accepts(self, path):
        return path.suffix.lower().lstrip(".") in self.tool.accepts[2]

    def usable(self, paths):
        """The paths this tool can take, telling the user about any it can't."""
        paths = [Path(p) for p in paths if p]
        good = [p for p in paths if p.is_file() and self.accepts(p)]
        if len(good) < len(paths):
            self.window.toast(f"Skipped {len(paths) - len(good)} that this tool can't use. "
                              f"It works with {kinds(self.tool)}.")
        return good

    def cancel(self):
        if self.job:
            self.job.cancel()

    def start(self, work, output, is_folder):
        """``work(job)`` returns a summary, or (summary, failures) for a batch."""
        self.job = job = Job(on_status=lambda text: GLib.idle_add(self.status.set_text, text))
        self.status.set_text("Working")
        self.set_busy(True)

        def run():
            try:
                result = work(job)
                summary, failures = result if isinstance(result, tuple) else (result, [])
                outcome = ("partial", f"{summary}. These were skipped:\n\n" + "\n".join(failures)) if failures \
                    else ("ok", summary)
            except Cancelled:
                outcome = ("cancelled", None)
            except (ToolError, PageRangeError) as e:
                outcome = ("error", str(e))
            except Exception as e:  # anything a PDF library throws at us should reach the user
                outcome = ("cancelled", None) if job.cancelled else ("error", f"{type(e).__name__}: {e}")
            GLib.idle_add(self.finished, output, is_folder, *outcome)

        threading.Thread(target=run, daemon=True).start()

    def set_busy(self, busy):
        self.run_button.set_visible(not busy)
        self.busy.set_visible(busy)

    def finished(self, output, is_folder, outcome, message):
        self.job = None
        self.set_busy(False)
        open_label = "Open folder" if is_folder else "Open"
        if outcome == "ok":
            self.window.toast(f"{message}." if message else "Done.", open_label, output)
        elif outcome == "cancelled":
            self.window.toast("Cancelled.")
        else:
            partial = outcome == "partial"
            dialog = Adw.AlertDialog(heading="Finished, but not every file worked" if partial
                                     else f"{self.tool.title} didn't finish", body=message)
            dialog.add_response("close", "Close")
            if partial:
                dialog.add_response("open", open_label)
                dialog.connect("response", lambda _d, response: response == "open" and self.window.launch(output))
            dialog.present(self.window)


def describe(path):
    parts = []
    if path.suffix.lower() == ".pdf":
        try:
            n = Poppler.Document.new_from_file(path.as_uri(), None).get_n_pages()
            parts.append(f"{n} page{'' if n == 1 else 's'}")
        except GLib.Error:
            parts.append("Password protected or unreadable")
    parts += [human_size(path.stat().st_size), str(path.parent).replace(str(Path.home()), "~", 1)]
    return " · ".join(parts)


class ToolPage(Runner):
    def __init__(self, window, tool):
        self.window, self.tool = window, tool
        self.files, self.rows, self.getters = [], [], {}
        self.init_runner()

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        box.append(Gtk.Label(label=tool.description, wrap=True, xalign=0, css_classes=["dim-label"]))

        add = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["flat"])
        add.set_child(Adw.ButtonContent(icon_name="list-add-symbolic",
                                        label="Add files" if tool.many else "Choose file"))
        add.connect("clicked", self.choose_files)
        self.file_group = Adw.PreferencesGroup(title="Files" if tool.many else "File", header_suffix=add)
        box.append(self.file_group)

        if tool.options:
            group = Adw.PreferencesGroup(title="Options")
            option_rows = {opt.key: self.option_row(opt) for opt in tool.options}
            for opt in tool.options:
                group.add(option_rows[opt.key])
                if opt.show_if:
                    key, wanted = opt.show_if
                    wanted = wanted if isinstance(wanted, tuple) else (wanted,)
                    update = lambda *_, r=option_rows[opt.key], k=key, w=wanted: r.set_visible(self.getters[k]() in w)
                    option_rows[key].connect("notify::selected", update)
                    update()
            box.append(group)

        self.run_button = Gtk.Button(label=tool.action, halign=Gtk.Align.CENTER,
                                     css_classes=["pill", "suggested-action", "run"])
        self.run_button.connect("clicked", self.choose_output)
        box.append(self.run_button)
        box.append(self.busy)

        self.nav_page = page(tool.title, clamp(box))
        self.nav_page.connect("hidden", lambda *_: self.cancel())
        self.nav_page.add_controller(file_drop_target(self.add_files))
        self.refresh_files()

    # --- options ---

    def option_row(self, opt):
        if opt.kind == "choice":
            choices = opt.choices() if callable(opt.choices) else opt.choices
            values = [value for value, _ in choices]
            row = Adw.ComboRow(title=opt.label, model=Gtk.StringList.new([label for _, label in choices]))
            row.set_selected(values.index(opt.default) if opt.default in values else 0)
            self.getters[opt.key] = lambda: values[row.get_selected()]
        elif opt.kind == "int":
            row = Adw.SpinRow.new_with_range(opt.lo, opt.hi, 1)
            row.set_title(opt.label)
            row.set_value(opt.default)
            self.getters[opt.key] = lambda: int(row.get_value())
        elif opt.kind == "bool":
            row = Adw.SwitchRow(title=opt.label, subtitle=opt.hint, active=opt.default)
            self.getters[opt.key] = row.get_active
        elif opt.kind == "password":
            row = Adw.PasswordEntryRow(title=opt.label)
            self.getters[opt.key] = row.get_text
        else:
            entry = Gtk.Entry(text=opt.default, valign=Gtk.Align.CENTER, width_chars=22)
            row = Adw.ActionRow(title=opt.label, subtitle=opt.hint, activatable_widget=entry)
            row.add_suffix(entry)
            self.getters[opt.key] = entry.get_text
        return row

    # --- files ---

    def choose_files(self, *_):
        dialog = file_dialog_filter(self.tool)
        if self.files:
            dialog.set_initial_folder(Gio.File.new_for_path(str(self.files[-1].parent)))

        def done(dialog, result):
            try:
                if self.tool.many:
                    chosen = [f.get_path() for f in dialog.open_multiple_finish(result)]
                else:
                    chosen = [dialog.open_finish(result).get_path()]
            except GLib.Error:
                return
            self.add_files(chosen)

        (dialog.open_multiple if self.tool.many else dialog.open)(self.window, None, done)

    @property
    def is_batch(self):
        return not self.tool.multiple and len(self.files) > 1

    def add_files(self, paths):
        good = self.usable(paths)
        if not good:
            return
        if self.tool.many:
            self.files += [p for p in good if p not in self.files]
        else:
            self.files = good[:1]
            if len(good) > 1:
                self.window.toast(f"{self.tool.title} works on one file at a time, using {good[0].name}.")
        self.refresh_files()

    def refresh_files(self):
        for row in self.rows:
            self.file_group.remove(row)
        self.rows = []
        for i, path in enumerate(self.files):
            row = Adw.ActionRow(title=path.name, subtitle=describe(path), use_markup=False)
            buttons = [("window-close-symbolic", "Remove", lambda i=i: self.files.pop(i), True)]
            if self.tool.multiple:
                buttons = [("go-up-symbolic", "Move up", lambda i=i: self.swap(i, i - 1), i > 0),
                           ("go-down-symbolic", "Move down", lambda i=i: self.swap(i, i + 1),
                            i < len(self.files) - 1)] + buttons
            for icon, tip, action, enabled in buttons:
                button = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER,
                                    css_classes=["flat"], sensitive=enabled)
                button.connect("clicked", lambda _b, action=action: (action(), self.refresh_files()))
                row.add_suffix(button)
            self.rows.append(row)
        if not self.files:
            what = "files" if self.tool.many else "a file"
            self.rows.append(Adw.ActionRow(title=f"Drop {what} here, or use the button above",
                                           css_classes=["dim-label"]))
        for row in self.rows:
            self.file_group.add(row)
        self.file_group.set_description(
            "Each file is processed on its own and saved into a folder you choose." if self.is_batch else "")
        self.run_button.set_sensitive(bool(self.files))

    def swap(self, a, b):
        self.files[a], self.files[b] = self.files[b], self.files[a]

    # --- running ---

    def choose_output(self, *_):
        tool, first = self.tool, self.files[0]
        dialog = Gtk.FileDialog(initial_folder=Gio.File.new_for_path(str(first.parent)))
        is_folder = tool.output == "folder" or self.is_batch
        if is_folder:
            dialog.set_title("Choose a folder for the results")
            begin, finish = dialog.select_folder, dialog.select_folder_finish
        else:
            dialog.set_title("Save as")
            dialog.set_initial_name(tool.output_name(first))
            begin, finish = dialog.save, dialog.save_finish

        def done(_dialog, result):
            try:
                output = Path(finish(result).get_path())
            except GLib.Error:
                return
            if not is_folder and output.suffix.lower() != f".{tool.output}":
                output = output.with_name(f"{output.name}.{tool.output}")
            self.run(output, is_folder)

        begin(self.window, None, done)

    def run(self, output, is_folder):
        opts = {key: get() for key, get in self.getters.items()}
        inputs, tool = list(self.files), self.tool
        if self.is_batch:
            name_for = None if tool.output == "folder" else tool.output_name
            work = lambda job: run_batch(job, tool.run, inputs, output, opts, name_for)
        else:
            work = lambda job: tool.run(job, inputs, output, opts)
        self.start(work, output, is_folder)


THUMB = 150


class Thumbnail(Gtk.Widget):
    """A fixed-size square that shows a page image scaled to fit, whatever the page's shape."""

    texture = None

    def do_measure(self, _orientation, _for_size):
        return THUMB, THUMB, -1, -1

    def set_texture(self, texture):
        self.texture = texture
        self.queue_draw()

    def do_snapshot(self, snapshot):
        if not self.texture:
            return
        scale = min(self.get_width() / self.texture.get_width(), self.get_height() / self.texture.get_height())
        w, h = self.texture.get_width() * scale, self.texture.get_height() * scale
        snapshot.append_texture(self.texture, Graphene.Rect().init(
            (self.get_width() - w) / 2, (self.get_height() - h) / 2, w, h))


class PageItem:
    """One page in the organiser: where it comes from, how far it has been turned, and its widgets."""

    def __init__(self, source, index, page):
        self.source, self.index, self.page, self.rotation = source, index, page, 0
        self.picture = Thumbnail(halign=Gtk.Align.CENTER)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(self.picture)
        box.append(Gtk.Label(label=str(index + 1), css_classes=["caption", "dim-label"]))
        self.child = Gtk.FlowBoxChild(child=box, halign=Gtk.Align.CENTER)
        self.child.item = self

    def render(self, pixels):
        width, height = self.page.get_size()
        scale = pixels / max(width, height)
        turned = self.rotation in (90, 270)
        w, h = (math.ceil(v * scale) for v in ((height, width) if turned else (width, height)))
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        ctx = cairo.Context(surface)
        ctx.set_source_rgb(1, 1, 1)
        ctx.paint()
        ctx.save()
        ctx.translate(w / 2, h / 2)
        ctx.rotate(math.radians(self.rotation))
        ctx.scale(scale, scale)
        ctx.translate(-width / 2, -height / 2)
        self.page.render(ctx)
        ctx.restore()
        ctx.set_source_rgb(0.6, 0.6, 0.6)
        ctx.set_line_width(1)
        ctx.rectangle(0.5, 0.5, w - 1, h - 1)
        ctx.stroke()
        surface.flush()
        self.picture.set_texture(Gdk.MemoryTexture.new(
            w, h, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, GLib.Bytes.new(bytes(surface.get_data())),
            surface.get_stride()))


class OrganisePage(Runner):
    """Thumbnails of every page, to select, reorder, rotate and delete before saving."""

    def __init__(self, window, tool):
        self.window, self.tool = window, tool
        self.sources, self.items, self.to_render, self.dragging = [], [], [], None
        self.init_runner()

        self.flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.MULTIPLE, homogeneous=True,
                                valign=Gtk.Align.START, max_children_per_line=30, activate_on_single_click=False,
                                css_classes=["page-grid"])
        self.flow.connect("selected-children-changed", lambda *_: self.update_state())
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, key, *_: key == Gdk.KEY_Delete and (self.delete() or True))
        self.flow.add_controller(keys)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.flow)
        empty = Adw.StatusPage(icon_name=tool.icon, title="Add a PDF to begin",
                               description="Drop one here or use Add file. Add more to combine them.")
        self.stack = Gtk.Stack()
        self.stack.add_named(empty, "empty")
        self.stack.add_named(scroller, "pages")

        add = Gtk.Button(child=Adw.ButtonContent(icon_name="list-add-symbolic", label="Add file"))
        add.connect("clicked", self.choose_files)
        self.run_button = Gtk.Button(label=tool.action, css_classes=["suggested-action"])
        self.run_button.connect("clicked", self.choose_output)

        bar = Gtk.ActionBar()
        self.selection_buttons = []
        for icon, tip, action, needs_selection in (
                ("edit-select-all-symbolic", "Select all", self.flow.select_all, False),
                ("object-rotate-left-symbolic", "Rotate left", lambda: self.rotate(270), True),
                ("object-rotate-right-symbolic", "Rotate right", lambda: self.rotate(90), True),
                ("go-previous-symbolic", "Move earlier", lambda: self.shift(-1), True),
                ("go-next-symbolic", "Move later", lambda: self.shift(1), True),
                ("user-trash-symbolic", "Delete", self.delete, True)):
            button = Gtk.Button(icon_name=icon, tooltip_text=tip)
            button.connect("clicked", lambda _b, action=action: action())
            bar.pack_start(button)
            if needs_selection:
                self.selection_buttons.append(button)
        self.summary = Gtk.Label(css_classes=["dim-label"])
        bar.set_center_widget(self.summary)
        bar.pack_end(self.busy)

        self.nav_page = page(tool.title, self.stack, start=add, end=self.run_button, bottom=bar)
        # Focus landing on the grid selects the first page; start with nothing selected instead.
        self.nav_page.connect("shown", lambda *_: self.flow.unselect_all())
        self.nav_page.connect("hidden", lambda *_: (self.cancel(), self.to_render.clear()))
        self.nav_page.add_controller(file_drop_target(self.add_files))
        self.update_state()

    # --- files ---

    def choose_files(self, *_):
        dialog = file_dialog_filter(self.tool)
        if self.sources:
            dialog.set_initial_folder(Gio.File.new_for_path(str(self.sources[-1].parent)))

        def done(dialog, result):
            try:
                self.add_files([f.get_path() for f in dialog.open_multiple_finish(result)])
            except GLib.Error:
                pass

        dialog.open_multiple(self.window, None, done)

    def add_files(self, paths):
        for path in self.usable(paths):
            try:
                document = Poppler.Document.new_from_file(path.as_uri(), None)
            except GLib.Error:
                self.window.toast(f"{path.name} is password protected or unreadable. Try Unlock PDF first.")
                continue
            self.sources.append(path)
            for index in range(document.get_n_pages()):
                item = PageItem(len(self.sources) - 1, index, document.get_page(index))
                item.child.set_tooltip_text(f"{path.name}, page {index + 1}")
                self.add_drag_and_drop(item)
                self.items.append(item)
                self.flow.append(item.child)
                self.to_render.append(item)
        if self.to_render:
            GLib.idle_add(self.render_next)
        self.update_state()

    def render_next(self):
        """Draw one thumbnail per idle moment so a long document doesn't freeze the window."""
        if not self.to_render:
            return False
        self.to_render.pop(0).render(THUMB * self.window.get_scale_factor())
        return bool(self.to_render)

    # --- editing ---

    def selected(self):
        chosen = {child.item for child in self.flow.get_selected_children()}
        return [item for item in self.items if item in chosen]

    def reorder(self, items, keep_selected):
        """Show ``items`` as the new page order."""
        self.items = items
        while child := self.flow.get_first_child():
            self.flow.remove(child)
        for item in items:
            self.flow.append(item.child)
        for item in keep_selected:
            self.flow.select_child(item.child)
        self.update_state()

    def rotate(self, degrees):
        for item in self.selected():
            item.rotation = (item.rotation + degrees) % 360
            if item not in self.to_render:
                item.render(THUMB * self.window.get_scale_factor())

    def delete(self):
        gone = self.selected()
        self.to_render = [item for item in self.to_render if item not in gone]
        self.reorder([item for item in self.items if item not in gone], [])

    def shift(self, step):
        chosen, items = self.selected(), list(self.items)
        positions = range(len(items)) if step < 0 else reversed(range(len(items)))
        for i in positions:
            j = i + step
            if items[i] in chosen and 0 <= j < len(items) and items[j] not in chosen:
                items[i], items[j] = items[j], items[i]
        self.reorder(items, chosen)

    def move(self, moving, target, after):
        """Put the ``moving`` pages, in their current order, next to ``target``."""
        if target in moving:
            return False
        rest = [item for item in self.items if item not in moving]
        at = rest.index(target) + (1 if after else 0)
        self.reorder(rest[:at] + moving + rest[at:], moving)
        return True

    def add_drag_and_drop(self, item):
        source = Gtk.DragSource(actions=Gdk.DragAction.MOVE)

        def prepare(*_):
            chosen = self.selected()
            self.dragging = chosen if item in chosen else [item]
            return Gdk.ContentProvider.new_for_value(GObject.Value(str, "pdftools-pages"))

        source.connect("prepare", prepare)
        source.connect("drag-begin", lambda src, _drag: src.set_icon(Gtk.WidgetPaintable.new(item.picture), 0, 0))
        item.child.add_controller(source)
        target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)

        def drop(_target, _value, x, _y):
            moving, self.dragging = self.dragging, None
            return bool(moving) and self.move(moving, item, x > item.child.get_width() / 2)

        target.connect("drop", drop)
        item.child.add_controller(target)

    def update_state(self):
        count, chosen = len(self.items), len(self.flow.get_selected_children())
        self.stack.set_visible_child_name("pages" if count else "empty")
        self.summary.set_label(f"{count} page{'' if count == 1 else 's'}" + (f", {chosen} selected" if chosen else ""))
        for button in self.selection_buttons:
            button.set_sensitive(bool(chosen))
        self.run_button.set_sensitive(bool(count))

    # --- saving ---

    def choose_output(self, *_):
        first = self.sources[self.items[0].source]
        dialog = Gtk.FileDialog(title="Save as", initial_folder=Gio.File.new_for_path(str(first.parent)),
                                initial_name=self.tool.output_name(first))

        def done(dialog, result):
            try:
                output = Path(dialog.save_finish(result).get_path())
            except GLib.Error:
                return
            self.save(output if output.suffix.lower() == ".pdf" else output.with_name(f"{output.name}.pdf"))

        dialog.save(self.window, None, done)

    def save(self, output):
        inputs = list(self.sources)
        opts = {"pages": [(item.source, item.index, item.rotation) for item in self.items]}
        self.start(lambda job: self.tool.run(job, inputs, output, opts), output, False)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME, default_width=980, default_height=760)
        self.pending = []
        self.nav = Adw.NavigationView()
        self.toasts = Adw.ToastOverlay(child=self.nav)
        self.set_content(self.toasts)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.pending_label = Gtk.Label(xalign=0, wrap=True, visible=False, css_classes=["accent"])
        box.append(self.pending_label)
        for category, tools in CATEGORIES:
            box.append(Gtk.Label(label=category, xalign=0, margin_top=12, css_classes=["title-4"]))
            grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, column_spacing=12,
                               row_spacing=12, min_children_per_line=1, max_children_per_line=3)
            for tool in tools:
                grid.append(self.card(tool))
                grid.get_last_child().set_focusable(False)
            box.append(grid)

        banner = None
        packages = missing_packages()
        if packages:
            command = f"sudo dnf install {' '.join(packages)}"
            banner = Adw.Banner(title="Some tools need extra packages", button_label="Copy install command",
                                revealed=True)
            banner.connect("button-clicked", lambda *_: (self.get_clipboard().set(command),
                                                         self.toast("Copied. Paste it in a terminal, then restart PDF Tools.")))
        self.nav.add(page(APP_NAME, clamp(box), banner))

    def card(self, tool):
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content.append(Gtk.Image(icon_name=tool.icon, pixel_size=32, halign=Gtk.Align.START, css_classes=["accent"]))
        content.append(Gtk.Label(label=tool.title, xalign=0, css_classes=["heading"]))
        content.append(Gtk.Label(label=tool.description, xalign=0, yalign=0, wrap=True, vexpand=True,
                                 css_classes=["dim-label", "caption"]))
        button = Gtk.Button(child=content, css_classes=["card", "tool-card"])
        missing = tool.missing()
        if missing:
            packages = " ".join(dict.fromkeys(pkg for need in missing for pkg in PACKAGES[need].split()))
            button.set_sensitive(False)
            button.set_has_tooltip(True)
            button.set_tooltip_text(f"Needs: sudo dnf install {packages}")
        button.connect("clicked", lambda *_: self.open_tool(tool))
        return button

    def open_tool(self, tool):
        tool_page = (OrganisePage if tool.visual else ToolPage)(self, tool)
        usable = [p for p in self.pending if tool_page.accepts(Path(p))]
        if usable:
            tool_page.add_files(usable)
            self.set_pending([])
        self.nav.push(tool_page.nav_page)

    def set_pending(self, paths):
        self.pending = paths
        names = ", ".join(Path(p).name for p in paths)
        self.pending_label.set_label(f"Ready to use: {names}. Pick a tool.")
        self.pending_label.set_visible(bool(paths))

    def toast(self, text, button=None, target=None):
        toast = Adw.Toast(title=text, timeout=8 if button else 4, use_markup=False)
        if button:
            toast.set_button_label(button)
            toast.connect("button-clicked", lambda *_: self.launch(target))
        self.toasts.add_toast(toast)

    def launch(self, path):
        Gtk.FileLauncher(file=Gio.File.new_for_path(str(path))).launch(self, None, None)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(self):
        Adw.Application.do_startup(self)
        Gtk.Window.set_default_icon_name(APP_ID)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        window = self.props.active_window or Window(self)
        window.present()
        return window

    def do_open(self, files, _n, _hint):
        window = self.do_activate()
        window.nav.pop_to_page(window.nav.get_navigation_stack().get_item(0))
        window.set_pending([f.get_path() for f in files if f.get_path()])
