"use strict";

const $ = (id) => document.getElementById(id);
const host = new HostConnection();
let settings = { ...SETTING_DEFAULTS };
let page = { url: "", title: "" };
let detected = null;
let mode = "auto";

hydrateIcons();

function shortPath(p) {
  return (p || "").replace(/^\/home\/[^/]+/, "~");
}

function effectiveMode() {
  return mode === "auto" ? (detected && detected.recommended) || "video" : mode;
}

function updateModeUI() {
  for (const b of $("mode").querySelectorAll("button")) {
    b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
  }
  const m = effectiveMode();
  const what = { gallery: "gallery", video: "video", audio: "audio" }[m];
  $("download-label").textContent = m === "gif" ? "Save as GIF"
    : mode === "auto" && !detected ? "Download" : `Download ${what}`;
}

function renderPage() {
  const isWeb = /^https?:\/\//.test(page.url);
  $("page-card").hidden = !isWeb;
  $("not-web").hidden = isWeb;
  if (!isWeb) return;
  $("page-title").textContent = page.title || "";
  $("page-url").textContent = page.url;
  $("page-url").title = page.url;
}

function renderDetected() {
  const chip = $("site-chip");
  if (!detected) return;
  chip.textContent = detected.known ? `Supported · ${detected.label}` : detected.label;
  chip.className = "chip " + (detected.known ? "accent" : "amber");
  chip.title = detected.known
    ? `Recognized by ${detected.recommended === "gallery" ? "gallery-dl" : "yt-dlp"}`
    : "No site-specific support; the generic downloader will try to find media on the page.";
  // mark the recommended mode on the Auto button
  const autoBtn = $("mode").querySelector('[data-mode="auto"]');
  autoBtn.title = `Auto: ${MODE_LABEL[detected.recommended] || "Video"} for this page`;
  updateModeUI();
}

function renderSaveTo(info) {
  const dir = settings.downloadDir || (info && info.defaultDownloadDir) || "";
  const box = $("save-to");
  box.replaceChildren("Saves to ", el("a", {
    title: "Open folder",
    onclick: () => host.request("openDir", { path: dir }).catch((e) => toast(e.message, { error: true })),
  }, shortPath(dir)));
}

function renderJobs(jobs) {
  const list = $("jobs");
  jobs = jobs || [];
  const active = jobs.filter(isActive);
  const queued = jobs.filter(isWaiting);
  const recent = jobs.filter((j) => !isActive(j) && !isWaiting(j)).reverse();
  const shown = [...active, ...queued, ...recent].slice(0, 5);

  const bits = [];
  if (active.length) bits.push(`${active.length} downloading`);
  if (queued.length) bits.push(`${queued.length} queued`);
  $("summary").textContent = bits.join(" · ");

  if (!shown.length) {
    list.replaceChildren(el("div", { class: "empty" }, "Nothing downloaded yet."));
    return;
  }
  const actions = jobActions(host);
  list.replaceChildren(...shown.map((j) => renderJob(j, actions, { compact: true })));
}

function renderBanner({ state, error }) {
  const b = setupBanner(state, error);
  $("banner").replaceChildren(...(b ? [b] : []));
  $("download").disabled = state !== "ready" || !/^https?:\/\//.test(page.url);
}

async function startDownload() {
  const btn = $("download");
  btn.disabled = true;
  try {
    await host.request("start", {
      items: [{ url: page.url, title: page.title }],
      mode,
      opts: jobOptions(settings),
    });
    $("download-label").textContent = "Added to downloads";
    btn.replaceChild(icon("check").firstChild, btn.firstElementChild);
    setTimeout(() => {
      btn.replaceChild(icon("download").firstChild, btn.firstElementChild);
      btn.disabled = false;
      updateModeUI();
    }, 1400);
  } catch (e) {
    toast(e.message, { error: true, ms: 5000 });
    btn.disabled = false;
  }
}

async function currentPage() {
  // ?url= lets the page be tested on its own
  const params = new URLSearchParams(location.search);
  if (params.get("url")) return { url: params.get("url"), title: params.get("title") || "" };
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  return { url: (tab && tab.url) || "", title: (tab && tab.title) || "" };
}

async function init() {
  settings = await getSettings();
  mode = settings.defaultMode || "auto";
  updateModeUI();

  host.on("state", renderBanner);
  host.on("jobs", renderJobs);
  renderJobs([]);

  page = await currentPage();
  renderPage();

  $("mode").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-mode]");
    if (!b) return;
    mode = b.dataset.mode;
    updateModeUI();
  });
  $("download").addEventListener("click", startDownload);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !$("download").disabled && document.activeElement.tagName !== "A") startDownload();
  });
  const openManager = async () => {
    await browser.runtime.sendMessage({ type: "openManager" });
    window.close();
  };
  $("open-manager").addEventListener("click", openManager);
  $("manager-link").addEventListener("click", openManager);
  $("open-settings").addEventListener("click", async () => {
    await browser.runtime.openOptionsPage();
    window.close();
  });

  try {
    const info = await host.ready();
    renderSaveTo(info);
    if (/^https?:\/\//.test(page.url)) {
      detected = await host.request("detect", { url: page.url });
      renderDetected();
    }
  } catch (e) {
    $("site-chip").textContent = "Helper not available";
  }
}

init();
