# PDF Tools

An offline PDF toolbox for Fedora, in the spirit of iLovePDF but running entirely on your own machine.
It is a native GNOME app (GTK4 and libadwaita). Your files are never uploaded anywhere: the app has no
network code and no server, and every operation runs through local libraries and programs.

## Tools

| Group | Tool | What it does |
|---|---|---|
| Organise | Merge PDF | Combine several PDFs into one, in the order you choose |
| | Split PDF | One file per page, every few pages, or by page ranges |
| | Extract pages | Keep only the pages you pick |
| | Delete pages | Remove pages you don't want |
| | Rotate PDF | Rotate all or selected pages by 90° or 180° |
| | Reorder pages | Reverse the document or give a new page order |
| Optimise and convert | Compress PDF | Shrink a PDF by downsampling its images (three levels) |
| | PDF to images | Save every page as PNG or JPEG at 72, 150 or 300 dpi |
| | Images to PDF | One image per page, at image size, A4 or US Letter |
| | Office to PDF | Convert Word, Excel, PowerPoint and OpenDocument files |
| | PDF to text | Extract the text into a plain text file |
| | OCR PDF | Make a scanned PDF searchable and selectable |
| Security and stamps | Protect PDF | Require a password to open the PDF (AES-256) |
| | Unlock PDF | Remove the password from a PDF you can open |
| | Watermark | Stamp text such as DRAFT across the pages |
| | Page numbers | Number pages in the header or footer |

## Requirements

Fedora Workstation with GNOME. Developed and tested on Fedora 45 with Python 3.15, GTK 4.24 and
libadwaita 1.10. Everything comes from the Fedora repositories; nothing is installed with pip.

## Installation

1. Install the packages the tools rely on. Fedora Workstation already ships most of them, so on a
   default install only the last line is new:

   ```
   sudo dnf install python3-gobject gtk4 libadwaita poppler-glib python3-cairo python3-pillow \
       ghostscript poppler-utils libreoffice-writer libreoffice-calc libreoffice-impress \
       python3-pikepdf python3-img2pdf ocrmypdf tesseract-langpack-eng
   ```

2. Get the code and run the installer:

   ```
   git clone https://github.com/shahparshva72/fedora-pdftools.git
   cd fedora-pdftools
   ./install.sh
   ```

The installer needs no root access. It adds, for your user only:

- a `pdftools` command in `~/.local/bin`
- a PDF Tools entry in the app grid, also offered under "Open With" for PDF files
- the app icon

The launcher points at the cloned folder, so keep the folder where it is. If you move it, run
`./install.sh` again from the new location.

To remove the app, run `./install.sh --uninstall`. This removes the launcher, app grid entry and icon;
it leaves the cloned folder and the dnf packages alone.

To try the app without installing it, run `python3 -m pdftools` from the cloned folder.

## Using it

1. Pick a tool on the home screen.
2. Add files with the button or drag them into the window. Tools that take several files let you
   reorder them with the arrow buttons.
3. Set any options and press the action button.
4. Choose where to save. Tools that produce several files (Split, PDF to images, Office to PDF) ask
   for a folder instead and never overwrite files already in it.

Page fields accept single pages and ranges separated by commas:

| You type | Meaning |
|---|---|
| `1-3, 5` | Pages 1, 2, 3 and 5 |
| `8-` | Page 8 to the end |
| `-4` | The start to page 4 |
| `5-2` | Pages 5, 4, 3, 2, in that order |

Things worth knowing:

- A tool whose package is missing is greyed out, and a banner offers the install command to copy.
- Password-protected PDFs must go through Unlock PDF before other tools can use them.
- Going back from a tool while it is working cancels the job. A cancelled or failed job leaves no
  partial output file.
- Reorder takes a typed order such as `3, 1, 2`; pages you leave out follow in their original order.
  There is no thumbnail drag-and-drop view.
- Compress never makes a file bigger: if nothing can be saved, you get an unchanged copy.
- OCR offers the languages Tesseract has installed. The command above installs English; add others with,
  for example, `sudo dnf install tesseract-langpack-deu`, then restart the app.

## Development

Run the tests from the project folder:

```
python3 -m unittest discover -s tests -t .
```

A test is skipped when the package its tool needs is not installed.

| Path | Contents |
|---|---|
| `pdftools/backend.py` | Every PDF operation. No GTK imports, so it can be tested without a display |
| `pdftools/tools.py` | The tool catalogue: inputs, options and dependencies. The UI is generated from it |
| `pdftools/app.py` | The GTK4/libadwaita interface |
| `pdftools/pages.py` | The page range parser |
| `data/` | Desktop entry template and icon |
| `tests/` | Backend and page range tests |

To add a tool, write a function `op(job, inputs, output, opts)` in `backend.py` and add a `Tool(...)`
entry to `tools.py`; the home screen card and options page are created from that entry.

What does the work:

| Tools | Engine |
|---|---|
| Merge, split, extract, delete, rotate, reorder, protect, unlock | pikepdf (qpdf) |
| Watermark, page numbers | cairo and Pango for the stamp, pikepdf to apply it |
| Compress | Ghostscript |
| PDF to images, PDF to text | Poppler (`pdftoppm`, `pdftotext`) |
| Images to PDF | img2pdf and Pillow |
| Office to PDF | LibreOffice, headless |
| OCR | ocrmypdf and Tesseract |
