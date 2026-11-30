/* Readlit Connector — content script (every page and frame).
 * - reports <video>/<audio> elements (Readlit hears them through Windows, not here)
 * - extracts webnovel chapter text and highlights the paragraph being read
 */
(() => {
  "use strict";
  if (window.__readlitLoaded) return;
  window.__readlitLoaded = true;

  // ── media discovery ──────────────────────────────────────────────────────
  function scan() {
    return Array.from(document.querySelectorAll("video, audio"))
      .filter((el) => el.readyState > 0 || el.currentSrc || el.src)
      .map((el) => ({
        paused: el.paused || el.ended,
        muted: el.muted,
        duration: isFinite(el.duration) ? el.duration : 0,
      }));
  }

  let notifyTimer = null;
  function notifyChange() {
    clearTimeout(notifyTimer);
    notifyTimer = setTimeout(() => browser.runtime.sendMessage({ cmd: "media_changed" }).catch(() => {}), 300);
  }
  document.addEventListener("play", notifyChange, true);
  document.addEventListener("pause", notifyChange, true);
  document.addEventListener("loadedmetadata", notifyChange, true);

  // ── chapter extraction ───────────────────────────────────────────────────
  const SITES = [
    [/royalroad\.com/, ".chapter-content"],
    [/scribblehub\.com/, "#chp_raw"],
    [/webnovel\.com/, ".cha-words, .chapter_content"],
    [/wuxiaworld\.com/, ".chapter-content, #chapter-content"],
    [/archiveofourown\.org/, "#chapters .userstuff"],
    [/novelbin|novelfull|readnovelfull|allnovel|novelfire|freewebnovel|lightnovel/, "#chr-content, #chapter-content, .chapter-content, #chapter-container"],
  ];
  const JUNK = /^(next|previous|prev|index|table of contents|report|comments?)(\s+chapter)?\s*[»›>→«‹<←]*$/i;

  function visible(el) {
    if (el.checkVisibility && !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.fontSize) < 4) return false;
    if (parseFloat(cs.opacity) < 0.1) return false;
    const r = el.getBoundingClientRect();
    return r.width > 2 && r.height > 2;
  }

  function findContainer() {
    for (const [re, sel] of SITES) {
      if (re.test(location.hostname)) {
        const el = document.querySelector(sel);
        if (el) return el;
      }
    }
    let best = null;
    let bestScore = 0;
    for (const el of document.querySelectorAll("article, main, section, div")) {
      let text = 0;
      for (const child of el.children) {
        if (child.tagName === "P") text += child.textContent.length;
      }
      if (text < 400) continue;
      const links = Array.from(el.querySelectorAll("a")).reduce((s, a) => s + a.textContent.length, 0);
      const score = text - links * 2;
      if (score > bestScore) { bestScore = score; best = el; }
    }
    return best || document.querySelector("article, main") || document.body;
  }

  let paraEls = [];

  function extract() {
    const root = findContainer();
    const els = Array.from(root.querySelectorAll("p, blockquote, h3, h4, li"))
      .filter((el) => !el.closest("nav, footer, aside, form, .comments, #comments"));
    paraEls = [];
    let paragraphs = [];
    if (els.length < 3) {
      // text separated by <br> instead of <p>
      paragraphs = (root.innerText || "").split(/\n+/).map((t) => t.trim()).filter((t) => t && !JUNK.test(t));
    } else {
      for (const el of els) {
        if (!visible(el)) continue; // skips hidden anti-piracy lines
        if (el.querySelector("p")) continue; // only leaf paragraphs
        const t = el.innerText.replace(/\s+/g, " ").trim();
        if (!t || JUNK.test(t)) continue;
        paragraphs.push(t);
        paraEls.push(el);
      }
    }
    const h = document.querySelector("h1, .chapter-title, .chapter_title, .chr-title, h2");
    return { title: (h && h.innerText.trim()) || document.title, paragraphs, nextUrl: findNext() };
  }

  function findNext() {
    const rel = document.querySelector("link[rel=next], a[rel=next]");
    if (rel && rel.href) return rel.href;
    const isNext = (a) => /^\s*next(\s+chapter)?\s*[»›>→]*\s*$/i.test(a.innerText || a.getAttribute("aria-label") || a.title || "");
    const a = Array.from(document.querySelectorAll("a[href]"))
      .find((x) => isNext(x) && !/^(#|javascript:)/.test(x.getAttribute("href")));
    return a ? a.href : null;
  }

  // ── paragraph highlight ──────────────────────────────────────────────────
  function highlight(index) {
    if (!document.getElementById("readlit-style")) {
      const s = document.createElement("style");
      s.id = "readlit-style";
      s.textContent = "[data-readlit-active]{background:rgba(233,179,95,.16)!important;box-shadow:-4px 0 0 #E9B35F!important;border-radius:3px;transition:background .25s}";
      document.documentElement.appendChild(s);
    }
    document.querySelectorAll("[data-readlit-active]").forEach((e) => e.removeAttribute("data-readlit-active"));
    const el = paraEls[index];
    if (!el) return;
    el.setAttribute("data-readlit-active", "");
    const r = el.getBoundingClientRect();
    if (r.top < 60 || r.bottom > innerHeight - 60) el.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  // ── messages from background ─────────────────────────────────────────────
  browser.runtime.onMessage.addListener((msg) => {
    switch (msg.cmd) {
      case "ping":
        return window.top === window ? Promise.resolve(true) : undefined;
      case "scan":
        return Promise.resolve(scan());
      case "extract":
        return window.top === window ? Promise.resolve(extract()) : undefined;
      case "highlight":
        if (window.top !== window) return undefined;
        highlight(msg.index);
        return Promise.resolve(true);
    }
    return undefined;
  });
})();
