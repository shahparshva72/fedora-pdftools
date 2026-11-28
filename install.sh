#!/usr/bin/env bash
# Adds PDF Tools to the GNOME app grid for the current user. Run with --uninstall to remove it.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
launcher="$HOME/.local/bin/pdftools"
desktop="$data/applications/org.local.PdfTools.desktop"
icon="$data/icons/hicolor/scalable/apps/org.local.PdfTools.svg"

if [[ "${1:-}" == "--uninstall" ]]; then
    rm -f "$launcher" "$desktop" "$icon"
    update-desktop-database "$data/applications" 2>/dev/null || true
    echo "PDF Tools removed."
    exit 0
fi

mkdir -p "$(dirname "$launcher")" "$(dirname "$desktop")" "$(dirname "$icon")"
printf '#!/bin/sh\nPYTHONPATH="%s${PYTHONPATH:+:$PYTHONPATH}" exec /usr/bin/python3 -m pdftools "$@"\n' "$here" > "$launcher"
chmod +x "$launcher"
sed "s|@LAUNCHER@|$launcher|" "$here/data/org.local.PdfTools.desktop.in" > "$desktop"
cp "$here/data/org.local.PdfTools.svg" "$icon"
update-desktop-database "$data/applications" 2>/dev/null || true
gtk4-update-icon-cache -q -t "$data/icons/hicolor" 2>/dev/null || true
echo "Installed. Look for PDF Tools in the app grid, or run: pdftools"

missing="$(cd "$here" && /usr/bin/python3 -c 'from pdftools.tools import missing_packages; print(" ".join(missing_packages()))')"
if [[ -n "$missing" ]]; then
    echo
    echo "Some tools stay greyed out until these packages are installed:"
    echo "    sudo dnf install $missing"
fi
