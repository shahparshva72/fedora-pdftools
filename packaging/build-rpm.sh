#!/usr/bin/env bash
# Builds the RPM from the files in this checkout (committed or not) into dist/.
# Needs: sudo dnf install rpm-build desktop-file-utils
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
spec="$repo/packaging/fedora-pdftools.spec"
top="$repo/dist/rpmbuild"
version="$(sed -n 's/^Version:[[:space:]]*//p' "$spec")"

rm -rf "$top"
mkdir -p "$top/SOURCES"
git -C "$repo" ls-files -z --cached --others --exclude-standard \
    | tar -C "$repo" --null -T - --transform "s|^|fedora-pdftools-$version/|" \
          -czf "$top/SOURCES/fedora-pdftools-$version.tar.gz"
rpmbuild -bb --define "_topdir $top" "$spec"
cp "$top"/RPMS/noarch/*.rpm "$repo/dist/"
echo
echo "Built:"
ls "$repo"/dist/*.rpm
