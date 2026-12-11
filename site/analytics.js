/* Anonymous usage counts for the field guide, sent to Application Insights.
   No SDK, no cookies, no user or session identifiers. The only thing stored in the
   browser is the owner's opt-out flag: ?notrack=1 sets it, ?notrack=0 clears it.
   ?tracktest=<label> tags this page load's events as a test so they can be filtered out.
   Nothing is sent off the production host, from automated browsers, or with
   Do Not Track / Global Privacy Control on. Every failure is silent. */
(() => {
  "use strict";

  const HOST = "marioaguileraaa.github.io";
  const ENDPOINT = "https://westeurope-5.in.applicationinsights.azure.com/v2/track";
  const IKEY = "2cbd41c5-0eda-44b1-8fbc-73314387ed4e";
  const OPT_OUT_KEY = "fieldguide-notrack";

  let testLabel = "";

  const optedOut = () => {
    try {
      const params = new URLSearchParams(location.search);
      const flag = params.get("notrack");
      const test = params.get("tracktest");
      if (flag === "1") localStorage.setItem(OPT_OUT_KEY, "1");
      else if (flag === "0") localStorage.removeItem(OPT_OUT_KEY);
      if (test !== null) testLabel = (test.replace(/[^\w.-]/g, "").slice(0, 32) || "1");
      if (flag !== null || test !== null) {
        params.delete("notrack");
        params.delete("tracktest");
        const q = params.toString();
        history.replaceState(history.state, "", location.pathname + (q ? `?${q}` : "") + location.hash);
      }
      return localStorage.getItem(OPT_OUT_KEY) === "1";
    } catch {
      return false;
    }
  };

  const disabled = () =>
    optedOut() ||
    location.hostname !== HOST ||
    navigator.webdriver === true ||
    navigator.doNotTrack === "1" || window.doNotTrack === "1" ||
    navigator.globalPrivacyControl === true;

  if (disabled()) return;

  const viewport = () => {
    const w = window.innerWidth || 0;
    return w < 480 ? "<480" : w < 768 ? "480-767" : w < 1024 ? "768-1023" : w < 1440 ? "1024-1439" : "1440+";
  };
  const referrerHost = (() => {
    try { return document.referrer ? new URL(document.referrer).hostname : ""; } catch { return ""; }
  })();
  const common = () => {
    const p = {
      path: location.pathname + location.hash,
      referrer_host: referrerHost,
      lang: navigator.language || "",
      viewport: viewport(),
    };
    if (testLabel) p.test = testLabel;
    return p;
  };

  const envelope = (type, baseData) => ({
    name: `Microsoft.ApplicationInsights.${IKEY.replace(/-/g, "")}.${type === "PageviewData" ? "Pageview" : "Event"}`,
    time: new Date().toISOString(),
    iKey: IKEY,
    tags: { "ai.internal.sdkVersion": "fieldguide-js:1" },
    data: { baseType: type, baseData: { ver: 2, ...baseData } },
  });

  let queue = [];
  let timer = 0;
  const flush = () => {
    clearTimeout(timer);
    timer = 0;
    if (!queue.length) return;
    const body = JSON.stringify(queue);
    queue = [];
    try {
      if (window.fetch) {
        fetch(ENDPOINT, { method: "POST", body, keepalive: true, credentials: "omit", referrerPolicy: "no-referrer", headers: { "Content-Type": "text/plain" } }).catch(() => {});
      } else if (navigator.sendBeacon) {
        navigator.sendBeacon(ENDPOINT, body);
      }
    } catch { /* never break the page */ }
  };
  const enqueue = (env, now) => {
    queue.push(env);
    if (now) flush();
    else if (!timer) timer = setTimeout(flush, 2000);
  };
  addEventListener("pagehide", flush);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flush(); });

  const track = (name, props, now = true) => {
    try { enqueue(envelope("EventData", { name, properties: { ...common(), ...props } }), now); } catch { /* ignore */ }
  };

  const caseOf = (plate) => {
    if (!plate) return null;
    const h = plate.querySelector("h3");
    let name = "";
    if (h) {
      const hidden = h.querySelector(".vh")?.textContent || "";
      name = h.textContent.slice(hidden.length).trim();
    }
    return { case_no: plate.id.replace(/^plate-/, ""), case_folder: plate.dataset.folder || "", case_name: name };
  };
  const plateByFolder = (folder) => [...document.querySelectorAll(".plate[data-folder]")].find((p) => p.dataset.folder === folder) || null;
  const plateByHash = (hash) => {
    const m = /^#plate-(\d+)$/.exec(hash || "");
    return m ? document.getElementById(`plate-${m[1]}`) : null;
  };
  const tutorialPlate = () => document.querySelector("[data-tutorial]")?.closest(".plate") || null;

  const actionFor = (href, folder) => {
    let url;
    try { url = new URL(href, location.href); } catch { return null; }
    const path = url.pathname.toLowerCase();
    if (path.endsWith(".pdf")) return "sample_pdf_open";
    if (/\.html?$/.test(path) && url.hostname === HOST && !path.endsWith("/index.html")) return "sample_report_open";
    if (/\.(png|jpe?g|webp|gif|svg|avif)$/.test(path)) return "image_full_open";
    if (/\.mp4$/.test(path)) return "video_download";
    if (url.hostname === "github.com" && folder && url.pathname.includes(`/${folder}`)) return "guide_open";
    return null;
  };
  const uiOf = (node) =>
    node.closest(".plate-frame") ? "image" :
    node.closest("figcaption") ? "caption" :
    node.closest(".sample") ? "sample_card" :
    node.closest(".iac") ? "iac_card" :
    node.closest("a.guide") ? "guide_button" :
    node.closest("dialog") ? "player" :
    node.closest(".compare") ? "compare" :
    node.closest("[data-key]") ? "index" : "other";

  const onClick = (e) => {
    try {
      if (e.type === "auxclick" && e.button !== 1) return;
      const target = e.target instanceof Element ? e.target.closest("a[href], button") : null;
      if (!target) return;

      if (target.matches("button[data-tutorial]")) {
        const c = caseOf(target.closest(".plate"));
        if (c) track("case_action", { ...c, action: "tutorial_open", ui: "tutorial_card" });
        return;
      }
      if (target.matches("button[data-iac-copy]")) {
        const c = caseOf(target.closest(".plate"));
        if (c) track("case_action", { ...c, action: "iac_copy", ui: "iac_card" });
        return;
      }
      if (target.tagName !== "A") return;
      const href = target.getAttribute("href") || "";

      if (target.matches("a[data-entry]")) {
        const c = caseOf(plateByFolder(target.dataset.entry));
        if (c) track("case_action", { ...c, action: "index_click", ui: "index" });
        return;
      }
      if (href.startsWith("#plate-")) {
        const c = caseOf(plateByHash(href));
        if (c) track("case_action", { ...c, action: "plate_link", ui: uiOf(target) });
        return;
      }

      const plate = target.closest(".plate") || (target.closest("dialog.player") ? tutorialPlate() : null);
      if (plate) {
        const c = caseOf(plate);
        const action = actionFor(href, c.case_folder);
        if (action) track("case_action", { ...c, action, ui: uiOf(target) });
        return;
      }

      if (target.matches("[data-tab]")) {
        track("site_action", { action: "tab_click", tab: target.dataset.tab });
        return;
      }
      const url = new URL(target.href, location.href);
      if (url.hostname !== location.hostname) track("site_action", { action: "outbound_click", target_host: url.hostname });
    } catch { /* ignore */ }
  };
  document.addEventListener("click", onClick, true);
  document.addEventListener("auxclick", onClick, true);
  // The IaC card is a <details>: count when someone opens it (toggle does not bubble, so listen while capturing).
  document.addEventListener("toggle", (e) => {
    try {
      const card = e.target;
      if (!(card instanceof Element) || !card.matches("details[data-iac]") || !card.open) return;
      const c = caseOf(card.closest(".plate"));
      if (c) track("case_action", { ...c, action: "iac_open", ui: "iac_card" });
    } catch { /* ignore */ }
  }, true);

  // A tutorial play counts once per page load.
  let played = false;
  document.addEventListener("play", (e) => {
    try {
      if (played || !(e.target instanceof HTMLVideoElement) || !e.target.closest("dialog.player")) return;
      played = true;
      const c = caseOf(tutorialPlate());
      if (c) track("case_action", { ...c, action: "video_play", ui: "player" });
    } catch { /* ignore */ }
  }, true);

  // A plate counts as seen once per page load, after half of it (or half the screen) stays in view for 1.5 s.
  const seen = new WeakSet();
  const watched = new WeakSet();
  const timers = new Map();
  let io = null;
  if ("IntersectionObserver" in window) {
    io = new IntersectionObserver((entries) => {
      for (const e of entries) {
        const plate = e.target;
        if (seen.has(plate)) continue;
        const enough = e.isIntersecting && e.intersectionRect.height >= Math.min(e.boundingClientRect.height, window.innerHeight) * 0.5;
        if (enough && !timers.has(plate)) {
          timers.set(plate, setTimeout(() => {
            timers.delete(plate);
            if (document.visibilityState !== "visible") return;
            seen.add(plate);
            io.unobserve(plate);
            const c = caseOf(plate);
            if (c) track("case_action", { ...c, action: "plate_seen", ui: "scroll" }, false);
          }, 1500));
        } else if (!enough && timers.has(plate)) {
          clearTimeout(timers.get(plate));
          timers.delete(plate);
        }
      }
    }, { threshold: [0, 0.25, 0.5, 0.75, 1] });
  }
  const watchPlates = () => {
    if (!io) return;
    document.querySelectorAll(".plate").forEach((p) => {
      if (!watched.has(p)) { watched.add(p); io.observe(p); }
    });
  };

  // Arriving on a plate link (#plate-05) counts as navigation to that case once the plates exist.
  let deepLinkDone = !/^#plate-\d+$/.test(location.hash);
  const checkDeepLink = () => {
    if (deepLinkDone) return;
    const c = caseOf(plateByHash(location.hash));
    if (!c) return;
    deepLinkDone = true;
    track("case_action", { ...c, action: "deep_link", ui: "url" });
  };

  const platesEl = document.querySelector("[data-plates]");
  if (platesEl && "MutationObserver" in window) {
    new MutationObserver(() => { watchPlates(); checkDeepLink(); }).observe(platesEl, { childList: true, subtree: true });
  }
  watchPlates();
  checkDeepLink();

  try {
    enqueue(envelope("PageviewData", {
      name: "page_view",
      url: location.origin + location.pathname + location.hash,
      duration: "00:00:00.000",
      properties: common(),
    }), true);
  } catch { /* ignore */ }
})();
