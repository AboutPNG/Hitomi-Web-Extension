#!/usr/bin/env bash
# Installs the helper program for the Media Downloader extension and builds
# the extension file (dist/media-downloader.xpi).
# Works for Firefox, Zen and other Firefox-based browsers. No sudo needed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NAME="media_downloader_host"
EXT_ID="media-downloader@local"
LIB_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/media-downloader"
HOST_PATH="$LIB_DIR/$NAME.py"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }

bold "Checking requirements"
[ -x /usr/bin/python3 ] && ok "python3" || { warn "/usr/bin/python3 not found. Install Python 3 with your package manager."; exit 1; }
missing=0
if command -v gallery-dl >/dev/null; then ok "gallery-dl $(gallery-dl --version)"; else warn "gallery-dl missing (install via your package manager or pipx install gallery-dl)"; missing=1; fi
if command -v yt-dlp >/dev/null; then ok "yt-dlp $(yt-dlp --version)"; else warn "yt-dlp missing (install via your package manager or pipx install yt-dlp)"; missing=1; fi
if command -v ffmpeg >/dev/null; then ok "ffmpeg"; else warn "ffmpeg missing (needed to merge video + audio and convert GIFs)"; missing=1; fi
if command -v deno >/dev/null; then ok "deno (for YouTube)"; else warn "deno missing; some YouTube videos may fail without a JS runtime"; fi

bold "Installing the helper"
install -Dm755 "$HERE/native/$NAME.py" "$HOST_PATH"
ok "$HOST_PATH"

manifest() {
  cat <<EOF
{
  "name": "$NAME",
  "description": "Runs gallery-dl and yt-dlp for the Media Downloader extension",
  "path": "$HOST_PATH",
  "type": "stdio",
  "allowed_extensions": ["$EXT_ID"]
}
EOF
}

# ~/.mozilla is used by Firefox, Zen and most forks; a few forks use their own folder.
targets=("$HOME/.mozilla/native-messaging-hosts")
for d in "$HOME/.librewolf" "$HOME/.waterfox" "$HOME/.floorp"; do
  [ -d "$d" ] && targets+=("$d/native-messaging-hosts")
done
for t in "${targets[@]}"; do
  mkdir -p "$t"
  manifest > "$t/$NAME.json"
  ok "registered in $t"
done

bold "Building the extension"
mkdir -p "$HERE/dist"
/usr/bin/python3 -I - "$HERE/extension" "$HERE/dist/media-downloader.xpi" <<'PY'
import os, sys, zipfile
src, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk(src):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(root, f)
            z.write(p, os.path.relpath(p, src))
PY
ok "$HERE/dist/media-downloader.xpi"

echo
bold "Done. Now add the extension to your browser:"
cat <<EOF

  Zen Browser (permanent install):
    1. Open about:config, search  xpinstall.signatures.required  and set it to false.
    2. Open about:addons, click the gear icon, choose "Install Add-on From File…"
       and pick:  $HERE/dist/media-downloader.xpi

  Firefox (temporary, removed when Firefox restarts):
    Open about:debugging#/runtime/this-firefox, click "Load Temporary Add-on…"
    and pick:  $HERE/extension/manifest.json

EOF
[ "$missing" = 1 ] && warn "Install the missing programs listed above, or some downloads will fail."
exit 0
