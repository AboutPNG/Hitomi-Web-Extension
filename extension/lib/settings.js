"use strict";

const SETTING_DEFAULTS = {
  downloadDir: "",          // empty = helper default (~/Downloads/Media Downloader)
  defaultMode: "auto",      // auto | gallery | video | audio | gif
  useCookies: true,         // let the tools use this browser's logins
  videoQuality: "best",     // best | 2160 | 1440 | 1080 | 720 | 480 | 360
  preferMp4: true,
  audioFormat: "mp3",       // mp3 | m4a | opus | flac | best
  embedMeta: true,
  downloadPlaylist: false,
  gifWidth: "480",          // 320 | 480 | 640 | 800 | original
  gifFps: 15,
  gifMaxSeconds: 0,         // 0 = whole clip
  gifKeepVideo: false,
  maxConcurrent: 2,
  playlistParallel: 3,      // playlist items downloaded at the same time
  rateLimit: "",            // e.g. 2M, 500K
  notify: true,
  contextMenus: true,
  galleryArgs: "",
  videoArgs: "",
};

async function getSettings() {
  const { settings } = await browser.storage.local.get("settings");
  return { ...SETTING_DEFAULTS, ...(settings || {}) };
}

async function saveSettings(patch) {
  const current = await getSettings();
  const next = { ...current, ...patch };
  await browser.storage.local.set({ settings: next });
  return next;
}

/** The subset of settings that each download job needs. */
function jobOptions(s) {
  return {
    downloadDir: s.downloadDir,
    useCookies: s.useCookies,
    videoQuality: s.videoQuality,
    preferMp4: s.preferMp4,
    audioFormat: s.audioFormat,
    embedMeta: s.embedMeta,
    downloadPlaylist: s.downloadPlaylist,
    playlistParallel: s.playlistParallel,
    gifWidth: s.gifWidth,
    gifFps: s.gifFps,
    gifMaxSeconds: s.gifMaxSeconds,
    gifKeepVideo: s.gifKeepVideo,
    rateLimit: s.rateLimit,
    galleryArgs: s.galleryArgs,
    videoArgs: s.videoArgs,
  };
}
