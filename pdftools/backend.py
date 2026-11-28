"""PDF operations. No GTK in here, so everything can be tested headless.

Every operation has the signature ``op(job, inputs, output, opts)`` and returns
an optional one-line summary. ``output`` is a file or a folder, depending on the tool.
"""

import contextlib
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .pages import PageRangeError, parse_groups, parse_pages


class ToolError(Exception):
    pass


class Cancelled(Exception):
    pass


class Job:
    """Carries status updates out of, and cancellation into, a running operation."""

    def __init__(self, on_status=None):
        self._on_status = on_status
        self._proc = None
        self.cancelled = False
        self.prefix = ""

    def status(self, text):
        self.check()
        if self._on_status:
            self._on_status(self.prefix + text)

    def check(self):
        if self.cancelled:
            raise Cancelled()

    def cancel(self):
        self.cancelled = True
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def run(self, args, what, env=None):
        self.check()
        try:
            self._proc = subprocess.Popen(
                [str(a) for a in args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, errors="replace", env=env)
        except FileNotFoundError:
            raise ToolError(f"{args[0]} is not installed")
        out, err = self._proc.communicate()
        self.check()
        if self._proc.returncode != 0:
            tail = "\n".join((err or out).strip().splitlines()[-6:])
            raise ToolError(f"{what} failed.\n\n{tail}".strip())
        return out


def human_size(n):
    for unit in ("bytes", "kB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1000


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


@contextlib.contextmanager
def _atomic(output):
    """Write to a temp file next to ``output`` and move it into place only on success."""
    output = Path(output)
    fd, tmp = tempfile.mkstemp(prefix=".pdftools-", suffix=output.suffix, dir=output.parent)
    os.close(fd)
    try:
        yield Path(tmp)
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, output)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def _unique(folder, name):
    """A path for ``name`` in ``folder`` that doesn't exist yet: name.pdf, name (2).pdf, ..."""
    target = Path(folder) / name
    n = 2
    while target.exists():
        target = Path(folder) / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return target


def _place(src, folder, name):
    """Move ``src`` into ``folder`` as ``name`` without overwriting anything already there."""
    target = _unique(folder, name)
    shutil.move(src, target)
    return target


def run_batch(job, op, inputs, folder, opts, name_for=None):
    """Run a one-file operation on each input in turn, saving into ``folder``.

    ``name_for(src)`` gives the output file name; leave it out for operations that
    write into a folder themselves. One bad file doesn't stop the rest. Returns
    ``(summary, failures)`` with one line per file that failed.
    """
    failures = []
    for n, src in enumerate(inputs, 1):
        job.check()
        job.prefix = f"File {n} of {len(inputs)}: "
        try:
            op(job, [src], _unique(folder, name_for(src)) if name_for else folder, opts)
        except (ToolError, PageRangeError) as e:
            failures.append(f"{src.name}: {str(e).splitlines()[0]}")
    job.prefix = ""
    if len(failures) == len(inputs):
        raise ToolError("None of the files could be processed.\n\n" + "\n".join(failures))
    return f"Processed {len(inputs) - len(failures)} of {_plural(len(inputs), 'file')}", failures


def _open(path, password=""):
    import pikepdf
    try:
        return pikepdf.open(path, password=password)
    except pikepdf.PasswordError:
        if password:
            raise ToolError(f"Wrong password for {Path(path).name}.")
        raise ToolError(f"{Path(path).name} is password protected. Use Unlock PDF first.")
    except pikepdf.PdfError as e:
        raise ToolError(f"{Path(path).name} could not be read as a PDF.\n\n{e}")


def _save_pages(src, indexes, target):
    import pikepdf
    dst = pikepdf.Pdf.new()
    for i in indexes:
        dst.pages.append(src.pages[i])
    dst.save(target)


# --- Organise -------------------------------------------------------------

def merge(job, inputs, output, opts):
    import pikepdf
    dst = pikepdf.Pdf.new()
    with contextlib.ExitStack() as stack:
        for path in inputs:
            job.status(f"Adding {path.name}")
            dst.pages.extend(stack.enter_context(_open(path)).pages)
        with _atomic(output) as tmp:
            dst.save(tmp)
    return f"Merged {_plural(len(inputs), 'file')} into {_plural(len(dst.pages), 'page')}"


def organise(job, inputs, output, opts):
    """Build a PDF from ``opts["pages"]``: (input number, page number, extra rotation), all 0-based."""
    import pikepdf
    plan = opts["pages"]
    if not plan:
        raise ToolError("There are no pages left to save.")
    dst = pikepdf.Pdf.new()
    with contextlib.ExitStack() as stack:
        sources = {}
        for which, index, rotation in plan:
            if which not in sources:
                sources[which] = stack.enter_context(_open(inputs[which]))
            dst.pages.append(sources[which].pages[index])
            if rotation % 360:
                dst.pages[-1].rotate(rotation % 360, relative=True)
        with _atomic(output) as tmp:
            dst.save(tmp)
    return f"Saved {_plural(len(plan), 'page')}"


def split(job, inputs, output, opts):
    src_path = inputs[0]
    with _open(src_path) as src, tempfile.TemporaryDirectory() as tmp:
        total = len(src.pages)
        if opts["mode"] == "ranges":
            groups = parse_groups(opts["ranges"], total)
            if not groups:
                raise ToolError("Enter the page ranges to split into, for example 1-3, 4-6")
        else:
            size = 1 if opts["mode"] == "each" else opts["every"]
            groups = [list(range(i, min(i + size, total))) for i in range(0, total, size)]
        width = len(str(len(groups)))
        for n, group in enumerate(groups, 1):
            job.status(f"Writing part {n} of {len(groups)}")
            part = Path(tmp) / "part.pdf"
            _save_pages(src, group, part)
            _place(part, output, f"{src_path.stem}-{n:0{width}d}.pdf")
    return f"Split into {_plural(len(groups), 'file')}"


def extract(job, inputs, output, opts):
    with _open(inputs[0]) as src:
        pages = parse_pages(opts["pages"], len(src.pages), empty_means_all=False)
        with _atomic(output) as tmp:
            _save_pages(src, pages, tmp)
    return f"Extracted {_plural(len(pages), 'page')}"


def delete(job, inputs, output, opts):
    with _open(inputs[0]) as src:
        total = len(src.pages)
        drop = set(parse_pages(opts["pages"], total, empty_means_all=False))
        if len(drop) == total:
            raise ToolError("That would delete every page.")
        with _atomic(output) as tmp:
            _save_pages(src, [i for i in range(total) if i not in drop], tmp)
    return f"Deleted {_plural(len(drop), 'page')}, {total - len(drop)} left"


def rotate(job, inputs, output, opts):
    with _open(inputs[0]) as pdf:
        pages = sorted(set(parse_pages(opts["pages"], len(pdf.pages))))
        for i in pages:
            pdf.pages[i].rotate(int(opts["angle"]), relative=True)
        with _atomic(output) as tmp:
            pdf.save(tmp)
    return f"Rotated {_plural(len(pages), 'page')}"


def reorder(job, inputs, output, opts):
    with _open(inputs[0]) as src:
        total = len(src.pages)
        if opts["mode"] == "reverse":
            order = list(reversed(range(total)))
        else:
            order = parse_pages(opts["order"], total, empty_means_all=False)
            if len(set(order)) != len(order):
                raise ToolError("A page is listed more than once in the new order.")
            order += [i for i in range(total) if i not in set(order)]
        with _atomic(output) as tmp:
            _save_pages(src, order, tmp)
    return f"Reordered {_plural(total, 'page')}"


# --- Optimise and convert -------------------------------------------------

def compress(job, inputs, output, opts):
    src = inputs[0]
    job.status("Compressing")
    with _atomic(output) as tmp:
        if opts["level"] == "lossless":
            import pikepdf
            with _open(src) as pdf:
                pdf.remove_unreferenced_resources()
                pdf.save(tmp, compress_streams=True, recompress_flate=True,
                         object_stream_mode=pikepdf.ObjectStreamMode.generate)
        else:
            job.run(["gs", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5", f"-dPDFSETTINGS=/{opts['level']}",
                     "-dNOPAUSE", "-dBATCH", "-dQUIET", "-dSAFER", f"-sOutputFile={tmp}", src], "Compression")
        before, after = src.stat().st_size, tmp.stat().st_size
        if after >= before:
            shutil.copyfile(src, tmp)
            return f"Already as small as it gets ({human_size(before)}), saved an unchanged copy"
    return f"{human_size(before)} → {human_size(after)} ({100 - after * 100 // before}% smaller)"


def pdf_to_images(job, inputs, output, opts):
    count = 0
    ext = "png" if opts["format"] == "png" else "jpg"
    for src in inputs:
        job.status(f"Rendering {src.name}")
        with tempfile.TemporaryDirectory() as tmp:
            job.run(["pdftoppm", f"-{opts['format']}", "-r", opts["dpi"], src, Path(tmp) / "page"], "Rendering")
            for image in sorted(Path(tmp).iterdir()):
                _place(image, output, f"{src.stem}-{image.stem.split('-')[-1]}.{ext}")
                count += 1
    return f"Saved {_plural(count, 'image')}"


PAGE_SIZES_MM = {"a4": (210, 297), "letter": (215.9, 279.4)}


def images_to_pdf(job, inputs, output, opts):
    import img2pdf
    from PIL import Image
    layout = None
    if opts["size"] in PAGE_SIZES_MM:
        size = tuple(img2pdf.mm_to_pt(v) for v in PAGE_SIZES_MM[opts["size"]])
        border = img2pdf.mm_to_pt(opts["margin"])
        layout = img2pdf.get_layout_fun(pagesize=size, border=(border, border), auto_orient=True)
    with tempfile.TemporaryDirectory() as tmp:
        sources = []
        for n, path in enumerate(inputs):
            job.status(f"Adding {path.name}")
            try:
                with Image.open(path) as im:
                    # img2pdf embeds images losslessly but refuses ones with transparency.
                    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
                        flat = Image.new("RGB", im.size, "white")
                        rgba = im.convert("RGBA")
                        flat.paste(rgba, mask=rgba.getchannel("A"))
                        path = Path(tmp) / f"{n}.png"
                        flat.save(path)
            except OSError as e:
                raise ToolError(f"{path.name} could not be read as an image.\n\n{e}")
            sources.append(str(path))
        with _atomic(output) as out:
            try:
                out.write_bytes(img2pdf.convert(sources, layout_fun=layout or img2pdf.default_layout_fun, rotation=img2pdf.Rotation.ifvalid))
            except img2pdf.ImageOpenError as e:
                raise ToolError(f"An image could not be converted.\n\n{e}")
    return f"Made a PDF with {_plural(len(inputs), 'page')}"


def office_to_pdf(job, inputs, output, opts):
    with tempfile.TemporaryDirectory() as tmp:
        # A private profile keeps this working while LibreOffice itself is open.
        profile = Path(tmp, "profile").as_uri()
        for src in inputs:
            job.status(f"Converting {src.name}")
            out = Path(tmp) / "out"
            job.run(["soffice", "--headless", "--norestore", f"-env:UserInstallation={profile}",
                     "--convert-to", "pdf", "--outdir", out, src], "Conversion")
            made = out / f"{src.stem}.pdf"
            if not made.exists():
                raise ToolError(f"LibreOffice could not convert {src.name}.")
            _place(made, output, made.name)
    return f"Converted {_plural(len(inputs), 'document')}"


def pdf_to_text(job, inputs, output, opts):
    job.status("Extracting text")
    with _atomic(output) as tmp:
        job.run(["pdftotext", *(["-layout"] if opts["layout"] else []), inputs[0], tmp], "Text extraction")
        if not tmp.read_text(errors="replace").strip():
            raise ToolError("No text found. If this is a scan, run OCR on it first.")
    return "Text extracted"


def ocr_languages():
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        return []
    return [line for line in out.splitlines()[1:] if line and line != "osd"]


def ocr(job, inputs, output, opts):
    job.status("Recognising text, this can take a while")
    args = ["ocrmypdf", "-l", opts["language"], {"skip": "--skip-text", "redo": "--redo-ocr"}[opts["existing"]]]
    if opts["deskew"]:
        if opts["existing"] == "redo":
            raise ToolError("Straightening pages can't be combined with redoing existing text.")
        args.append("--deskew")
    with _atomic(output) as tmp:
        job.run([*args, inputs[0], tmp], "OCR")
    return "Text recognised, the PDF is now searchable"


# --- Security -------------------------------------------------------------

def protect(job, inputs, output, opts):
    import pikepdf
    if not opts["password"]:
        raise ToolError("Enter a password.")
    if opts["password"] != opts["confirm"]:
        raise ToolError("The two passwords don't match.")
    with _open(inputs[0]) as pdf, _atomic(output) as tmp:
        pdf.save(tmp, encryption=pikepdf.Encryption(user=opts["password"], owner=opts["password"], R=6))
    return "Protected with AES-256"


def unlock(job, inputs, output, opts):
    with _open(inputs[0], opts["password"]) as pdf:
        if not pdf.is_encrypted:
            raise ToolError("This PDF isn't password protected.")
        with _atomic(output) as tmp:
            pdf.save(tmp)
    return "Password removed"


# --- Stamps ---------------------------------------------------------------

def _rotation(page):
    node = page.obj
    while node is not None:
        if "/Rotate" in node:
            return int(node["/Rotate"]) % 360
        node = node.get("/Parent")
    return 0


def _stamp(job, src_path, output, pages_spec, draw):
    """Draw on top of the selected pages. ``draw(ctx, n, total, w, h)`` works in
    upright page coordinates, origin top left, in PDF points."""
    import cairo
    with _open(src_path) as pdf, tempfile.TemporaryDirectory() as tmp:
        selected = sorted(set(parse_pages(pages_spec, len(pdf.pages))))
        overlay_path = str(Path(tmp) / "overlay.pdf")
        surface = cairo.PDFSurface(overlay_path, 1, 1)
        ctx = cairo.Context(surface)
        for n, i in enumerate(selected):
            job.check()
            box = [float(v) for v in pdf.pages[i].trimbox]
            w, h, rot = box[2] - box[0], box[3] - box[1], _rotation(pdf.pages[i])
            vw, vh = (h, w) if rot in (90, 270) else (w, h)
            # add_overlay compensates for /Rotate itself, so the overlay is drawn as the page is seen.
            surface.set_size(vw, vh)
            ctx.save()
            draw(ctx, n, len(selected), vw, vh)
            ctx.restore()
            ctx.show_page()
        surface.finish()
        with _open(overlay_path) as overlay:
            for n, i in enumerate(selected):
                pdf.pages[i].add_overlay(overlay.pages[n])
            with _atomic(output) as out:
                pdf.save(out)
    return len(selected)


def _layout(ctx, text, size, bold=False):
    import gi
    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo
    layout = PangoCairo.create_layout(ctx)
    font = Pango.FontDescription("Sans Bold" if bold else "Sans")
    font.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(font)
    layout.set_text(text, -1)
    _, extents = layout.get_pixel_extents()
    return layout, extents.width, extents.height, lambda: PangoCairo.show_layout(ctx, layout)


COLOURS = {"grey": (0.5, 0.5, 0.5), "red": (0.8, 0.1, 0.1), "blue": (0.1, 0.3, 0.8), "black": (0, 0, 0)}


def watermark(job, inputs, output, opts):
    text = opts["text"].strip()
    if not text:
        raise ToolError("Enter the watermark text.")

    def draw(ctx, n, total, w, h):
        _, tw, th, show = _layout(ctx, text, opts["size"], bold=True)
        ctx.translate(w / 2, h / 2)
        ctx.rotate(-math.radians(int(opts["angle"])))
        ctx.move_to(-tw / 2, -th / 2)
        ctx.set_source_rgba(*COLOURS[opts["colour"]], opts["opacity"] / 100)
        show()

    count = _stamp(job, inputs[0], output, opts["pages"], draw)
    return f"Watermarked {_plural(count, 'page')}"


NUMBER_FORMATS = {"n": "{n}", "page_n": "Page {n}", "n_of": "{n} / {total}", "page_n_of": "Page {n} of {total}"}


def page_numbers(job, inputs, output, opts):
    vertical, horizontal = opts["position"].split("-")
    margin = 28

    def draw(ctx, n, total, w, h):
        first = opts["start"]
        text = NUMBER_FORMATS[opts["format"]].format(n=first + n, total=first + total - 1)
        _, tw, th, show = _layout(ctx, text, opts["size"])
        x = {"left": margin, "center": (w - tw) / 2, "right": w - margin - tw}[horizontal]
        ctx.move_to(x, margin if vertical == "top" else h - margin - th)
        ctx.set_source_rgb(0, 0, 0)
        show()

    count = _stamp(job, inputs[0], output, opts["pages"], draw)
    return f"Numbered {_plural(count, 'page')}"
