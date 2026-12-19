"use strict";

const $ = (id) => document.getElementById(id);
const host = new HostConnection();
const form = $("form");

hydrateIcons();

function fill(s) {
  for (const [key, value] of Object.entries(s)) {
    const input = form.elements[key];
    if (!input) continue;
    if (input.type === "checkbox") input.checked = !!value;
    else input.value = value == null ? "" : String(value);
  }
}

function readField(input) {
  if (input.type === "checkbox") return input.checked;
  if (["maxConcurrent", "playlistParallel", "gifFps", "gifMaxSeconds"].includes(input.name)) return Number(input.value);
  return input.value.trim();
}

let saveTimer = null;
async function save(input) {
  if (input.validity && !input.validity.valid) {
    toast("That value doesn't look right", { error: true });
    return;
  }
  const patch = { [input.name]: readField(input) };
  await saveSettings(patch);
  if (input.name === "maxConcurrent") {
    host.request("config", { max_concurrent: patch.maxConcurrent }).catch(() => {});
  }
  toast("Saved", { ms: 1200 });
}

form.addEventListener("change", (e) => {
  if (e.target.name) { clearTimeout(saveTimer); save(e.target); }
});
form.addEventListener("input", (e) => {
  if (e.target.name && e.target.type === "text") {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => save(e.target), 700);
  }
});
form.addEventListener("submit", (e) => e.preventDefault());

$("open-dir").addEventListener("click", () => {
  const dir = form.elements.downloadDir.value.trim() || (host.info && host.info.defaultDownloadDir);
  host.request("openDir", { path: dir }).catch((e) => toast(e.message, { error: true }));
});

$("reset").addEventListener("click", async () => {
  if (!confirm("Reset all settings to their defaults? Your downloads aren't affected.")) return;
  await browser.storage.local.set({ settings: { ...SETTING_DEFAULTS } });
  fill(SETTING_DEFAULTS);
  host.request("config", { max_concurrent: SETTING_DEFAULTS.maxConcurrent }).catch(() => {});
  toast("Settings reset");
});

function setVal(id, text, ok) {
  const dd = $(id);
  dd.textContent = text;
  dd.className = ok === undefined ? "" : ok ? "ok" : "bad";
}

host.on("state", ({ state, error, info }) => {
  const b = setupBanner(state, error);
  $("banner").replaceChildren(...(b ? [b] : []));
  if (state === "missing") setVal("a-helper", "Not installed", false);
  else if (state === "error") setVal("a-helper", error || "Error", false);
  if (state !== "ready" || !info) return;
  const t = info.tools || {};
  setVal("a-helper", `Connected · version ${info.version}`, true);
  setVal("a-gdl", t["gallery-dl"] || "Not installed", !!t["gallery-dl"]);
  setVal("a-ytdl", t["yt-dlp"] || "Not installed", !!t["yt-dlp"]);
  setVal("a-ffmpeg", t.ffmpeg ? "Installed" : "Not installed", !!t.ffmpeg);
  setVal("a-state", info.stateDir);
  form.elements.downloadDir.placeholder = info.defaultDownloadDir;
  $("profile-hint").textContent = info.browserProfile
    ? `Using the profile at ${info.browserProfile.replace(/^\/home\/[^/]+/, "~")}`
    : "";
});

(async function init() {
  fill(await getSettings());
  try { await host.ready(); } catch (e) { /* banner explains */ }
})();
