#!/usr/bin/env bash
# Removes the Media Downloader helper. Your downloaded files are never touched.
# Pass --purge to also delete the download history (the list in the manager).
set -euo pipefail

NAME="media_downloader_host"
LIB_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/media-downloader"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/media-downloader"

for d in "$HOME/.mozilla" "$HOME/.librewolf" "$HOME/.waterfox" "$HOME/.floorp"; do
  f="$d/native-messaging-hosts/$NAME.json"
  [ -f "$f" ] && rm -v "$f"
done
[ -d "$LIB_DIR" ] && rm -rv "$LIB_DIR"

if [ "${1:-}" = "--purge" ]; then
  [ -d "$STATE_DIR" ] && rm -rv "$STATE_DIR"
else
  echo "Kept the download history in $STATE_DIR (run with --purge to delete it)."
fi
echo "Helper removed. Remove the extension itself from about:addons."
