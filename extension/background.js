"use strict";

/*
 * Background page: right-click menu, keyboard shortcut, toolbar badge and
 * notifications. Downloads themselves run in the native helper.
 */

const host = new HostConnection();
const MANAGER_URL = browser.runtime.getURL("manager.html");
let lastStates = null; // id -> state, to notice jobs that just finished

/* ---------- open / focus the manager tab ---------- */

async function openManager(query = "") {
  for (const view of browser.extension.getViews({ type: "tab" })) {
    if (view.location.href.startsWith(MANAGER_URL)) {
      const tab = await view.browser.tabs.getCurrent();
      await browser.tabs.update(tab.id, { active: true });
      await browser.windows.update(tab.windowId, { focused: true });
      return;
    }
  }
  await browser.tabs.create({ url: MANAGER_URL + query });
}

/* ---------- starting downloads ---------- */

async function startDownload(items, mode) {
  const s = await getSettings();
  try {
    const res = await host.request("start", {
      items,
      mode: mode || s.defaultMode || "auto",
      opts: jobOptions(s),
    });
    return res;
  } catch (e) {
    const missing = host.state === "missing";
    browser.notifications.create({
      type: "basic",
      iconUrl: "icons/icon-96.png",
      title: missing ? "Media Downloader needs its helper" : "Couldn't start the download",
      message: missing ? "Run install.sh from the firefox-extension folder, then restart the browser." : e.message,
    });
    return null;
  }
}

/* ---------- right-click menu ---------- */

const MENU = [
  { id: "page-auto", title: "Download this page", contexts: ["page"], target: "page", mode: "auto" },
  { id: "page-gallery", title: "Download this page as a gallery", contexts: ["page"], target: "page", mode: "gallery" },
  { id: "page-video", title: "Download this page as a video", contexts: ["page"], target: "page", mode: "video" },
  { id: "page-audio", title: "Download this page as audio", contexts: ["page"], target: "page", mode: "audio" },
  { id: "page-gif", title: "Save this page's video as a GIF", contexts: ["page"], target: "page", mode: "gif" },
  { id: "link-auto", title: "Download link", contexts: ["link"], target: "link", mode: "auto" },
  { id: "link-gallery", title: "Download link as a gallery", contexts: ["link"], target: "link", mode: "gallery" },
  { id: "link-video", title: "Download link as a video", contexts: ["link"], target: "link", mode: "video" },
  { id: "link-audio", title: "Download link as audio", contexts: ["link"], target: "link", mode: "audio" },
  { id: "link-gif", title: "Save link as a GIF", contexts: ["link"], target: "link", mode: "gif" },
  { id: "image", title: "Download image", contexts: ["image"], target: "src", mode: "gallery" },
  { id: "video", title: "Download video from this page", contexts: ["video", "audio"], target: "page", mode: "video" },
  { id: "video-gif", title: "Save this video as a GIF", contexts: ["video"], target: "media", mode: "gif" },
];

let menuChain = Promise.resolve();
function buildMenus() {
  // serialize: overlapping rebuilds would create duplicate ids
  menuChain = menuChain.then(rebuildMenus).catch((e) => console.error("menus", e));
  return menuChain;
}

async function rebuildMenus() {
  await browser.menus.removeAll();
  const s = await getSettings();
  if (!s.contextMenus) return;
  browser.menus.create({
    id: "root",
    title: "Media Downloader",
    contexts: ["page", "link", "image", "video", "audio"],
    icons: { 16: "icons/icon.svg", 32: "icons/icon.svg" },
  });
  let lastTarget = null;
  for (const m of MENU) {
    if (lastTarget && lastTarget !== m.target) {
      browser.menus.create({ id: `sep-${m.id}`, type: "separator", parentId: "root", contexts: m.contexts });
    }
    lastTarget = m.target;
    browser.menus.create({ id: m.id, parentId: "root", title: m.title, contexts: m.contexts });
  }
  browser.menus.create({ id: "sep-open", type: "separator", parentId: "root", contexts: ["page", "link", "image", "video", "audio"] });
  browser.menus.create({ id: "open-manager", parentId: "root", title: "Open download manager", contexts: ["page", "link", "image", "video", "audio"] });
}

browser.menus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "open-manager") { openManager(); return; }
  const m = MENU.find((x) => x.id === info.menuItemId);
  if (!m) return;
  // "media": the <video> file itself when it has a real URL (e.g. X/Reddit GIFs), else the page
  let url = m.target === "link" ? info.linkUrl
    : m.target === "src" || m.target === "media" ? info.srcUrl : info.pageUrl;
  let title = m.target === "page" ? tab && tab.title : m.target === "link" ? info.linkText : "";
  // blob:/data: media can't be fetched by an outside program; fall back to the page
  if (!/^https?:/i.test(url || "")) { url = info.pageUrl; title = tab && tab.title; }
  const res = await startDownload([{ url, title }], m.mode);
  if (res) flashBadge();
});

/* ---------- keyboard shortcut ---------- */

browser.commands.onCommand.addListener(async (command) => {
  if (command !== "download-page") return;
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/i.test(tab.url || "")) return;
  const res = await startDownload([{ url: tab.url, title: tab.title }]);
  if (res) flashBadge();
});

/* ---------- badge + notifications ---------- */

let flashTimer = null;
function flashBadge() {
  browser.browserAction.setBadgeText({ text: "+" });
  browser.browserAction.setBadgeBackgroundColor({ color: "#2b8a3e" });
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => updateBadge(host.jobs || []), 1200);
}

function updateBadge(jobs) {
  const active = jobs.filter((j) => j.state === "running" || j.state === "starting" || j.state === "queued").length;
  browser.browserAction.setBadgeText({ text: active ? String(active) : "" });
  browser.browserAction.setBadgeBackgroundColor({ color: "#d6336c" });
  browser.browserAction.setTitle({
    title: active ? `Media Downloader · ${active} in progress` : "Media Downloader",
  });
}

async function notifyFinished(jobs) {
  const s = await getSettings();
  const states = new Map(jobs.map((j) => [j.id, j.state]));
  if (lastStates && s.notify) {
    for (const j of jobs) {
      const before = lastStates.get(j.id);
      if (!before || before === j.state) continue;
      if (!["queued", "starting", "running"].includes(before)) continue;
      if (j.state !== "done" && j.state !== "error") continue;
      browser.notifications.create(`job:${j.id}`, {
        type: "basic",
        iconUrl: "icons/icon-96.png",
        title: j.mode === "convert"
          ? (j.state === "done" ? "Conversion finished" : "Conversion failed")
          : (j.state === "done" ? "Download finished" : "Download failed"),
        message: `${j.title || j.url}\n${j.message || ""}`.slice(0, 300),
      });
    }
  }
  lastStates = states;
}

browser.notifications.onClicked.addListener((id) => {
  if (id.startsWith("job:")) {
    host.request("open", { job: id.slice(4), what: "folder" }).catch(() => openManager());
  }
  browser.notifications.clear(id);
});

host.on("jobs", (jobs) => {
  updateBadge(jobs);
  notifyFinished(jobs);
});
host.on("state", ({ state, info }) => {
  if (state === "ready") {
    // keep the helper's concurrency in sync with the setting
    getSettings().then((s) => {
      if (info && info.config && info.config.max_concurrent !== s.maxConcurrent) {
        host.request("config", { max_concurrent: s.maxConcurrent }).catch(() => {});
      }
    });
  } else if (state === "missing") {
    browser.browserAction.setBadgeText({ text: "!" });
    browser.browserAction.setBadgeBackgroundColor({ color: "#b26a00" });
    browser.browserAction.setTitle({ title: "Media Downloader: helper not installed (click for details)" });
  }
});

/* ---------- messages from the popup ---------- */

browser.runtime.onMessage.addListener((msg) => {
  if (msg && msg.type === "openManager") return openManager(msg.query || "");
  return undefined;
});

browser.storage.onChanged.addListener((changes) => {
  if (changes.settings) buildMenus();
});

browser.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === "install") openManager();
});

buildMenus();
host.ready().catch(() => { /* state listener shows the problem */ });

/** For troubleshooting from about:debugging → Inspect: debugState() */
function debugState() {
  return {
    helper: host.state,
    error: host.error,
    jobs: (host.jobs || []).length,
    tracked: lastStates ? lastStates.size : 0,
  };
}
