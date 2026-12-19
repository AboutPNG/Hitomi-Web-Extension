"use strict";

const HOST_NAME = "media_downloader_host";

/**
 * Connection to the native helper (media_downloader_host.py).
 * Every extension page opens its own; the helper keeps the real state on disk,
 * so they all see the same queue.
 */
class HostConnection {
  constructor() {
    this.port = null;
    this.pending = new Map();
    this.nextId = 1;
    this.jobs = null;
    this.info = null;        // result of "hello"
    this.state = "idle";     // idle | connecting | ready | missing | error
    this.error = null;
    this.listeners = { jobs: new Set(), state: new Set() };
    this.retryDelay = 1000;
    this.retryTimer = null;
    this.readyPromise = null;
  }

  on(type, fn) {
    this.listeners[type].add(fn);
    return () => this.listeners[type].delete(fn);
  }

  _emit(type, value) {
    for (const fn of this.listeners[type]) {
      try { fn(value); } catch (e) { console.error(e); }
    }
  }

  _setState(state, error = null) {
    this.state = state;
    this.error = error;
    this._emit("state", { state, error, info: this.info });
  }

  /** Connects (if needed) and resolves once the helper answered "hello". */
  ready() {
    if (this.state === "ready") return Promise.resolve(this.info);
    if (!this.readyPromise) {
      this.readyPromise = new Promise((resolve, reject) => {
        const off = this.on("state", ({ state, error }) => {
          if (state === "ready") { off(); resolve(this.info); }
          else if (state === "missing" || state === "error") {
            off();
            this.readyPromise = null;
            reject(new Error(error || state));
          }
        });
        this._connect();
      });
    }
    return this.readyPromise;
  }

  _connect() {
    if (this.port) return;
    clearTimeout(this.retryTimer);
    this._setState("connecting");
    let port;
    try {
      port = browser.runtime.connectNative(HOST_NAME);
    } catch (e) {
      this._setState("missing", String(e && e.message || e));
      return;
    }
    this.port = port;
    port.onMessage.addListener((msg) => this._onMessage(msg));
    port.onDisconnect.addListener((p) => {
      const err = (p && p.error && p.error.message) || "The helper program stopped.";
      const wasReady = this.state === "ready";
      this.port = null;
      for (const { reject, timer } of this.pending.values()) {
        clearTimeout(timer);
        reject(new Error(err));
      }
      this.pending.clear();
      this.readyPromise = null;
      // "No such native application" = helper not installed
      const missing = /no such native application|not found|manifest/i.test(err) && !wasReady;
      this._setState(missing ? "missing" : "error", err);
      if (!missing) {
        // helper crashed or was restarted: reconnect with backoff
        this.retryTimer = setTimeout(() => this._connect(), this.retryDelay);
        this.retryDelay = Math.min(this.retryDelay * 2, 30000);
      }
    });
    this._send({ cmd: "hello" }, 20000).then((info) => {
      this.info = info;
      this.retryDelay = 1000;
      this._setState("ready");
    }).catch(() => { /* onDisconnect handles state */ });
  }

  /** Retry after the user installed the helper. */
  reconnect() {
    if (this.port) {
      try { this.port.disconnect(); } catch (e) { /* ignore */ }
      this.port = null;
    }
    this.readyPromise = null;
    this.retryDelay = 1000;
    return this.ready();
  }

  _onMessage(msg) {
    if (msg.type === "response") {
      const p = this.pending.get(msg.id);
      if (!p) return;
      this.pending.delete(msg.id);
      clearTimeout(p.timer);
      if (msg.ok) p.resolve(msg.result);
      else p.reject(new Error(msg.error || "Request failed"));
    } else if (msg.type === "jobs") {
      this.jobs = msg.jobs;
      this._emit("jobs", msg.jobs);
    } else if (msg.type === "log") {
      console.debug("[helper]", msg.message);
    }
  }

  _send(payload, timeout = 30000) {
    return new Promise((resolve, reject) => {
      if (!this.port) { reject(new Error("Not connected to the helper.")); return; }
      const id = this.nextId++;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error("The helper did not answer in time."));
      }, timeout);
      this.pending.set(id, { resolve, reject, timer });
      try {
        this.port.postMessage({ ...payload, id });
      } catch (e) {
        clearTimeout(timer);
        this.pending.delete(id);
        reject(e);
      }
    });
  }

  async request(cmd, args = {}, timeout) {
    await this.ready();
    return this._send({ cmd, ...args }, timeout);
  }
}
