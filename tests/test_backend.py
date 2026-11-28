import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import cairo

from pdftools import backend
from pdftools.backend import Job, ToolError
from pdftools.tools import CATEGORIES, available

TOOLS = {t.id: t for _, tools in CATEGORIES for t in tools}


def defaults(tool_id, **overrides):
    return {o.key: o.default for o in TOOLS[tool_id].options} | overrides


def make_pdf(path, pages, size=(300, 400)):
    surface = cairo.PDFSurface(str(path), *size)
    ctx = cairo.Context(surface)
    ctx.set_font_size(24)
    for n in range(1, pages + 1):
        ctx.move_to(40, 80)
        ctx.show_text(f"Sheet{n}")
        ctx.show_page()
    surface.finish()
    return path


def text(path):
    """The text of each page, e.g. ["Sheet1", "Sheet2"]."""
    out = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, check=True).stdout
    return [page.split() for page in out.split("\f") if page.strip()]


def sheets(path):
    return [int(words[0].removeprefix("Sheet")) for words in text(path)]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.out = self.dir / "out.pdf"
        self.folder = self.dir / "outdir"
        self.folder.mkdir()

    def pdf(self, pages, name="in.pdf", **kw):
        return make_pdf(self.dir / name, pages, **kw)

    def run_tool(self, tool_id, inputs, output=None, **opts):
        return TOOLS[tool_id].run(Job(), inputs, output or self.out, defaults(tool_id, **opts))


@unittest.skipUnless(available("pikepdf"), "pikepdf not installed")
class Organise(Base):
    def test_merge_keeps_file_order(self):
        a, b = self.pdf(2, "a.pdf"), self.pdf(3, "b.pdf")
        self.run_tool("merge", [b, a])
        self.assertEqual(sheets(self.out), [1, 2, 3, 1, 2])

    def test_organise_reorders_rotates_and_combines_files(self):
        import pikepdf
        a, b = self.pdf(3, "a.pdf"), self.pdf(2, "b.pdf")
        TOOLS["organise"].run(Job(), [a, b], self.out, {"pages": [(1, 1, 0), (0, 2, 90), (0, 0, 450)]})
        with pikepdf.open(self.out) as pdf:
            self.assertEqual([int(p.get("/Rotate", 0)) for p in pdf.pages], [0, 90, 90])
        self.assertEqual(len(text(self.out)), 3)
        with self.assertRaisesRegex(ToolError, "no pages"):
            TOOLS["organise"].run(Job(), [a], self.out, {"pages": []})

    def test_split_each_every_and_ranges(self):
        src = self.pdf(5)
        self.run_tool("split", [src], self.folder)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [f"in-{n}.pdf" for n in range(1, 6)])
        self.run_tool("split", [src], self.folder, mode="every", every=2)
        self.assertEqual(sheets(self.folder / "in-3 (2).pdf"), [5])
        other = self.dir / "ranges"
        other.mkdir()
        self.run_tool("split", [src], other, mode="ranges", ranges="1-2, 4-")
        self.assertEqual([sheets(p) for p in sorted(other.iterdir())], [[1, 2], [4, 5]])

    def test_extract_delete_reorder(self):
        src = self.pdf(5)
        self.run_tool("extract", [src], pages="5, 1-2")
        self.assertEqual(sheets(self.out), [5, 1, 2])
        self.run_tool("delete", [src], pages="2-4")
        self.assertEqual(sheets(self.out), [1, 5])
        self.run_tool("reorder", [src], order="3, 1")
        self.assertEqual(sheets(self.out), [3, 1, 2, 4, 5])
        self.run_tool("reorder", [src], mode="reverse")
        self.assertEqual(sheets(self.out), [5, 4, 3, 2, 1])

    def test_delete_everything_is_refused(self):
        with self.assertRaises(ToolError):
            self.run_tool("delete", [self.pdf(2)], pages="1-2")
        self.assertFalse(self.out.exists())

    def test_rotate_selected_pages(self):
        import pikepdf
        self.run_tool("rotate", [self.pdf(3)], angle="270", pages="2")
        with pikepdf.open(self.out) as pdf:
            self.assertEqual([int(p.get("/Rotate", 0)) for p in pdf.pages], [0, 270, 0])

    def test_output_can_replace_the_input(self):
        src = self.pdf(3)
        self.run_tool("extract", [src], src, pages="2")
        self.assertEqual(sheets(src), [2])

    def test_failure_leaves_no_temp_files(self):
        bad = self.dir / "bad.pdf"
        bad.write_text("not a pdf")
        with self.assertRaises(ToolError):
            self.run_tool("merge", [self.pdf(1), bad])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["bad.pdf", "in.pdf", "outdir"])


@unittest.skipUnless(available("pikepdf"), "pikepdf not installed")
class SecurityAndStamps(Base):
    def test_protect_then_unlock(self):
        import pikepdf
        src, locked = self.pdf(2), self.dir / "locked.pdf"
        with self.assertRaisesRegex(ToolError, "match"):
            self.run_tool("protect", [src], locked, password="a", confirm="b")
        self.run_tool("protect", [src], locked, password="s3cret", confirm="s3cret")
        with self.assertRaises(pikepdf.PasswordError):
            pikepdf.open(locked)
        with self.assertRaisesRegex(ToolError, "Unlock PDF"):
            self.run_tool("merge", [locked])
        with self.assertRaisesRegex(ToolError, "Wrong password"):
            self.run_tool("unlock", [locked], password="nope")
        self.run_tool("unlock", [locked], password="s3cret")
        self.assertEqual(sheets(self.out), [1, 2])
        with self.assertRaisesRegex(ToolError, "isn't password protected"):
            self.run_tool("unlock", [src])

    def test_watermark_only_selected_pages(self):
        self.run_tool("watermark", [self.pdf(3)], text="DRAFT", angle="0", pages="1,3")
        self.assertEqual(["DRAFT" in words for words in text(self.out)], [True, False, True])

    def test_page_numbers(self):
        self.run_tool("page_numbers", [self.pdf(3)], format="page_n_of", start=5, pages="2-")
        pages = [" ".join(words) for words in text(self.out)]
        self.assertEqual(pages, ["Sheet1", "Sheet2 Page 5 of 6", "Sheet3 Page 6 of 6"])


class Convert(Base):
    @unittest.skipUnless(available("gs"), "ghostscript not installed")
    def test_compress_never_grows_the_file(self):
        src = self.pdf(3)
        self.run_tool("compress", [src])
        self.assertEqual(sheets(self.out), [1, 2, 3])
        self.assertLessEqual(self.out.stat().st_size, src.stat().st_size)

    @unittest.skipUnless(available("pikepdf"), "pikepdf not installed")
    def test_lossless_compress_keeps_pages_bit_for_bit(self):
        import pikepdf
        src = self.dir / "loose.pdf"
        with pikepdf.open(self.pdf(3)) as pdf:
            pdf.save(src, compress_streams=False, object_stream_mode=pikepdf.ObjectStreamMode.disable)
        self.run_tool("compress", [src], level="lossless")
        self.assertLess(self.out.stat().st_size, src.stat().st_size)
        with pikepdf.open(src) as before, pikepdf.open(self.out) as after:
            self.assertEqual([p.Contents.read_bytes() for p in before.pages],
                             [p.Contents.read_bytes() for p in after.pages])

    @unittest.skipUnless(available("pdftoppm"), "poppler-utils not installed")
    def test_pdf_to_images(self):
        self.run_tool("pdf_to_images", [self.pdf(2)], self.folder, format="jpeg", dpi="72")
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["in-1.jpg", "in-2.jpg"])

    @unittest.skipUnless(available("img2pdf"), "img2pdf not installed")
    def test_images_to_pdf_including_transparency(self):
        from PIL import Image
        opaque, clear = self.dir / "a.jpg", self.dir / "b.png"
        Image.new("RGB", (200, 100), "red").save(opaque)
        Image.new("RGBA", (100, 200), (0, 0, 255, 128)).save(clear)
        for size in ("fit", "a4"):
            self.run_tool("images_to_pdf", [opaque, clear], size=size)
            info = subprocess.run(["pdfinfo", str(self.out)], capture_output=True, text=True).stdout
            self.assertIn("Pages:           2", info)

    @unittest.skipUnless(available("pdftotext"), "poppler-utils not installed")
    def test_pdf_to_text(self):
        out = self.dir / "out.txt"
        self.run_tool("pdf_to_text", [self.pdf(2)], out)
        self.assertEqual(out.read_text().split(), ["Sheet1", "Sheet2"])

    @unittest.skipUnless(available("soffice"), "libreoffice not installed")
    def test_office_to_pdf(self):
        src = self.dir / "notes.txt"
        src.write_text("hello from libreoffice")
        self.run_tool("office_to_pdf", [src], self.folder)
        self.assertEqual(text(self.folder / "notes.pdf"), [["hello", "from", "libreoffice"]])

    @unittest.skipUnless(available("ocrmypdf"), "ocrmypdf not installed")
    def test_ocr(self):
        from PIL import Image, ImageDraw, ImageFont
        scan = self.dir / "scan.png"
        im = Image.new("RGB", (1000, 300), "white")
        ImageDraw.Draw(im).text((50, 100), "Fedora", fill="black", font=ImageFont.load_default(size=120))
        im.save(scan, dpi=(150, 150))
        pdf = self.dir / "scan.pdf"
        im.save(pdf, resolution=150)
        self.run_tool("ocr", [pdf])
        self.assertEqual(text(self.out), [["Fedora"]])


class Batch(Base):
    @unittest.skipUnless(available("pikepdf"), "pikepdf not installed")
    def test_each_file_gets_its_own_output_and_bad_files_are_reported(self):
        tool = TOOLS["rotate"]
        good, short = self.pdf(3, "good.pdf"), self.pdf(1, "short.pdf")
        (self.folder / "good-rotated.pdf").write_text("already here")
        statuses = []
        summary, failures = backend.run_batch(Job(statuses.append), tool.run, [good, short], self.folder,
                                              defaults("rotate", pages="2"), tool.output_name)
        self.assertEqual(summary, "Processed 1 of 2 files")
        self.assertEqual(failures, ["short.pdf: Page 2 is out of range: the document has 1 page"])
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["good-rotated (2).pdf", "good-rotated.pdf"])
        self.assertEqual((self.folder / "good-rotated.pdf").read_text(), "already here")

    @unittest.skipUnless(available("pikepdf"), "pikepdf not installed")
    def test_folder_tools_and_total_failure(self):
        a, b = self.pdf(2, "a.pdf"), self.pdf(1, "b.pdf")
        backend.run_batch(Job(), TOOLS["split"].run, [a, b], self.folder, defaults("split"))
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["a-1.pdf", "a-2.pdf", "b-1.pdf"])
        with self.assertRaisesRegex(ToolError, "None of the files"):
            backend.run_batch(Job(), TOOLS["extract"].run, [a, b], self.folder, defaults("extract", pages="7"),
                              TOOLS["extract"].output_name)

    @unittest.skipUnless(available("pdftotext"), "poppler-utils not installed")
    def test_status_says_which_file(self):
        statuses = []
        backend.run_batch(Job(statuses.append), TOOLS["pdf_to_text"].run, [self.pdf(1, "a.pdf"), self.pdf(1, "b.pdf")],
                          self.folder, defaults("pdf_to_text"), TOOLS["pdf_to_text"].output_name)
        self.assertEqual(statuses, ["File 1 of 2: Extracting text", "File 2 of 2: Extracting text"])
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["a.txt", "b.txt"])


class Jobs(Base):
    def test_cancelled_job_stops_before_running(self):
        job = Job()
        job.cancel()
        with self.assertRaises(backend.Cancelled):
            job.run(["true"], "Nothing")

    def test_missing_program_is_reported(self):
        with self.assertRaisesRegex(ToolError, "not installed"):
            Job().run(["definitely-not-a-program"], "Nothing")


if __name__ == "__main__":
    unittest.main()
