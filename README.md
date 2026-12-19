# Media Downloader for Firefox / Zen

A browser extension inspired by Hitomi Downloader, built natively for Linux and Windows:
one click on the toolbar button downloads the gallery, image set, video or
audio on the current page. It uses **gallery-dl** (images, galleries, posts on
1000+ sites) and **yt-dlp** (video and audio from thousands of sites).

## Requirements

- Linux or Windows 10/11 with Python 3
- Firefox, Zen Browser, LibreWolf, Waterfox, or Floorp
- **yt-dlp** (video & audio downloads)
- **gallery-dl** (image & gallery downloads)
- **ffmpeg** (merging video + audio, GIF conversion, and local thumbnails)
- **deno** *(optional, recommended for YouTube JS challenges)*

## How it fits together

```
toolbar popup / download manager / right-click menu      (extension/)
                 │  native messaging
                 ▼
media_downloader_host.py        (native/, installed per-user by the installer)
                 │  starts one worker per download, in the background
                 ▼
gallery-dl  or  yt-dlp   →   ~/Downloads/Media Downloader/<site>/…
```

Browser extensions can't start programs by themselves, so a small Python
helper does that. Downloads run as their own processes: closing the browser
doesn't stop them, and the queue continues when you come back.

## Install

### Windows

1. Clone or download this repository and extract it.
2. Double-click **`install.bat`** (or run `.\install.ps1 -InstallDeps` in PowerShell).
   - No Administrator privileges are required.
   - It detects Python 3 (and offers to install it via `winget` if missing), offers to install missing `yt-dlp`, `gallery-dl`, `ffmpeg`, and `deno`, registers the native helper under `HKCU\Software\Mozilla\NativeMessagingHosts\media_downloader_host`, and builds `dist\media-downloader.xpi`.
3. Add the extension to your browser (see step 3 below).

### Linux

1. Install the command-line downloaders:

   **Arch Linux:**
   ```bash
   sudo pacman -S python yt-dlp ffmpeg deno
   paru -S gallery-dl
   ```

   **Debian / Ubuntu / Fedora (or any distro via pipx):**
   Install `python3`, `ffmpeg`, and `deno` using your package manager, then:
   ```bash
   pipx install "yt-dlp[default]"
   pipx install gallery-dl
   ```

2. Clone this repository, install the native helper, and build the `.xpi`:

   ```bash
   git clone https://github.com/AboutPNG/Hitomi-Web-Extension.git
   cd Hitomi-Web-Extension
   ./install.sh
   ```

### Add the extension to your browser

- **Zen Browser (permanent):** Zen lets you install add-ons that aren't signed by Mozilla.
  1. Open `about:config`, search for `xpinstall.signatures.required`, set it to `false`.
  2. Open `about:addons` → gear icon → **Install Add-on From File…** → pick
     `dist/media-downloader.xpi`.
- **Regular Firefox:** release Firefox only accepts Mozilla-signed add-ons
  permanently. For a quick try, open `about:debugging#/runtime/this-firefox` →
  **Load Temporary Add-on…** → pick `extension/manifest.json` (it is removed
  when Firefox restarts). For a permanent install, sign it for free as an
  *unlisted* add-on at addons.mozilla.org (Developer Hub → Submit a New
  Add-on → "On your own").

## Using it

- **Toolbar button:** shows whether the current site is supported, lets you pick
  *Auto / Gallery / Video / Audio / GIF*, and starts the download. The latest downloads
  are listed underneath.
- **Save as GIF:** downloads the clip, then converts it to an animated GIF with
  ffmpeg (good palette, looping). Works for videos on most sites, X/Reddit/Imgur
  "GIFs" (which are really MP4s) and Pixiv animations. Width, frame rate,
  maximum length and whether to keep the original video are in Settings → GIF.
  Right-click a video, a link or a page for "Save … as a GIF".
- **Download manager** (list icon in the popup): paste many links at once, drop
  links onto the page, filter, retry, cancel, open folders, view logs.
- **Faster playlists:** a playlist, channel or album shows as one download but
  fetches several videos at once (3 by default; Settings → Speed & queue →
  "Playlist videos at the same time"). Set it to 1 if a site starts refusing
  requests.
- **Convert:** the ⇄ button on a finished download converts its files with
  ffmpeg to MP3, M4A, Opus, FLAC, WAV, MP4, MKV, WebM or GIF. Streams that
  already fit the new format are copied instead of re-encoded, so MP4 → MKV
  takes seconds. The originals are kept unless you untick "Keep the original files".
- **Right-click menu:** "Media Downloader" on any page, link, image or video.
- **Keyboard:** `Alt+Shift+D` downloads the current page, `Alt+Shift+M` opens the popup.
- **Settings:** download folder, quality, MP4 preference, audio format,
  simultaneous downloads, speed limit, notifications, and extra command-line
  options for gallery-dl / yt-dlp.

"Use my browser logins" (on by default) lets both tools read this browser's
cookies, so content you can see while logged in (Pixiv, Instagram, X, …)
downloads too. Nothing leaves your computer except the normal requests to the
site itself.

## Files

| Path | What it is |
| --- | --- |
| `extension/` | The extension (popup, manager, settings, background) |
| `native/media_downloader_host.py` | The helper (installed to `~/.local/share/media-downloader/` on Linux or `%LOCALAPPDATA%\media-downloader\` on Windows) |
| `install.sh` / `uninstall.sh` | Linux installer and uninstaller |
| `install.bat` / `install.ps1` | Windows installer (no admin required) |
| `uninstall.bat` / `uninstall.ps1` | Windows uninstaller (pass `-Purge` to also delete history) |
| `~/.mozilla/native-messaging-hosts/media_downloader_host.json` | Linux native messaging manifest |
| `HKCU\Software\Mozilla\NativeMessagingHosts\media_downloader_host` | Windows native messaging registry entry |
| `~/.local/state/media-downloader/jobs/` | Download history, cached thumbnails, and logs (Windows: `%LOCALAPPDATA%\media-downloader\state\jobs\`) |
| `dist/media-downloader.xpi` | Built extension file (created by the installer) |

## Troubleshooting

- **"One more step: install the helper"** — run `./install.sh` (Linux) or `install.bat` (Windows), then restart the browser.
- **A site stopped working** — update `yt-dlp` and `gallery-dl` (e.g. `sudo pacman -Syu` / `paru`, or `pipx upgrade yt-dlp gallery-dl`, or `python -m pip install -U yt-dlp gallery-dl`);
  sites change often. The log button on each download shows the exact error.
- **YouTube errors about "JS challenge" or "n-sig"** — make sure `deno` is installed.
- **Missing thumbnails in the Download Manager** — thumbnails are generated locally from downloaded images/videos (cached as `thumb.jpg` in each job folder) using `ffmpeg`, with a direct-image fallback for small images and a referrer-policy retry for remote thumbnails. Make sure `ffmpeg` is installed for video/GIF thumbnails.
- **Uninstall** — run `./uninstall.sh` (add `--purge` to delete history) on Linux or `uninstall.bat` (run `.\uninstall.ps1 -Purge` to delete history) on Windows, then remove the extension in `about:addons`. Downloaded files are never deleted.
