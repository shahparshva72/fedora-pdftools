"""The tool catalogue: what each tool accepts, its options, and which backend function runs it."""

import importlib.util
import shutil
from dataclasses import dataclass, field

from . import backend

PDF = ("PDF documents", ["application/pdf"], ["pdf"])
IMAGES = ("Images", ["image/png", "image/jpeg", "image/tiff", "image/gif", "image/bmp", "image/webp"],
          ["png", "jpg", "jpeg", "tif", "tiff", "gif", "bmp", "webp"])
OFFICE = ("Office documents", [],
          ["odt", "ods", "odp", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "rtf", "txt", "csv"])

# What a tool needs -> the Fedora package that provides it.
PACKAGES = {
    "pikepdf": "python3-pikepdf",
    "img2pdf": "python3-img2pdf",
    "gs": "ghostscript",
    "pdftoppm": "poppler-utils",
    "pdftotext": "poppler-utils",
    "soffice": "libreoffice-writer libreoffice-calc libreoffice-impress",
    "ocrmypdf": "ocrmypdf tesseract-langpack-eng",
}
MODULES = {"pikepdf", "img2pdf"}

PAGES_HINT = "For example 1-3, 5, 8-"


@dataclass
class Opt:
    key: str
    label: str
    kind: str  # text, password, int, choice, bool
    default: object = ""
    choices: object = ()  # (value, label) pairs, or a function returning them
    lo: int = 0
    hi: int = 100
    hint: str = ""
    show_if: tuple = ()  # (other option's key, value it must have)


@dataclass
class Tool:
    id: str
    title: str
    description: str
    icon: str
    run: object
    needs: tuple
    accepts: tuple = PDF
    multiple: bool = False  # the operation itself combines several files
    batch: bool = True  # otherwise several files are processed one by one into a folder
    visual: bool = False  # uses the thumbnail page organiser instead of an options form
    output: str = "pdf"  # pdf, txt or folder
    suffix: str = ""
    action: str = ""
    options: list = field(default_factory=list)

    @property
    def many(self):
        return self.multiple or self.batch

    def output_name(self, src):
        ext = "pdf" if self.output == "folder" else self.output
        return f"{src.stem}-{self.suffix}.{ext}" if self.suffix else f"{src.stem}.{ext}"

    def missing(self):
        return [n for n in self.needs if not available(n)]


def available(need):
    if need in MODULES:
        return importlib.util.find_spec(need) is not None
    return shutil.which(need) is not None


def missing_packages():
    needs = {n for _, tools in CATEGORIES for t in tools for n in t.missing()}
    return sorted({pkg for n in needs for pkg in PACKAGES[n].split()})


def _pages(label="Pages", hint=f"Leave empty for all pages. {PAGES_HINT}"):
    return Opt("pages", label, "text", hint=hint)


def _ocr_languages():
    return [(code, code) for code in backend.ocr_languages()] or [("eng", "eng")]


CATEGORIES = [
    ("Organise", [
        Tool("organise", "Organise pages", "See every page, then reorder, rotate and delete by hand",
             "view-grid-symbolic", backend.organise, ("pikepdf",), multiple=True, visual=True,
             suffix="organised", action="Save"),
        Tool("merge", "Merge PDF", "Combine several PDFs into one, in the order you choose",
             "edit-copy-symbolic", backend.merge, ("pikepdf",), multiple=True, suffix="merged", action="Merge"),
        Tool("split", "Split PDF", "Break one PDF into several files",
             "edit-cut-symbolic", backend.split, ("pikepdf",), output="folder", action="Split", options=[
                 Opt("mode", "Split", "choice", "each", [("each", "Every page into its own file"),
                                                         ("every", "Every few pages"),
                                                         ("ranges", "By page ranges")]),
                 Opt("every", "Pages per file", "int", 2, lo=1, hi=9999, show_if=("mode", "every")),
                 Opt("ranges", "Ranges", "text", hint="One file per range, for example 1-3, 4-6, 7-",
                     show_if=("mode", "ranges")),
             ]),
        Tool("extract", "Extract pages", "Keep only the pages you pick, in a new PDF",
             "edit-select-all-symbolic", backend.extract, ("pikepdf",), suffix="extract", action="Extract",
             options=[_pages("Pages to keep", PAGES_HINT)]),
        Tool("delete", "Delete pages", "Remove pages you don't want",
             "user-trash-symbolic", backend.delete, ("pikepdf",), suffix="trimmed", action="Delete pages",
             options=[_pages("Pages to delete", PAGES_HINT)]),
        Tool("rotate", "Rotate PDF", "Turn pages that are sideways or upside down",
             "object-rotate-right-symbolic", backend.rotate, ("pikepdf",), suffix="rotated", action="Rotate",
             options=[
                 Opt("angle", "Rotate", "choice", "90", [("90", "90° clockwise"), ("270", "90° anticlockwise"),
                                                         ("180", "180°")]),
                 _pages(),
             ]),
        Tool("reorder", "Reorder pages", "Reverse the pages or put them in a new order",
             "view-sort-ascending-symbolic", backend.reorder, ("pikepdf",), suffix="reordered", action="Reorder",
             options=[
                 Opt("mode", "Order", "choice", "custom", [("custom", "Custom order"), ("reverse", "Reverse")]),
                 Opt("order", "New order", "text", show_if=("mode", "custom"),
                     hint="For example 3, 1, 2. Pages you leave out follow in their original order"),
             ]),
    ]),
    ("Optimise and convert", [
        Tool("compress", "Compress PDF", "Make a PDF smaller, with or without lowering image quality",
             "folder-download-symbolic", backend.compress, ("gs", "pikepdf"), suffix="compressed", action="Compress",
             options=[Opt("level", "Compression", "choice", "ebook", [
                 ("printer", "Light: best quality, 300 dpi images"),
                 ("ebook", "Recommended: good quality, 150 dpi images"),
                 ("screen", "Strong: smallest file, 72 dpi images"),
                 ("lossless", "Lossless: repack only, nothing is changed")])]),
        Tool("pdf_to_images", "PDF to images", "Save every page as a PNG or JPEG",
             "image-x-generic-symbolic", backend.pdf_to_images, ("pdftoppm",), multiple=True, output="folder",
             action="Convert", options=[
                 Opt("format", "Format", "choice", "png", [("png", "PNG"), ("jpeg", "JPEG")]),
                 Opt("dpi", "Resolution", "choice", "150", [("72", "72 dpi, screen"), ("150", "150 dpi, standard"),
                                                           ("300", "300 dpi, print")]),
             ]),
        Tool("images_to_pdf", "Images to PDF", "Turn photos or scans into a PDF, one image per page",
             "insert-image-symbolic", backend.images_to_pdf, ("img2pdf",), accepts=IMAGES, multiple=True,
             suffix="images", action="Create PDF", options=[
                 Opt("size", "Page size", "choice", "fit", [("fit", "Same as each image"), ("a4", "A4"),
                                                            ("letter", "US Letter")]),
                 Opt("margin", "Margin (mm)", "int", 10, lo=0, hi=50, show_if=("size", ("a4", "letter"))),
             ]),
        Tool("office_to_pdf", "Office to PDF", "Convert Word, Excel, PowerPoint and OpenDocument files",
             "x-office-document-symbolic", backend.office_to_pdf, ("soffice",), accepts=OFFICE, multiple=True,
             output="folder", action="Convert"),
        Tool("pdf_to_text", "PDF to text", "Pull the text out into a plain text file",
             "text-x-generic-symbolic", backend.pdf_to_text, ("pdftotext",), output="txt", action="Extract text",
             options=[Opt("layout", "Keep the page layout", "bool", True,
                          hint="Preserves columns and tables using spaces")]),
        Tool("ocr", "OCR PDF", "Make a scanned PDF searchable and selectable",
             "edit-find-symbolic", backend.ocr, ("ocrmypdf",), suffix="ocr", action="Recognise text", options=[
                 Opt("language", "Language", "choice", "eng", _ocr_languages),
                 Opt("existing", "Pages that already have text", "choice", "skip",
                     [("skip", "Leave as they are"), ("redo", "Redo the text layer")]),
                 Opt("deskew", "Straighten crooked pages", "bool", False),
             ]),
    ]),
    ("Security and stamps", [
        Tool("protect", "Protect PDF", "Require a password to open the PDF",
             "channel-secure-symbolic", backend.protect, ("pikepdf",), suffix="protected", action="Protect",
             options=[Opt("password", "Password", "password"), Opt("confirm", "Confirm password", "password")]),
        Tool("unlock", "Unlock PDF", "Remove the password from a PDF you can open",
             "channel-insecure-symbolic", backend.unlock, ("pikepdf",), suffix="unlocked", action="Unlock",
             options=[Opt("password", "Current password", "password")]),
        Tool("watermark", "Watermark", "Stamp text such as DRAFT across the pages",
             "insert-text-symbolic", backend.watermark, ("pikepdf",), suffix="watermarked", action="Add watermark",
             options=[
                 Opt("text", "Text", "text", "CONFIDENTIAL"),
                 Opt("size", "Font size", "int", 60, lo=8, hi=300),
                 Opt("opacity", "Opacity (%)", "int", 30, lo=5, hi=100),
                 Opt("angle", "Direction", "choice", "45", [("45", "Diagonal"), ("0", "Horizontal")]),
                 Opt("colour", "Colour", "choice", "grey", [("grey", "Grey"), ("red", "Red"), ("blue", "Blue"),
                                                           ("black", "Black")]),
                 _pages(),
             ]),
        Tool("page_numbers", "Page numbers", "Number the pages in the header or footer",
             "view-list-ordered-symbolic", backend.page_numbers, ("pikepdf",), suffix="numbered",
             action="Add numbers", options=[
                 Opt("position", "Position", "choice", "bottom-center", [
                     ("bottom-center", "Bottom centre"), ("bottom-right", "Bottom right"),
                     ("bottom-left", "Bottom left"), ("top-center", "Top centre"),
                     ("top-right", "Top right"), ("top-left", "Top left")]),
                 Opt("format", "Style", "choice", "n", [("n", "1"), ("page_n", "Page 1"), ("n_of", "1 / 12"),
                                                        ("page_n_of", "Page 1 of 12")]),
                 Opt("start", "First number", "int", 1, lo=0, hi=99999),
                 Opt("size", "Font size", "int", 11, lo=6, hi=48),
                 _pages(hint=f"Leave empty to number every page. {PAGES_HINT}"),
             ]),
    ]),
]
