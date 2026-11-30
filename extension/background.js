/* Readlit Connector — background page.
 * Owns the WebSocket to the desktop app and routes messages to content scripts.
 *
 * Readlit hears audio through Windows (it captures what Firefox outputs), so this
 * extension never touches a page's sound. Its jobs: list tabs that have video or
 * sound, mute the other tabs while one is being captioned, and pull chapter text.
 */
"use strict";

const APP_URL = "ws://127.0.0.1:47811";
let ws = null;
let connected = false;
const pendingAutoload = new Set(); // tabIds waiting for the next chapter to load
let soloMuted = []; // tabs we muted for "solo", restored on "unsolo"

// ── connection ──────────────────────────────────────────────────────────────
function connect() {
  try {
    ws = new WebSocket(APP_URL);
  } catch (e) {
    setTimeout(connect, 2000);
    return;
  }
  ws.onopen = () => {
    connected = true;
    send({ type: "hello", browser: "firefox", version: browser.runtime.getManifest().version });
    pushMediaList();
  };
  ws.onclose = () => {
    connected = false;
    ws = null;
    unsolo();
    setTimeout(connect, 2000);
  };
  ws.onerror = () => {};
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") return;
    let msg;
    try { msg = JSON.parse(ev.data); } catch (e) { return; }
    handleAppMessage(msg).catch((err) => console.warn("[Readlit]", err));
  };
}

function send(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
}

// ── app → extension ─────────────────────────────────────────────────────────
async function handleAppMessage(msg) {
  switch (msg.type) {
    case "list_media":
      return pushMediaList();
    case "solo":
      return solo(msg.tabId);
    case "unsolo":
      return unsolo();
    case "get_page_text":
      return sendPageText(msg.tabId, !!msg.autoplay);
    case "open_url":
      pendingAutoload.add(msg.tabId);
      return browser.tabs.update(msg.tabId, { url: msg.url });
    case "highlight":
      return message(msg.tabId, { cmd: "highlight", index: msg.index }).catch(() => {});
  }
}

// ── content-script messaging (injects into tabs opened before the add-on) ──
const injectable = (tab) => /^https?:/.test(tab.url || "");

async function inject(tabId) {
  await browser.tabs.executeScript(tabId, { file: "content.js", allFrames: true, runAt: "document_idle" });
}

async function message(tabId, payload, frameId = 0) {
  try {
    return await browser.tabs.sendMessage(tabId, payload, { frameId });
  } catch (e) {
    await inject(tabId); // no listener yet: the tab predates the add-on
    return browser.tabs.sendMessage(tabId, payload, { frameId });
  }
}

async function framesOf(tabId) {
  try {
    const frames = await browser.webNavigation.getAllFrames({ tabId });
    return frames ? frames.map((f) => f.frameId) : [0];
  } catch (e) {
    return [0];
  }
}

// One entry per tab that has a video/audio element or is making sound.
async function scanAll() {
  const tabs = (await browser.tabs.query({})).filter(injectable);
  const items = [];
  await Promise.all(tabs.map(async (tab) => {
    let media = [];
    try {
      await message(tab.id, { cmd: "ping" });
      const frames = await framesOf(tab.id);
      const found = await Promise.all(frames.map((frameId) =>
        browser.tabs.sendMessage(tab.id, { cmd: "scan" }, { frameId }).catch(() => [])));
      media = found.flat().filter(Boolean);
    } catch (e) { /* restricted page */ }
    if (!media.length && !tab.audible) return;
    const playing = media.some((m) => !m.paused) || !!tab.audible;
    const longest = media.reduce((a, m) => Math.max(a, m.duration || 0), 0);
    items.push({
      id: String(tab.id),
      tabId: tab.id,
      title: tab.title,
      url: tab.url,
      audible: !!tab.audible,
      muted: !!(tab.mutedInfo && tab.mutedInfo.muted),
      paused: !playing,
      duration: longest,
    });
  }));
  items.sort((a, b) => (a.paused - b.paused) || (b.audible - a.audible));
  return items;
}

let mediaTimer = null;
function pushMediaListSoon() {
  clearTimeout(mediaTimer);
  mediaTimer = setTimeout(pushMediaList, 600);
}

async function pushMediaList() {
  if (!connected) return;
  send({ type: "media_list", items: await scanAll() });
}

// ── solo: only the chosen tab is heard while captioning ────────────────────
async function solo(tabId) {
  await unsolo();
  const tabs = await browser.tabs.query({});
  for (const t of tabs) {
    const muted = t.mutedInfo && t.mutedInfo.muted;
    if (t.id === tabId) {
      if (muted) send({ type: "capture_state", error: "That tab is muted in Firefox — unmute it to get captions." });
      continue;
    }
    if (!muted) {
      try {
        await browser.tabs.update(t.id, { muted: true });
        soloMuted.push(t.id);
      } catch (e) { /* tab closed */ }
    }
  }
}

async function unsolo() {
  const ids = soloMuted;
  soloMuted = [];
  for (const id of ids) {
    try { await browser.tabs.update(id, { muted: false }); } catch (e) { /* tab closed */ }
  }
}

// ── chapter text ────────────────────────────────────────────────────────────
async function activeTab() {
  const [tab] = await browser.tabs.query({ active: true, lastFocusedWindow: true });
  return tab;
}

async function sendPageText(tabId, autoplay = false) {
  const tab = tabId != null ? await browser.tabs.get(tabId) : await activeTab();
  if (!tab) return send({ type: "page_text", error: "No active tab." });
  if (!injectable(tab)) return send({ type: "page_text", error: "Open a webnovel chapter in the current tab first." });
  try {
    const page = await message(tab.id, { cmd: "extract" });
    if (!page || !page.paragraphs || !page.paragraphs.length) {
      return send({ type: "page_text", error: "Couldn't find chapter text on this page." });
    }
    send({ type: "page_text", tabId: tab.id, url: tab.url, autoplay, ...page });
  } catch (e) {
    send({ type: "page_text", error: "This page can't be read. Try reloading it." });
  }
}

// ── content / popup → background ────────────────────────────────────────────
browser.runtime.onMessage.addListener((msg) => {
  if (msg.cmd === "media_changed") {
    pushMediaListSoon();
  } else if (msg.cmd === "status") {
    return Promise.resolve({ connected });
  } else if (msg.cmd === "send_page") {
    return activeTab().then((tab) => sendPageText(tab && tab.id, true)).then(() => ({ ok: connected }));
  }
  return undefined;
});

// ── tab events ──────────────────────────────────────────────────────────────
browser.tabs.onUpdated.addListener((tabId, info) => {
  if (info.audible !== undefined || info.title !== undefined) pushMediaListSoon();
  if (info.status === "complete" && pendingAutoload.has(tabId)) {
    pendingAutoload.delete(tabId);
    setTimeout(() => sendPageText(tabId, true), 900);
  }
});
browser.tabs.onRemoved.addListener((tabId) => {
  soloMuted = soloMuted.filter((id) => id !== tabId);
  pushMediaListSoon();
});

connect();
