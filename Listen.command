#!/bin/sh
# Finder opens this in Terminal. Keep the thread link out of shell history.
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
printf 'Paste a local T3 thread link or ID, then press Return.\n> '
IFS= read -r thread
[ -n "$thread" ] || exit 0
exec ./aperture watch "$thread"
