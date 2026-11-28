Name:           fedora-pdftools
Version:        0.2.0
Release:        1%{?dist}
Summary:        Offline PDF toolbox for GNOME: merge, split, compress, convert, OCR
License:        MIT
URL:            https://github.com/shahparshva72/fedora-pdftools
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  desktop-file-utils

Requires:       python3
Requires:       python3-gobject
Requires:       python3-cairo
Requires:       python3-pillow
Requires:       python3-pikepdf
Requires:       python3-img2pdf
Requires:       gtk4
Requires:       libadwaita
Requires:       poppler-glib
Requires:       poppler-utils
Requires:       ghostscript
Requires:       hicolor-icon-theme
# The tools that use these are greyed out in the app when they are missing.
Recommends:     ocrmypdf
Recommends:     tesseract-langpack-eng
Recommends:     libreoffice-writer
Recommends:     libreoffice-calc
Recommends:     libreoffice-impress

%description
PDF Tools is a GTK4/libadwaita application for everyday PDF work: organise
pages visually, merge, split, rotate, compress, convert to and from images and
office documents, extract text, OCR scans, add or remove passwords, and stamp
watermarks and page numbers. Everything runs on the local machine; no file is
ever uploaded.

%prep
%autosetup

%build

%install
install -d %{buildroot}%{_datadir}/%{name}
cp -a pdftools %{buildroot}%{_datadir}/%{name}/

install -d %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/pdftools <<'LAUNCHER'
#!/bin/sh
PYTHONPATH="%{_datadir}/%{name}${PYTHONPATH:+:$PYTHONPATH}" exec /usr/bin/python3 -m pdftools "$@"
LAUNCHER
chmod 755 %{buildroot}%{_bindir}/pdftools

install -d %{buildroot}%{_datadir}/applications
sed 's|@LAUNCHER@|pdftools|' data/org.local.PdfTools.desktop.in \
    > %{buildroot}%{_datadir}/applications/org.local.PdfTools.desktop
install -Dpm 644 data/org.local.PdfTools.svg \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/org.local.PdfTools.svg

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/org.local.PdfTools.desktop

%files
%license LICENSE
%doc README.md
%{_bindir}/pdftools
%{_datadir}/%{name}/
%{_datadir}/applications/org.local.PdfTools.desktop
%{_datadir}/icons/hicolor/scalable/apps/org.local.PdfTools.svg

%changelog
* Sat Nov 28 2026 Parshva Shah <shahparshva72@gmail.com> - 0.2.0-1
- Visual page organiser, batch processing, lossless compression
- First RPM package
