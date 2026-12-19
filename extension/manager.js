"use strict";

const $ = (id) => document.getElementById(id);
const host = new HostConnection();
let settings = { ...SETTING_DEFAULTS };
let jobs = [];
let filter = "all";
let mode = "auto";
let logJob = null;
let logTimer = null;
const rowCache = new Map(); // id -> { key, node }
const thumbCache = new Map(); // id -> { stateKey, dataUrl, promise }

// Cap concurrent ffmpeg thumbnail generations so older histories load smoothly.
const thumbQueue = [];
let thumbInFlight = 0;
const MAX_THUMB_CONCURRENCY = 3;

function drainThumbQueue() {
  while (thumbInFlight < MAX_THUMB_CONCURRENCY && thumbQueue.length) {
    const task = thumbQueue.shift();
    thumbInFlight++;
    host.request("thumb", { job: task.id }, 20000)
      .then((res) => task.resolve((res && res.dataUrl) || null))
      .catch(() => task.resolve(null))
      .finally(() => { thumbInFlight--; drainThumbQueue(); });
  }
}

function getLocalThumb(job) {
  if (!job || !job.canThumb || host.state !== "ready") return null;
  const stateKey = `${job.thumbVer || 0}|${job.files || 0}|${job.state}`;
  const cached = thumbCache.get(job.id);
  if (cached && cached.dataUrl) return { dataUrl: cached.dataUrl };
  if (cached && cached.stateKey === stateKey) {
    return cached.promise ? { promise: cached.promise } : null;
  }
  const entry = { stateKey, dataUrl: null, promise: null };
  entry.promise = new Promise((resolve) => {
    thumbQueue.push({ id: job.id, resolve });
    drainThumbQueue();
  }).then((dataUrl) => {
    entry.dataUrl = dataUrl;
    entry.promise = null;
    return dataUrl;
  });
  thumbCache.set(job.id, entry);
  return { promise: entry.promise };
}

hydrateIcons();

/* ---------- links input ---------- */

function extractLinks(text) {
  const found = (text || "").match(/https?:\/\/[^\s<>"'`]+/gi) || [];
  const clean = found.map((u) => u.replace(/[),.;!?\]]+$/, ""));
  return [...new Set(clean)];
}

function updateAddButton() {
  const n = extractLinks($("links").value).length;
  $("add").disabled = !n || host.state !== "ready";
  $("link-count").textContent = n > 1 ? `${n} links` : "";
}

async function addLinks(urls, chosenMode = mode) {
  if (!urls.length) return;
  try {
    const res = await host.request("start", {
      items: urls.map((url) => ({ url })),
      mode: chosenMode,
      opts: jobOptions(settings),
    });
    toast(`Added ${res.ids.length} download${res.ids.length === 1 ? "" : "s"}`);
    return true;
  } catch (e) {
    toast(e.message, { error: true, ms: 5000 });
    return false;
  }
}

/* ---------- job list ---------- */

function matchesFilter(j) {
  if (filter === "active" && !(isActive(j) || isWaiting(j))) return false;
  if (filter === "done" && j.state !== "done") return false;
  if (filter === "failed" && !isFailed(j)) return false;
  const q = $("search").value.trim().toLowerCase();
  if (q && !`${j.title || ""} ${j.url} ${j.site || ""}`.toLowerCase().includes(q)) return false;
  return true;
}

const actions = { ...jobActions(host, { onLog: openLog }), thumb: getLocalThumb, convert: openConvert };

function renderJobs() {
  const counts = {
    all: jobs.length,
    active: jobs.filter((j) => isActive(j) || isWaiting(j)).length,
    done: jobs.filter((j) => j.state === "done").length,
    failed: jobs.filter(isFailed).length,
  };
  for (const [k, v] of Object.entries(counts)) $(`c-${k}`).textContent = v || "";
  $("retry-failed").hidden = !counts.failed;
  $("clear").disabled = !jobs.some((j) => j.state === "done" || isFailed(j));

  const shown = jobs.filter(matchesFilter).sort((a, b) => (b.created || 0) - (a.created || 0));
  const list = $("jobs");
  if (!shown.length) {
    rowCache.clear();
    const msg = jobs.length ? "Nothing matches this filter." : "No downloads yet. Paste a link above, or use the toolbar button on any page.";
    list.replaceChildren(el("div", { class: "empty" }, icon("inbox").firstChild, el("div", {}, msg)));
    return;
  }
  const live = new Set();
  const nodes = shown.map((j) => {
    live.add(j.id);
    const key = JSON.stringify(j);
    const cached = rowCache.get(j.id);
    if (cached && cached.key === key) return cached.node;
    const node = renderJob(j, actions);
    rowCache.set(j.id, { key, node });
    return node;
  });
  for (const id of rowCache.keys()) if (!live.has(id)) rowCache.delete(id);
  for (const id of thumbCache.keys()) if (!live.has(id)) thumbCache.delete(id);
  list.replaceChildren(...nodes);
}

/* ---------- log dialog ---------- */

async function refreshLog() {
  if (!logJob) return;
  try {
    const { log } = await host.request("log", { job: logJob.id });
    const pre = $("log-body");
    const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30;
    pre.textContent = log || "(empty)";
    if (atBottom) pre.scrollTop = pre.scrollHeight;
  } catch (e) {
    $("log-body").textContent = e.message;
  }
}

function openLog(job) {
  logJob = job;
  $("log-title").textContent = job.title || job.url;
  $("log-body").textContent = "Loading…";
  $("log-dialog").showModal();
  refreshLog().then(() => { const p = $("log-body"); p.scrollTop = p.scrollHeight; });
  clearInterval(logTimer);
  logTimer = setInterval(() => {
    const j = jobs.find((x) => x.id === logJob.id);
    if (j && (isActive(j) || isWaiting(j))) refreshLog();
  }, 1500);
}

$("log-dialog").addEventListener("close", () => { clearInterval(logTimer); logJob = null; });
$("log-close").addEventListener("click", () => $("log-dialog").close());
$("log-refresh").addEventListener("click", refreshLog);
$("log-copy").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("log-body").textContent);
  toast("Log copied");
});

/* ---------- convert dialog ---------- */

let convertJob = null;
let convertFmt = "mp3";
let convertCount = 0;

function setConvertFormat(fmt) {
  convertFmt = fmt;
  for (const b of $("convert-dialog").querySelectorAll("button[data-fmt]")) {
    b.setAttribute("aria-pressed", String(b.dataset.fmt === fmt));
  }
  const hints = {
    mp3: "Plays everywhere. Highest-quality VBR.",
    m4a: "AAC audio. Good for Apple devices.",
    opus: "Smallest files at the same quality.",
    flac: "Lossless copy of the audio track. Large files.",
    wav: "Uncompressed. Very large files.",
    mp4: "Plays everywhere. Copied without re-encoding when the codecs already fit.",
    mkv: "Copies the streams into MKV without re-encoding. Fast.",
    webm: "VP9 + Opus. Re-encoding can be slow.",
    gif: "Animated GIF using your GIF settings. No sound.",
  };
  $("convert-hint").textContent = hints[fmt] || "";
  $("convert-go").disabled = !convertCount;
  $("convert-go").lastChild.textContent = `Convert to ${fmt.toUpperCase()}`;
}

async function openConvert(job) {
  convertJob = job;
  convertCount = 0;
  $("convert-title").textContent = `Convert · ${job.title || shortUrl(job.url)}`;
  $("convert-files").textContent = "Looking for files…";
  // keep the last format picked; GIF downloads most often go to MP4
  setConvertFormat(job.mode === "gif" && convertFmt === "gif" ? "mp4" : convertFmt);
  $("convert-dialog").showModal();
  try {
    const info = await host.request("convertInfo", { job: job.id });
    if (convertJob !== job) return;
    convertCount = info.count;
    if (!info.ffmpeg) {
      $("convert-files").textContent = "ffmpeg isn't installed, so files can't be converted. Run the installer again to add it.";
      convertCount = 0;
    } else if (!info.count) {
      $("convert-files").textContent = "No video or audio files found for this download. They may have been moved or deleted.";
    } else {
      const more = info.count > info.files.length ? ` and ${info.count - info.files.length} more` : "";
      $("convert-files").textContent = `${info.count} file${info.count === 1 ? "" : "s"}: ${info.files.join(", ")}${more}`;
    }
  } catch (e) {
    $("convert-files").textContent = /Unknown command/.test(e.message)
      ? "The helper is out of date. Run the installer again to update it."
      : e.message;
  }
  setConvertFormat(convertFmt);
}

$("convert-dialog").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-fmt]");
  if (b) setConvertFormat(b.dataset.fmt);
});
$("convert-dialog").addEventListener("close", () => { convertJob = null; });
$("convert-close").addEventListener("click", () => $("convert-dialog").close());
$("convert-cancel").addEventListener("click", () => $("convert-dialog").close());
$("convert-go").addEventListener("click", async () => {
  if (!convertJob) return;
  $("convert-go").disabled = true;
  try {
    await host.request("convert", { job: convertJob.id, format: convertFmt, keep: $("convert-keep").checked });
    toast(`Converting ${convertCount} file${convertCount === 1 ? "" : "s"} to ${convertFmt.toUpperCase()}`);
    $("convert-dialog").close();
  } catch (e) {
    toast(e.message, { error: true, ms: 5000 });
    $("convert-go").disabled = false;
  }
});

/* ---------- header / footer ---------- */

function renderInfo(info) {
  if (!info) return;
  const t = info.tools || {};
  const chip = $("tools-chip");
  chip.hidden = false;
  chip.textContent = `gallery-dl ${t["gallery-dl"] || "missing"} · yt-dlp ${t["yt-dlp"] || "missing"}`;
  chip.className = "chip " + (t["gallery-dl"] && t["yt-dlp"] ? "" : "red");
  const dir = settings.downloadDir || info.defaultDownloadDir;
  const foot = [
    el("span", {}, `Saving to ${dir.replace(/^\/home\/[^/]+/, "~")}`),
    el("span", {}, `Helper ${info.version}`),
    el("span", {}, `${info.config.max_concurrent} download${info.config.max_concurrent === 1 ? "" : "s"} at a time`),
  ];
  if (!t.ffmpeg) foot.push(el("span", { class: "chip red" }, "ffmpeg not found: video merging won't work"));
  $("foot").replaceChildren(...foot);
}

function renderBanner({ state, error, info }) {
  const b = setupBanner(state, error);
  $("banner").replaceChildren(...(b ? [b] : []));
  if (state === "ready") {
    renderInfo(info);
    // Retrigger thumbnail fetches once the host connects if jobs arrived early.
    rowCache.clear();
    renderJobs();
  }
  updateAddButton();
}

/* ---------- wiring ---------- */

$("links").addEventListener("input", updateAddButton);
$("links").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !$("add").disabled) $("add").click();
});
$("add").addEventListener("click", async () => {
  const urls = extractLinks($("links").value);
  $("add").disabled = true;
  if (await addLinks(urls)) $("links").value = "";
  updateAddButton();
});
$("paste").addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    const urls = extractLinks(text);
    if (!urls.length) { toast("No links found in the clipboard"); return; }
    const box = $("links");
    box.value = [box.value.trim(), ...urls].filter(Boolean).join("\n");
    updateAddButton();
    box.focus();
  } catch (e) {
    toast("Couldn't read the clipboard. Press Ctrl+V in the box instead.", { error: true });
  }
});
$("mode").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-mode]");
  if (!b) return;
  mode = b.dataset.mode;
  for (const x of $("mode").querySelectorAll("button")) x.setAttribute("aria-pressed", String(x === b));
});
$("tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-filter]");
  if (!b) return;
  filter = b.dataset.filter;
  for (const x of $("tabs").querySelectorAll("button")) x.setAttribute("aria-selected", String(x === b));
  renderJobs();
});
$("search").addEventListener("input", renderJobs);
$("clear").addEventListener("click", async () => {
  try {
    const { changed } = await host.request("clear", { states: ["done", "cancelled"] });
    toast(changed.length ? `Removed ${changed.length} from the list (files are kept)` : "Nothing to clear");
  } catch (e) { toast(e.message, { error: true }); }
});
$("retry-failed").addEventListener("click", async () => {
  const ids = jobs.filter(isFailed).map((j) => j.id);
  try {
    await host.request("retry", { ids });
    toast(`Retrying ${ids.length}`);
  } catch (e) { toast(e.message, { error: true }); }
});
$("open-settings").addEventListener("click", () => browser.runtime.openOptionsPage());
$("open-root").addEventListener("click", () => {
  const dir = settings.downloadDir || (host.info && host.info.defaultDownloadDir);
  host.request("openDir", { path: dir }).catch((e) => toast(e.message, { error: true }));
});

// drag & drop links anywhere on the page
let dragDepth = 0;
document.addEventListener("dragenter", (e) => { e.preventDefault(); dragDepth++; document.body.classList.add("dragging"); });
document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; document.body.classList.remove("dragging"); } });
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0;
  document.body.classList.remove("dragging");
  const text = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");
  const urls = extractLinks(text);
  if (urls.length) addLinks(urls);
  else toast("That didn't contain a link");
});

browser.storage.onChanged.addListener(async (changes) => {
  if (changes.settings) {
    settings = await getSettings();
    renderInfo(host.info);
  }
});

(async function init() {
  settings = await getSettings();
  mode = settings.defaultMode || "auto";
  for (const x of $("mode").querySelectorAll("button")) x.setAttribute("aria-pressed", String(x.dataset.mode === mode));
  host.on("state", renderBanner);
  host.on("jobs", (list) => { jobs = list; renderJobs(); });
  renderJobs();
  const params = new URLSearchParams(location.search);
  if (params.get("focus") === "add") $("links").focus();
  try { await host.ready(); } catch (e) { /* banner shows the problem */ }
})();
