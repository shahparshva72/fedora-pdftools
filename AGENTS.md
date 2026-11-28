# PDF Tools

Offline GTK4/libadwaita PDF toolbox for Fedora. Python, system packages only (no pip/venv at runtime).

- Run from the checkout: `python3 -m pdftools`
- Install for the user (launcher, desktop entry, icon): `./install.sh` (`--uninstall` to remove)
- Tests: `python3 -m unittest discover -s tests -t .` (tests skip when their dependency is not installed)
- Runtime packages: `sudo dnf install python3-pikepdf python3-img2pdf ocrmypdf tesseract-langpack-eng`
  plus ghostscript, poppler-utils and LibreOffice, which Fedora Workstation ships.

Layout: `pdftools/backend.py` holds every PDF operation and has no GTK imports; `pdftools/tools.py` is the
catalogue (inputs, options, dependencies) the UI is generated from; `pdftools/app.py` is the UI.
To add a tool, write `op(job, inputs, output, opts)` in the backend and add a `Tool(...)` entry.
