#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
dest="$HOME/Applications/Aperture.app"
if [ -e "$dest" ]; then
    echo "Move the existing $dest aside before installing." >&2
    exit 1
fi
mkdir -p "$HOME/Applications"
temp=$(mktemp -d "$HOME/Applications/.aperture.XXXXXXXX")
trap 'rm -rf "$temp"' EXIT
app="$temp/Aperture.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp macos/Info.plist "$app/Contents/"
cp plugins/aperture/*.py "$app/Contents/Resources/"
swiftc -parse-as-library -target "$(uname -m)-apple-macosx13.0" macos/Aperture.swift -o "$app/Contents/MacOS/Aperture"
codesign --sign - --force "$app"
codesign --verify --strict "$app"
mv "$app" "$dest"
echo "Installed $dest"
