# PDF Tools

Offline GTK4/libadwaita PDF toolbox for Fedora. Python, system packages only (no pip/venv at runtime).

- Run from the checkout: `python3 -m pdftools`
- Install for the user (launcher, desktop entry, icon): `./install.sh` (`--uninstall` to remove)
- Build the RPM into `dist/`: `./packaging/build-rpm.sh` (needs rpm-build and desktop-file-utils)
- Tests: `python3 -m unittest discover -s tests -t .` (tests skip when their dependency is not installed)
- Runtime packages: `sudo dnf install python3-pikepdf python3-img2pdf ocrmypdf tesseract-langpack-eng`
  plus ghostscript, poppler-utils and LibreOffice, which Fedora Workstation ships.

Layout: `pdftools/backend.py` holds every PDF operation and has no GTK imports; `pdftools/tools.py` is the
catalogue (inputs, options, dependencies) the UI is generated from; `pdftools/app.py` is the UI.
To add a tool, write `op(job, inputs, output, opts)` in the backend and add a `Tool(...)` entry.
Tools with `batch=True` (the default) get multi-file processing for free through `backend.run_batch`.
The thumbnail organiser is `OrganisePage` in `app.py`; it is used for tools marked `visual=True`.

When testing the UI from a script while the installed app is open, add `Gio.ApplicationFlags.NON_UNIQUE`
to the app's flags, otherwise the script just activates the running instance and exits.
Version lives in both `pdftools/__init__.py` and `packaging/fedora-pdftools.spec`.
