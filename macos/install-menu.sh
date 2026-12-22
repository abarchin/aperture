#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
home=$(python3 -B -c 'from plugins.aperture.launch import data_dir; print(data_dir())')
test -x "$home/venv/bin/python" || { echo "Install the Aperture speech runtime first." >&2; exit 1; }
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
swiftc -parse-as-library -O macos/ApertureMenu.swift -o "$temp/ApertureMenu"
codesign --force --sign - "$temp/ApertureMenu"
codesign --verify --strict "$temp/ApertureMenu"
mv "$temp/ApertureMenu" "$home/ApertureMenu"
python3 -B -c 'from plugins.aperture.launch import data_dir, start_menu; start_menu(data_dir())'
