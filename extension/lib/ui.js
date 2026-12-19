"use strict";

/* Shared UI helpers for the popup, manager and settings pages. */

const ICONS = {
  gallery: '<path d="M4 6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><circle cx="9" cy="9.5" r="1.6"/><path d="m4.5 17 5-5 3.5 3.5 2.5-2.5 4 4"/>',
  video: '<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m10 9.2 5 2.8-5 2.8z" fill="currentColor"/>',
  audio: '<path d="M9 18V6l11-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
  gif: '<rect x="2.5" y="5" width="19" height="14" rx="2.5"/><path d="M9.8 10.2H8.2a1.6 1.6 0 0 0-1.6 1.6v.4a1.6 1.6 0 0 0 1.6 1.6h1.6v-1.6H9M12.4 10.2v3.6M15 13.8v-3.6h2.6M15 12h2"/>',
  auto: '<path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/><circle cx="12" cy="12" r="3"/>',
  download: '<path d="M12 4v11M7 10.5l5 5 5-5M5 20h14"/>',
  folder: '<path d="M3.5 7.5A2 2 0 0 1 5.5 5.5h4l2 2h7a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
  file: '<path d="M14 3.5H7.5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8z"/><path d="M14 3.5V8h4.5"/>',
  retry: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
  cancel: '<path d="M6 6l12 12M18 6 6 18"/>',
  trash: '<path d="M4.5 7h15M10 11v6M14 11v6M6.5 7l1 12a2 2 0 0 0 2 1.8h5a2 2 0 0 0 2-1.8l1-12M9.5 7V4.5h5V7"/>',
  log: '<path d="M5 5h14M5 9.5h14M5 14h9M5 18.5h6"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  list: '<path d="M8 6h12M8 12h12M8 18h12"/><circle cx="4" cy="6" r="1" fill="currentColor"/><circle cx="4" cy="12" r="1" fill="currentColor"/><circle cx="4" cy="18" r="1" fill="currentColor"/>',
  paste: '<rect x="6" y="4.5" width="12" height="16" rx="2"/><path d="M9 4.5V3.5h6v1M9.5 11h5M9.5 15h5"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4"/>',
  inbox: '<path d="M4 13.5 6.5 5h11l2.5 8.5V18a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><path d="M4 13.5h4.5l1 2h5l1-2H20"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  convert: '<path d="M4 8.5h14l-3.5-3.5M20 15.5H6l3.5 3.5"/>',
};

function icon(name, extraClass = "") {
  const span = document.createElement("span");
  span.className = "ico " + extraClass;
  span.style.display = "inline-grid";
  // ICONS are static strings defined above, never page data
  span.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;
  return span;
}

/** Fill every <span data-icon="name"> in static HTML. */
function hydrateIcons(root = document) {
  for (const el of root.querySelectorAll("[data-icon]")) {
    if (el.firstChild) continue;
    el.appendChild(icon(el.dataset.icon).firstChild);
  }
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(node.dataset, v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

/* ---------- formatting ---------- */

function fmtBytes(n) {
  if (n == null || !isFinite(n)) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${units[i]}`;
}

function fmtSpeed(bps) {
  return bps ? `${fmtBytes(bps)}/s` : "";
}

function fmtEta(sec) {
  if (sec == null || !isFinite(sec)) return "";
  sec = Math.round(sec);
  if (sec < 60) return `${sec}s left`;
  const m = Math.floor(sec / 60), s = sec % 60;
  if (m < 60) return `${m}m ${String(s).padStart(2, "0")}s left`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m left`;
}

function fmtWhen(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  if (d.toDateString() === new Date().toDateString()) {
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  return d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " +
    d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function hostOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch (e) { return url; }
}

/** "pixiv.net/en/artworks/123" style label for jobs without a page title. */
function shortUrl(url) {
  try {
    const u = new URL(url);
    let path = u.pathname;
    try { path = decodeURIComponent(path); } catch (e) { /* keep encoded */ }
    let s = u.host.replace(/^www\./, "") + path.replace(/\/$/, "");
    if (u.search) s += u.search.length <= 32 ? u.search : "?…";
    return s.length > 90 ? s.slice(0, 89) + "…" : s;
  } catch (e) {
    return url;
  }
}

const MODE_LABEL = { gallery: "Gallery", video: "Video", audio: "Audio", gif: "GIF", auto: "Auto", convert: "Convert" };
const CONVERTIBLE = /\.(mp4|webm|mkv|mov|m4v|avi|flv|gifv?|mp3|m4a|ogg|oga|opus|flac|wav|aac|wma)$/i;
const isConverting = (j) => /^Converting/.test(j.message || "");
const STATE_LABEL = {
  queued: "Queued", starting: "Starting", running: "Downloading", done: "Done",
  error: "Failed", cancelled: "Cancelled", interrupted: "Interrupted",
};
const isActive = (j) => j.state === "running" || j.state === "starting";
const isWaiting = (j) => j.state === "queued";
const isFailed = (j) => j.state === "error" || j.state === "interrupted" || j.state === "cancelled";

function statusLine(job) {
  const parts = [];
  if (isActive(job)) {
    if (job.parallel > 1 && job.items) {
      // a playlist split over several downloader processes
      parts.push(`${job.item || 0}/${job.items} done`, `${job.parallel} at a time`);
      if (job.percent != null) parts.push(`${Math.floor(job.percent)}%`);
      if (job.speed) parts.push(fmtSpeed(job.speed));
      return parts.join(" · ");
    }
    if (job.items > 1) parts.push(`Item ${job.item}/${job.items}`);
    if (isConverting(job)) {
      parts.push(job.percent != null ? `${job.message} · ${Math.floor(job.percent)}%` : job.message);
    } else if (job.mode === "gallery" || (job.mode === "gif" && job.percent == null)) {
      parts.push(job.files ? `${job.files} file${job.files === 1 ? "" : "s"}` : "Looking for files…");
      if (job.skipped) parts.push(`${job.skipped} already saved`);
    } else if (job.percent != null && job.message === "Downloading") {
      parts.push(`${Math.floor(job.percent)}%`);
      if (job.total) parts.push(`${fmtBytes(job.downloaded)} of ${fmtBytes(job.total)}`);
      if (job.speed) parts.push(fmtSpeed(job.speed));
      if (job.eta != null) parts.push(fmtEta(job.eta));
    } else if (job.message) {
      parts.push(job.message);
    }
    return parts.join(" · ") || "Starting…";
  }
  return job.message || STATE_LABEL[job.state] || job.state;
}

function stateChip(job) {
  const color = {
    queued: "", starting: "blue", running: "blue", done: "green",
    error: "red", interrupted: "amber", cancelled: "",
  }[job.state] || "";
  let label = STATE_LABEL[job.state] || job.state;
  if (job.mode === "convert" && job.state === "running") label = "Converting";
  if (job.state === "done" && /with errors/i.test(job.message || "")) {
    return el("span", { class: "chip amber" }, "Partly done");
  }
  return el("span", { class: `chip ${color}` }, label);
}

function progressBar(job) {
  const bar = el("div", { class: "progress" }, el("span"));
  const fill = bar.firstChild;
  if (job.state === "done") {
    bar.classList.add("done");
    fill.style.width = "100%";
  } else if (job.state === "error") {
    bar.classList.add("error");
    fill.style.width = "100%";
  } else if (job.state === "cancelled" || job.state === "interrupted") {
    bar.classList.add("paused");
    fill.style.width = `${job.percent || 0}%`;
  } else if (job.state === "queued") {
    fill.style.width = "0%";
  } else if (job.mode !== "gallery" && job.percent != null && (job.message === "Downloading" || isConverting(job))) {
    fill.style.width = `${job.percent}%`;
  } else {
    bar.classList.add("indeterminate");
  }
  return bar;
}

function _renderRemoteThumb(thumb, job) {
  let retried = false;
  const img = el("img", { src: job.thumbnail, alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
  img.addEventListener("error", () => {
    if (!retried) {
      // Retry once with default referrer policy for CDNs that require Referer.
      retried = true;
      img.removeAttribute("referrerpolicy");
      img.src = job.thumbnail;
      return;
    }
    img.remove();
    thumb.replaceChildren(icon(job.mode).firstChild);
  });
  thumb.replaceChildren(img);
}

function _renderDataThumb(thumb, job, dataUrl) {
  const img = el("img", { src: dataUrl, alt: "", loading: "lazy" });
  img.addEventListener("error", () => {
    if (job.thumbnail) _renderRemoteThumb(thumb, job);
    else thumb.replaceChildren(icon(job.mode).firstChild);
  });
  thumb.replaceChildren(img);
}

/**
 * One job row. `actions` is an object of callbacks: open, openFile, retry, cancel, remove, log, thumb.
 */
function renderJob(job, actions, { compact = false } = {}) {
  const thumb = el("div", { class: "job-thumb" });
  thumb.append(icon(job.mode).firstChild);
  if (!compact) {
    const local = actions && actions.thumb ? actions.thumb(job) : null;
    if (local && local.dataUrl) {
      _renderDataThumb(thumb, job, local.dataUrl);
    } else if (local && local.promise) {
      if (job.thumbnail) _renderRemoteThumb(thumb, job);
      local.promise.then((dataUrl) => {
        if (!thumb.isConnected) return;
        if (dataUrl) _renderDataThumb(thumb, job, dataUrl);
        else if (!job.thumbnail) thumb.replaceChildren(icon(job.mode).firstChild);
      }).catch(() => {});
    } else if (job.thumbnail) {
      _renderRemoteThumb(thumb, job);
    }
  }

  const title = job.title || shortUrl(job.url);
  const titleEl = el("a", {
    class: "job-title", href: job.url, target: "_blank", rel: "noopener noreferrer", title: `${title}\n${job.url}`,
  }, title);

  const meta = el("div", { class: "job-meta" });
  if (!compact) {
    meta.append(stateChip(job));
    meta.append(el("span", { class: "chip" }, MODE_LABEL[job.mode] || job.mode));
    if (job.site) meta.append(el("span", { class: "chip", title: job.site }, job.site));
  }
  meta.append(el("span", { class: "status-text", title: job.message || "" }, statusLine(job)));
  if (!compact && job.created) {
    meta.append(el("span", { class: "when", title: "Added " + new Date(job.created * 1000).toLocaleString() }, fmtWhen(job.created)));
  }

  const main = el("div", { class: "job-main" }, titleEl, meta);
  if (isActive(job) || isWaiting(job) || !compact) main.append(progressBar(job));

  const btns = el("div", { class: "job-actions" });
  const add = (name, label, fn, cls = "") =>
    btns.append(el("button", { class: `icon-btn ${cls}`, title: label, "aria-label": label, onclick: (e) => { e.preventDefault(); fn(job); } }, icon(name).firstChild));

  if (isActive(job) || isWaiting(job)) {
    if (!compact && job.files) add("folder", "Open folder", actions.open);
    add("cancel", "Cancel", actions.cancel, "danger");
  } else {
    if (job.state === "done" && (job.files || job.skipped)) {
      if (!compact && job.files === 1 && actions.openFile) add("file", "Open file", actions.openFile);
      add("folder", "Open folder", actions.open);
    }
    if (!compact && actions.convert && job.state === "done" && job.files &&
        (job.mode !== "gallery" || (job.lastFiles || []).some((f) => CONVERTIBLE.test(f)))) {
      add("convert", "Convert to another format", actions.convert);
    }
    const again = job.mode === "convert" ? "Convert again" : "Download again (only new files)";
    if (job.state !== "done" || !compact) add("retry", job.state === "done" ? again : "Retry", actions.retry);
    if (!compact) {
      add("log", "Show log", actions.log);
      add("trash", "Remove from list (keeps the files)", actions.remove, "danger");
    }
  }
  if (!compact && (isActive(job) || isWaiting(job))) add("log", "Show log", actions.log);

  return el("div", { class: `job state-${job.state}`, dataset: { id: job.id } }, thumb, main, btns);
}

/* ---------- toast ---------- */
let toastTimer = null;
function toast(message, { error = false, ms = 2600 } = {}) {
  let t = document.querySelector(".toast");
  if (!t) {
    t = el("div", { class: "toast", role: "status", "aria-live": "polite" });
    document.body.append(t);
  }
  t.textContent = message;
  t.classList.toggle("error", error);
  requestAnimationFrame(() => t.classList.add("show"));
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), ms);
}

/* ---------- "helper not installed" banner ---------- */
function setupBanner(state, error) {
  if (state === "ready" || state === "connecting" || state === "idle") return null;
  if (state === "missing") {
    const isWin = /win/i.test(navigator.platform || navigator.userAgent || "");
    const cmd = isWin ? "install.bat" : "./install.sh";
    return el("div", { class: "banner warn" },
      el("strong", {}, "One more step: install the helper"),
      isWin
        ? "The extension needs a small helper program to run gallery-dl and yt-dlp. Run this from the extension folder:"
        : "The extension needs a small helper program to run gallery-dl and yt-dlp. In a terminal, run:",
      el("code", {}, cmd),
      el("div", { class: "small muted", style: "margin-top:6px" }, "Then restart the browser."));
  }
  return el("div", { class: "banner error" },
    el("strong", {}, "Can't reach the helper"),
    error || "Unknown error",
  );
}

/** Job action callbacks bound to a HostConnection. */
function jobActions(host, { onLog } = {}) {
  const run = async (cmd, args, okMsg) => {
    try {
      await host.request(cmd, args);
      if (okMsg) toast(okMsg);
    } catch (e) {
      toast(e.message, { error: true, ms: 4500 });
    }
  };
  return {
    open: (j) => run("open", { job: j.id, what: "folder" }),
    openFile: (j) => run("open", { job: j.id, what: "file" }),
    retry: (j) => run("retry", { ids: [j.id] }, "Queued again"),
    cancel: (j) => run("cancel", { ids: [j.id] }),
    remove: (j) => run("remove", { ids: [j.id] }),
    log: (j) => onLog && onLog(j),
  };
}
