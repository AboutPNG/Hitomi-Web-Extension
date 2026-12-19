#!/usr/bin/python3
"""Native helper for the "Media Downloader" Firefox/Zen extension.

The extension can't start programs by itself, so the browser launches this
script through native messaging. It runs gallery-dl (images/galleries) and
yt-dlp (video/audio) for the extension.

Modes:
  (no arguments)       native-messaging host, started by the browser
  --worker JOB_DIR     runs one download; detached, so it survives the browser closing
  --version            prints the helper version

All state lives in ~/.local/state/media-downloader/ (override with
MEDIA_DL_STATE_DIR), one folder per job, so several browser windows (or no
browser at all) can share one download queue.
"""
import base64
import json
import os
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

IS_WIN = os.name == "nt"
if IS_WIN:
    import msvcrt
else:
    import fcntl

VERSION = "1.2.0"
HOST_NAME = "media_downloader_host"


def _default_state_dir():
    env = os.environ.get("MEDIA_DL_STATE_DIR")
    if env:
        return Path(env)
    if IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData/Local")
        return Path(base) / "media-downloader" / "state"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "media-downloader"


STATE_DIR = _default_state_dir()
JOBS_DIR = STATE_DIR / "jobs"
CONFIG_FILE = STATE_DIR / "config.json"
LOCK_FILE = STATE_DIR / ".lock"
SELF = os.path.abspath(__file__)
PY = sys.executable or ("python" if IS_WIN else "/usr/bin/python3")

ACTIVE = {"starting", "running"}
FINISHED = {"done", "error", "cancelled", "interrupted"}
MAX_LISTED_JOBS = 300
MAX_THUMB_BYTES = 600 * 1024  # stay safely under Firefox's 1 MB native-messaging limit

# gallery-dl matches some video sites too; for these, yt-dlp does a better job.
VIDEO_FIRST = {
    "youtube", "tiktok", "bilibili", "vimeo", "twitch", "niconico", "soundcloud",
    "dailymotion", "facebook", "reddit", "afreecatv", "naver", "coub", "fc2",
}
# gallery-dl categories that only mean "this URL ends in .jpg" and not a real site match
WEAK_GALLERY = {"directlink", "noop"}
MEDIA_EXT = (".mp4", ".webm", ".mkv", ".mov", ".m4v", ".avi", ".flv", ".m3u8", ".mpd",
             ".mp3", ".m4a", ".ogg", ".oga", ".opus", ".flac", ".wav", ".aac")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif")
DIRECT_THUMB_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif",
}
VIDEO_THUMB_EXT = (".mp4", ".webm", ".mkv", ".mov", ".m4v", ".avi", ".flv", ".gifv")


# --------------------------------------------------------------------------- helpers

def _popen_kwargs():
    """Subprocess creation options that keep children detached and windowless."""
    if IS_WIN:
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True, "close_fds": True}


def _nowindow_kwargs():
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}


def _fmt_cmd(cmd):
    return subprocess.list2cmdline(cmd) if IS_WIN else shlex.join(cmd)


def _split_args(text):
    text = (text or "").strip()
    if not text:
        return []
    if not IS_WIN:
        return shlex.split(text)
    parts = shlex.split(text, posix=False)
    out = []
    for p in parts:
        if len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
            out.append(p[1:-1])
        else:
            out.append(p)
    return out


class Lock:
    """Cross-process lock around every read-modify-write of job state."""

    def __enter__(self):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.f = open(LOCK_FILE, "a+b")
        if IS_WIN:
            while True:
                try:
                    self.f.seek(0)
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
        else:
            fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        try:
            if IS_WIN:
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(self.f, fcntl.LOCK_UN)
        finally:
            self.f.close()


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = f"{path}.tmp-{os.getpid()}-{threading.get_ident()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def default_download_dir():
    base = None
    if IS_WIN:
        try:
            import winreg
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                val, _ = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")
                expanded = os.path.expandvars(val)
                if expanded and os.path.isdir(expanded):
                    base = expanded
        except OSError:
            pass
    elif sys.platform != "darwin":
        try:
            out = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=3)
            base = out.stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            pass
    if not base or base == str(Path.home()):
        base = str(Path.home() / "Downloads")
    return str(Path(base) / "Media Downloader")


def expand_dir(path):
    path = (path or "").strip() or default_download_dir()
    return os.path.abspath(os.path.expanduser(os.path.expandvars(path)))


def tool_cmd(exe, module):
    found = shutil.which(exe)
    return [found] if found else [PY, "-m", module]


def ytdlp_ejs_args(cmd):
    """Let yt-dlp fetch its YouTube challenge solver when it isn't installed.

    A plain `pip install yt-dlp` lacks the yt-dlp-ejs package, so even with deno
    installed YouTube only offers images. Only done for the module we can
    inspect; official yt-dlp executables already bundle the solver.
    """
    if cmd[:2] != [PY, "-m"]:
        return []
    try:
        import importlib.util
        if importlib.util.find_spec("yt_dlp_ejs") is not None:
            return []
        from yt_dlp import version as yv
        if tuple(int(x) for x in yv.__version__.split(".")[:3]) < (2025, 11, 12):
            return []  # --remote-components doesn't exist yet
    except Exception:  # noqa: BLE001
        return []
    return ["--remote-components", "ejs:github"]


def load_config():
    cfg = read_json(CONFIG_FILE, {}) or {}
    try:
        cfg["max_concurrent"] = max(1, min(8, int(cfg.get("max_concurrent", 2))))
    except (TypeError, ValueError):
        cfg["max_concurrent"] = 2
    return cfg


def pid_alive(pid, job_id):
    """True if pid is still the worker for job_id (guards against pid reuse)."""
    if not pid:
        return False
    if IS_WIN:
        try:
            import ctypes
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == STILL_ACTIVE
            finally:
                k32.CloseHandle(handle)
        except Exception:  # noqa: BLE001
            return False
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
            cmd = f.read().decode("utf-8", "replace")
    except (OSError, ValueError):
        return False
    return "--worker" in cmd and job_id in cmd


def safe_job_dir(jid):
    jid = str(jid or "")
    if not jid or jid in (".", "..") or "/" in jid or "\\" in jid or os.path.sep in jid:
        raise RuntimeError("Invalid job id.")
    d = (JOBS_DIR / jid).resolve()
    if d.parent != JOBS_DIR.resolve():
        raise RuntimeError("Invalid job id.")
    return d


def job_dirs():
    try:
        return sorted(p for p in JOBS_DIR.iterdir() if p.is_dir())
    except OSError:
        return []


def update_status(job_dir, **fields):
    with Lock():
        st = read_json(job_dir / "status.json", {}) or {}
        st.update(fields)
        write_json(job_dir / "status.json", st)
        return st


# --------------------------------------------------------------------------- scheduler

_children = []  # Popen objects started by this process, reaped by the host's watcher


def schedule():
    """Start queued jobs while there are free slots. Safe to call from any process."""
    started = []
    with Lock():
        max_c = load_config()["max_concurrent"]
        running = 0
        queued = []
        now = time.time()
        for d in job_dirs():
            st = read_json(d / "status.json", {}) or {}
            state = st.get("state")
            if state in ACTIVE:
                if pid_alive(st.get("pid"), d.name):
                    running += 1
                elif state == "starting" and now - st.get("since", 0) < 20:
                    running += 1
                else:
                    st.update(state="interrupted", finished=now, speed=None, eta=None,
                              message="Stopped unexpectedly (the computer may have restarted). Press Retry to resume.")
                    write_json(d / "status.json", st)
            elif state == "queued":
                queued.append((d, st))
        for d, st in queued:
            if running >= max_c:
                break
            st.update(state="starting", since=now, pid=None, message="Starting…")
            write_json(d / "status.json", st)
            try:
                err = open(d / "worker.err", "ab")
                p = subprocess.Popen(
                    [PY, SELF, "--worker", str(d)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                    cwd=str(Path.home()), **_popen_kwargs(),
                )
                err.close()
                st["pid"] = p.pid
                write_json(d / "status.json", st)
                _children.append(p)
                started.append(d.name)
                running += 1
            except OSError as e:
                st.update(state="error", finished=now, message=f"Could not start the download: {e}")
                write_json(d / "status.json", st)
    return started


# --------------------------------------------------------------------------- site detection

_ytdl_classes = None


def _ytdl_extractors():
    global _ytdl_classes
    if _ytdl_classes is None:
        from yt_dlp.extractor import gen_extractor_classes
        _ytdl_classes = [ie for ie in gen_extractor_classes() if ie.ie_key() != "Generic"]
    return _ytdl_classes


def detect(url):
    res = {"url": url, "gallery": None, "video": None}
    if not url.startswith(("http://", "https://")):
        res["recommended"] = None
        res["label"] = "Not a web page"
        return res
    try:
        from gallery_dl import extractor as gext
        ex = gext.find(url)
        if ex is not None:
            res["gallery"] = {"category": ex.category, "subcategory": ex.subcategory}
    except Exception as e:  # noqa: BLE001 - detection must never crash the host
        res["galleryError"] = str(e)
    try:
        for ie in _ytdl_extractors():
            if ie.suitable(url):
                res["video"] = {"extractor": ie.ie_key()}
                break
    except Exception as e:  # noqa: BLE001
        res["videoError"] = str(e)

    g, v = res["gallery"], res["video"]
    strong_g = g and g["category"] not in WEAK_GALLERY
    path = url.split("?", 1)[0].split("#", 1)[0].lower()
    direct_media = bool(g) and not strong_g and path.endswith(MEDIA_EXT)
    if strong_g and v and g["category"] in VIDEO_FIRST:
        mode = "video"
    elif strong_g:
        mode = "gallery"
    elif v or direct_media:
        mode = "video"  # yt-dlp names and tracks direct video/audio files better
    elif g:
        mode = "gallery"
    else:
        mode = "video"  # yt-dlp's generic extractor finds embedded videos on many pages
    res["recommended"] = mode
    if strong_g and mode == "gallery":
        sub = g["subcategory"]
        res["label"] = f"{g['category']} · {sub}" if sub and sub != g["category"] else g["category"]
    elif v and mode == "video":
        res["label"] = v["extractor"]
    elif direct_media:
        res["label"] = "Direct video/audio link"
    elif g:
        res["label"] = "Direct image link"
    else:
        res["label"] = "Unknown site, will look for embedded video"
    res["known"] = bool(strong_g or v)
    return res


# --------------------------------------------------------------------------- browser profile (for cookies)

def _windows_firefox_profile():
    """Pick the default Firefox or Zen profile on Windows if available."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    for base in (Path(appdata) / "zen" / "Profiles", Path(appdata) / "Mozilla" / "Firefox" / "Profiles"):
        try:
            candidates = sorted(
                (p for p in base.iterdir() if p.is_dir() and (p / "cookies.sqlite").exists()),
                key=lambda p: (p / "cookies.sqlite").stat().st_mtime,
                reverse=True,
            )
            if candidates:
                return str(candidates[0])
        except OSError:
            continue
    return None


def detect_browser():
    """Find the profile folder of the browser that launched us, from its open cookie DB."""
    info = {"profile": None, "browser": None}
    if IS_WIN:
        info["profile"] = _windows_firefox_profile()
        return info
    ppid = os.getppid()
    try:
        info["browser"] = os.path.basename(os.readlink(f"/proc/{ppid}/exe"))
    except OSError:
        pass
    try:
        for fd in os.listdir(f"/proc/{ppid}/fd"):
            try:
                target = os.readlink(f"/proc/{ppid}/fd/{fd}")
            except OSError:
                continue
            if target.endswith("/cookies.sqlite"):
                info["profile"] = os.path.dirname(target)
                break
    except OSError:
        pass
    return info


_browser_info = None


def cookies_spec():
    """Value for --cookies-from-browser (both tools read Firefox-format profiles)."""
    global _browser_info
    if _browser_info is None:
        _browser_info = detect_browser()
    prof = _browser_info.get("profile")
    return f"firefox:{prof}" if prof else "firefox"


# --------------------------------------------------------------------------- jobs

def new_job(url, mode, opts, title=None, detected=None, source=None, extra=None):
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    # sortable to the nanosecond, so jobs added together start in the order they were added
    now_ns = time.time_ns()
    jid = time.strftime("%Y%m%d-%H%M%S", time.localtime(now_ns / 1e9)) + f"-{now_ns % 10**9:09d}-{uuid.uuid4().hex[:4]}"
    d = JOBS_DIR / jid
    d.mkdir()
    job = {
        "id": jid, "url": url, "mode": mode, "opts": opts, "created": time.time(),
        "title": (title or "").strip()[:300] or None,
        "site": (detected or {}).get("label"),
        "source": source or mode,  # tool family that downloads it (gif jobs: gallery or video)
    }
    job.update(extra or {})
    write_json(d / "job.json", job)
    write_json(d / "status.json", {"state": "queued", "message": "Waiting for a free slot…"})
    return jid


_thumb_locks = {}
_thumb_locks_guard = threading.Lock()


def _thumb_lock(jid):
    with _thumb_locks_guard:
        lk = _thumb_locks.get(jid)
        if lk is None:
            lk = threading.Lock()
            _thumb_locks[jid] = lk
        return lk


def _thumb_candidates(st):
    """Return existing downloaded media files, preferring images over videos."""
    raw = []
    for f in ([st.get("first_file")] + list(st.get("last_files") or [])):
        if isinstance(f, str) and f and f not in raw:
            raw.append(f)
    imgs, vids = [], []
    for f in raw:
        ext = os.path.splitext(f)[1].lower()
        if ext in IMAGE_EXT:
            imgs.append(f)
        elif ext in VIDEO_THUMB_EXT:
            vids.append(f)
    return [f for f in imgs + vids if os.path.isfile(f)]


def _job_can_thumb(d, st):
    thumb = d / "thumb.jpg"
    if thumb.is_file() and thumb.stat().st_size > 0:
        return True
    return bool(_thumb_candidates(st))


def _run_ffmpeg_thumb(src, dst, seek=None):
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    if seek:
        cmd += ["-ss", seek]
    cmd += [
        "-i", src,
        "-frames:v", "1",
        "-vf", "scale='min(240,iw)':'min(160,ih)':force_original_aspect_ratio=decrease",
        "-q:v", "4",
        "-f", "image2",
        dst,
    ]
    subprocess.run(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=10, **_nowindow_kwargs(),
    )
    return os.path.isfile(dst) and 0 < os.path.getsize(dst) <= MAX_THUMB_BYTES


def generate_thumbnail(job_dir):
    """Generate and cache <job_dir>/thumb.jpg from downloaded files. Returns Path or None."""
    job_dir = Path(job_dir)
    out = job_dir / "thumb.jpg"
    try:
        if out.is_file() and out.stat().st_size > 0:
            return out
    except OSError:
        pass
    if not shutil.which("ffmpeg"):
        return None
    st = read_json(job_dir / "status.json", {}) or {}
    cands = _thumb_candidates(st)
    if not cands:
        return None
    tmp = str(job_dir / f"thumb.jpg.tmp-{os.getpid()}-{threading.get_ident()}")
    try:
        for src in cands:
            ext = os.path.splitext(src)[1].lower()
            ok = False
            if ext in VIDEO_THUMB_EXT:
                ok = _run_ffmpeg_thumb(src, tmp, seek="00:00:01")
                if not ok:
                    ok = _run_ffmpeg_thumb(src, tmp, seek=None)
            else:
                ok = _run_ffmpeg_thumb(src, tmp, seek=None)
            if ok:
                os.replace(tmp, out)
                return out
            if os.path.exists(tmp):
                os.remove(tmp)
    except (OSError, subprocess.SubprocessError):
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
    return None


def get_thumbnail_data_url(jid):
    d = safe_job_dir(jid)
    if not d.is_dir():
        return None
    with _thumb_lock(jid):
        out = d / "thumb.jpg"
        try:
            if not (out.is_file() and out.stat().st_size > 0):
                out = generate_thumbnail(d)
            if out and out.is_file():
                size = out.stat().st_size
                if 0 < size <= MAX_THUMB_BYTES:
                    data = out.read_bytes()
                    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        except OSError:
            pass
        # Fallback when ffmpeg isn't installed: serve a small downloaded image directly.
        st = read_json(d / "status.json", {}) or {}
        for src in _thumb_candidates(st):
            mime = DIRECT_THUMB_MIME.get(os.path.splitext(src)[1].lower())
            if not mime:
                continue
            try:
                size = os.path.getsize(src)
                if 0 < size <= MAX_THUMB_BYTES:
                    data = Path(src).read_bytes()
                    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
            except OSError:
                continue
    return None


_snapshot_cache = {}


def job_snapshot(d):
    try:
        thumb_path = d / "thumb.jpg"
        thumb_mt = thumb_path.stat().st_mtime_ns if thumb_path.is_file() else 0
        mt = (d / "status.json").stat().st_mtime_ns, (d / "job.json").stat().st_mtime_ns, thumb_mt
    except OSError:
        return None
    cached = _snapshot_cache.get(d.name)
    if cached and cached[0] == mt:
        return cached[1]
    job = read_json(d / "job.json")
    st = read_json(d / "status.json", {}) or {}
    if not job:
        return None
    snap = {
        "id": job["id"], "url": job["url"], "mode": job["mode"], "site": job.get("site"),
        "title": st.get("title") or job.get("title"), "created": job.get("created"),
        "state": st.get("state", "queued"), "message": st.get("message"),
        "percent": st.get("percent"), "downloaded": st.get("downloaded"), "total": st.get("total"),
        "speed": st.get("speed"), "eta": st.get("eta"), "item": st.get("item"), "items": st.get("items"),
        "parallel": st.get("parallel"),
        "files": st.get("file_count", 0), "skipped": st.get("skipped", 0),
        "lastFiles": [os.path.basename(f) for f in st.get("last_files", [])[-3:]],
        "folder": st.get("folder"), "thumbnail": st.get("thumbnail"),
        "canThumb": _job_can_thumb(d, st), "thumbVer": thumb_mt,
        "started": st.get("started"), "finished": st.get("finished"),
    }
    _snapshot_cache[d.name] = (mt, snap)
    return snap


def list_jobs():
    snaps = [s for s in (job_snapshot(d) for d in job_dirs()[-MAX_LISTED_JOBS:]) if s]
    live = {s["id"] for s in snaps}
    for k in list(_snapshot_cache):
        if k not in live:
            _snapshot_cache.pop(k, None)
    return snaps


def _kill_tree(pid):
    if IS_WIN:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=10, **_nowindow_kwargs(),
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def cancel_job(jid):
    d = safe_job_dir(jid)
    with Lock():
        st = read_json(d / "status.json", {}) or {}
        state = st.get("state")
        if state == "queued":
            st.update(state="cancelled", finished=time.time(), message="Cancelled")
            write_json(d / "status.json", st)
            return True
        pid = st.get("pid")
        if state in ACTIVE and pid_alive(pid, jid):
            try:
                (d / "cancel.flag").write_text("1", encoding="utf-8")
            except OSError:
                pass
            _kill_tree(pid)
            st["message"] = "Cancelling…"
            write_json(d / "status.json", st)
            return True
        if state in ACTIVE:
            st.update(state="cancelled", finished=time.time(), message="Cancelled")
            write_json(d / "status.json", st)
            return True
    return False


def retry_job(jid):
    d = safe_job_dir(jid)
    with Lock():
        st = read_json(d / "status.json", {}) or {}
        if st.get("state") not in FINISHED:
            return False
        try:
            (d / "cancel.flag").unlink(missing_ok=True)
        except OSError:
            pass
        keep = {k: st[k] for k in ("title", "thumbnail", "first_file", "last_files") if st.get(k)}
        write_json(d / "status.json", dict(keep, state="queued", message="Waiting for a free slot…"))
    try:
        with open(d / "log.txt", "a", encoding="utf-8") as f:
            f.write(f"\n===== retry at {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    except OSError:
        pass
    return True


def remove_job(jid):
    d = safe_job_dir(jid)
    with Lock():
        st = read_json(d / "status.json", {}) or {}
        if st.get("state") in ACTIVE:
            return False
        shutil.rmtree(d, ignore_errors=True)
    return True


def job_folder(jid):
    d = safe_job_dir(jid)
    job = read_json(d / "job.json") or {}
    st = read_json(d / "status.json", {}) or {}
    folder = st.get("folder") or expand_dir((job.get("opts") or {}).get("downloadDir"))
    return folder, (st.get("last_files") or [None])[-1]


def open_path(path):
    if not path or not os.path.exists(path):
        raise RuntimeError("That file or folder no longer exists.")
    if IS_WIN:
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        subprocess.Popen(["xdg-open", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def read_log(jid, max_lines=400):
    d = safe_job_dir(jid)
    try:
        with open(d / "log.txt", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return ""
    return "".join(lines[-max_lines:])


# --------------------------------------------------------------------------- worker

YT_PROG = ("HFX-PROG %(progress.downloaded_bytes)s|%(progress.total_bytes)s|"
           "%(progress.total_bytes_estimate)s|%(progress.speed)s|%(progress.eta)s|%(progress.status)s")
YT_ITEM = "HFX-ITEM %(playlist_index|)s|%(n_entries|)s|%(thumbnail|)s|%(title|)s"
YT_FILE = "HFX-FILE %(filepath)s"


def build_command(job):
    o = job.get("opts") or {}
    mode = job["mode"]
    url = job["url"]
    base = expand_dir(o.get("downloadDir"))
    os.makedirs(base, exist_ok=True)
    cookies = o.get("cookies")
    rate = str(o.get("rateLimit") or "").strip()
    source = job.get("source") or mode

    if source == "gallery":
        cmd = tool_cmd("gallery-dl", "gallery_dl") + ["-d", base]
        if mode == "gif":
            cmd += ["--ugoira", "gif"]  # Pixiv animations straight to GIF
        if cookies:
            cmd += ["--cookies-from-browser", cookies]
        if rate:
            cmd += ["--limit-rate", rate]
        cmd += _split_args(o.get("galleryArgs") or "")
        return cmd + ["--", url], base

    cmd = tool_cmd("yt-dlp", "yt_dlp") + [
        "--newline", "--progress", "--color", "never",
        "-P", base, "-o", "%(extractor_key)s/%(title).150B [%(id)s].%(ext)s",
        "--progress-template", "download:" + YT_PROG,
        "--print", "before_dl:" + YT_ITEM,
        "--print", "after_move:" + YT_FILE,
    ]
    if mode == "gif":
        # video only, modest resolution: it gets shrunk to the GIF width anyway
        cmd += ["-f", "bv*/b", "-S", "res:720,ext:mp4"]
    elif mode == "audio":
        cmd += ["-f", "ba/b", "-x", "--audio-quality", "0"]
        fmt = o.get("audioFormat") or "mp3"
        if fmt != "best":
            cmd += ["--audio-format", fmt]
    else:
        cmd += ["-f", "bv*+ba/b"]
        sort = []
        q = str(o.get("videoQuality") or "best")
        if q.isdigit():
            sort.append(f"res:{q}")
        if o.get("preferMp4", True):
            sort.append("ext:mp4:m4a")
            cmd += ["--merge-output-format", "mp4/mkv"]
        if sort:
            cmd += ["-S", ",".join(sort)]
    if o.get("embedMeta", True) and mode != "gif":
        cmd += ["--embed-metadata", "--embed-thumbnail"]
    if not o.get("downloadPlaylist", False):
        cmd += ["--no-playlist"]
    if cookies:
        cmd += ["--cookies-from-browser", cookies]
    if rate:
        cmd += ["--limit-rate", rate]
    cmd += ytdlp_ejs_args(cmd)
    cmd += _split_args(o.get("videoArgs") or "")
    return cmd + ["--", url], base


def _num(s):
    try:
        v = float(s)
        return v if v == v else None  # NaN guard
    except (TypeError, ValueError):
        return None


class OutputParser:
    def __init__(self, mode, base):
        self.mode = mode
        self.base = base
        self.files = []
        self.skipped = 0
        self.errors = []
        self.warnings = []
        self.st = {}

    def _is_under_base(self, path):
        try:
            nb = os.path.normcase(os.path.abspath(self.base))
            np = os.path.normcase(os.path.abspath(path))
            return np.startswith(nb + os.sep) or np == nb
        except OSError:
            return False

    def _add_file(self, path):
        path = path.strip()
        if not os.path.isabs(path):
            path = os.path.join(self.base, path)
        self.files.append(path)
        self.st["file_count"] = len(self.files)
        self.st["last_files"] = self.files[-5:]
        if "first_file" not in self.st:
            self.st["first_file"] = path
        if "folder" not in self.st:
            self.st["folder"] = os.path.dirname(path)

    def feed(self, line):
        """Returns True when something worth saving right away happened."""
        if not line.strip():
            return False
        if self.mode == "gallery":
            return self._gallery(line)
        return self._ytdlp(line)

    def _gallery(self, line):
        if line.startswith("[") and "][" in line[:60]:
            level = line.split("][", 1)[1].split("]", 1)[0]
            msg = line.split("] ", 1)[1] if "] " in line else line
            if level == "error":
                self.errors.append(msg)
                self.st["message"] = msg
            elif level == "warning":
                self.warnings.append(msg)
            return False
        if line.startswith("# "):
            skipped_path = line[2:].strip()
            self.skipped += 1
            self.st["skipped"] = self.skipped
            if "folder" not in self.st:
                self.st["folder"] = os.path.dirname(skipped_path)
            if "first_file" not in self.st and os.path.isfile(skipped_path):
                self.st["first_file"] = skipped_path
            self.st["message"] = f"{self.skipped} already downloaded"
            return True
        s = line.strip()
        if s.startswith(("/", "./", ".\\")) or os.path.isabs(s) or self._is_under_base(s):
            self._add_file(s)
            self.st["message"] = f"Downloaded {os.path.basename(s)}"
            return True
        return False

    def _ytdlp(self, line):
        if line.startswith("HFX-PROG "):
            parts = line[9:].split("|")
            parts += [""] * (6 - len(parts))
            done, total, est, speed, eta, status = parts[:6]
            done, total, est = _num(done), _num(total), _num(est)
            total = total or est
            self.st.update(downloaded=done, total=total, speed=_num(speed), eta=_num(eta))
            if done is not None and total:
                self.st["percent"] = round(min(100.0, done * 100.0 / total), 1)
            if status == "finished":
                self.st.update(percent=100.0, speed=None, eta=None, message="Processing…")
            else:
                self.st["message"] = "Downloading"
            return False
        if line.startswith("HFX-ITEM "):
            parts = line[9:].split("|", 3)
            parts += [""] * (4 - len(parts))
            idx, n, thumb, title = parts
            if title and title != "NA":
                self.st["title"] = title
            if thumb.startswith("http"):
                self.st["thumbnail"] = thumb
            if idx.isdigit() and n.isdigit():
                self.st.update(item=int(idx), items=int(n))
            self.st.update(percent=0.0, downloaded=None, total=None, message="Starting download")
            return True
        if line.startswith("HFX-FILE "):
            self._add_file(line[9:])
            self.st["message"] = "Saved"
            return True
        if line.startswith("ERROR:"):
            msg = line[6:].strip()
            self.errors.append(msg)
            self.st["message"] = msg
            return True
        if line.startswith("WARNING:"):
            self.warnings.append(line[8:].strip())
        return False


GIF_SOURCES = (".mp4", ".webm", ".mkv", ".mov", ".m4v", ".avi", ".flv", ".gifv")
CONVERTIBLE_EXT = tuple(sorted(set(GIF_SOURCES + MEDIA_EXT + (".gif", ".wma")) - {".m3u8", ".mpd"}))

# Target format -> kind of output.
CONVERT_FORMATS = {
    "mp3": "audio", "m4a": "audio", "opus": "audio", "flac": "audio", "wav": "audio",
    "mp4": "video", "mkv": "video", "webm": "video", "gif": "gif",
}
AUDIO_ENCODE = {
    "mp3": ["-c:a", "libmp3lame", "-q:a", "0", "-id3v2_version", "3"],
    "m4a": ["-c:a", "aac", "-b:a", "192k"],
    "opus": ["-c:a", "libopus", "-b:a", "160k"],
    "flac": ["-c:a", "flac"],
    "wav": ["-c:a", "pcm_s16le"],
    "mp4": ["-c:a", "aac", "-b:a", "192k"],
    "webm": ["-c:a", "libopus", "-b:a", "128k"],
}
VIDEO_ENCODE = {
    # even width/height: yuv420p H.264 refuses odd sizes (GIFs often have them)
    "mp4": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"],
    "webm": ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-row-mt", "1",
             "-deadline", "good", "-cpu-used", "4"],
}
# Streams already in these codecs are copied, not re-encoded: much faster and lossless.
COPY_OK = {
    "mp4": ({"h264", "hevc"}, {"aac", "mp3", "alac"}),
    "webm": ({"vp8", "vp9", "av1"}, {"opus", "vorbis"}),
}


def probe_media(path):
    """Duration and main stream codecs of a media file (cover art doesn't count as video)."""
    info = {"duration": None, "video": None, "audio": None}
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,codec_name:stream_disposition=attached_pic",
             "-of", "json", path],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            **_nowindow_kwargs())
        data = json.loads(out.stdout or "{}")
    except (OSError, ValueError, subprocess.SubprocessError):
        return info
    try:
        info["duration"] = float((data.get("format") or {}).get("duration"))
    except (TypeError, ValueError):
        pass
    for s in data.get("streams") or []:
        kind = s.get("codec_type")
        if kind == "video" and not (s.get("disposition") or {}).get("attached_pic") and not info["video"]:
            info["video"] = s.get("codec_name") or "unknown"
        elif kind == "audio" and not info["audio"]:
            info["audio"] = s.get("codec_name") or "unknown"
    return info


def probe_duration(path):
    return probe_media(path)["duration"]


def gif_filter(o):
    try:
        fps = max(1, min(50, int(o.get("gifFps") or 15)))
    except (TypeError, ValueError):
        fps = 15
    width = str(o.get("gifWidth") or "480")
    scale = f",scale='min({int(width)},iw)':-1:flags=lanczos" if width.isdigit() else ""
    # two-pass palette in one filter graph: much better colors than ffmpeg's default GIF palette
    return (f"fps={fps}{scale},split[a][b];[a]palettegen=stats_mode=diff[p];"
            "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle")


def run_ffmpeg(cmd, duration, holder, log, report):
    """Runs an ffmpeg command whose last argument is the output file. Returns the exit code."""
    cmd = cmd[:-1] + ["-progress", "pipe:1", "-nostats", cmd[-1]]
    log.write("$ " + _fmt_cmd(cmd) + "\n")
    log.flush()
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
                             text=True, encoding="utf-8", errors="replace", **_popen_kwargs())
    except OSError as e:
        log.write(f"Could not run ffmpeg: {e}\n")
        return -1
    holder["procs"].append(p)
    for line in p.stdout:
        if line.startswith("out_time_us=") and duration:
            us = _num(line.split("=", 1)[1])
            if us is not None and us >= 0:
                report(min(99.0, round(us / 1e6 * 100 / duration, 1)))
    rc = p.wait()
    log.write(f"[ffmpeg exit code {rc}]\n")
    log.flush()
    return rc


def _remove_quietly(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def convert_to_gif(path, o, holder, log, report, out=None):
    """Converts one video file to GIF. Returns the GIF path, or None on failure."""
    out = out or os.path.splitext(path)[0] + ".gif"
    duration = probe_duration(path)
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-i", path]
    try:
        limit = float(o.get("gifMaxSeconds") or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit > 0:
        cmd += ["-t", str(limit)]
        duration = min(duration, limit) if duration else limit
    cmd += ["-vf", gif_filter(o), "-loop", "0", out]
    rc = run_ffmpeg(cmd, duration, holder, log, report)
    if rc != 0 or not os.path.exists(out):
        _remove_quietly(out)
        return None
    if not o.get("gifKeepVideo", False):
        _remove_quietly(path)
    return out


def convert_output_path(src, fmt):
    stem = os.path.splitext(src)[0]
    out = f"{stem}.{fmt}"
    n = 1
    while os.path.exists(out):
        out = f"{stem} ({n}).{fmt}"
        n += 1
    return out


def convert_command(src, out, fmt, info):
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-i", src]
    if CONVERT_FORMATS[fmt] == "audio":
        return cmd + ["-map", "0:a:0", "-vn", "-map_metadata", "0"] + AUDIO_ENCODE[fmt] + [out]
    # 0:V = real video streams, skipping embedded cover art
    cmd += ["-map", "0:V:0", "-map", "0:a:0?", "-map_metadata", "0"]
    if fmt == "mkv":
        return cmd + ["-c", "copy", out]
    v_ok, a_ok = COPY_OK[fmt]
    cmd += ["-c:v", "copy"] if info["video"] in v_ok else VIDEO_ENCODE[fmt]
    if info["audio"]:
        cmd += ["-c:a", "copy"] if info["audio"] in a_ok else AUDIO_ENCODE[fmt]
    if fmt == "mp4":
        cmd += ["-movflags", "+faststart"]
    return cmd + [out]


def run_convert_job(job_dir, job, holder, log, cancel_flag):
    o = job.get("opts") or {}
    fmt = o.get("format")
    label = str(fmt or "").upper()
    keep = o.get("keepOriginal", True)
    srcs = list(job.get("inputs") or [])
    n = len(srcs)
    done, failed, reasons, skipped = [], [], [], 0

    def cancelled():
        if cancel_flag.exists():
            holder["cancel"] = True
        return holder["cancel"]

    if fmt not in CONVERT_FORMATS:
        reasons.append(f"Unknown format: {fmt}")
        failed = srcs
    elif not shutil.which("ffmpeg"):
        reasons.append("ffmpeg isn't installed, so files can't be converted.")
        failed = srcs
    else:
        for i, src in enumerate(srcs, 1):
            if cancelled():
                break
            name = os.path.basename(src)

            def report(pct, i=i):
                update_status(job_dir, percent=round(((i - 1) + pct / 100.0) * 100.0 / n, 1),
                              message=f"Converting to {label}", item=i, items=n if n > 1 else None,
                              speed=None, eta=None)

            if not os.path.isfile(src):
                log.write(f"Missing, skipped: {src}\n")
                reasons.append(f"{name} no longer exists.")
                failed.append(src)
                continue
            if src.lower().endswith("." + fmt):
                log.write(f"Already {label}, skipped: {src}\n")
                skipped += 1
                continue
            report(0.0)
            info = probe_media(src)
            out = convert_output_path(src, fmt)
            kind = CONVERT_FORMATS[fmt]
            if kind == "audio" and not info["audio"]:
                reasons.append(f"{name} has no audio track.")
            elif kind != "audio" and not info["video"]:
                reasons.append(f"{name} has no video, so it can't become {label}.")
            elif kind == "gif":
                if convert_to_gif(src, dict(o, gifKeepVideo=True), holder, log, report, out=out):
                    done.append(out)
                elif not cancelled():
                    reasons.append(f"ffmpeg couldn't convert {name}. See log.")
            else:
                rc = run_ffmpeg(convert_command(src, out, fmt, info), info["duration"], holder, log, report)
                if rc == 0 and os.path.isfile(out) and os.path.getsize(out) > 0:
                    done.append(out)
                else:
                    _remove_quietly(out)
                    if not cancelled():
                        reasons.append(f"ffmpeg couldn't convert {name}. See log.")
            if done and done[-1] == out:
                if not keep:
                    _remove_quietly(src)
                update_status(job_dir, file_count=len(done), last_files=done[-5:], first_file=done[0],
                              folder=os.path.dirname(out))
            elif cancelled():
                break
            else:
                failed.append(src)

    write_json(job_dir / "files.json", done)
    final = {"finished": time.time(), "speed": None, "eta": None, "file_count": len(done),
             "last_files": done[-5:]}
    if done:
        final.update(first_file=done[0], folder=os.path.dirname(done[-1]))
    k = len(done)
    if holder["cancel"]:
        final.update(state="cancelled", message="Cancelled")
    elif failed and done:
        final.update(state="done", percent=100.0,
                     message=f"Done with errors · {k} converted, {len(failed)} failed. See log.")
    elif failed:
        final.update(state="error", message=reasons[-1] if reasons else "Conversion failed. See log.")
    elif done:
        final.update(state="done", percent=100.0,
                     message=f"Done · {k} file{'s' if k != 1 else ''} converted to {label}")
    else:
        final.update(state="done", percent=100.0, message=f"Nothing to do · already {label}")
    log.write(f"[converted {k}, failed {len(failed)}, skipped {skipped}]\n")
    log.close()
    update_status(job_dir, **final)
    if done and not holder["cancel"]:
        try:
            generate_thumbnail(job_dir)
        except Exception:  # noqa: BLE001
            pass
    schedule()
    return 0


# --------------------------------------------------------------------------- parallel playlists

# Extractor names that usually mean a playlist, channel, album, etc. rather than one video.
COLLECTION_HINT = re.compile(
    r"tab|playlist|channel|user|album|set|collection|series|season|show|search|feed|"
    r"favou?rites|likes|mix|list|artist|program", re.I)
PLAYLIST_ARGS = {"-I", "--playlist-items", "--playlist-start", "--playlist-end",
                 "--playlist-random", "--playlist-reverse", "--lazy-playlist"}


def playlist_parallel(job):
    """How many items of a playlist to download at once (1 = don't split)."""
    if (job.get("source") or job["mode"]) == "gallery":
        return 1
    o = job.get("opts") or {}
    try:
        n = max(1, min(8, int(o.get("playlistParallel", 3))))
    except (TypeError, ValueError):
        n = 1
    if n < 2:
        return 1
    for a in _split_args(o.get("videoArgs") or ""):
        if a.split("=", 1)[0] in PLAYLIST_ARGS:
            return 1  # the user picks playlist items themselves
    if not (o.get("downloadPlaylist") or COLLECTION_HINT.search(job.get("site") or "")):
        return 1  # a single video: skip the extra playlist lookup
    return n


def probe_playlist(job, holder, log, env):
    """(entry count, playlist title) if the URL is a playlist, else None."""
    o = job.get("opts") or {}
    cmd = tool_cmd("yt-dlp", "yt_dlp") + ["--flat-playlist", "-J", "--no-warnings"]
    if not o.get("downloadPlaylist", False):
        cmd += ["--no-playlist"]
    if o.get("cookies"):
        cmd += ["--cookies-from-browser", o["cookies"]]
    cmd += _split_args(o.get("videoArgs") or "")
    cmd += ["--", job["url"]]
    log.write("$ " + _fmt_cmd(cmd) + "\n")
    log.flush()
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
                             text=True, encoding="utf-8", errors="replace", env=env, **_popen_kwargs())
    except OSError:
        return None
    holder["procs"].append(p)
    try:
        out, _ = p.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        _kill_tree(p.pid)
        return None
    if p.returncode != 0:
        return None
    data = None
    for line in reversed(out.splitlines()):
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                pass
            break
    if not isinstance(data, dict) or data.get("_type") not in ("playlist", "multi_video"):
        return None
    return len(data.get("entries") or []), data.get("title")


def run_streams(cmds, base, mode, job_dir, log, holder, cancel_flag, env, playlist=None):
    """Runs one or more downloader processes and merges their output into the job's status.

    Several processes each take every k-th playlist item (-I i::k), so a playlist downloads
    k items at a time while still showing as one job.
    """
    multi = len(cmds) > 1
    parsers = [OutputParser(mode, base) for _ in cmds]
    files, errors = [], []
    lock = threading.Lock()
    procs = []
    for i, cmd in enumerate(cmds, 1):
        log.write(f"$ [{i}] " if multi else "$ ")
        log.write(_fmt_cmd(cmd) + "\n")
    log.flush()
    try:
        for cmd in cmds:
            p = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1, env=env, cwd=base,
                **_popen_kwargs(),
            )
            procs.append(p)
            holder["procs"].append(p)
    except OSError:
        holder["stop"]()
        raise
    if holder["cancel"] or cancel_flag.exists():
        holder["stop"]()

    def pump(i, p):
        prefix = f"[{i + 1}] " if multi else ""
        par = parsers[i]
        for line in p.stdout:
            with lock:
                log.write(prefix + line)
                nf, ne = len(par.files), len(par.errors)
                par.feed(line.rstrip("\r\n"))
                files.extend(par.files[nf:])
                errors.extend(par.errors[ne:])

    def combine():
        if not multi:
            return dict(parsers[0].st)
        n_items, title = playlist
        running = [par for par, p in zip(parsers, procs) if p.poll() is None]
        done = min(n_items, len(files) + len(errors))
        partial = sum((par.st.get("percent") or 0) / 100.0 for par in running
                      if par.st.get("message") in ("Downloading", "Processing…"))
        speed = sum(par.st.get("speed") or 0 for par in running if par.st.get("message") == "Downloading")
        st = {
            "title": title or next((par.st["title"] for par in parsers if par.st.get("title")), None),
            "item": done, "items": n_items, "parallel": len(running),
            "percent": round(min(99.9, (done + partial) * 100.0 / n_items), 1) if n_items else None,
            "speed": speed or None, "eta": None, "downloaded": None, "total": None,
            "message": "Downloading", "skipped": sum(par.skipped for par in parsers),
            "file_count": len(files), "last_files": files[-5:],
        }
        thumb = next((par.st["thumbnail"] for par in parsers if par.st.get("thumbnail")), None)
        if thumb:
            st["thumbnail"] = thumb
        if files:
            st.update(first_file=files[0], folder=os.path.dirname(files[0]))
        if not st["title"]:
            del st["title"]
        return st

    threads = [threading.Thread(target=pump, args=(i, p), daemon=True) for i, p in enumerate(procs)]
    for t in threads:
        t.start()
    last = None
    while any(t.is_alive() for t in threads):
        time.sleep(0.4)
        if cancel_flag.exists() and not holder["cancel"]:
            holder["stop"]()
        with lock:
            log.flush()
            st = combine()
        if st != last:
            update_status(job_dir, **st)
            last = st
    rcs = [p.wait() for p in procs]
    for i, rc in enumerate(rcs, 1):
        log.write(f"[{i}] [exit code {rc}]\n" if multi else f"[exit code {rc}]\n")
    log.flush()
    st = combine()
    st.pop("parallel", None)
    rc = next((r for r in rcs if r != 0), 0)
    return {"files": files, "errors": errors, "skipped": sum(par.skipped for par in parsers),
            "st": st, "rc": rc, "cmd": cmds[0]}


def run_worker(job_dir):
    job_dir = Path(job_dir)
    job = read_json(job_dir / "job.json")
    if not job:
        return 1
    holder = {"procs": [], "cancel": False}

    def on_term(signum, frame):
        holder["cancel"] = True
        for p in list(holder["procs"]):
            if p.poll() is None:
                if IS_WIN:
                    _kill_tree(p.pid)
                else:
                    try:
                        os.killpg(p.pid, signal.SIGTERM)
                    except OSError:
                        pass

    holder["stop"] = lambda: on_term(None, None)
    cancel_flag = job_dir / "cancel.flag"
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)

    update_status(job_dir, state="running", pid=os.getpid(), started=time.time(), parallel=None,
                  finished=None, message="Starting…", percent=None, speed=None, eta=None)
    log = open(job_dir / "log.txt", "a", encoding="utf-8")
    if job.get("source") == "convert":
        return run_convert_job(job_dir, job, holder, log, cancel_flag)
    try:
        cmd, base = build_command(job)
    except Exception as e:  # noqa: BLE001
        update_status(job_dir, state="error", finished=time.time(), message=f"Bad settings: {e}")
        log.write(f"Bad settings: {e}\n")
        log.close()
        schedule()
        return 1

    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    cmds, playlist = [cmd], None
    parallel = playlist_parallel(job)
    if parallel > 1:
        update_status(job_dir, message="Reading playlist…")
        playlist = probe_playlist(job, holder, log, env)
        if playlist and playlist[0] > 1:
            k = min(parallel, playlist[0])
            # cmd ends with ["--", url]; give process i every k-th item starting at i
            cmds = [cmd[:-2] + ["-I", f"{i}::{k}"] + cmd[-2:] for i in range(1, k + 1)]
            log.write(f"Playlist with {playlist[0]} items: downloading {k} at a time\n")
            update_status(job_dir, title=playlist[1] or None, items=playlist[0], item=0)
        else:
            playlist = None

    if holder["cancel"] or cancel_flag.exists():
        res = {"files": [], "errors": [], "skipped": 0, "st": {}, "rc": -1, "cmd": cmd}
        holder["cancel"] = True
    else:
        try:
            res = run_streams(cmds, base, job.get("source") or job["mode"], job_dir, log, holder,
                              cancel_flag, env, playlist)
        except OSError as e:
            update_status(job_dir, state="error", finished=time.time(),
                          message=f"Could not run {cmd[0]}: {e}. Is it installed?")
            log.write(f"Could not run {cmd[0]}: {e}\n")
            log.close()
            schedule()
            return 1
    files, st, rc = res["files"], res["st"], res["rc"]

    gif_failed = 0
    if job["mode"] == "gif" and not holder["cancel"] and not cancel_flag.exists() and files:
        o = job.get("opts") or {}
        todo = [f for f in files if f.lower().endswith(GIF_SOURCES)]
        result = [f for f in files if f not in todo]
        for i, src in enumerate(todo, 1):
            if holder["cancel"] or cancel_flag.exists():
                holder["cancel"] = True
                break
            label = f"Converting to GIF ({i}/{len(todo)})" if len(todo) > 1 else "Converting to GIF"

            def report(pct, label=label):
                update_status(job_dir, percent=pct, message=label, speed=None, eta=None)

            report(0.0)
            gif = convert_to_gif(src, o, holder, log, report)
            if gif:
                result.append(gif)
            else:
                gif_failed += 1
                result.append(src)
        files = result
        st.update(file_count=len(result), last_files=result[-5:])
        if result:
            st["folder"] = os.path.dirname(result[-1])
    log.close()
    write_json(job_dir / "files.json", files)

    final = dict(st, finished=time.time(), speed=None, eta=None, exit_code=rc, parallel=None)
    n = len(files)
    if holder["cancel"]:
        final.update(state="cancelled", message="Cancelled")
    elif gif_failed:
        final.update(state="done", message=f"Downloaded, but {gif_failed} GIF conversion(s) failed. See log.")
    elif rc == 0:
        if n:
            final.update(state="done", percent=100.0, message=f"Done · {n} file{'s' if n != 1 else ''}")
        elif res["skipped"]:
            final.update(state="done", percent=100.0, message="Done · already downloaded" if res["skipped"] == 1
                         else f"Done · all {res['skipped']} files were already downloaded")
        else:
            final.update(state="done", percent=100.0, message="Done · nothing new to download")
    elif n:
        final.update(state="done", message=f"Done with errors · {n} file(s) saved, some failed. See log.")
    else:
        errors = res["errors"]
        msg = errors[-1] if errors else f"{os.path.basename(cmd[0])} failed (exit code {rc}). See log."
        final.update(state="error", message=msg)
    update_status(job_dir, **final)
    if not holder["cancel"]:
        try:
            generate_thumbnail(job_dir)
        except Exception:  # noqa: BLE001 - thumbnail failure must never fail a download
            pass
    schedule()
    return 0


# --------------------------------------------------------------------------- converting finished downloads

def job_files(d):
    """Every file a finished job saved, oldest first."""
    files = read_json(d / "files.json")
    if not isinstance(files, list):
        # jobs from before files.json existed: recover the list from the log
        files = []
        try:
            with open(d / "log.txt", encoding="utf-8", errors="replace") as f:
                for line in f:
                    i = line.find("HFX-FILE ")
                    if i == 0 or (i > 0 and line[:i].strip().startswith("[")):
                        files.append(line[i + 9:].rstrip("\r\n"))
        except OSError:
            pass
        st = read_json(d / "status.json", {}) or {}
        files += [st.get("first_file")] + list(st.get("last_files") or [])
    seen, out = set(), []
    for f in files:
        if isinstance(f, str) and f and f not in seen:
            seen.add(f)
            out.append(f)
    return out


def convertible_files(jid):
    d = safe_job_dir(jid)
    return [f for f in job_files(d) if f.lower().endswith(CONVERTIBLE_EXT) and os.path.isfile(f)]


def start_convert(jid, fmt, keep):
    fmt = str(fmt or "").lower()
    if fmt not in CONVERT_FORMATS:
        raise RuntimeError(f"Can't convert to {fmt or 'that format'}.")
    d = safe_job_dir(jid)
    src_job = read_json(d / "job.json") or {}
    st = read_json(d / "status.json", {}) or {}
    if st.get("state") in ACTIVE or st.get("state") == "queued":
        raise RuntimeError("Wait until the download has finished.")
    files = convertible_files(jid)
    if not files:
        raise RuntimeError("No video or audio files found for this download. They may have been moved or deleted.")
    o = src_job.get("opts") or {}
    opts = {k: o[k] for k in ("gifWidth", "gifFps", "gifMaxSeconds", "downloadDir") if k in o}
    opts.update(format=fmt, keepOriginal=bool(keep))
    title = st.get("title") or src_job.get("title") or src_job.get("url") or "Converted files"
    new = new_job(src_job.get("url") or "", "convert", opts, f"{title} → {fmt.upper()}",
                  {"label": src_job.get("site")}, "convert", extra={"inputs": files, "fromJob": jid})
    if st.get("thumbnail"):
        update_status(JOBS_DIR / new, thumbnail=st["thumbnail"])
    schedule()
    return new


# --------------------------------------------------------------------------- native messaging host

def tool_versions():
    v = {"gallery-dl": None, "yt-dlp": None, "ffmpeg": bool(shutil.which("ffmpeg")),
         "deno": bool(shutil.which("deno"))}
    try:
        from gallery_dl import version as gv
        v["gallery-dl"] = gv.__version__
    except Exception:  # noqa: BLE001
        if shutil.which("gallery-dl"):
            v["gallery-dl"] = "installed"
    try:
        from yt_dlp import version as yv
        v["yt-dlp"] = yv.__version__
    except Exception:  # noqa: BLE001
        if shutil.which("yt-dlp"):
            v["yt-dlp"] = "installed"
    return v


def handle(msg):
    cmd = msg.get("cmd")
    if cmd == "hello":
        global _browser_info
        _browser_info = detect_browser()
        return {
            "version": VERSION, "tools": tool_versions(), "defaultDownloadDir": default_download_dir(),
            "browserProfile": _browser_info.get("profile"), "config": load_config(),
            "stateDir": str(STATE_DIR),
        }
    if cmd == "detect":
        return detect(str(msg.get("url") or ""))
    if cmd == "list":
        return list_jobs()
    if cmd == "start":
        opts = dict(msg.get("opts") or {})
        opts["cookies"] = cookies_spec() if opts.get("useCookies") else None
        mode = msg.get("mode") or "auto"
        ids = []
        for item in msg.get("items") or []:
            url = str(item.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            det = detect(url)
            m = det["recommended"] if mode == "auto" else mode
            if m not in ("gallery", "video", "audio", "gif"):
                m = "video"
            source = m
            if m == "gif":
                source = "gallery" if det.get("recommended") == "gallery" else "video"
            ids.append(new_job(url, m, opts, item.get("title"), det, source))
        if not ids:
            raise RuntimeError("No valid http(s) links to download.")
        schedule()
        return {"ids": ids}
    if cmd == "cancel":
        return {"changed": [j for j in msg.get("ids", []) if cancel_job(j)]}
    if cmd == "retry":
        changed = [j for j in msg.get("ids", []) if retry_job(j)]
        schedule()
        return {"changed": changed}
    if cmd == "remove":
        return {"changed": [j for j in msg.get("ids", []) if remove_job(j)]}
    if cmd == "clear":
        states = set(msg.get("states") or ["done"]) & FINISHED
        removed = []
        for d in job_dirs():
            st = read_json(d / "status.json", {}) or {}
            if st.get("state") in states and remove_job(d.name):
                removed.append(d.name)
        return {"changed": removed}
    if cmd == "open":
        folder, last_file = job_folder(str(msg.get("job")))
        open_path(last_file if msg.get("what") == "file" else folder)
        return {}
    if cmd == "openDir":
        path = expand_dir(msg.get("path"))
        os.makedirs(path, exist_ok=True)
        open_path(path)
        return {}
    if cmd == "log":
        return {"log": read_log(str(msg.get("job")))}
    if cmd == "thumb":
        return {"dataUrl": get_thumbnail_data_url(str(msg.get("job")))}
    if cmd == "convertInfo":
        files = convertible_files(str(msg.get("job")))
        return {"count": len(files), "files": [os.path.basename(f) for f in files[:200]],
                "formats": list(CONVERT_FORMATS), "ffmpeg": bool(shutil.which("ffmpeg"))}
    if cmd == "convert":
        return {"ids": [start_convert(str(msg.get("job")), msg.get("format"), msg.get("keep", True))]}
    if cmd == "config":
        with Lock():
            cfg = load_config()
            if "max_concurrent" in msg:
                cfg["max_concurrent"] = msg["max_concurrent"]
            write_json(CONFIG_FILE, cfg)
        schedule()
        return load_config()
    raise RuntimeError(f"Unknown command: {cmd}")


def run_host():
    if IS_WIN:
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    out_lock = threading.Lock()

    def send(obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        with out_lock:
            stdout.write(struct.pack("=I", len(data)))
            stdout.write(data)
            stdout.flush()

    def serve(msg):
        try:
            result = handle(msg)
            send({"type": "response", "id": msg.get("id"), "ok": True, "result": result})
        except Exception as e:  # noqa: BLE001
            send({"type": "response", "id": msg.get("id"), "ok": False, "error": str(e)})

    def watcher():
        last = None
        tick = 0
        while True:
            try:
                for p in list(_children):
                    if p.poll() is not None:
                        _children.remove(p)
                if tick % 8 == 0:
                    schedule()  # notices crashed workers and starts queued jobs
                jobs = list_jobs()
                key = json.dumps(jobs, sort_keys=True)
                if key != last:
                    send({"type": "jobs", "jobs": jobs})
                    last = key
            except BrokenPipeError:
                os._exit(0)
            except Exception as e:  # noqa: BLE001
                try:
                    send({"type": "log", "message": f"watcher: {e}"})
                except Exception:  # noqa: BLE001
                    os._exit(0)
            tick += 1
            time.sleep(0.6)

    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=watcher, daemon=True).start()
    while True:
        header = stdin.read(4)
        if len(header) < 4:
            os._exit(0)
        (length,) = struct.unpack("=I", header)
        body = stdin.read(length)
        try:
            msg = json.loads(body.decode("utf-8"))
        except ValueError:
            continue
        threading.Thread(target=serve, args=(msg,), daemon=True).start()


def main():
    args = sys.argv[1:]
    if args[:1] == ["--worker"] and len(args) >= 2:
        sys.exit(run_worker(args[1]))
    if args[:1] == ["--version"]:
        print(VERSION)
        return
    run_host()


if __name__ == "__main__":
    main()
