/* Sentinel status pages: in-place updates (D73) and the live player (D75).

   Served from this origin only (CSP: script-src 'self'; connect-src 'self'). No third-party code. Without it the
   pages still work, read-only: they show what the server rendered and turn NOT CURRENT after the watchdog window;
   reload to update.

   - Every fragment is rendered and escaped by the server; this script only places it, keyed, so that elements stay
     where they are (focus, expanded sections, text that did not change, the selected incident) and the whole page is
     never rebuilt or reloaded.
   - The D71 timers (the CSS watchdog) restart only after a document that was received with HTTP 200, parsed and
     validated, and is newer than the last one (server instance and sequence). Their window counts from when that
     document's request was sent, so a delayed answer gets less time, never more, and one that arrives after the
     window is not applied. Nothing else restarts them: not a failed or repeated answer, not a picture, not the chat.
   - One request at a time; a request is abandoned after the window; failures back off (2, 4, 8, at most 15 s). A
     hidden tab is not polled, and its claims expire when it is hidden and again when it is shown; on return the page
     updates at once.
   - The live picture (D75) is the player's, apart from the status updates: it asks GET /live/frame for one picture
     at a time, the newest newer than the one it has, as soon as it has the last; it decodes it off the page and draws
     it on a canvas, so the picture never blanks. Every picture restarts the picture's own timer (the CSS watchdog
     for the picture and the LIVE label): its window is the device's stale threshold minus the picture's age when
     sent, counted from when this browser asked for it, so a picture is never shown as live once its frame could be
     older than the threshold. A picture that cannot be had leaves the last one in place, dimmed and labelled as an
     old frame with its time. Nothing else restarts that timer: not a status update, not the chat, not an animation.
     The player stops asking while the tab is hidden or the picture is out of sight, and backs off on failures.
   - Chat (D74, only where the runtime offers it): one question at a time, about one identified frame; answers are
     shown as text, labelled with that frame's time and age, and never touch the timers above. The conversation and
     the draft stay in this tab; the token in the form belongs to the server that sent this page.
   - Navigation and appearance (D96): the section in view is marked in the sidebar; the sidebar collapses to a rail
     (wide screens) or opens as a drawer (narrow ones: Escape or the scrim closes it, focus stays inside while open and
     returns to the menu button); the camera's focus view shows the picture and recognition only; the loaded
     incidents can be filtered by status and severity (only what this page loaded, and it says so); theme, palette and
     density apply in place and are saved in this browser. None of these restarts a timer, reloads the page or touches
     the conversation, the draft, the selected incident or an expanded section.
   - The controls' states (session 114): each control gets its edge and pulse ring when first used (decorations that
     updates keep); a control is marked pending (aria-busy) only while its own request is in flight.
   - The zones over the live picture (beta.2 S3; off until Zones is pressed): each configured zone as it is saved,
     each person box of the picture's frame and the point each zone's rule tests, with the rule's own verdict. The
     numbers are the server's (the zone list's data and the picture's X-Zone-Marks); this script derives none and
     only places them: a point (x, y), fractions of the whole picture, at (x * width, y * height) of the picture as
     it is displayed, in a layer laid over the picture's own box and measured again when anything changes size. The
     picture's pixels are not touched, and no timer is restarted. */
(() => {
  "use strict";
  const root = document.documentElement;
  const SOURCE = root.dataset.source;
  const EVERY = Number(root.dataset.refreshMs);
  const WINDOW = Number(root.dataset.currentMs);
  const KIND = root.dataset.page;
  if (!SOURCE || !SOURCE.startsWith("/") || SOURCE.startsWith("//") || !(EVERY > 0) || !(WINDOW > 0)) return;
  let source = SOURCE;  // the appearance chosen in place is dropped from it (D96), nothing else changes it
  const MAX_TEXT = 600000;
  const MAX_WAIT = 15000;
  const INSTANCE = /^[0-9a-f]{16}$/;
  const TOKEN = /^[0-9a-f]{32}$/;
  const INCIDENT = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;
  const state = {
    instance: root.dataset.instance || null, sequence: Number(root.dataset.sequence || "-1"),
    last: Object.create(null), timer: 0, inflight: null, failures: 0, token: null,
    selected: null, detail: null, detailTimer: 0,
    // D96: the appearance the address chose (kept in links until a choice is made in place), and whether one was
    appearanceQuery: root.hasAttribute("data-pref") ? (SOURCE.split("?")[1] || "").split("&")
      .filter((part) => /^(theme|palette|density)=[a-z-]{1,40}$/.test(part)).join("&") : "",
    chosenInPlace: false,
  };
  root.classList.add("js");
  let refreshAsk = () => {};  // the chat's Ask button follows chat's availability, which updates with the page
  let refreshControls = () => {};  // D99: the feature switches follow the page's currency and the runtime's state
  let player = null;  // the live player, on the status page with the live view on
  let zoneLayer = null;  // beta.2 S3: the zones over the live picture, once Zones is pressed
  let zoneEditor = null;  // beta.2 S3: the editor of the zones for the next launch
  let operator = null;  // D99: the unlocked controls' key and their POST, for the zone editor's save too

  // ------------------------------------------------------------------ the watchdog timers

  // The delay is given to each timed element itself (animation-delay, not inherited), never as a custom property on
  // the root: a root property restyles the whole document on every update, which on a slow device delays the live
  // picture (D96, measured). The stylesheet's var(--fresh-delay, 0s) stays the delay without script.
  function delayTimers(ms) {
    const value = `${-Math.round(ms)}ms`;
    for (const node of document.querySelectorAll(".cur, .old, .report")) {
      if (node.style.animationDelay !== value) node.style.animationDelay = value;
    }
  }

  function restart(name, sentAt) {
    // A new animation name restarts every timer of this kind; the negative delay ends the window WINDOW ms after
    // the request was sent (a bound on the age of what it brought, on this browser's monotonic clock).
    delayTimers(Math.max(0, performance.now() - sentAt));
    root.dataset[name] = root.dataset[name] === "1" ? "0" : "1";
  }

  function expireNow() {  // after a freeze or a back-forward restore: nothing is current until an update arrives
    state.currentUntil = 0;
    delayTimers(10 * WINDOW);
    root.dataset.fresh = root.dataset.fresh === "1" ? "0" : "1";
    if (player) player.expire();
  }

  const navigation = performance.getEntriesByType ? performance.getEntriesByType("navigation")[0] : null;
  const requested = navigation && navigation.requestStart > 0 ? navigation.requestStart : 0;
  restart("fresh", requested);
  state.currentUntil = requested + WINDOW;  // the served document's own window (D71), for the feature switches (D99)

  // ------------------------------------------------------------------ keyed placement of server fragments

  function key(node) {
    return node.nodeType === 1 ? node.getAttribute("data-key") || node.id || null : null;
  }

  // A control's decorations (session 114: its edge and pulse ring, added here) are never the server's: an update
  // neither removes them nor makes one of them into a server node.
  function deco(node) {
    return node.nodeType === 1 && node.hasAttribute("data-deco");
  }

  function same(a, b) {
    return !deco(a) && a.nodeType === b.nodeType && a.nodeName === b.nodeName && key(a) === key(b);
  }

  function morph(target, source) {
    const keyed = new Map();
    for (let node = target.firstChild; node; node = node.nextSibling) {
      const k = key(node);
      if (k) keyed.set(k, node);
    }
    let cursor = target.firstChild;
    for (const node of [...source.childNodes]) {
      const k = key(node);
      let match = k ? keyed.get(k) : cursor && same(cursor, node) ? cursor : null;
      if (match && !same(match, node)) match = null;
      if (match) {
        if (match === cursor) cursor = cursor.nextSibling;
        else target.insertBefore(match, cursor);
        if (k) keyed.delete(k);
        patch(match, node);
      } else {
        target.insertBefore(document.importNode(node, true), cursor);
      }
    }
    while (cursor) {
      const next = cursor.nextSibling;
      if (!deco(cursor)) target.removeChild(cursor);
      cursor = next;
    }
  }

  function patch(current, wanted) {
    if (current.nodeType === 3 || current.nodeType === 8) {
      if (current.nodeValue !== wanted.nodeValue) current.nodeValue = wanted.nodeValue;
      return;
    }
    if (current.nodeType !== 1) return;
    const own = current.tagName === "DETAILS" ? "open" : null;  // the reader decides what stays expanded
    for (const {name} of [...current.attributes]) {
      if (name !== own && !wanted.hasAttribute(name)) current.removeAttribute(name);
    }
    for (const {name, value} of [...wanted.attributes]) {
      if (name !== own && current.getAttribute(name) !== value) current.setAttribute(name, value);
    }
    morph(current, wanted);
  }

  function place(name, html) {
    if (state.last[name] === html) return;
    const target = document.querySelector(`[data-region="${name}"]`);
    if (!target) return;
    const template = document.createElement("template");
    template.innerHTML = html;  // rendered and escaped by the server, from this origin only
    morph(target, template.content);
    state.last[name] = html;
  }

  // ------------------------------------------------------------------ validation

  function valid(doc) {
    if (!doc || typeof doc !== "object" || !doc.page || typeof doc.page !== "object") return false;
    const page = doc.page;
    if (typeof page.instance !== "string" || !INSTANCE.test(page.instance)) return false;
    if (!Number.isSafeInteger(page.sequence) || page.sequence < 0) return false;
    if (!page.regions || typeof page.regions !== "object") return false;
    for (const [name, html] of Object.entries(page.regions)) {
      if (!/^[a-z-]{1,40}$/.test(name) || typeof html !== "string") return false;
    }
    if (KIND === "status") {
      if (typeof page.frame_empty !== "string") return false;
      if (page.token !== undefined && (typeof page.token !== "string" || !TOKEN.test(page.token))) return false;
      const preview = doc.preview;
      if (preview !== undefined && (preview === null || typeof preview !== "object")) return false;
    }
    return true;
  }

  function newer(page) {
    return page.instance !== state.instance || page.sequence > state.sequence;
  }

  // ------------------------------------------------------------------ updating

  const sync = document.getElementById("sync");
  function say(text, mode) {
    if (!sync) return;
    if (sync.textContent !== text) sync.textContent = text;
    if (mode) sync.dataset.state = mode;
    else delete sync.dataset.state;
  }
  let lastApplied = null;  // when the last valid update arrived (this browser's clock), for the reconnect line
  const afterUpdate = [];  // beta.2 fix15: what a part of the page does once an update's regions are in place

  function schedule(ms) {
    clearTimeout(state.timer);
    state.timer = setTimeout(update, ms);
  }

  function why(error) {
    if (error && error.name === "AbortError") return "no answer in time";
    if (error instanceof TypeError) return "connection failed";
    return error && error.message ? error.message : "update failed";
  }

  async function update() {
    clearTimeout(state.timer);
    if (state.inflight) return;
    if (document.visibilityState === "hidden") {
      say("Updates are paused while this tab is hidden.");
      return;
    }
    const sent = performance.now();
    const controller = new AbortController();
    state.inflight = controller;
    const timeout = setTimeout(() => controller.abort(), WINDOW);
    try {
      const response = await fetch(source, {
        cache: "no-store", credentials: "same-origin", redirect: "error", signal: controller.signal,
        headers: {Accept: "application/json"},
      });
      const type = response.headers.get("Content-Type") || "";
      if (response.status !== 200 || !type.startsWith("application/json")) throw new Error(`HTTP ${response.status}`);
      const text = await response.text();
      if (text.length > MAX_TEXT) throw new Error("answer too large");
      let doc;
      try {
        doc = JSON.parse(text);
      } catch (error) {
        throw new Error("answer not readable");
      }
      if (!valid(doc)) throw new Error("answer not valid");
      if (document.visibilityState === "hidden") return;  // arrived after the tab was hidden: asked again on return
      if (newer(doc.page)) {
        if (performance.now() - sent >= WINDOW) throw new Error("answer arrived too late");
        apply(doc, sent);
      }  // an older or repeated document is ignored: it restarts nothing
      state.failures = 0;
      say("");
      schedule(EVERY);
    } catch (error) {
      state.failures += 1;
      const wait = Math.min(EVERY * 2 ** state.failures, MAX_WAIT);
      // One steady line while reconnecting (no countdown, so assistive technology is not interrupted every retry).
      const since = lastApplied ? ` since ${lastApplied.toISOString().slice(11, 19)} UTC` : "";
      say(`Reconnecting: no current update${since} (${why(error)}). Retrying automatically; what is shown is the last `
        + "report, marked NOT CURRENT.", "reconnecting");
      schedule(wait);
    } finally {
      clearTimeout(timeout);
      if (state.inflight === controller) state.inflight = null;
    }
  }

  // ------------------------------------------------------------------ beta.2 F3: the question box stays put

  // While a question is being written (the box has focus, or holds a draft while it is in view), an update never moves
  // the question box in the window: what grows above it is followed by the page's own scroll, by exactly as much and in
  // the same task, before anything is drawn (Chromium's scroll anchoring does some of this, but not at the top of the
  // page, and WebKit has none); what would shrink above it keeps its height while the question is being written. Nothing
  // else is scrolled: not the conversation's own list, not what the reader scrolled. The page's script measures only
  // around its own placement of the server's regions, so a reader's own scrolling in between is never undone.
  const held = new Map();  // a region above the box -> its own min-height before it was held at its height

  function release() {
    for (const [region, before] of held) region.style.minHeight = before;
    held.clear();
  }

  function holdQuestionBox() {
    const box = document.getElementById("chat-q");
    if (!box) return () => {};
    const first = box.getBoundingClientRect();
    const writing = document.activeElement === box
      || (box.value !== "" && first.bottom > 0 && first.top < window.innerHeight);
    if (!writing) {
      release();
      return () => {};
    }
    const above = [];
    for (const region of document.querySelectorAll("[data-region]")) {
      if (region.contains(box)) continue;
      const rect = region.getBoundingClientRect();
      if (rect.top < first.top) above.push([region, rect.height]);
    }
    return () => {
      for (const [region, height] of above) {
        if (region.getBoundingClientRect().height < height - 0.5) {
          if (!held.has(region)) held.set(region, region.style.minHeight);
          region.style.minHeight = `${height}px`;
        }
      }
      const moved = box.getBoundingClientRect().top - first.top;
      if (Math.abs(moved) >= 0.5) {
        window.scrollBy({top: moved, left: 0, behavior: "instant"});
        // At fractional zoom, WebKit can round the first scroll by more than a CSS pixel.
        // Correct that rounding once in this update, leaving larger layout changes alone.
        const drift = box.getBoundingClientRect().top - first.top;
        if (Math.abs(drift) > 1 && Math.abs(drift) < 2) {
          window.scrollBy({top: Math.sign(drift) * 2, left: 0, behavior: "instant"});
        }
      }
    };
  }

  // ------------------------------------------------------------------ beta.2 fix15: the guard's notice was shown

  // Only for a run under the memory guard's supervised-trial swap rule (the page then carries the notice's number).
  // The guard lets a page of swap pass only while somebody is shown to have this page open: each time an update has
  // put the notice on a page whose tab is VISIBLE, the script says so, once for each number and state. A hidden tab
  // says nothing (its updates are paused anyway), and so does a page that could not be updated. Nothing is retried:
  // the next update says it again. The answer is not read: the page changes nothing by it.
  function acknowledgeGuardNotice() {
    if (KIND !== "status" || document.visibilityState !== "visible" || !state.token) return;
    const shown = document.querySelector(".guard-notice[data-notice-seq]");
    if (!shown) return;
    const seq = Number(shown.dataset.noticeSeq);
    const said = shown.dataset.noticeState;
    if (!Number.isInteger(seq) || seq < 1 || (said !== "watching" && said !== "warned")) return;
    const mark = `${seq}:${said}`;
    if (state.guardSeen === mark) return;
    state.guardSeen = mark;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), WINDOW);
    fetch("/guard/notice/seen", {
      method: "POST", cache: "no-store", credentials: "same-origin", redirect: "error", signal: controller.signal,
      headers: {"Content-Type": "application/json", "X-Sentinel-Token": state.token},
      body: JSON.stringify({seq, state: said}),
    }).catch(() => {}).finally(() => clearTimeout(timeout));
  }

  function apply(doc, sent) {
    if (doc.page.instance !== state.instance) state.last = Object.create(null);
    const steady = holdQuestionBox();  // beta.2 F3
    // Placed elements get their bounded delay from the restart below, in this same task (before any rendering).
    for (const [name, html] of Object.entries(doc.page.regions)) place(name, html);
    steady();
    if (KIND === "status") {
      if (doc.page.token) state.token = doc.page.token;
      if (player) player.status(doc);
    }
    lastApplied = new Date();
    state.currentUntil = sent + WINDOW;  // D99: what this document says is current until then, at most
    acknowledgeGuardNotice();  // beta.2 fix15
    for (const after of afterUpdate) after();  // beta.2 fix15: the zone editor's name block stays in the window
    if (state.chosenInPlace) stripLinks();  // a region asked for before an in-place choice keeps no old appearance
    filterIncidents();
    markSelected();
    state.instance = doc.page.instance;
    state.sequence = doc.page.sequence;
    root.dataset.instance = doc.page.instance;
    root.dataset.sequence = String(doc.page.sequence);
    refreshAsk();
    refreshControls();
    if (zoneLayer) zoneLayer.layout();  // the zone list may have been placed anew
    if (zoneEditor) zoneEditor.refresh();
    restart("fresh", sent);
  }

  // ------------------------------------------------------------------ small helpers

  function clock(iso) {
    const when = new Date(iso);
    return Number.isNaN(when.getTime()) ? "an unknown time" : `${when.toISOString().slice(11, 23)} UTC`;
  }

  function svgIcon(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "ic");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", `#i-${name}`);
    svg.append(use);
    return svg;
  }

  function el(tag, attributes, children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes || {})) node.setAttribute(name, value);
    for (const child of children || []) node.append(child);
    return node;
  }

  function badge(kind, text, glyph, big) {
    return el("span", {class: `badge k-${kind}${big ? " big" : ""}`}, [svgIcon(glyph), text]);
  }

  // ------------------------------------------------------------------ the controls' edge and pulse (session 114)

  // A control gets, the first time it is hovered, focused or pending, one SVG rectangle on its own outline (its edge:
  // hover and focus send the highlight once around it, the stylesheet's trace; it circles while the control's request
  // is pending) and an empty ring for the press pulse. Both are decorations (aria-hidden, data-deco: updates keep
  // them). The rectangle's corners are the control's own, measured each time, so a density or rail change never
  // leaves them behind; a pill's corners are half its height, as the browser draws them.
  const CONTROLS = ".button, .ghost, .peek, .plain, .seg, .swatch, .icon-btn, a.inc, .back, .nav a, .switch, .field, "
    + ".pick";
  const SVG = "http://www.w3.org/2000/svg";

  function dress(control) {
    let edge = control.querySelector(":scope > .edge");
    if (!edge) {
      edge = document.createElementNS(SVG, "svg");
      for (const [name, value] of [["class", "edge"], ["aria-hidden", "true"], ["focusable", "false"],
                                   ["data-deco", ""]]) {
        edge.setAttribute(name, value);
      }
      const outline = document.createElementNS(SVG, "rect");
      for (const [name, value] of [["x", "0"], ["y", "0"], ["width", "100%"], ["height", "100%"], ["pathLength", "100"]]) {
        outline.setAttribute(name, value);
      }
      edge.append(outline);
      control.append(edge, el("span", {class: "ring", "aria-hidden": "true", "data-deco": ""}));
    }
    const box = edge.getBoundingClientRect();
    const corner = parseFloat(getComputedStyle(control).borderTopLeftRadius) || 0;
    const radius = String(Math.round(Math.max(0, Math.min(corner, box.width / 2, box.height / 2)) * 10) / 10);
    const outline = edge.firstElementChild;
    if (outline.getAttribute("rx") !== radius) {
      outline.setAttribute("rx", radius);
      outline.setAttribute("ry", radius);
    }
  }

  function controlOf(target) {
    return target instanceof Element ? target.closest(CONTROLS) : null;
  }

  function busy(control, on) {  // pending: only while the control's own request is in flight
    if (on) {
      dress(control);
      control.setAttribute("aria-busy", "true");
    } else {
      control.removeAttribute("aria-busy");
    }
  }

  function pulse(control) {
    if (control.disabled || control.getAttribute("aria-disabled") === "true"
        || control.getAttribute("aria-busy") === "true" || control.matches(".field, .pick")) return;
    dress(control);
    control.classList.remove("pulse");
    void control.offsetWidth;  // restarts the pulse
    control.classList.add("pulse");
  }

  document.addEventListener("pointerover", (event) => {
    const control = controlOf(event.target);
    if (control && !(event.relatedTarget instanceof Node && control.contains(event.relatedTarget))) dress(control);
  });
  document.addEventListener("focusin", (event) => {
    const control = controlOf(event.target);
    if (control) dress(control);
  });
  document.addEventListener("pointerdown", (event) => {
    const control = controlOf(event.target);
    if (control) pulse(control);
  });
  document.addEventListener("keydown", (event) => {  // Enter presses a link or a button; Space, a button
    if (event.repeat || (event.key !== "Enter" && event.key !== " ")) return;
    const control = controlOf(event.target);
    if (control && (event.key === "Enter" || control.tagName === "BUTTON")) pulse(control);
  });
  document.addEventListener("animationend", (event) => {
    if (event.animationName === "pulse" && event.target.parentElement) event.target.parentElement.classList.remove("pulse");
  });

  function median(values) {
    if (!values.length) return null;
    const sorted = [...values].sort((a, b) => a - b);
    const middle = sorted.length >> 1;
    return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
  }

  // ------------------------------------------------------------------ the live player (D75)

  function makePlayer() {
    const slot = document.getElementById("frame");
    const panel = document.getElementById("live");
    const label = document.getElementById("player-state");
    const facts = document.getElementById("player-facts");
    if (!slot || !panel || !label || slot.dataset.live !== "on") return null;
    const LIVE = "/live/frame";
    const FRAME = /^[0-9]{1,9}-[0-9]{1,12}$/;
    const SIZE = /^([0-9]{1,4})x([0-9]{1,4})$/;
    const STAMP = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{8,15}Z$/;
    const STALE_AFTER = Math.min(Math.max(Number(slot.dataset.staleAfterMs) || 2000, 250), 30000);
    const ASK_TIMEOUT = 5000;  // the device waits at most 1.5 s for a newer picture; the rest is transfer
    const p = {
      token: TOKEN.test(slot.dataset.token || "") ? slot.dataset.token : "",
      after: null, shown: null, state: null, reason: "", failures: 0, running: false, wake: null,
      pending: null, decoding: false, canvas: null, context: null, seen: [], inSight: true, statsTimer: 0,
      held: false, lost: null,
      draftAsks: null,  // beta.2 fix14: {n, count}: pictures asked out of sight for the draft's state number n
    };

    // ------------------------------------------------ its timer (the picture and the LIVE label share it)

    function restartPicture(sentAt, windowMs) {
      const elapsed = Math.max(0, performance.now() - sentAt);
      panel.style.setProperty("--pic-window", `${Math.max(0, Math.round(windowMs))}ms`);
      panel.style.setProperty("--pic-delay", `${-Math.round(elapsed)}ms`);
      panel.dataset.pic = panel.dataset.pic === "1" ? "0" : "1";
    }

    function expire() {  // nothing shown is live until a new picture arrives
      panel.style.setProperty("--pic-delay", `${-10 * STALE_AFTER}ms`);
      panel.dataset.pic = panel.dataset.pic === "1" ? "0" : "1";
    }

    // ------------------------------------------------ what it says

    const LABELS = {
      connecting: ["off", "clock", "CONNECTING", "asking the device for live pictures"],
      paused: ["off", "clock", "PAUSED", "not asked for while the picture is out of sight or this tab is hidden"],
      stale: ["warn", "clock", "STALE: not current", ""], offline: ["crit", "crit", "OFFLINE", ""],
      starting: ["off", "clock", "STARTING", ""], closed: ["off", "off", "STOPPED", "the runtime is stopping"],
      disconnected: ["crit", "off", "DISCONNECTED", ""], busy: ["warn", "warn", "BUSY", ""],
      reload: ["off", "off", "RELOAD TO RESUME", "the runtime restarted after this page was loaded; reload the page"],
      error: ["crit", "crit", "NO PICTURE", ""], off: ["off", "off", "OFF", ""],
      turned_off: ["off", "off", "OFF", "the live view is turned off in Features"],  // D99
      // beta.2 S3: the zone editor holds the picture shown while a zone is drawn on it (not live, and not an old
      // frame that could not be replaced: held on purpose, in this page only, until Return to live view)
      held: ["off", "clock", "HELD", ""],
    };

    // Beta.2 fix16 (found by the suite on f92c8be: in WebKit the question box was 50.3 px lower, once). The picture
    // changes its own label, and is removed, by itself: between the page's updates (it left the window, so it is
    // no longer asked for and says PAUSED, with why; a request failed) and after them (the live view was turned off:
    // the picture is taken away). At a phone's width, where the panels stand one under another, the PAUSED label is
    // 50 px higher than LIVE and the picture's removal takes 354 px, and the question box under them moved by as
    // much: a moment after it had taken the focus (which takes the picture out of the window), or whenever the
    // picture's change came. The page's hold of the question box (F3, above) covers the placing of the server's
    // regions only; a browser with scroll anchoring follows such a change by itself, and WebKit (Safari) has none.
    // While a question is being written and its box is in the window, a change the picture makes by itself is now
    // followed by the page's own scroll, by exactly as much as it moved the box and in the same task, before
    // anything is drawn; where it did not move the box (panels side by side; a browser that has followed already),
    // nothing is scrolled. Left alone: a page that is on its way (a smooth scroll to the field that took the
    // focus, a finger's scroll), since a jump from here would end that scroll where it then is; and a reader who
    // is not writing, whose page moves as before (reported, not changed here).
    const onTheWay = {events: 0, at: [-1e9, -1e9]};  // the page's scroll events since its last scroll ended
    window.addEventListener("scroll", () => {
      onTheWay.events += 1;
      onTheWay.at = [onTheWay.at[1], performance.now()];
    }, {passive: true});
    window.addEventListener("scrollend", () => {
      onTheWay.events = 0;
    }, {passive: true});

    function scrolling() {  // one scroll event is a jump that is over; a second one before the end is a scroll on its way
      if ("onscrollend" in window) return onTheWay.events >= 2;
      const now = performance.now();  // a browser that does not say when a scroll has ended: two events close together
      return now - onTheWay.at[1] < 150 && onTheWay.at[1] - onTheWay.at[0] < 150;
    }

    function keepQuestionBox(change) {
      const box = document.getElementById("chat-q");
      const first = box ? box.getBoundingClientRect() : null;
      const written = first !== null && first.bottom > 0 && first.top < window.innerHeight
        && (document.activeElement === box || box.value !== "");
      change();
      if (!written || scrolling()) return;
      const moved = box.getBoundingClientRect().top - first.top;
      if (Math.abs(moved) >= 0.5) window.scrollBy({top: moved, left: 0, behavior: "instant"});
    }

    function clearPicture() {  // D99: turned off: the picture is removed, not kept dimmed; the server's empty frame
      p.shown = null;
      p.after = null;
      p.pending = null;
      keepQuestionBox(() => {  // beta.2 fix16
        if (slot.querySelector("figure.frame")) slot.replaceChildren();
        delete state.last["frame-empty"];
        if (p.empty) place("frame-empty", p.empty);
        if (zoneLayer) zoneLayer.shown(null);
      });
    }

    function setState(name, reason) {
      const text = reason || "";
      if (p.held && name !== "held") {
        // a picture is held on purpose: an answer that was on its way when it was held changes nothing of it (asked
        // again on the return to the live view), except that the live view was turned off, which removes the
        // picture for everyone: the hold ends, and whoever holds it is told
        if (name !== "turned_off") return;
        p.held = false;
        const lost = p.lost;
        p.lost = null;
        if (lost) lost();
      }
      if (p.state === name && p.reason === text) return;
      p.state = name;
      p.reason = text;
      keepQuestionBox(() => {  // beta.2 fix16: the label's height differs from one state to the next
        panel.dataset.player = name;
        if (name === "live") {  // a claim that the picture is current: only while its own timer runs (D75)
          label.replaceChildren(el("span", {class: "fs inl"}, [
            el("span", {class: "pcur"}, [badge("ok", "LIVE", "video", true)]),
            el("span", {class: "pold"}, [badge("stale", "NOT CURRENT: no newer picture in time", "clock", true)]),
          ]));
        } else {
          const [kind, glyph, title, standing] = LABELS[name] || LABELS.error;
          label.replaceChildren(badge(kind, title, glyph, true), el("span", {class: "muted"}, [text || standing]));
        }
        if (name !== "live") keep(name);
      });
    }

    function keep(name) {  // the last picture stays, dimmed, with why it is old and when it was received
      const figure = slot.querySelector("figure.frame");
      const shown = p.shown || (figure && figure.dataset.frame ? {id: figure.dataset.frame, ingest: figure.dataset.ingest}
                                                                : null);
      if (!figure || !shown || name === "connecting") return;
      if (name === "held") {  // held on purpose: shown at full strength, with its own label, never as an old frame
        figure.dataset.state = "held";
        if (zoneLayer) zoneLayer.layout();
        return;
      }
      figure.dataset.state = name === "disconnected" || name === "error" || name === "busy" ? "failed" : "retained";
      const cause = {
        stale: "the camera has no current frame", offline: "the camera has no current frame",
        disconnected: "the page cannot reach the device", busy: "the device is busy with other viewers",
        error: "the newest picture could not be shown", paused: "pictures are not asked for while out of sight",
        reload: "the runtime restarted", closed: "the runtime is stopping", starting: "the runtime is starting",
      }[name] || "no newer picture has arrived";
      const [epoch, seq] = (shown.id || "").split("-");
      const text = `OLD FRAME: ${cause}; this one was received at ${clock(shown.ingest)} (stream epoch ${epoch || "?"}, `
        + `frame ${seq || "?"}).`;
      const span = figure.querySelector(".kept span");
      if (span && span.textContent !== text) span.textContent = text;
      if (zoneLayer) zoneLayer.layout();  // beta.2 S3: its words say that the frame shown is an old one
    }

    // ------------------------------------------------ the picture

    function figure(width, height) {
      let shown = slot.querySelector("figure.frame");
      if (!shown || !shown.querySelector("canvas.pic")) {
        const canvas = el("canvas", {class: "pic", width: String(width), height: String(height), role: "img",
                                      "aria-label": "Live camera picture"});
        const built = el("figure", {class: "frame player"}, [
          canvas,
          el("figcaption", {class: "pic-old"}, [svgIcon("clock"), el("span")]),
          el("figcaption", {class: "kept"}, [svgIcon("clock"), el("span")]),
        ]);
        slot.replaceChildren(built);
        delete state.last["frame-empty"];
        shown = built;
        p.canvas = canvas;
        p.context = canvas.getContext("2d", {alpha: false});
      }
      return shown;
    }

    async function decode(blob) {
      if (typeof createImageBitmap === "function") return createImageBitmap(blob);
      const url = URL.createObjectURL(blob);
      try {
        const image = new Image();
        image.src = url;
        await image.decode();
        return image;
      } finally {
        URL.revokeObjectURL(url);
      }
    }

    function newerThanShown(meta) {
      return !p.shown || meta.epoch > p.shown.epoch || (meta.epoch === p.shown.epoch && meta.seq > p.shown.seq);
    }

    function draw(image, meta) {
      if (!drawable()) return;  // hidden or out of sight: a late picture restarts nothing (asked again on return)
      const shown = figure(meta.width, meta.height);
      if (p.canvas.width !== meta.width || p.canvas.height !== meta.height) {
        p.canvas.width = meta.width;
        p.canvas.height = meta.height;
      }
      p.context.drawImage(image, 0, 0, meta.width, meta.height);
      meta.drawn = performance.now();
      p.canvas.dataset.drawn = "1";
      // Beta.2 fix14: one picture asked for the editor's draft while the picture is out of sight and the player is
      // paused. It is drawn, with its marks, and stays what the picture already was: one kept picture, not a live
      // view (its caption names this picture and its time; the label stays PAUSED). Nothing above the editor's fields
      // changes its height while the tester is at them, and the live view begins again when the picture is in sight.
      const single = !p.inSight && p.state === "paused";
      if (!single) shown.dataset.state = "live";
      shown.dataset.frame = meta.id;
      shown.dataset.frameShown = meta.id;
      shown.dataset.ingest = meta.ingest;
      p.shown = meta;
      if (zoneLayer) zoneLayer.shown(meta);  // beta.2 S3: this picture's own marks, or none
      const old = shown.querySelector(".pic-old span");
      const text = `NOT CURRENT: no newer picture has arrived in time; this one was received at ${clock(meta.ingest)}.`;
      if (old && old.textContent !== text) old.textContent = text;
      if (single) {
        keep("paused");
      } else {
        restartPicture(meta.sent, STALE_AFTER - meta.age);
        setState("live");
      }
      p.seen.push(meta);
      if (p.seen.length > 120) p.seen.splice(0, p.seen.length - 120);
      requestAnimationFrame((at) => { meta.presented = at; });
    }

    async function decodeNewest() {
      if (p.decoding) return;
      p.decoding = true;
      try {
        while (p.pending) {
          const {meta, blob} = p.pending;
          p.pending = null;  // a newer one that arrives meanwhile replaces nothing older than it
          if (!newerThanShown(meta)) continue;
          let image = null;
          try {
            image = await decode(blob);
          } catch (error) {
            image = null;
          }
          meta.decoded = performance.now();
          if (!image) {
            setState("error", "a picture could not be decoded");
            continue;
          }
          if (newerThanShown(meta)) draw(image, meta);
          if (typeof image.close === "function") image.close();
        }
      } finally {
        p.decoding = false;
      }
    }

    function readMeta(headers, sent) {
      const id = headers.get("X-Frame") || "";
      const age = Number(headers.get("X-Frame-Age-Ms"));
      const size = SIZE.exec(headers.get("X-Frame-Size") || "");
      const ingest = headers.get("X-Frame-Ingest") || "";
      if (!FRAME.test(id) || !Number.isSafeInteger(age) || age < 0 || age > 3600000 || !size || !STAMP.test(ingest)) {
        return null;
      }
      const width = Number(size[1]);
      const height = Number(size[2]);
      if (width < 1 || height < 1 || width > 4096 || height > 4096) return null;
      const [epoch, seq] = id.split("-").map(Number);
      const marks = zoneLayer ? zoneLayer.read(headers.get("X-Zone-Marks")) : null;  // beta.2 S3
      // beta.2 doorway batch: the camera's own picture size in source pixels (null from a device that does not say)
      const native = SIZE.exec(headers.get("X-Frame-Source-Size") || "");
      const source = native && Number(native[1]) >= 1 && Number(native[2]) >= 1 && Number(native[1]) <= 16384
        && Number(native[2]) <= 16384 ? [Number(native[1]), Number(native[2])] : null;
      return {id, epoch, seq, age, width, height, ingest, sent, marks, source, received: 0, decoded: 0, drawn: 0,
              presented: 0};
    }

    // ------------------------------------------------ asking

    // Beta.2 fix14 (the review of 19 December 2026, finding 8): the zone editor gives the keyboard to the new zone's
    // name field, the page goes to that field, the picture leaves the view, and pictures are not asked for while it
    // is out of sight; the device's verdict for a draft comes with a picture, so the draft said "Checking the draft…"
    // until the tester scrolled back. While the editor's draft has no verdict, pictures are asked for although the
    // picture is out of sight: until the verdict has come, and at most DRAFT_ASKS pictures for one state of the
    // draft (a device that does not answer for it is not asked for ever). With the verdict shown, or the draft
    // closed, the picture out of sight is not asked for, as before.
    const DRAFT_ASKS = 3;

    function draftWaits() {  // the number of the editor's draft while it has no verdict (null: none, or it has one)
      return zoneLayer && !p.held ? zoneLayer.draftWaiting() : null;
    }

    function forDraft() {
      const n = draftWaits();
      if (n === null) return false;
      if (!p.draftAsks || p.draftAsks.n !== n) p.draftAsks = {n, count: 0};
      return p.draftAsks.count < DRAFT_ASKS;
    }

    function wanted() {  // (never while a picture is held: no picture is asked for, and a late one is not drawn)
      return document.visibilityState !== "hidden" && !p.held && (p.inSight || forDraft());
    }

    function drawable() {  // a picture that was asked for a draft is drawn although the last of its asks is spent
      return document.visibilityState !== "hidden" && !p.held && (p.inSight || draftWaits() !== null);
    }

    function sleep(ms) {
      return new Promise((resolve) => {
        const timer = setTimeout(() => { p.wake = null; resolve(); }, ms);
        p.wake = () => { clearTimeout(timer); p.wake = null; resolve(); };
      });
    }

    async function readJson(response) {
      const text = await response.text();
      if (text.length > 20000) return null;
      try {
        const doc = JSON.parse(text);
        return doc && typeof doc === "object" && !Array.isArray(doc) ? doc : null;
      } catch (error) {
        return null;
      }
    }

    async function askOnce() {  // the time to wait before asking again (0: at once)
      const sent = performance.now();
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), ASK_TIMEOUT);
      const token = state.token && state.token !== p.token && p.failures ? state.token : p.token;
      if (!p.inSight && p.draftAsks) p.draftAsks.count += 1;  // (beta.2 fix14) asked for the draft, out of sight
      try {
        const asked = Boolean(zoneLayer && zoneLayer.wanted());  // beta.2 S3: this picture's marks, only while shown
        const query = [p.after ? `after=${p.after}` : "", asked ? "zones=1" : ""].filter(Boolean).join("&");
        const draft = asked ? zoneLayer.draftHeader() : null;  // the editor's draft: this picture's marks are made for it
        const response = await fetch(query ? `${LIVE}?${query}` : LIVE, {
          cache: "no-store", credentials: "same-origin", redirect: "error", signal: controller.signal,
          headers: draft ? {"X-Sentinel-Token": token, "X-Zone-Draft": draft} : {"X-Sentinel-Token": token},
        });
        const type = response.headers.get("Content-Type") || "";
        if (response.status === 200 && type === "image/jpeg") {
          const meta = readMeta(response.headers, sent);
          const blob = await response.blob();
          if (!meta || blob.size < 4 || blob.size > 1048576) throw new Error("the picture was not valid");
          meta.asked = asked;
          meta.received = performance.now();
          p.token = token;
          p.after = meta.id;
          p.failures = 0;
          p.pending = {meta, blob};  // the newest wins: an older one not yet decoded is dropped
          decodeNewest();
          return 0;
        }
        const doc = type.startsWith("application/json") ? await readJson(response) : null;
        const reason = doc && typeof doc.reason === "string" ? doc.reason.slice(0, 200) : "";
        if (response.status === 403) {
          if (state.token && state.token !== token) {  // the runtime restarted: its newer page brought a new token
            p.token = state.token;
            p.after = null;
            return 0;
          }
          p.failures += 1;
          setState("reload");
          return Math.min(2000 * p.failures, MAX_WAIT);
        }
        if (response.status === 503) {
          p.failures += 1;
          setState("busy", reason || "too many live picture requests at once");
          return 1000;
        }
        if (response.status === 200 && doc && typeof doc.state === "string") {
          p.token = token;
          p.failures = 0;
          if (doc.state === "live") return 0;  // live, but nothing newer within the device's wait: ask again
          if (doc.state === "paused") {  // D99: turned off in Features; asked again slowly, to notice it back on
            setState("turned_off", reason);
            clearPicture();
            return 2000;
          }
          setState(LABELS[doc.state] ? doc.state : "error", reason);
          return 500;
        }
        if (response.status === 404 && doc && doc.state === "off") {
          setState("off", reason);
          return MAX_WAIT;
        }
        throw new Error(`HTTP ${response.status}`);
      } catch (error) {
        p.failures += 1;
        const wait = Math.min(500 * 2 ** (p.failures - 1), 5000);
        setState("disconnected", `${why(error)}; trying again in ${Math.max(1, Math.round(wait / 1000))} s`);
        return wait;
      } finally {
        clearTimeout(timeout);
      }
    }

    async function run() {
      if (p.running) return;
      p.running = true;
      try {
        if (!p.shown && !slot.querySelector("figure.frame")) setState("connecting");
        while (wanted()) {
          const wait = await askOnce();
          // (beta.2 fix14) out of sight, the picture just received is drawn before the next one is thought of: it
          // may carry the verdict the editor's draft was waiting for, and then no further picture is asked for
          while (!p.inSight && (p.decoding || p.pending)) await new Promise((resolve) => setTimeout(resolve, 10));
          if (wait > 0 && wanted()) await sleep(wait);
        }
        if (!p.held) setState("paused");
      } finally {
        p.running = false;
        if (zoneLayer) zoneLayer.sight();  // (beta.2 fix14) the editor's line says whether its draft is still asked for
      }
    }

    function resume() {
      if (p.wake) p.wake();
      if (wanted()) run();
    }

    // ------------------------------------------------ measuring (delivered rate apart from age)

    function stats() {
      const now = performance.now();
      const recent = p.seen.filter((m) => now - m.drawn <= 5000);
      if (!recent.length || p.state !== "live") {
        facts.hidden = !p.shown;
        slot.dataset.fps = "0";
        return;
      }
      const span = Math.max(1, Math.min(5000, now - recent[0].drawn));
      const fps = recent.length > 1 ? ((recent.length - 1) * 1000) / (recent[recent.length - 1].drawn - recent[0].drawn || 1) : 0;
      const sentAge = median(recent.map((m) => m.age));
      const bound = recent.map((m) => m.age + ((m.presented || m.drawn) - m.sent));
      const transfer = median(recent.map((m) => m.received - m.sent));
      const decoding = median(recent.map((m) => m.decoded - m.received));
      Object.assign(slot.dataset, {fps: fps.toFixed(1), ageSentMs: String(Math.round(sentAge)),
                                   ageBoundMs: String(Math.round(median(bound))),
                                   ageBoundMaxMs: String(Math.round(Math.max(...bound))), span: String(Math.round(span))});
      const shown = p.shown;
      const rows = [
        ["Delivered", `${fps.toFixed(1)} pictures/s (last ${Math.round(span / 1000)} s)`],
        ["Age when sent", `${Math.round(sentAge)} ms median, on the device's clock (ingest to sending)`],
        ["Age when shown", `at most ${Math.round(median(bound))} ms median, ${Math.round(Math.max(...bound))} ms `
          + "largest (age when sent plus the time since this browser asked)"],
        ["Asking to arrival", `${Math.round(transfer)} ms median (includes waiting for the next frame)`],
        ["Decoding", `${Math.round(decoding)} ms median`],
        ["Shown frame", `stream epoch ${shown.epoch}, frame ${shown.seq}; received by the device at ${clock(shown.ingest)}; `
          + "the camera's capture time is not known"],
      ];
      const nodes = rows.map(([term, value]) => el("div", {}, [el("dt", {}, [term]), el("dd", {}, [value])]));
      facts.replaceChildren(...nodes);
      facts.hidden = false;
    }

    // ------------------------------------------------ start

    const first = slot.querySelector("figure.frame");
    if (first && first.dataset.frame && FRAME.test(first.dataset.frame)) {  // the page's own first picture
      const [epoch, seq] = first.dataset.frame.split("-").map(Number);
      const age = Number(first.dataset.ageMs);
      p.after = first.dataset.frame;
      p.shown = {id: first.dataset.frame, epoch, seq, ingest: first.dataset.ingest || "", age: Number.isFinite(age) ? age : 0,
                 sent: requested, drawn: performance.now()};
      restartPicture(requested, STALE_AFTER - p.shown.age);
      setState("live");
    } else {
      expire();
    }
    panel.classList.add("playing");
    if (typeof IntersectionObserver === "function") {
      new IntersectionObserver((entries) => {
        for (const entry of entries) p.inSight = entry.isIntersecting;
        if (p.inSight) resume();
        else if (p.wake) p.wake();
        if (zoneLayer) zoneLayer.sight();  // (beta.2 fix14) the editor says where the picture is
      }).observe(slot);
    }
    p.statsTimer = setInterval(stats, 1000);
    return {
      run, resume, expire,
      // Beta.2 fix14: whether the picture is in the window, and whether pictures are still asked for the editor's
      // draft while it is not (false once DRAFT_ASKS pictures brought no verdict, or while this tab is hidden)
      inSight: () => p.inSight,
      askingForDraft: () => p.running && wanted(),
      // Beta.2 S3: hold the picture now shown (a drawn picture of the player's: null when there is none). No picture
      // is asked for while it is held; release() asks again.
      hold(lost) {  // lost(): called if the picture is removed while held (the live view turned off)
        if (!p.shown || !p.canvas || !p.canvas.isConnected) return null;
        p.held = true;
        p.lost = lost || null;
        p.pending = null;
        if (p.wake) p.wake();
        setState("held", `frame ${p.shown.id}, received at ${clock(p.shown.ingest)}: held in this page while you draw; `
                         + "nothing is saved, and no newer picture is shown until you return to the live view");
        return p.shown;
      },
      release() {
        if (!p.held) return;
        p.held = false;
        p.lost = null;
        setState("connecting");
        resume();
      },
      status(doc) {  // a status update may say the live view is off or starting; it never restarts the picture's timer
        const preview = doc.preview;
        p.empty = doc.page.frame_empty;
        if (preview && preview.enabled === false) setState("off", preview.reason);
        if (preview && preview.state === "paused") {  // D99
          setState("turned_off", preview.reason);
          clearPicture();
        }
        if (!p.shown && !slot.querySelector("figure.frame")) place("frame-empty", doc.page.frame_empty);
      },
    };
  }

  // ------------------------------------------------------------------ the zones over the live picture (beta.2 S3)

  // The picture's own box inside its element, in viewport coordinates. The element can be wider or taller than the
  // picture it shows (a 4:3 picture in a wide panel, capped in height: object-fit shows it centred, with bars); the
  // zones' fractions are of the picture, never of the element.
  function pictureBox(pic) {
    const rect = pic.getBoundingClientRect();
    const width = pic.tagName === "CANVAS" ? pic.width : pic.naturalWidth || Number(pic.getAttribute("width"));
    const height = pic.tagName === "CANVAS" ? pic.height : pic.naturalHeight || Number(pic.getAttribute("height"));
    if (!(width > 0) || !(height > 0) || !(rect.width > 0) || !(rect.height > 0)) return null;
    if (getComputedStyle(pic).objectFit !== "contain") {
      return {left: rect.left, top: rect.top, width: rect.width, height: rect.height};
    }
    const scale = Math.min(rect.width / width, rect.height / height);
    const shown = {width: width * scale, height: height * scale};
    return {left: rect.left + (rect.width - shown.width) / 2, top: rect.top + (rect.height - shown.height) / 2, ...shown};
  }

  function fraction(value) {
    return typeof value === "number" && value >= 0 && value <= 1;
  }

  function point(value) {
    return Array.isArray(value) && value.length === 2 && fraction(value[0]) && fraction(value[1]);
  }

  function makeZoneLayer() {
    const toggle = document.getElementById("zones-toggle");
    const slot = document.getElementById("frame");
    const readout = document.getElementById("zone-readout");
    if (!toggle || !slot || !readout) return null;
    const NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$/;
    const z = {on: false, meta: null, layer: null, watched: [], observer: null, text: "", draft: null,
               held: null, asking: false, again: false, size: null};

    function svg(tag, attributes) {
      const node = document.createElementNS(SVG, tag);
      for (const [name, value] of Object.entries(attributes || {})) node.setAttribute(name, String(value));
      return node;
    }

    // The picture's marks as the server sent them, or null: only a document of the expected shape is drawn.
    function read(text) {
      if (typeof text !== "string" || !text || text.length > 9000) return null;
      let doc = null;
      try {
        doc = JSON.parse(text);
      } catch (error) {
        return null;
      }
      if (!doc || typeof doc !== "object" || !Array.isArray(doc.people) || doc.people.length > 32
          || typeof doc.frame !== "string" || !/^[0-9]{1,9}-[0-9]{1,12}$/.test(doc.frame)) return null;
      const people = [];
      for (const person of doc.people) {
        if (!person || typeof person !== "object" || !Array.isArray(person.box) || person.box.length !== 4
            || !person.box.every(fraction) || !point(person.foot) || !Array.isArray(person.zones)
            || person.zones.length > 16 || !Number.isSafeInteger(person.track_id)) return null;
        const zones = [];
        for (const tested of person.zones) {
          if (!tested || typeof tested.zone_id !== "string" || !NAME.test(tested.zone_id) || !point(tested.point)
              || typeof tested.inside !== "boolean") return null;
          zones.push({zone: tested.zone_id, point: tested.point, inside: tested.inside, active: tested.active !== false});
        }
        people.push({track: person.track_id, box: person.box, foot: person.foot, zones,
                     confirmed: person.confirmed === true, predicted: person.predicted === true,
                     detected: person.detected !== false, counted: person.counted === true});
      }
      const draft = doc.draft && typeof doc.draft === "object" && Number.isSafeInteger(doc.draft.n)
        ? {n: doc.draft.n, problem: typeof doc.draft.problem === "string" ? doc.draft.problem.slice(0, 400) : ""} : null;
      // beta.2 doorway batch: the frame's own size in source pixels (the picture shown may be a scaled copy)
      const size = Array.isArray(doc.size) && doc.size.length === 2 && doc.size.every((n) => Number.isSafeInteger(n)
        && n >= 1 && n <= 16384) ? [doc.size[0], doc.size[1]] : null;
      return {frame: doc.frame, own: doc.own === true, lag: Number.isSafeInteger(doc.lag_ms) ? doc.lag_ms : 0,
              more: Number.isSafeInteger(doc.more) && doc.more > 0 ? doc.more : 0, people, draft,
              none: doc.none === true, size};
    }

    // The configured zones, from the server's list: each as it is saved.
    function saved() {
      const zones = [];
      for (const item of document.querySelectorAll('[data-region="zones"] li.zone[data-polygon]')) {
        let polygon = null;
        try {
          polygon = JSON.parse(item.dataset.polygon);
        } catch (error) {
          polygon = null;
        }
        if (!NAME.test(item.dataset.zone || "") || !Array.isArray(polygon) || polygon.length < 3 || polygon.length > 32
            || !polygon.every(point)) continue;
        zones.push({zone: item.dataset.zone, enabled: item.dataset.enabled === "1", polygon,
                    line: lineOf(item.dataset.line)});
      }
      return zones;
    }

    // A zone's threshold line as the device gives it (beta.2 doorway batch): its two ends, and where the words
    // "inside" and "outside" are written beside it. Which side is which is the device's: this script places the words.
    function lineOf(value) {
      let line = value;
      if (typeof value === "string") {
        try {
          line = JSON.parse(value);
        } catch (error) {
          return null;
        }
      }
      if (!line || typeof line !== "object" || !point(line.a) || !point(line.b)) return null;
      return {a: line.a, b: line.b, inside: line.inside === "right" ? "right" : "left",
              insideAt: point(line.inside_at) ? line.inside_at : null,
              outsideAt: point(line.outside_at) ? line.outside_at : null};
    }

    function number(value) {
      return value.toFixed(3);
    }

    // What the rule did with each person, in words, and where that comes from: two lines, both always present, so
    // that the line count (and everything under it) does not change from picture to picture.
    // The editor's draft: whether these marks were made for the draft as it is now, and what the validator said.
    function drafted(marks) {
      if (!z.draft) return {on: false, names: null, problem: "", current: true};
      const current = Boolean(marks && marks.draft && marks.draft.n === z.draft.n());
      return {on: true, current, problem: current ? marks.draft.problem : "",
              names: new Map(z.draft.zones().map((zone) => [zone.zone, zone.name]))};
    }

    function describe(meta, old) {
      let marks = meta ? meta.marks : null;
      const draft = drafted(marks);
      if (marks && marks.none) marks = null;
      let said = draft.on ? "The draft is drawn, not the zones that are active now." : "The zones are drawn as this run loaded them.";
      if (draft.on && draft.problem) said = `The draft cannot be used as it is: ${draft.problem}.`;
      else if (draft.on && !draft.current) {
        said = z.held && z.held.failed ? "The device did not answer for the draft on this held frame, so no verdict is "
          + "shown. Change the draft to ask again, or return to the live view." : "Checking the draft…";
      }
      else if (marks && !marks.people.length) said = "No person box on this frame.";
      else if (marks && marks.people.length) {
        const lines = marks.people.slice(0, 3).map((person) => {
          const at = `#${person.track} foot (${number(person.foot[0])}, ${number(person.foot[1])})`;
          if (!person.counted) {
            return `${at}: not counted, ${person.predicted ? "a tracker prediction"
              : !person.detected ? "not detected on this frame (the box of its last detection)"
                : "the track is not confirmed"}`;
          }
          if (!person.zones.length) return `${at}: no zone is enabled`;
          const name = (tested) => (draft.on ? draft.names.get(tested.zone) || tested.zone : tested.zone);
          const would = draft.on ? "would be " : "";
          return `${at}: ` + person.zones.map((tested) => (!tested.inside ? `${would}OUT of ${name(tested)}`
            : tested.active ? `${would}IN ${name(tested)}`
              : `in ${name(tested)} outside its schedule (not counted)`)).join(", ");
        });
        const rest = marks.people.length - lines.length + marks.more;
        const preview = !draft.on ? "" : z.draft.dirty()
          ? "PREVIEW of the draft (not saved, not active; this run's own zones still decide alerts): "
          : "PREVIEW of the zones saved for the next launch (not active; this run's own zones still decide alerts): ";
        said = preview
          + lines.join("; ") + (rest > 0 ? `; and ${rest} more` : "") + ".";
      }
      let source = "";
      if (z.held) {
        const whose = !z.held.known ? "no tracking result came with this picture, so there is no person to test"
          : z.held.own ? "the picture and these marks are that frame's"
            : "the marks are the tracking result of an earlier frame, about "
              + `${Math.max(50, Math.round(z.held.lag / 50) * 50)} ms before this picture`;
        source = `HELD FRAME ${z.held.id}, received at ${clock(z.held.ingest)}: ${whose}. Return to live view to see `
          + "pictures again.";
      } else if (old) source = "OLD FRAME: these are the marks of the old picture shown, not of now.";
      else if (!meta || !meta.asked) source = "Person boxes and the points tested come with the next picture.";
      else if (!marks) source = "No tracking result came with this picture.";
      else if (marks.own) source = "Tracking result of this picture's own frame.";
      else source = `Tracking result of an earlier frame, about ${Math.max(50, Math.round(marks.lag / 50) * 50)} ms `
        + "before this picture.";
      return [said, source];
    }

    // Every stroked mark is drawn twice: a dark casing under it (class zone-case, the same geometry), so that it shows
    // on a bright part of the picture as on a dark one.
    function cased(tag, attributes) {
      const {class: name, ...geometry} = attributes;
      const casing = svg(tag, {...geometry, class: "zone-case"});
      for (const data of Object.keys(geometry)) if (data.startsWith("data-")) casing.removeAttribute(data);
      return [casing, svg(tag, attributes)];
    }

    function paint(layer, width, height) {
      const nodes = [];
      const labels = [];
      // the editor's draft, while it is open (told apart by its dashes and by "(draft)"), or this run's zones
      const shown = z.draft ? z.draft.zones() : saved();
      for (const zone of shown) {
        if (zone.polygon.length < 3) continue;  // a box being drawn has no area yet
        const corners = zone.polygon.map(([x, y]) => `${x * width},${y * height}`).join(" ");
        const kind = z.draft ? `zone-shape zone-draft${zone.selected ? " selected" : ""}` : "zone-shape";
        nodes.push(...cased("polygon", {class: kind, "data-zone": z.draft ? zone.name : zone.zone,
                                        "data-enabled": zone.enabled ? "1" : "0", points: corners}));
        const [x, y] = zone.polygon.reduce((best, next) => (next[1] < best[1] || (next[1] === best[1] && next[0] < best[0])
          ? next : best));
        const label = svg("text", {class: "zone-label", x: x * width + 5, y: Math.max(13, y * height + 15)});
        const name = z.draft ? `${zone.name} (draft)` : zone.zone;
        label.textContent = zone.enabled ? name : `${name} (disabled)`;
        labels.push(label);
        if (zone.line) {  // its threshold line, with the device's words on its two sides
          const [a, b] = [zone.line.a, zone.line.b];
          nodes.push(...cased("line", {class: z.draft ? "zone-line zone-draft" : "zone-line",
                                       "data-zone": z.draft ? zone.name : zone.zone, "data-inside": zone.line.inside,
                                       x1: a[0] * width, y1: a[1] * height, x2: b[0] * width, y2: b[1] * height}));
          for (const [at, word] of [[zone.line.insideAt, "inside"], [zone.line.outsideAt, "outside"]]) {
            if (!at) continue;
            const side = svg("text", {class: `zone-side zone-side-${word}`, "data-zone": z.draft ? zone.name : zone.zone,
                                      "data-x": at[0], "data-y": at[1], x: at[0] * width, y: at[1] * height,
                                      "text-anchor": "middle", "dominant-baseline": "middle"});
            side.textContent = word;
            labels.push(side);
          }
        }
      }
      // the editor's recent measured foot points (beta.2 doorway batch): dots placed by the device's own numbers; which
      // of them lie in the selected draft zone is the device's verdict too (this script tests no geometry)
      for (const dot of z.draft && z.draft.samples ? z.draft.samples() : []) {
        nodes.push(svg("circle", {class: "zone-sample", "data-in": dot.inside === null ? "" : dot.inside ? "1" : "0",
                                  "data-clipped": dot.clipped ? "1" : "0", cx: dot.x * width, cy: dot.y * height, r: 3}));
      }
      const marks = layer.dataset.marks && z.meta ? z.meta.marks : null;
      const draft = drafted(marks);
      for (const person of marks ? marks.people : []) {
        if (draft.on) {  // verdicts only of the draft as it is now, under the names the tester gave
          person.shown = draft.current && !draft.problem
            ? person.zones.map((tested) => ({...tested, zone: draft.names.get(tested.zone) || tested.zone})) : [];
        } else {
          person.shown = person.zones;
        }
        const [x1, y1, x2, y2] = person.box;
        nodes.push(...cased("rect", {class: "zone-person", "data-track": person.track,
                                     "data-counted": person.counted ? "1" : "0", x: x1 * width, y: y1 * height,
                                     width: Math.max(0, x2 - x1) * width, height: Math.max(0, y2 - y1) * height}));
        // one mark for each point tested (zones that test the same point share it); with no enabled zone, the foot.
        // A zone outside its schedule tests nothing now: its polygon may hold the point, and it is not counted (idle)
        const tested = new Map();
        for (const zone of person.shown) {
          const name = `${zone.point[0]},${zone.point[1]}`;
          const entry = tested.get(name) || {point: zone.point, inside: [], outside: [], idle: []};
          (!zone.inside ? entry.outside : zone.active ? entry.inside : entry.idle).push(zone.zone);
          tested.set(name, entry);
        }
        if (!tested.size) tested.set("foot", {point: person.foot, inside: [], outside: [], idle: []});
        for (const entry of tested.values()) {
          const [x, y] = [entry.point[0] * width, entry.point[1] * height];
          const state = !person.counted ? "uncounted" : entry.inside.length ? "in" : entry.outside.length ? "out"
            : entry.idle.length ? "uncounted" : "none";
          const mark = svg("g", {class: "zone-foot", "data-track": person.track, "data-state": state,
                                 "data-x": entry.point[0], "data-y": entry.point[1], "data-in": entry.inside.join(" "),
                                 "data-out": entry.outside.join(" "), "data-idle": entry.idle.join(" ")});
          const cross = `M${x - 11} ${y}H${x + 11}M${x} ${y - 11}V${y + 11}`;
          mark.append(svg("circle", {class: "zone-case", cx: x, cy: y, r: 7}), svg("path", {class: "zone-case", d: cross}),
                      svg("circle", {class: "zone-ring", cx: x, cy: y, r: 7}), svg("path", {class: "zone-cross", d: cross}));
          nodes.push(mark);
        }
      }
      layer.replaceChildren(...nodes, ...labels);  // the names last: above every mark
      // a name stays inside the picture, and names that would start at the same place stand under one another
      const taken = new Map();
      for (const label of labels) {
        if (label.classList.contains("zone-side")) continue;  // a line's words stay where the device put them
        const over = Number(label.getAttribute("x")) + label.getComputedTextLength() - (width - 3);
        if (over > 0) label.setAttribute("x", Math.max(3, Number(label.getAttribute("x")) - over));
        const place = `${Math.round(Number(label.getAttribute("x")))},${Math.round(Number(label.getAttribute("y")))}`;
        const before = taken.get(place) || 0;
        if (before) label.setAttribute("y", Number(label.getAttribute("y")) + 14 * before);
        taken.set(place, before + 1);
      }
    }

    function watch(nodes) {
      if (typeof ResizeObserver !== "function") return;
      if (!z.observer) z.observer = new ResizeObserver(() => layout());
      if (nodes.length === z.watched.length && nodes.every((node, index) => node === z.watched[index])) return;
      z.observer.disconnect();
      for (const node of nodes) z.observer.observe(node);
      z.watched = nodes;
    }

    function say(said, source) {
      const text = `${said}\n${source || ""}`;
      if (z.text !== text) {
        z.text = text;
        tellDraft();
      }
      write();
    }

    // The two lines under the picture, written from what was last said. Beta.2 fix14: while the editor is open and
    // the picture is out of sight they are left as they are and written when it is in sight again: a line that
    // wraps differently changes the height of everything under the picture, and the tester is then at the editor's
    // fields below it, which would move under their hands in a browser that does not hold the page still. The
    // editor's own line, beside the fields, says what these lines would.
    function write() {
      if (z.written === z.text) return;
      if (z.draft) {  // (asked of the page as it is now: the observer's report comes a few pictures after a scroll)
        const at = readout.getBoundingClientRect();
        if (at.bottom <= 0 || at.top >= window.innerHeight) return;
      }
      z.written = z.text;
      const [said, source] = (z.text || "\n").split("\n");
      if (readout.children.length !== 2) {
        readout.replaceChildren(el("span", {class: "zone-said"}), el("span", {class: "zone-source"}));
      }
      readout.children[0].textContent = said;
      readout.children[1].textContent = source || "";
    }

    // Beta.2 fix14: the same two lines for the editor, which shows them beside its fields: the tester who is at the
    // name field reads the device's verdict there, and is told when the picture it belongs to is out of sight.
    function tellDraft() {
      if (!z.draft || !z.draft.said) return;
      const [said, source] = (z.text || "\n").split("\n");
      z.draft.said(said, source || "");
    }

    // Lays the layer over the picture's own box and draws the marks in that box's pixels: called when the layer is
    // switched on, for every picture, and whenever the picture, its frame or the window changes size.
    function layout() {
      const pic = slot.querySelector("figure.frame .pic");
      const frame = pic ? pic.closest("figure") : null;
      const box = (z.on || z.draft) && pic ? pictureBox(pic) : null;
      if (!box) {
        if (z.layer) z.layer.remove();
        watch([]);
        if (z.draft) z.draft.placed(null, null);
        if (z.on || z.draft) say("The zones are drawn on the live picture once there is one.", "");
        return;
      }
      if (!z.layer) z.layer = svg("svg", {class: "zone-marks", "aria-hidden": "true", focusable: "false"});
      // directly after the picture, before its captions: an old picture's caption stays readable above the marks
      if (z.layer.parentNode !== frame || z.layer.previousElementSibling !== pic) pic.after(z.layer);
      const outer = frame.getBoundingClientRect();
      Object.assign(z.layer.style, {
        left: `${box.left - outer.left - frame.clientLeft + frame.scrollLeft}px`,
        top: `${box.top - outer.top - frame.clientTop + frame.scrollTop}px`,
        width: `${box.width}px`, height: `${box.height}px`,
      });
      z.layer.setAttribute("viewBox", `0 0 ${box.width} ${box.height}`);
      // A picture's marks are shown only for what they were made for: this run's zones, or the editor's draft. When
      // the editor has just been opened or closed, the picture on screen has the other kind: none are shown for it.
      const meta = pic.tagName === "CANVAS" ? z.meta : null;
      const fits = Boolean(meta && meta.marks && Boolean(meta.marks.draft) === Boolean(z.draft));
      const marks = fits && !meta.marks.none ? meta.marks : null;
      z.layer.dataset.marks = marks ? marks.frame : "";  // the frame whose tracking result is drawn ("": none)
      z.layer.dataset.draft = z.draft ? String(z.draft.n()) : "";
      paint(z.layer, box.width, box.height);
      if (z.draft) z.draft.placed(box, frame);  // the editor's corner handles, on the same box
      watch([pic, frame]);
      const old = frame.dataset.state === "retained" || frame.dataset.state === "failed";
      say(...describe(fits ? meta : null, old));
    }

    // A held frame (the editor's): the picture stays, and so do its people. The device keeps a frame's people only
    // for a few seconds, so the boxes it gave with the frame are sent back with each new draft, and the device makes
    // the marks for them (POST /zones/preview): the verdicts shown are still its own, never this script's.
    async function askHeld() {
      if (!z.held || !z.draft) return;
      if (z.asking) {
        z.again = true;
        return;
      }
      z.asking = true;
      try {
        do {
          z.again = false;
          const held = z.held;
          const text = held && z.draft ? z.draft.header() : null;  // (the editor may have been closed meanwhile)
          if (!held || !text) break;
          const draft = JSON.parse(text);
          let answer = null;
          try {
            const response = await fetch("/zones/preview", {
              method: "POST", cache: "no-store", credentials: "same-origin", redirect: "error",
              headers: {"Content-Type": "application/json", "X-Sentinel-Token": state.token || slot.dataset.token || ""},
              body: JSON.stringify({n: draft.n, zones: draft.zones, people: held.people, at: held.ingest}),
            });
            const body = response.status === 200 ? await response.text() : "";
            answer = body && body.length < 20000 ? JSON.parse(body) : null;
          } catch (error) {
            answer = null;
          }
          // released meanwhile: nothing of this answer is shown; a picture held again since has asked (again),
          // and is served by the next turn of the loop
          if (z.held !== held) continue;
          // the answer is that of the frame the people were of (the held picture's own, or the earlier one its marks
          // came from), under that frame's name
          const marks = answer && read(JSON.stringify({frame: held.frame, own: held.own, lag_ms: held.lag,
                                                        more: held.more, none: !held.known,
                                                        people: answer.people, draft: answer.draft}));
          held.failed = !marks;
          if (marks && z.meta) z.meta.marks = marks;
          layout();
        } while (z.again);
      } finally {
        z.asking = false;
      }
    }

    function set(on) {
      z.on = on;
      toggle.setAttribute("aria-pressed", on || z.draft ? "true" : "false");
      readout.hidden = !(on || z.draft);
      if (!on && !z.draft) z.text = z.written = "";
      layout();
    }

    toggle.addEventListener("click", () => set(!z.on));
    window.addEventListener("resize", () => layout());
    return {
      read, layout, wanted: () => z.on || Boolean(z.draft),
      draftHeader: () => (z.draft ? z.draft.header() : null),
      // Beta.2 fix14: the number of the draft's present state while the picture shown carries no verdict for it
      // (null: no draft, a held frame, whose marks are asked for apart, or the verdict is shown); whether the
      // picture is in the window; and a call for when either changed
      draftWaiting: () => (!z.draft || z.held || drafted(z.meta ? z.meta.marks : null).current ? null : z.draft.n()),
      pictureInSight: () => !player || player.inSight(),
      askingForDraft: () => Boolean(player && player.askingForDraft()),
      sight() {
        write();
        tellDraft();
      },
      // The editor holds the picture shown, with its people as the device gave them (false: there is none to hold),
      // and returns to the live view. While held, every change of the draft asks the device for that frame's marks.
      hold(lost) {  // lost(): the held picture was removed (the live view was turned off)
        const meta = player ? player.hold(() => {
          z.held = null;
          layout();
          if (lost) lost();
        }) : null;
        if (!meta) return false;
        const marks = meta.marks && !meta.marks.none ? meta.marks : null;
        z.held = {id: meta.id, ingest: meta.ingest, known: Boolean(marks), frame: marks ? marks.frame : meta.id,
                  own: Boolean(marks && marks.own), lag: marks ? marks.lag : 0, more: marks ? marks.more : 0,
                  failed: false,
                  people: (marks ? marks.people : []).map((person) => ({
                    track_id: person.track, box: person.box, confirmed: person.confirmed, predicted: person.predicted,
                    detected: person.detected}))};
        z.meta = meta;
        layout();
        askHeld();
        return true;
      },
      release() {
        if (!z.held) return;
        z.held = null;
        if (player) player.release();
        layout();
      },
      held: () => Boolean(z.held),
      changed() {  // the draft changed: a held frame's marks are asked for again
        askHeld();
        // (beta.2 fix14) and a live picture is asked for it, also while the picture is out of sight
        if (player && !z.held) player.resume();
        tellDraft();
      },
      // The editor's draft (null: none): while one is set the layer is shown, with the draft in place of the run's
      // zones, and Zones cannot be switched off; afterwards the layer is as it was.
      setDraft(draft) {
        z.draft = draft;
        toggle.disabled = Boolean(draft);
        // (beta.2 fix14) the lines under the picture begin anew with a draft and without one: what they said of a
        // draft that was closed or discarded is not left standing while they wait for the picture to be in sight
        z.written = null;
        for (const span of readout.children) span.textContent = "";
        set(z.on);
      },
      shown(meta) {  // the picture now shown (null: none): its marks are its own, an earlier picture's are dropped
        z.meta = meta;
        if (meta && meta.source) z.size = meta.source;
        else if (meta && meta.marks && meta.marks.size) z.size = meta.marks.size;
        if (z.on || z.draft) layout();
      },
      // The camera's own picture size in source pixels, once a picture's marks or the samples have said it (null
      // before): the editor's one-pixel steps and its magnified corner are in these pixels, at whatever size the
      // picture is shown.
      sourceSize: () => z.size,
      setSize(size) {
        if (!z.size && Array.isArray(size) && size.length === 2 && size.every((n) => Number.isSafeInteger(n) && n >= 1
            && n <= 16384)) z.size = [size[0], size[1]];
      },
      picture: () => slot.querySelector("figure.frame .pic"),
    };
  }

  // ------------------------------------------------------------------ the zone editor (beta.2 S3)

  // The zones for the next launch, edited on the live picture: draw a box, move its corners (pointer or arrow keys,
  // or type them), name it, enable or disable it, save. The draft is this page's only (taken once from the server's
  // list when the editor is opened; an update never replaces it), and nothing is saved until Save, which needs the
  // operator's key as a feature switch does. While the editor is open the zone layer shows the draft, and every
  // verdict shown for it is the device's, made for this very draft by the zone rule's own functions (the draft goes
  // with each picture's request, numbered; marks are shown only if they carry the draft's present number). This
  // script derives no geometry: it places corners at (x * width, y * height) of the picture's own box and reads a
  // pointer's place the same way. This run's zones never change: a save takes effect at the next launch.
  function makeZoneEditor() {
    const opener = document.getElementById("zones-edit");
    const panel = document.getElementById("zone-editor");
    if (!opener || !panel || !zoneLayer) return null;
    const $ = (id) => document.getElementById(id);
    const NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$/;
    const MOST = 16;
    const STEP = 0.005;
    const LOUPE = {cells: 22, scale: 8};  // the magnified corner: 22 x 22 source pixels at 8x, a 176 px canvas
    const e = {open: false, base: "", zones: [], selected: -1, n: 0, drawing: false, handles: null, box: null,
               drag: null, sending: false, corners: -1, picked: null, last: null, named: null,
               corner: 0, target: "corner", cal: null, calTimer: 0, calAsking: false, calAgain: false};
    const source = () => $("zone-draft-source");
    const fraction4 = (value) => Math.round(Math.min(1, Math.max(0, value)) * 10000) / 10000;
    const same = (a, b) => a.length === b.length && a.every((corner, i) => corner[0] === b[i][0] && corner[1] === b[i][1]);
    const copy = (polygon) => polygon.map((corner) => [corner[0], corner[1]]);
    // a zone's threshold line in the draft: its two ends and which side is inside (null: none)
    const lineOfDraft = (line) => (line && typeof line === "object" && point(line.a) && point(line.b)
      ? {a: [line.a[0], line.a[1]], b: [line.b[0], line.b[1]], inside: line.inside === "right" ? "right" : "left"} : null);
    const sameLine = (a, b) => (a === null || b === null ? a === b
      : a.inside === b.inside && a.a[0] === b.a[0] && a.a[1] === b.a[1] && a.b[0] === b.b[0] && a.b[1] === b.b[1]);
    const changed = (zone) => !zone.from || zone.name !== zone.was.name || zone.enabled !== zone.was.enabled
      || !same(zone.polygon, zone.was.polygon) || !sameLine(zone.line || null, zone.was.line || null);
    const dirty = () => e.zones.some(changed);
    const current = () => (e.selected >= 0 ? e.zones[e.selected] : null);

    function tell(text) {
      const note = $("zone-editor-note");
      if (note.textContent !== text) note.textContent = text;
    }

    // ------------------------------------------------ fine adjustment, in the camera's own pixels (beta.2 doorway batch)

    // One coordinate moved by `by` source pixels on the camera's own pixel grid, written as the four-decimal fraction
    // that names the pixel it lands on. A coordinate that names a pixel moves by exactly `by` pixels; one that lies
    // between two pixels first goes to the next whole pixel in the direction asked for. From then on every step is a
    // whole pixel, and a step back undoes a step exactly: repeated steps never drift.
    function onGrid(value, by, extent) {
      const exact = value * extent;
      const near = Math.round(exact);
      // (a four-decimal fraction names a pixel when it lies within half of its own last digit of it)
      const pixel = Math.abs(exact - near) <= extent * 0.00005 + 1e-9 ? near : (by > 0 ? Math.floor(exact) : Math.ceil(exact));
      return fraction4(Math.min(extent, Math.max(0, pixel + by)) / extent);
    }

    function stepsOf(event) {
      return (event && event.shiftKey) || $("zone-coarse").checked ? 10 : 1;
    }

    function nudgeCorner(index, dx, dy, steps) {
      const zone = current();
      if (!zone || !zone.polygon[index]) return;
      const size = zoneLayer.sourceSize();
      const [x, y] = zone.polygon[index];
      // (before the picture's size is known, a step is the earlier fraction of the picture)
      if (!size) moveCorner(index, x + dx * steps * STEP, y + dy * steps * STEP);
      else moveCorner(index, dx ? onGrid(x, dx * steps, size[0]) : x, dy ? onGrid(y, dy * steps, size[1]) : y);
    }

    // The whole zone by whole pixels: its first corner goes to the pixel grid, and every corner moves by exactly
    // that much, so the shape is kept and a step back undoes a step.
    function nudgeZone(dx, dy, steps) {
      const zone = current();
      if (!zone || !zone.polygon.length) return;
      const size = zoneLayer.sourceSize();
      const [x, y] = zone.polygon[0];
      const moved = size
        ? shifted(zone.polygon, dx ? onGrid(x, dx * steps, size[0]) - x : 0, dy ? onGrid(y, dy * steps, size[1]) - y : 0)
        : shifted(zone.polygon, dx * steps * STEP, dy * steps * STEP);
      if (same(moved, zone.polygon)) return;  // at the edge: nothing moves, nothing changes
      zone.polygon = moved;
      bump();
    }

    // ------------------------------------------------ the zone's threshold line (beta.2 doorway batch)

    // The draft's line as the picture shows it: its ends are the draft's own; the words on its sides are placed
    // where the device says (its answer for the draft as it is now), and are left out until it has said.
    function shownLine(zone, index) {
      if (!zone.line) return null;
      const said = e.cal && e.cal.n === e.n && e.cal.lineSides ? e.cal.lineSides[index] : null;
      const fits = said && said.a[0] === zone.line.a[0] && said.a[1] === zone.line.a[1] && said.b[0] === zone.line.b[0]
        && said.b[1] === zone.line.b[1] && said.inside === zone.line.inside;
      return {a: zone.line.a, b: zone.line.b, inside: zone.line.inside, insideAt: fits ? said.insideAt : null,
              outsideAt: fits ? said.outsideAt : null};
    }

    function renderLine() {
      const zone = current();
      const line = zone ? zone.line : null;
      $("zone-line-edit").hidden = !zone;
      $("zone-line-add").hidden = Boolean(line);
      $("zone-line-swap").hidden = !line;
      $("zone-line-remove").hidden = !line;
      const text = !zone ? "" : !line ? "This zone has no threshold line."
        : `Line from A (${line.a[0]}, ${line.a[1]}) to B (${line.b[0]}, ${line.b[1]}); inside is to the ${line.inside} `
          + "of that direction on the picture. The picture shows the words inside and outside as the device places them.";
      const said = $("zone-line-what");
      if (said.textContent !== text) said.textContent = text;
    }

    function moveEnd(end, x, y) {
      const zone = current();
      if (!zone || !zone.line) return;
      const [ox, oy] = zone.line[end];
      const moved = [x === ox ? ox : fraction4(x), y === oy ? oy : fraction4(y)];
      if (moved[0] === ox && moved[1] === oy) return;
      zone.line[end] = moved;
      bump();
    }

    function nudgeEnd(end, dx, dy, steps) {
      const zone = current();
      if (!zone || !zone.line) return;
      const size = zoneLayer.sourceSize();
      const [x, y] = zone.line[end];
      if (!size) moveEnd(end, x + dx * steps * STEP, y + dy * steps * STEP);
      else moveEnd(end, dx ? onGrid(x, dx * steps, size[0]) : x, dy ? onGrid(y, dy * steps, size[1]) : y);
    }

    // One end of the line, to take hold of: dragged by a pointer or a finger, moved by the arrow keys in pixels of
    // the camera's own picture.
    function lineHandle(end) {
      const button = el("button", {type: "button", class: "zone-handle zone-line-handle", "data-end": end});
      button.append(el("span", {"aria-hidden": "true"}, [end.toUpperCase()]));
      const finish = (event, keep) => {
        if (!e.drag || e.drag.end !== end || e.drag.pointer !== event.pointerId) return;
        if (!keep && current() && current().line) current().line[end] = e.drag.start;
        e.drag = null;
        bump();
      };
      button.addEventListener("pointerdown", (event) => {
        if ((event.button !== 0 && event.pointerType === "mouse") || e.drag || !current() || !current().line) return;
        event.preventDefault();
        button.focus();
        capture(button, event);
        e.drag = {end, start: [...current().line[end]], pointer: event.pointerId};
      });
      button.addEventListener("pointermove", (event) => {
        if (!e.drag || e.drag.end !== end || e.drag.pointer !== event.pointerId) return;
        if (released(event)) finish(event, true);
        else moveEnd(end, ...at(event));
      });
      button.addEventListener("pointerup", (event) => finish(event, true));
      button.addEventListener("pointercancel", (event) => finish(event, false));
      button.addEventListener("lostpointercapture", (event) => finish(event, true));
      button.addEventListener("keydown", (event) => {
        const by = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
        if (!by) return;
        event.preventDefault();
        nudgeEnd(end, by[0], by[1], stepsOf(event));
      });
      return button;
    }

    function renderPrecise() {
      const zone = current();
      const has = Boolean(zone && zone.polygon.length && !e.drawing);
      if (has && e.corner >= zone.polygon.length) e.corner = 0;
      const size = zoneLayer.sourceSize();
      const steps = $("zone-coarse").checked ? 10 : 1;
      const whole = e.target === "zone";
      const what = whole ? "the whole zone" : `corner ${e.corner + 1}`;
      const unit = size ? `${steps} pixel${steps === 1 ? "" : "s"}` : `${Math.round(steps * STEP * 1000) / 1000} of the picture`;
      let text = "No corner is selected.";
      if (has) {
        const [x, y] = zone.polygon[e.corner];
        text = `Corner ${e.corner + 1} of ${zone.polygon.length}: x ${x}, y ${y}`
          + (size ? `, pixel ${Math.round(x * size[0])}, ${Math.round(y * size[1])} of the camera's ${size[0]} x ${size[1]} picture. `
            : ". The camera's picture size is not known yet (it comes with the next picture). ")
          + `Each press moves ${what} by ${unit}.`;
      }
      const said = $("zone-nudge-what");
      if (said.textContent !== text) said.textContent = text;
      for (const button of panel.querySelectorAll("[data-nudge]")) {
        button.disabled = !has;
        const label = `Move ${what} ${button.textContent.trim().toLowerCase()} by ${unit}`;
        if (button.getAttribute("aria-label") !== label) button.setAttribute("aria-label", label);
      }
      for (const id of ["zone-corner-prev", "zone-corner-next"]) $(id).disabled = !has || whole;
      if (e.handles) {
        for (const button of e.handles.querySelectorAll("button.zone-handle[data-corner]")) {
          button.dataset.active = has && Number(button.dataset.corner) === e.corner ? "1" : "0";
        }
      }
      drawLoupe();
    }

    // The magnified corner: the picture's own pixels around the selected corner (from the picture as it is shown,
    // which may be a scaled copy of the camera's), the pixel grid, the picture's edges, the draft's outline, the
    // recent samples and the corner itself. A fixed size, so nothing around it moves.
    function drawLoupe() {
      const canvas = $("zone-loupe");
      const context = canvas && canvas.getContext ? canvas.getContext("2d") : null;
      if (!context) return;
      context.setTransform(1, 0, 0, 1, 0, 0);
      context.fillStyle = "#20242b";
      context.fillRect(0, 0, canvas.width, canvas.height);
      const zone = current();
      const size = zoneLayer.sourceSize();
      if (!e.open || !zone || !zone.polygon[e.corner] || !size || e.drawing) {
        canvas.dataset.state = "empty";
        return;
      }
      const [width, height] = size;
      const [cx, cy] = zone.polygon[e.corner];
      const left = cx * width - LOUPE.cells / 2;
      const top = cy * height - LOUPE.cells / 2;
      const place = (x, y) => [(x * width - left) * LOUPE.scale, (y * height - top) * LOUPE.scale];
      const picture = zoneLayer.picture();
      let pictured = false;
      if (picture && picture.tagName === "CANVAS" && picture.width > 0 && picture.height > 0) {
        const [kx, ky] = [picture.width / width, picture.height / height];
        const [x0, y0] = [Math.max(0, left), Math.max(0, top)];
        const [x1, y1] = [Math.min(width, left + LOUPE.cells), Math.min(height, top + LOUPE.cells)];
        if (x1 > x0 && y1 > y0) {
          context.imageSmoothingEnabled = false;
          try {
            context.drawImage(picture, x0 * kx, y0 * ky, (x1 - x0) * kx, (y1 - y0) * ky, (x0 - left) * LOUPE.scale,
                              (y0 - top) * LOUPE.scale, (x1 - x0) * LOUPE.scale, (y1 - y0) * LOUPE.scale);
            pictured = true;
          } catch (error) {
            pictured = false;  // a picture that cannot be read: the geometry alone is drawn
          }
        }
      }
      context.lineWidth = 1;
      context.strokeStyle = "rgba(255, 255, 255, .2)";
      context.beginPath();
      for (let n = Math.ceil(left); n <= left + LOUPE.cells; n += 1) {
        const at = Math.round((n - left) * LOUPE.scale) + 0.5;
        context.moveTo(at, 0);
        context.lineTo(at, canvas.height);
      }
      for (let n = Math.ceil(top); n <= top + LOUPE.cells; n += 1) {
        const at = Math.round((n - top) * LOUPE.scale) + 0.5;
        context.moveTo(0, at);
        context.lineTo(canvas.width, at);
      }
      context.stroke();
      context.lineWidth = 3;
      context.strokeStyle = "#ff5a4f";  // the picture's own edges: nothing is measured beyond them
      context.beginPath();
      for (const [a, b] of [[[0, 0], [1, 0]], [[1, 0], [1, 1]], [[1, 1], [0, 1]], [[0, 1], [0, 0]]]) {
        context.moveTo(...place(...a));
        context.lineTo(...place(...b));
      }
      context.stroke();
      if (zone.polygon.length >= 2) {
        context.lineWidth = 2;
        context.strokeStyle = "#5ce1ff";
        context.beginPath();
        zone.polygon.forEach(([x, y], index) => (index ? context.lineTo(...place(x, y)) : context.moveTo(...place(x, y))));
        context.closePath();
        context.stroke();
      }
      for (const dot of samples()) {
        const [x, y] = place(dot.x, dot.y);
        if (x < -4 || y < -4 || x > canvas.width + 4 || y > canvas.height + 4) continue;
        context.beginPath();
        context.arc(x, y, 4, 0, 2 * Math.PI);
        context.fillStyle = dot.inside ? "#00dc6e" : "rgba(255, 255, 255, .85)";
        context.fill();
        context.lineWidth = 1.5;
        context.strokeStyle = dot.clipped ? "#ff5a4f" : "#000";
        context.stroke();
      }
      const [mx, my] = place(cx, cy);
      context.lineWidth = 2;
      context.strokeStyle = "#fff";
      context.beginPath();
      context.moveTo(mx - 12, my);
      context.lineTo(mx + 12, my);
      context.moveTo(mx, my - 12);
      context.lineTo(mx, my + 12);
      context.stroke();
      canvas.dataset.state = pictured ? "pictured" : "outline";
      canvas.dataset.corner = String(e.corner);
      canvas.dataset.pixel = `${Math.round(cx * width)},${Math.round(cy * height)}`;
    }

    // ------------------------------------------------ recent measured foot points (beta.2 doorway batch)

    // The device's recent samples against the zones active now and against this draft: its numbers and its
    // verdicts (POST /zones/calibration). Only a document of the expected shape is shown.
    function readCalibration(doc) {
      if (!doc || typeof doc !== "object" || !Array.isArray(doc.samples) || doc.samples.length > 512
          || !doc.draft || !Number.isSafeInteger(doc.draft.n) || !Array.isArray(doc.active) || doc.active.length > MOST
          || !Array.isArray(doc.lines) || doc.lines.length > 24) return null;
      const dots = [];
      for (const sample of doc.samples) {
        if (!Array.isArray(sample) || sample.length !== 4 || !fraction(sample[0]) || !fraction(sample[1])
            || typeof sample[2] !== "boolean" || !Number.isSafeInteger(sample[3])) return null;
        dots.push({x: sample[0], y: sample[1], clipped: sample[2]});
      }
      const zone = (item) => (item && typeof item.zone_id === "string" && NAME.test(item.zone_id)
        && (item.inside === null || Number.isSafeInteger(item.inside)) && Number.isSafeInteger(item.of)
        ? {zone: item.zone_id, inside: item.inside, of: item.of, enabled: item.enabled === true,
           members: typeof item.members === "string" && /^[01]*$/.test(item.members)
             && item.members.length === dots.length ? item.members : null} : null);
      const active = doc.active.map(zone);
      const drafted = Array.isArray(doc.drafted) && doc.drafted.length <= MOST ? doc.drafted.map(zone) : null;
      if (active.includes(null) || (drafted && drafted.includes(null))) return null;
      const frame = doc.frame && Number.isSafeInteger(doc.frame.width) && Number.isSafeInteger(doc.frame.height)
        ? [doc.frame.width, doc.frame.height] : null;
      const side = (line) => {
        if (!line || !point(line.a) || !point(line.b) || !point(line.inside_at) || !point(line.outside_at)) return null;
        return {a: line.a, b: line.b, inside: line.inside === "right" ? "right" : "left", insideAt: line.inside_at,
                outsideAt: line.outside_at};
      };
      const lineSides = Array.isArray(doc.line_sides) && doc.line_sides.length <= MOST ? doc.line_sides.map(side) : null;
      return {n: doc.draft.n, problem: typeof doc.draft.problem === "string" ? doc.draft.problem.slice(0, 400) : "",
              dots, active, drafted, frame, lineSides, state: typeof doc.state === "string" ? doc.state : "",
              lines: doc.lines.filter((line) => typeof line === "string").map((line) => line.slice(0, 700))};
    }

    function samples() {  // the dots, each with the device's verdict for the selected zone of the draft (null: none)
      const cal = e.cal;
      if (!cal) return [];
      const chosen = cal.drafted && cal.n === e.n && e.selected >= 0 ? cal.drafted[e.selected] : null;
      const members = chosen ? chosen.members : null;
      return cal.dots.map((dot, index) => ({...dot, inside: members ? members[index] === "1" : null}));
    }

    function renderSamples() {
      const box = $("zone-samples-lines");
      const cal = e.cal;
      const lines = [];
      if (cal === null) lines.push("The samples come with the device's next answer.");
      else if (cal === false) lines.push("The device did not answer for the samples; the editor asks again.");
      else {
        lines.push(cal.lines[0] || "");
        for (const zone of cal.active.filter((item) => item.enabled).slice(0, 6)) {
          lines.push(zone.inside === null ? `Active now, ${zone.zone}: not compared (its rule tests the centre of the box).`
            : `Active now, ${zone.zone}: ${zone.inside} of ${zone.of} samples inside.`);
        }
        if (cal.problem) lines.push(`This draft cannot be compared as it is: ${cal.problem}.`);
        else if (cal.drafted && cal.n === e.n) {
          cal.drafted.forEach((zone, index) => {
            const name = (e.zones[index] && e.zones[index].name) || `zone ${index + 1}`;
            const now = e.zones[index] && e.zones[index].from
              ? cal.active.find((item) => item.zone === e.zones[index].from) : null;
            lines.push(zone.inside === null ? `This draft, ${name}: not compared (its rule tests the centre of the box).`
              : `This draft, ${name}: ${zone.inside} of ${zone.of} samples inside`
                + (now && now.inside !== null ? ` (active now: ${now.inside}).` : "."));
          });
        } else lines.push("Comparing the draft as it is now…");
        lines.push(...cal.lines.slice(1));
      }
      const text = lines.join("\n");
      if (box.dataset.text === text) return;
      box.dataset.text = text;
      box.dataset.samples = cal ? String(cal.dots.length) : "";
      box.replaceChildren(...lines.filter(Boolean).map((line) => el("p", {}, [line])));
    }

    function askCalibrationSoon(delay) {
      if (!e.open) return;
      clearTimeout(e.calTimer);
      e.calTimer = setTimeout(askCalibration, delay === undefined ? 350 : delay);
    }

    async function askCalibration() {
      if (!e.open) return;
      if (e.calAsking) {
        e.calAgain = true;
        return;
      }
      e.calAsking = true;
      try {
        do {
          e.calAgain = false;
          let doc = null;
          try {
            const body = JSON.stringify({n: e.n, zones: entries(false)});
            if (body.length <= 9000) {
              const response = await fetch("/zones/calibration", {
                method: "POST", cache: "no-store", credentials: "same-origin", redirect: "error",
                headers: {"Content-Type": "application/json",
                          "X-Sentinel-Token": state.token || $("frame").dataset.token || ""}, body});
              const text = response.status === 200 ? await response.text() : "";
              doc = text && text.length < 80000 ? JSON.parse(text) : null;
            }
          } catch (error) {
            doc = null;
          }
          if (!e.open) break;
          e.cal = readCalibration(doc) || false;
          if (e.cal && e.cal.frame) zoneLayer.setSize(e.cal.frame);
          renderSamples();
          renderPrecise();
          zoneLayer.layout();
        } while (e.calAgain);
      } finally {
        e.calAsking = false;
        if (e.open) askCalibrationSoon(2500);  // the samples go on arriving while the editor is open
      }
    }

    // The list as the server gave it (the page's own region, or a save's answer): the draft starts from it.
    function taken(base, zones) {
      if (typeof base !== "string" || !Array.isArray(zones) || zones.length > MOST) return false;
      const list = [];
      for (const zone of zones) {
        if (!zone || !NAME.test(zone.zone_id || "") || !Array.isArray(zone.polygon) || zone.polygon.length < 3
            || zone.polygon.length > 32 || !zone.polygon.every(point)) return false;
        const line = lineOfDraft(zone.line);
        list.push({from: zone.zone_id, name: zone.zone_id, enabled: zone.enabled === true, polygon: copy(zone.polygon),
                   line, was: {name: zone.zone_id, enabled: zone.enabled === true, polygon: copy(zone.polygon),
                               line: line ? {a: [...line.a], b: [...line.b], inside: line.inside} : null}});
      }
      e.base = base;
      e.zones = list;
      // the zone that was being edited stays selected (a save keeps the list's order); otherwise the first
      e.selected = e.selected >= 0 && e.selected < list.length ? e.selected : (list.length ? 0 : -1);
      $("zone-corner-list").dataset.for = "";
      return true;
    }

    function fromPage() {
      const data = source();
      if (!data || data.dataset.editor !== "on") return false;
      // the page's list is still the one from before this editor's own save: what that save's answer gave is newer
      if (e.last && data.dataset.base === e.last.before) return taken(e.last.base, e.last.zones);
      e.last = null;
      try {
        return taken(data.dataset.base, JSON.parse(data.dataset.zones));
      } catch (error) {
        return false;
      }
    }

    // The draft as the device takes it: every zone names the saved zone it comes from, and gives only what was
    // changed (an untouched zone stays exactly as it is saved). For a preview the names are places in the list: a
    // name being typed never travels in a header.
    function entries(named) {
      return e.zones.map((zone, index) => ({
        zone_id: named ? zone.name : `z${index}`, from: zone.from,
        ...(!zone.from || !same(zone.polygon, zone.was.polygon) ? {polygon: zone.polygon} : {}),
        ...(!zone.from || zone.enabled !== zone.was.enabled ? {enabled: zone.enabled} : {}),
        // its threshold line, whole, only when it was changed (null: taken away); a new zone's only when it has one
        ...((zone.from && !sameLine(zone.line || null, zone.was.line || null)) || (!zone.from && zone.line)
          ? {line: zone.line ? {a: zone.line.a, b: zone.line.b, inside: zone.line.inside} : null} : {}),
      }));
    }

    function nameProblem(zone) {
      if (!NAME.test(zone.name)) {
        return "A zone's name is 1 to 32 letters, digits, dots, hyphens or underscores, beginning with a letter or digit.";
      }
      return e.zones.some((other) => other !== zone && other.name === zone.name) ? "Another zone already has this name." : "";
    }

    function freeName(stem) {
      for (let number = 1; number <= 99; number += 1) {
        const name = number === 1 && stem !== "zone" ? stem : `${stem}-${number}`;
        if (!e.zones.some((zone) => zone.name === name)) return name;
      }
      return stem;
    }

    // ------------------------------------------------ what the panel shows

    function render() {
      const zone = current();
      $("zone-count").textContent = `${e.zones.length} of ${MOST} zones`;
      for (const id of ["zone-add-box", "zone-add-whole", "zone-draw"]) $(id).disabled = e.zones.length >= MOST;
      $("zone-draw").setAttribute("aria-pressed", e.drawing ? "true" : "false");
      const holding = zoneLayer.held();
      $("zone-hold").setAttribute("aria-pressed", holding ? "true" : "false");
      const holdLabel = $("zone-hold").querySelector("span");
      const holdText = holding ? "Return to live view" : "Hold this picture";
      if (holdLabel.textContent !== holdText) holdLabel.textContent = holdText;
      $("zone-pick-empty").hidden = e.zones.length > 0;
      const list = $("zone-pick-list");
      const held = document.activeElement && document.activeElement.name === "zone-pick";
      list.replaceChildren(...e.zones.map((item, index) => {
        const radio = el("input", {type: "radio", name: "zone-pick", value: String(index), id: `zone-pick-${index}`});
        radio.checked = index === e.selected;
        const state = [!item.from ? "new, not saved" : changed(item) ? "changed, not saved" : "as saved",
                       item.enabled ? "enabled" : "disabled"].join(", ");
        return el("label", {class: "zone-pick-row", for: `zone-pick-${index}`}, [radio, el("strong", {}, [item.name || "(no name)"]),
                                                                              el("span", {class: "muted"}, [state])]);
      }));
      if (held && e.selected >= 0) $(`zone-pick-${e.selected}`).focus();
      $("zone-fields").hidden = !zone;
      renderLine();
      if (!zone) {
        renderPrecise();
        return;
      }
      const name = $("zone-name");
      // another zone's name replaces what the field shows; the same zone's is never rewritten under the typist
      if ((e.named !== zone || document.activeElement !== name) && name.value !== zone.name) name.value = zone.name;
      e.named = zone;
      const problem = nameProblem(zone);
      if (problem) name.setAttribute("aria-invalid", "true");
      else name.removeAttribute("aria-invalid");
      $("zone-enabled").checked = zone.enabled;
      $("zone-undo").hidden = !zone.from;
      $("zone-undo").disabled = !changed(zone);
      $("zone-remove").hidden = Boolean(zone.from);
      const corners = $("zone-corner-list");
      const key = `${e.selected}:${zone.polygon.length}`;
      if (corners.dataset.for !== key) {  // rebuilt only for another zone, never under the typist
        corners.dataset.for = key;
        corners.replaceChildren(...zone.polygon.map((corner, index) => el("div", {class: "zone-corner-row"}, [
          el("span", {}, [`Corner ${index + 1}`]),
          ...["x", "y"].map((axis, at) => el("label", {}, [axis, el("input", {
            type: "number", min: "0", max: "1", step: "0.0001", inputmode: "decimal", "data-corner": String(index),
            "data-axis": String(at), "aria-label": `Corner ${index + 1} ${axis}`})])),
        ])));
      }
      for (const input of corners.querySelectorAll("input")) {
        const value = String(zone.polygon[Number(input.dataset.corner)][Number(input.dataset.axis)]);
        if (document.activeElement !== input && (input.value !== value || input.hasAttribute("aria-invalid"))) {
          input.value = value;
          input.removeAttribute("aria-invalid");
        }
      }
      renderPrecise();
    }

    // A change of the draft: a new number (the device's verdicts for the old one are no longer shown), the panel
    // and the picture's layer drawn again.
    function bump() {
      e.n = (e.n + 1) % 2000000000;
      render();
      zoneLayer.layout();
      zoneLayer.changed();  // a held frame's marks are made again for the draft as it is now
      renderSamples();  // the counts shown are for the draft as it was: said until the device has compared this one
      askCalibrationSoon();
    }

    // ------------------------------------------------ on the picture: the selected zone's corners, and drawing

    function released(event) {  // a mouse that moves with its primary button up: the drag is over
      return event.pointerType === "mouse" && !(event.buttons & 1);
    }

    function capture(element, event) {  // the drag follows the pointer outside the element, where the browser can
      try {
        element.setPointerCapture(event.pointerId);
      } catch (error) {
        // not an active pointer of this browser: the element still gets the events sent to it
      }
    }

    // The whole zone, moved by (dx, dy): every corner by the same amount, so its shape is kept, and no further than
    // the picture's edges.
    function shifted(start, dx, dy) {
      const xs = start.map((corner) => corner[0]);
      const ys = start.map((corner) => corner[1]);
      const x = Math.min(Math.max(dx, -Math.min(...xs)), 1 - Math.max(...xs));
      const y = Math.min(Math.max(dy, -Math.min(...ys)), 1 - Math.max(...ys));
      // a coordinate that does not move is kept exactly as it is (a hand-written zone's may have more decimals):
      // a move stopped by the edge changes nothing, so the zone stays the very zone it was, with its rule revision
      return start.map(([cx, cy]) => [x ? fraction4(cx + x) : cx, y ? fraction4(cy + y) : cy]);
    }

    // The selected zone's own shape, to take hold of: a drag on it moves the whole zone, as do the arrow keys while
    // it has focus. (The browser decides whether a pointer is on the shape; this script tests no geometry.)
    function grab() {
      const svg = document.createElementNS(SVG, "svg");
      svg.setAttribute("class", "zone-grab");
      svg.setAttribute("viewBox", "0 0 1 1");
      svg.setAttribute("preserveAspectRatio", "none");
      const shape = document.createElementNS(SVG, "polygon");
      for (const [name, value] of [["class", "zone-grab-shape"], ["tabindex", "0"], ["role", "button"]]) {
        shape.setAttribute(name, value);
      }
      const end = (event, keep) => {
        if (!e.drag || !e.drag.move || e.drag.pointer !== event.pointerId) return;
        if (!keep) current().polygon = e.drag.start;
        e.drag = null;
        bump();
      };
      shape.addEventListener("pointerdown", (event) => {
        if ((event.pointerType === "mouse" && event.button !== 0) || e.drag || !current()) return;
        event.preventDefault();
        shape.focus();
        capture(shape, event);
        e.drag = {move: at(event), start: copy(current().polygon), pointer: event.pointerId};
      });
      shape.addEventListener("pointermove", (event) => {
        if (!e.drag || !e.drag.move || e.drag.pointer !== event.pointerId) return;
        if (released(event)) {
          end(event, true);
          return;
        }
        const [x, y] = at(event);
        const moved = shifted(e.drag.start, x - e.drag.move[0], y - e.drag.move[1]);
        if (same(moved, current().polygon)) return;
        current().polygon = moved;
        bump();
      });
      shape.addEventListener("pointerup", (event) => end(event, true));
      shape.addEventListener("pointercancel", (event) => end(event, false));
      shape.addEventListener("lostpointercapture", (event) => end(event, true));
      shape.addEventListener("keydown", (event) => {
        const by = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
        if (event.key === "Escape" && e.drag && e.drag.move) {
          event.stopPropagation();
          current().polygon = e.drag.start;
          e.drag = null;
          bump();
          return;
        }
        if (!by || !current()) return;
        event.preventDefault();
        nudgeZone(by[0], by[1], stepsOf(event));  // by whole pixels of the camera's own picture
      });
      svg.append(shape);
      return svg;
    }

    function at(event) {  // the pointer's place as fractions of the picture's own box
      const rect = e.handles.getBoundingClientRect();
      return [fraction4((event.clientX - rect.left) / rect.width), fraction4((event.clientY - rect.top) / rect.height)];
    }

    function moveCorner(index, x, y) {
      const zone = current();
      if (!zone || !zone.polygon[index]) return;
      // a coordinate that is not changed is kept exactly as it is (see shifted)
      const [ox, oy] = zone.polygon[index];
      const corner = [x === ox ? ox : fraction4(x), y === oy ? oy : fraction4(y)];
      if (corner[0] === ox && corner[1] === oy) return;  // at the edge, or the same number typed: nothing changes
      zone.polygon[index] = corner;
      bump();
    }

    function handle(index) {
      const button = el("button", {type: "button", class: "zone-handle", "data-corner": String(index)});
      button.addEventListener("pointerdown", (event) => {
        if ((event.button !== 0 && event.pointerType === "mouse") || e.drag) return;
        event.preventDefault();
        e.corner = index;
        button.focus();
        capture(button, event);
        e.drag = {index, start: copy(current().polygon), pointer: event.pointerId};
      });
      const end = (event, keep) => {
        if (!e.drag || e.drag.box || e.drag.move || e.drag.pointer !== event.pointerId) return;
        if (!keep) current().polygon = e.drag.start;
        e.drag = null;
        bump();
      };
      button.addEventListener("pointermove", (event) => {
        if (!e.drag || e.drag.box || e.drag.move || e.drag.pointer !== event.pointerId) return;
        if (released(event)) end(event, true);  // the button was let go where the page did not see it
        else moveCorner(index, ...at(event));
      });
      button.addEventListener("pointerup", (event) => end(event, true));
      button.addEventListener("pointercancel", (event) => end(event, false));
      button.addEventListener("lostpointercapture", (event) => end(event, true));
      button.addEventListener("keydown", (event) => {
        const by = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
        if (event.key === "Escape" && e.drag && !e.drag.move && !e.drag.box) {  // a drag is undone; nothing else hears it
          event.stopPropagation();
          current().polygon = e.drag.start;
          e.drag = null;
          bump();
          return;
        }
        if (!by) return;
        event.preventDefault();
        nudgeCorner(index, by[0], by[1], stepsOf(event));  // one pixel of the camera's own picture (ten with Shift)
      });
      button.addEventListener("focus", () => {  // the corner the fine adjustment and the magnifier are about
        if (e.corner === index) return;
        e.corner = index;
        renderPrecise();
      });
      return button;
    }

    // Called by the zone layer whenever it has laid itself on the picture's box (null: no picture): the handles'
    // layer lies on the same box, last in the figure (above an old picture's caption).
    function placed(box, frame) {
      if (!box || !frame || !e.open) {
        if (e.handles) e.handles.remove();
        drawLoupe();
        return;
      }
      if (!e.handles) {
        e.handles = el("div", {class: "zone-handles"});
        e.handles.addEventListener("pointerdown", startBox);
        e.handles.addEventListener("pointermove", growBox);
        e.handles.addEventListener("pointerup", (event) => endBox(event, true));
        e.handles.addEventListener("pointercancel", (event) => endBox(event, false));
        e.handles.addEventListener("lostpointercapture", (event) => endBox(event, true));
      }
      if (e.handles.parentNode !== frame || e.handles.nextElementSibling) frame.append(e.handles);
      const outer = frame.getBoundingClientRect();
      Object.assign(e.handles.style, {
        left: `${box.left - outer.left - frame.clientLeft + frame.scrollLeft}px`,
        top: `${box.top - outer.top - frame.clientTop + frame.scrollTop}px`,
        width: `${box.width}px`, height: `${box.height}px`,
      });
      e.handles.classList.toggle("drawing", e.drawing);
      const zone = current();
      const count = zone && !e.drawing ? zone.polygon.length : 0;
      const lined = Boolean(count && zone.line);
      const key = `${e.selected}:${count}:${lined ? "line" : ""}`;
      if (e.handles.dataset.for !== key) {  // never rebuilt during a drag: the pointer's capture and focus stay
        e.handles.dataset.for = key;
        // the zone's shape first (to move it whole), its corners over it, then the two ends of its line
        e.handles.replaceChildren(...(count ? [grab()] : []), ...Array.from({length: count}, (_, index) => handle(index)),
                                  ...(lined ? [lineHandle("a"), lineHandle("b")] : []));
      }
      for (const button of e.handles.querySelectorAll("button.zone-line-handle")) {
        const [x, y] = zone.line[button.dataset.end];
        button.style.left = `${x * 100}%`;
        button.style.top = `${y * 100}%`;
        const label = `${zone.name || "zone"} threshold line, end ${button.dataset.end.toUpperCase()}, x ${x}, y ${y}`;
        if (button.getAttribute("aria-label") !== label) button.setAttribute("aria-label", label);
      }
      const shape = e.handles.querySelector(".zone-grab-shape");
      if (shape) {
        shape.setAttribute("points", zone.polygon.map(([x, y]) => `${x},${y}`).join(" "));
        const label = `Move ${zone.name || "zone"} as a whole: drag it, or use the arrow keys`;
        if (shape.getAttribute("aria-label") !== label) shape.setAttribute("aria-label", label);
      }
      for (const button of e.handles.querySelectorAll("button.zone-handle[data-corner]")) {
        const [x, y] = zone.polygon[Number(button.dataset.corner)];
        button.style.left = `${x * 100}%`;
        button.style.top = `${y * 100}%`;
        const label = `${zone.name || "zone"} corner ${Number(button.dataset.corner) + 1} of ${count}, x ${x}, y ${y}`;
        if (button.getAttribute("aria-label") !== label) button.setAttribute("aria-label", label);
        button.dataset.active = Number(button.dataset.corner) === e.corner ? "1" : "0";
      }
      drawLoupe();  // the picture under the magnifier is the one now shown
    }

    function startBox(event) {
      if (!e.drawing || event.target !== e.handles || e.zones.length >= MOST || e.drag) return;
      if (event.pointerType === "mouse" && event.button !== 0) return;  // only the primary button draws
      event.preventDefault();
      capture(e.handles, event);
      const [x, y] = at(event);
      e.zones.push({from: null, name: freeName("zone"), enabled: true, polygon: [[x, y], [x, y], [x, y], [x, y]],
                    line: null, was: null});
      e.selected = e.zones.length - 1;
      e.drag = {box: [x, y], pointer: event.pointerId};
      bump();
    }

    function growBox(event) {
      if (!e.drag || !e.drag.box || e.drag.pointer !== event.pointerId) return;
      if (released(event)) {  // the button was let go where the page did not see it
        endBox(event, true);
        return;
      }
      const [x0, y0] = e.drag.box;
      const [x, y] = at(event);
      const [left, right, top, bottom] = [Math.min(x0, x), Math.max(x0, x), Math.min(y0, y), Math.max(y0, y)];
      current().polygon = [[left, top], [right, top], [right, bottom], [left, bottom]];
      bump();
    }

    function endBox(event, keep) {
      if (!e.drag || !e.drag.box || e.drag.pointer !== event.pointerId) return;
      const [[left, top], , [right, bottom]] = current().polygon;
      e.drag = null;
      e.drawing = false;
      if (!keep || right - left < 0.02 || bottom - top < 0.02) {  // too small to be meant: nothing is added
        e.zones.pop();
        e.selected = e.zones.length - 1;
        tell("No zone was drawn: drag across the area the zone should cover.");
        bump();
        return;
      }
      tell("A zone was drawn. Give it a name, adjust its corners, then Save for the next launch.");
      bump();
      // Beta.2 fix14: the tester has just drawn on the picture and is looking at it. The name field takes the keyboard
      // (typing names the zone, and brings the field into view), but the page is not moved away from the picture; a
      // finger's drawing leaves the keyboard closed. (Before, the page went to the name field and the picture with
      // the new zone was out of sight.)
      if (event.pointerType !== "touch") {
        const name = $("zone-name");
        e.stayAtPicture = true;  // (beta.2 fix15) this focus must not bring the fields into the window
        name.focus({preventScroll: true});
        e.stayAtPicture = false;
        e.naming = false;  // (also when the field had the keyboard already and no focus came)
        name.select();
      }
    }

    // Beta.2 fix15 (the independent review of 20 December 2026, finding 8). After a zone drawn with a pointer the page
    // stays at the picture and the name field has the keyboard. The first letter typed made the browser bring the
    // caret to the window's lower edge: in a 1,280 x 900 window the field ended at 871 to 909 of 900, and the line
    // beside it (the device's answer for the draft, and Show the picture) below the window, until the tester
    // scrolled. The name field, that line and the button are one block (#zone-naming), and the block is in the
    // window whole whenever the name is typed or the field takes the keyboard by itself: BEFORE the letter goes in
    // (so the browser has nothing left to bring into view, and the page moves once, at once, not smoothly after
    // it), after it, and when the visible part of the window changes while the field has the keyboard (a phone's
    // on-screen keyboard), and when the answer beside it gets longer. Its top comes first where the window is too
    // small for all of it: the field is never pushed out by its own line. Nothing else is scrolled, the keyboard is
    // not taken from the field, and a page that already shows the block does not move at all. (Room kept free
    // below the caret by the page's scroll padding was tried and not kept: it made the browser begin a smooth
    // scroll of its own, which then undid the adjustment made when the answer arrived.)
    function namingRoom() {
      const view = window.visualViewport;
      const top = view ? view.offsetTop : 0;
      const height = view ? view.height : window.innerHeight;
      const bar = document.querySelector("header.topbar");
      const under = bar ? Math.max(0, bar.getBoundingClientRect().bottom) : 0;  // the page's bar lies over the top
      return {top: Math.max(top, under) + 8, bottom: top + height - 8};
    }

    function pictureNearlyWhole() {
      const pic = document.querySelector("#frame figure.frame .pic");
      if (!pic) return false;
      const room = namingRoom();
      const box = pic.getBoundingClientRect();
      const seen = Math.min(box.bottom, room.bottom + 8) - Math.max(box.top, room.top - 8);
      return seen >= 0.9 * Math.min(box.height, room.bottom - room.top + 16);
    }

    // What is above the block can change its height in the same update, after the block was put in place (the lines
    // under the picture get the same answer), and with any later update of the page: once more at the next frame.
    function settleNaming() {
      if (e.settling) return;
      e.settling = requestAnimationFrame(() => {
        e.settling = 0;
        if (e.naming && document.activeElement === $("zone-name")) keepNamingInView();
      });
    }
    afterUpdate.push(() => {
      if (e.naming && document.activeElement === $("zone-name")) settleNaming();
    });

    // Beta.2 fix16 (the retest of 21 December 2026). In a 390 x 415 window (a phone with its on-screen keyboard up)
    // the block was taller than the room under the page's bar. Its top came first, rightly, so the window cut its
    // last line: Show the picture, by 22 px (it lay at 401 to 437). What can give way is the answer: on a phone it
    // keeps room free for its longest sentence, and that reserve, then as much of its text as must, is given up
    // while the name field has the keyboard and the block would not fit. The answer is then as high as the room
    // leaves (two lines at least), is read to its end inside its own box (which the keyboard reaches), and the
    // field, the answer and the button are in the window whole. Where the block fits nothing is bounded, and when
    // the field gives the keyboard up the answer has its own height again. In a window too low even for that (two
    // lines of the answer), the top still comes first, as before.
    function letVerdictBe() {
      const line = $("zone-draft-verdict");
      if (!line || line.dataset.bounded !== "true") return;
      line.style.minHeight = "";
      line.style.maxHeight = "";
      line.style.overflowY = "";
      line.removeAttribute("tabindex");
      delete line.dataset.bounded;
    }

    function fitVerdict(block, room) {
      const line = $("zone-draft-verdict");
      if (!line) return;
      const bounded = line.dataset.bounded === "true";
      // what the answer would take by itself: its text, and the room its style keeps free for it
      const natural = bounded ? Math.max(line.scrollHeight, e.verdictReserve || 0) : line.getBoundingClientRect().height;
      if (!bounded) e.verdictReserve = parseFloat(getComputedStyle(line).minHeight) || 0;
      const others = block.getBoundingClientRect().height - line.getBoundingClientRect().height;
      const left = room.bottom - room.top - others;
      if (natural <= left + 0.5) {
        letVerdictBe();
        return;
      }
      const least = 2 * 1.5 * (parseFloat(getComputedStyle(line).fontSize) || 14);
      const height = `${Math.floor(Math.max(least, left))}px`;
      if (line.style.maxHeight !== height) line.style.maxHeight = height;
      if (!bounded) {
        line.style.minHeight = "0";
        line.style.overflowY = "auto";
        line.tabIndex = 0;
        line.dataset.bounded = "true";
      }
    }

    function keepNamingInView() {
      const block = $("zone-naming");
      if (!block || $("zone-fields").hidden || !e.open) return;
      const room = namingRoom();
      fitVerdict(block, room);  // beta.2 fix16
      const box = block.getBoundingClientRect();
      let by = 0;
      if (box.bottom > room.bottom) by = box.bottom - room.bottom;
      if (box.top - by < room.top) by = box.top - room.top;  // its top first: the field itself
      if (Math.abs(by) >= 1) window.scrollBy({top: by, left: 0, behavior: "instant"});
      e.namingY = window.scrollY;  // where this put the page, and where the field then lies in the document
      e.namingTop = fieldTop();
    }

    // Whose scroll is it? The keeping ends when the tester scrolls away themselves. Two scrolls are not theirs, and
    // were taken for theirs (found by a full suite: after Add a whole-view zone the answer line was left below a
    // 650 px window, about one time in two when the page was read every frame). (1) The browser's own, right after
    // the field took the keyboard or a letter: it reveals the field by its own rule, here 8 px further than this
    // page had put it. After such an act the page is left to come to rest (four frames without moving), and then
    // the block is put in place once more, unless the field has been moved out of the window meanwhile (that was
    // the tester). (2) The browser's adjustment when something above grows: it keeps what is on screen in place by
    // changing the scroll position. A tester's scroll never changes where the field lies in the document; that one
    // does, and is told by it. Neither of the browser's two takes the field out of the window: a scroll that does is
    // the tester's whatever else happened in the same frame.
    function fieldTop() {
      return $("zone-name").getBoundingClientRect().top + window.scrollY;
    }

    function fieldInRoom() {
      const room = namingRoom();
      const box = $("zone-name").getBoundingClientRect();
      return box.bottom > room.top && box.top < room.bottom;
    }

    function restAfterOwn() {
      if (e.resting) return;
      e.resting = true;
      let frames = 0;
      let still = 0;
      let last = window.scrollY;
      const frame = () => {
        frames += 1;
        still = window.scrollY === last ? still + 1 : 0;
        last = window.scrollY;
        if (still < 4 && frames < 120) {  // (bounded: two seconds of frames at most)
          requestAnimationFrame(frame);
          return;
        }
        e.resting = false;
        if (!e.naming || document.activeElement !== $("zone-name")) return;
        if (fieldInRoom()) keepNamingInView();
        else e.naming = false;
      };
      requestAnimationFrame(frame);
    }

    function add(polygon, stem, said) {
      if (e.zones.length >= MOST) return;
      e.zones.push({from: null, name: freeName(stem), enabled: true, polygon, line: null, was: null});
      e.selected = e.zones.length - 1;
      e.drawing = false;
      tell(said);
      bump();
      $("zone-name").focus();
      $("zone-name").select();
    }

    // ------------------------------------------------ opening, saving, closing

    function show() {
      if (e.open) return;
      if (!fromPage()) {
        tell("");
        return;
      }
      e.open = true;
      e.drawing = false;
      panel.hidden = false;
      opener.setAttribute("aria-expanded", "true");
      for (const id of ["zone-reload", "zone-unlock", "zone-discard"]) $(id).hidden = true;
      tell(e.zones.length ? "" : "No zone yet: press Draw a zone and drag on the picture, or press Add a box.");
      e.cal = null;
      renderSamples();
      askCalibrationSoon(0);
      zoneLayer.setDraft({n: () => e.n, placed, dirty, samples, said: draftSaid,
                          zones: () => e.zones.map((zone, index) => ({zone: `z${index}`, name: zone.name || "(no name)",
                                                                       enabled: zone.enabled, polygon: zone.polygon,
                                                                       selected: index === e.selected,
                                                                       line: shownLine(zone, index)})),
                          header: () => {
                            const text = JSON.stringify({n: e.n, zones: entries(false)});
                            return text.length <= 9000 ? text : null;
                          }});
      bump();
      $("h-zone-editor").focus();
    }

    // Beta.2 fix14: the device's verdict for the draft, beside the fields (the same words as under the picture). A
    // field that takes the keyboard brings the page to it, and the picture can then be out of sight: the verdict is
    // still asked for and shown here, the line says that the picture is out of sight, and Show the picture brings it
    // back. When no picture is asked for any more (three brought no verdict, or this tab is hidden), it says so.
    function draftSaid(said, source) {
      const line = $("zone-draft-verdict");
      const button = $("zone-show-picture");
      if (!line || !button) return;
      const away = !zoneLayer.pictureInSight();
      let text = said;
      if (/^(OLD|HELD) FRAME/.test(source)) text += ` ${source}`;
      if (away && zoneLayer.draftWaiting() !== null && !zoneLayer.askingForDraft()) {
        text = "No verdict for this draft yet: pictures are not asked for while the picture is out of sight. Show "
          + "the picture to ask again.";
      } else if (away) {
        text += " (The picture with this draft is out of sight.)";
      }
      // Beta.2 fix15: the way back is offered whenever the picture is not in the window nearly whole (nine tenths of
      // it, or of what the window can hold), not only when none of it is: after a typed letter a strip of the picture
      // can be left at the window's top, with the zone that was drawn out of sight above it.
      const offer = away || !pictureNearlyWhole();
      const changed = line.textContent !== text || button.hidden !== !offer;
      if (line.textContent !== text) line.textContent = text;
      button.hidden = !offer;
      // (beta.2 fix15) an answer that makes the name's block taller while the name is being typed stays in the window
      if (changed && e.naming && document.activeElement === $("zone-name")) {
        keepNamingInView();
        settleNaming();
      }
    }

    function hide() {
      zoneLayer.release();  // a held picture is let go: the live view again
      e.open = false;
      e.drawing = false;
      e.drag = null;
      clearTimeout(e.calTimer);
      e.cal = null;
      panel.hidden = true;
      opener.setAttribute("aria-expanded", "false");
      if (e.handles) e.handles.remove();
      zoneLayer.setDraft(null);
      $("zone-draft-verdict").textContent = "";  // (beta.2 fix14) a draft that is closed or discarded has no verdict
      letVerdictBe();  // (beta.2 fix16)
      $("zone-show-picture").hidden = true;
      opener.focus();
    }

    async function save() {
      if (e.sending) return;
      for (const [index, zone] of e.zones.entries()) {
        const problem = nameProblem(zone);
        if (problem) {
          e.selected = index;
          bump();
          tell(`Not saved: ${problem}`);
          $("zone-name").focus();
          return;
        }
      }
      if (!dirty()) {
        tell("Nothing to save: the draft is the list that is saved for the next launch.");
        return;
      }
      const key = operator ? operator.key() : null;
      if (!key) {
        tell("Not saved: saving needs the operator's control key. Unlock the controls under Features (the key is in "
             + "this run's control-key file, and is new for each run), then press Save again. The draft is kept.");
        $("zone-unlock").hidden = false;
        return;
      }
      e.sending = true;
      const button = $("zone-save");
      busy(button, true);
      const {status, doc} = await operator.post("/zones", {base: e.base, zones: entries(true)}, key, 60000);
      busy(button, false);
      e.sending = false;
      const next = doc && doc.next;
      const why = typeof doc.reason === "string" ? doc.reason.slice(0, 400) : "";
      const sent = {base: e.base, zones: e.zones.map((zone) => ({name: zone.name, enabled: zone.enabled, polygon: copy(zone.polygon),
                                                                  line: zone.line || null}))};
      // the list the device now holds is this draft: its own save (also one whose answer was lost on the way)
      const mine = (list) => Array.isArray(list) && list.length === sent.zones.length && list.every((zone, index) => zone
        && zone.zone_id === sent.zones[index].name && zone.enabled === sent.zones[index].enabled
        && Array.isArray(zone.polygon) && zone.polygon.every(point) && same(zone.polygon, sent.zones[index].polygon)
        && sameLine(lineOfDraft(zone.line), sent.zones[index].line));
      const done = () => {
        const on = e.zones.filter((zone) => zone.enabled).map((zone) => zone.name);
        e.last = {before: sent.base, base: next.base, zones: next.zones};  // until the page's own list has it too
        $("zone-unlock").hidden = true;
        $("zone-reload").hidden = true;
        tell(`Saved for the next launch at ${clock(next.saved_utc)}: ${e.zones.length} zone${e.zones.length === 1 ? "" : "s"}, `
             + `${on.length} enabled${on.length ? ` (${on.join(", ")})` : ""}. Not active in this run: stop Sentinel and `
             + "start it again to use them.");
        bump();
        schedule(250);  // the page's own lists follow at once
      };
      if (status === 200 && next && next.state === "ok" && taken(next.base, next.zones)) {
        done();
      } else if (status === 409 && next && next.state === "ok" && mine(next.zones) && taken(next.base, next.zones)) {
        done();
      } else if (status === 409 && next && next.state === "ok") {
        e.picked = next;
        $("zone-reload").hidden = false;
        tell("Not saved: the zones for the next launch were changed after this draft was opened. The draft is kept; "
             + "Load the saved zones discards it.");
      } else if (status === 0) {
        tell(`No answer from the device (${why || "the connection failed"}): it is not known whether the zones were `
             + "saved. The draft is kept; the list for the next launch, under the picture, shows what is saved. Press "
             + "Save again to make sure.");
        schedule(250);
      } else if (doc.state === "locked" || (status === 403 && doc.state === "refused" && /key/.test(why))) {
        $("zone-unlock").hidden = false;
        tell(`Not saved: ${why || "the control key was not accepted"}. Unlock the controls under Features with this `
             + "run's key, then press Save again. The draft is kept.");
      } else {
        tell(`Not saved: ${why || "the device did not answer"}. The draft is kept.`);
      }
    }

    opener.addEventListener("click", () => {
      if (e.open) $("zone-close").click();
      else show();
    });
    $("zone-draw").addEventListener("click", () => {
      e.drawing = !e.drawing;
      tell(e.drawing ? "Drag on the live picture, from one corner of the area to the opposite one." : "");
      bump();
    });
    $("zone-hold").addEventListener("click", () => {
      if (zoneLayer.held()) {
        zoneLayer.release();
        tell("The live view again: the draft is drawn on each new picture.");
      } else if (zoneLayer.hold(() => {
        tell("The held picture was let go: the live view was turned off.");
        render();
      })) {
        tell("This picture is held while you draw: it and its marks stay this frame's. Return to live view shows new "
             + "pictures again.");
      } else {
        tell("There is no live picture to hold now.");
      }
      render();
    });
    // Beta.2 fix14: back to the picture, without taking the keyboard from the field that has it
    $("zone-show-picture").addEventListener("click", () => {
      const back = document.activeElement === $("zone-show-picture") ? $("zone-name") : document.activeElement;
      document.getElementById("frame").scrollIntoView({block: "center", behavior: "instant"});
      e.stayAtPicture = true;  // (beta.2 fix15) the keyboard goes back to the field; the page stays at the picture
      if (back && back !== document.body && typeof back.focus === "function") back.focus({preventScroll: true});
      e.stayAtPicture = false;
      e.naming = false;  // (also when the field kept the keyboard through the press and no focus came: a phone's tap)
      zoneLayer.sight();  // (beta.2 fix15) the picture is back: the line and the button say so now
    });
    // Beta.2 fix15: the tester's own scrolling brings the picture back, or takes it away, as well: the way back is
    // offered or withdrawn when that changes (read once a frame, and only while the editor is open)
    window.addEventListener("scroll", () => {
      // The tester scrolled the page themselves (to the picture, to another field): the name's block is no longer
      // brought back, until the next letter or until the field takes the keyboard again. Without this the page
      // returned to the block with every update while the field had the keyboard. (Not the browser's own scroll
      // after the field took the keyboard, and not its adjustment when something above grew: restAfterOwn, above.)
      if (e.naming && Math.abs(window.scrollY - e.namingY) > 1) {
        if (!fieldInRoom()) e.naming = false;  // the field itself is out of the window: whoever moved it, let go
        else if (e.resting) return;
        else if (Math.abs(fieldTop() - e.namingTop) <= 0.5) e.naming = false;
        else settleNaming();
      }
      if (!e.open || e.sighting) return;
      e.sighting = requestAnimationFrame(() => {
        e.sighting = 0;
        const whole = pictureNearlyWhole();
        if (whole !== e.pictureWhole) {
          e.pictureWhole = whole;
          zoneLayer.sight();
        }
      });
    }, {passive: true});
    // Beta.2 fix15: the name's block in the window while the name is typed (keepNamingInView, above)
    // (e.naming: the block is being kept in the window. Not after a drawn zone or Show the picture, where the page
    // stays at the picture until the next letter.)
    $("zone-name").addEventListener("focus", () => {
      e.naming = !e.stayAtPicture;
      if (e.naming) {
        keepNamingInView();
        restAfterOwn();
      }
    });
    $("zone-name").addEventListener("blur", () => {
      e.naming = false;
    });
    // Beta.2 fix16: the answer has its own height again once the keyboard has left the name's block. Not while it
    // only moves inside it (a press on Show the picture, or into the answer's own box): giving the answer its height
    // back between the press and its release would move the button from under the pointer, and the press was lost.
    $("zone-naming").addEventListener("focusout", (event) => {
      const to = event.relatedTarget;
      if (!(to instanceof Node) || !$("zone-naming").contains(to)) letVerdictBe();
    });
    $("zone-name").addEventListener("beforeinput", () => {
      e.naming = true;
      keepNamingInView();
    });
    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", () => {
        if (e.naming && document.activeElement === $("zone-name")) keepNamingInView();
        // beta.2 fix16: the field has the keyboard but the page is the tester's (they scrolled away): the answer is
        // fitted to the window as it now is, and the page is not moved
        else if (document.activeElement === $("zone-name") && $("zone-naming") && e.open) fitVerdict($("zone-naming"), namingRoom());
        else letVerdictBe();
      });
    }
    $("zone-add-box").addEventListener("click", () => add([[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]], "zone",
      "A box was added in the middle of the picture. Move its corners, give it a name, then Save for the next launch."));
    $("zone-add-whole").addEventListener("click", () => add([[0, 0], [1, 0], [1, 1], [0, 1]], "whole-view",
      "A zone over the whole view was added. A person whose box is cut off by the picture's bottom edge is still in "
      + "no zone."));
    $("zone-pick-list").addEventListener("change", (event) => {
      if (event.target.name !== "zone-pick") return;
      e.selected = Number(event.target.value);
      e.drawing = false;
      bump();
    });
    $("zone-name").addEventListener("input", () => {
      const zone = current();
      if (!zone) return;
      zone.name = $("zone-name").value;
      tell(nameProblem(zone));
      bump();
      e.naming = true;
      keepNamingInView();  // (beta.2 fix15) after the letter too: what was shown above it may have changed its height
      settleNaming();
      restAfterOwn();
    });
    $("zone-enabled").addEventListener("change", () => {
      const zone = current();
      if (!zone) return;
      zone.enabled = $("zone-enabled").checked;
      tell(zone.enabled ? "" : "Disabled from the next launch: the zone is kept, and its rule does not run.");
      bump();
    });
    $("zone-corner-list").addEventListener("change", (event) => {
      const input = event.target;
      const zone = current();
      if (!zone || !input.dataset || input.dataset.corner === undefined) return;
      const value = Number(input.value);
      if (input.value.trim() === "" || !(value >= 0 && value <= 1)) {
        input.setAttribute("aria-invalid", "true");
        tell("A corner is a fraction of the picture, from 0 to 1.");
        return;
      }
      input.removeAttribute("aria-invalid");
      const corner = [...zone.polygon[Number(input.dataset.corner)]];
      corner[Number(input.dataset.axis)] = value;
      moveCorner(Number(input.dataset.corner), corner[0], corner[1]);
      // committed: the field shows what the draft holds (kept to four decimals)
      input.value = String(zone.polygon[Number(input.dataset.corner)][Number(input.dataset.axis)]);
    });
    $("zone-undo").addEventListener("click", () => {
      const zone = current();
      if (!zone || !zone.from) return;
      Object.assign(zone, {name: zone.was.name, enabled: zone.was.enabled, polygon: copy(zone.was.polygon),
                           line: lineOfDraft(zone.was.line)});
      $("zone-corner-list").dataset.for = "";
      tell("This zone is again as it is saved.");
      bump();
    });
    $("zone-remove").addEventListener("click", () => {
      const zone = current();
      if (!zone || zone.from) return;
      e.zones.splice(e.selected, 1);
      e.selected = Math.min(e.selected, e.zones.length - 1);
      tell("The new zone was removed from the draft.");
      bump();
      (e.selected >= 0 ? $(`zone-pick-${e.selected}`) : $("zone-draw")).focus();
    });
    // the threshold line: added along the zone's first side, its inside to the left until swapped; taken away
    $("zone-line-add").addEventListener("click", () => {
      const zone = current();
      if (!zone || zone.line || zone.polygon.length < 2) return;
      zone.line = {a: [...zone.polygon[0]], b: [...zone.polygon[1]], inside: "left"};
      tell("A threshold line was added along the zone's first side. Drag its ends A and B across the way in, and check "
           + "the words on the picture: Swap inside and outside if the zone's side does not read inside.");
      bump();
    });
    $("zone-line-swap").addEventListener("click", () => {
      const zone = current();
      if (!zone || !zone.line) return;
      zone.line.inside = zone.line.inside === "left" ? "right" : "left";
      tell("Inside and outside were swapped: a crossing that counted as inward now counts as outward.");
      bump();
    });
    $("zone-line-remove").addEventListener("click", () => {
      const zone = current();
      if (!zone || !zone.line) return;
      zone.line = null;
      tell("The threshold line was removed from this zone in the draft: the zone itself is as it was.");
      bump();
    });
    // fine adjustment: the arrow buttons, which corner they are about, and what they move
    for (const button of panel.querySelectorAll("[data-nudge]")) {
      button.addEventListener("click", () => {
        const [dx, dy] = button.dataset.nudge.split(",").map(Number);
        if (e.target === "zone") nudgeZone(dx, dy, stepsOf(null));
        else nudgeCorner(e.corner, dx, dy, stepsOf(null));
      });
    }
    for (const [id, by] of [["zone-corner-prev", -1], ["zone-corner-next", 1]]) {
      $(id).addEventListener("click", () => {
        const zone = current();
        if (!zone || !zone.polygon.length) return;
        e.corner = (e.corner + by + zone.polygon.length) % zone.polygon.length;
        renderPrecise();
      });
    }
    for (const id of ["zone-nudge-corner", "zone-nudge-zone"]) {
      $(id).addEventListener("change", () => {
        e.target = $("zone-nudge-zone").checked ? "zone" : "corner";
        renderPrecise();
      });
    }
    $("zone-coarse").addEventListener("change", renderPrecise);
    $("zone-corner-list").addEventListener("focusin", (event) => {  // a corner's typed numbers: that corner
      const index = event.target && event.target.dataset ? Number(event.target.dataset.corner) : NaN;
      if (!Number.isInteger(index) || index === e.corner) return;
      e.corner = index;
      renderPrecise();
    });
    $("zone-samples-clear").addEventListener("click", async () => {
      let cleared = false;
      try {
        const response = await fetch("/zones/calibration/clear", {
          method: "POST", cache: "no-store", credentials: "same-origin", redirect: "error",
          headers: {"Content-Type": "application/json", "X-Sentinel-Token": state.token || $("frame").dataset.token || ""},
          body: "{}"});
        cleared = response.status === 200;
      } catch (error) {
        cleared = false;
      }
      tell(cleared ? "The samples were cleared: new ones are kept from now on. Nothing else was changed."
        : "The samples could not be cleared: the device did not answer.");
      askCalibrationSoon(0);
    });
    $("zone-save").addEventListener("click", save);
    $("zone-reload").addEventListener("click", () => {
      if ((e.picked && taken(e.picked.base, e.picked.zones)) || fromPage()) {
        e.picked = null;
        $("zone-reload").hidden = true;
        tell("The saved zones were loaded: the draft's changes were discarded.");
        bump();
        $("h-zone-editor").focus();
      }
    });
    $("zone-close").addEventListener("click", () => {
      if (dirty()) {
        $("zone-discard").hidden = false;
        tell("The draft has changes that are not saved: Save for the next launch, or Discard changes and close.");
        return;
      }
      hide();
    });
    $("zone-discard").addEventListener("click", hide);
    window.addEventListener("beforeunload", (event) => {
      if (e.open && dirty()) {
        event.preventDefault();
        event.returnValue = "";
      }
    });
    return {
      refresh() {  // after every update: Edit zones is offered only while the device would take a save
        const data = source();
        opener.disabled = !e.open && !(data && data.dataset.editor === "on");
      },
    };
  }

  // ------------------------------------------------------------------ the selected incident (status page)

  function markSelected() {
    for (const item of document.querySelectorAll(".inc-list > li[data-key]")) {
      const on = state.selected !== null && item.dataset.key === `i-${state.selected}`;
      item.classList.toggle("selected", on);
      const button = item.querySelector(".peek");
      if (button) {
        button.setAttribute("aria-pressed", on ? "true" : "false");
        const label = on ? "Shown below" : "Preview";
        const span = button.querySelector("span");
        if (span && span.textContent !== label) span.textContent = label;
      }
    }
  }

  const SEVERITY = {info: ["off", "info"], warning: ["warn", "warn"], critical: ["crit", "crit"]};
  const STATUS = {candidate: ["off", "clock"], open: ["warn", "bell"], acknowledged: ["done", "check"],
                  resolved: ["done", "check"], dismissed: ["off", "off"]};

  function capital(text) {
    return text ? text[0].toUpperCase() + text.slice(1) : "";
  }

  function renderPreview(detail) {
    const pane = document.getElementById("inc-preview");
    if (!pane || !detail || detail.state !== "available" || !detail.incident) return;
    const incident = detail.incident;
    if (incident.incident_id !== state.selected) return;
    const [sevKind, sevIcon] = SEVERITY[incident.severity] || ["off", "info"];
    const [stKind, stIcon] = STATUS[incident.status] || ["off", "info"];
    // the observation that opened it (the server's), not the first entry among the latest rows shown
    const opening = "opening" in detail ? detail.opening
      : ((detail.evidence || {}).shown || []).find((item) => item.phase === "entered");
    const ack = detail.acknowledgment || {};
    const rows = ((detail.deliveries || {}).shown || []).map((d) => `${d.channel}: ${d.state}`);
    const snapshot = detail.snapshot || {};
    const theme = state.appearanceQuery ? `?${state.appearanceQuery}` : "";
    const children = [
      el("div", {class: "phead"}, [el("h3", {}, [incident.title || ""]),
        el("button", {type: "button", class: "plain", "data-close": "1"}, ["Close"])]),
      el("div", {class: "tags"}, [badge(sevKind, capital(incident.severity), sevIcon),
        badge(stKind, capital(incident.status), stIcon),
        ack.state === "acknowledged" ? badge("done", "Acknowledged", "check") : badge("off", "Not acknowledged", "bell")]),
    ];
    const view = `/incidents/${incident.incident_id}/snapshot.jpg`;
    if (snapshot.state === "saved" && snapshot.file === "verified" && snapshot.view_url === view) {
      // The same picture is kept, not fetched again, so a refresh never flashes it (D96).
      const kept = pane.querySelector(`.frame.thumb img[src="${view}"]`);
      children.push(kept ? kept.parentNode : el("div", {class: "frame thumb"}, [el("img", {src: view,
        alt: "Incident snapshot", width: String(snapshot.width || 640), height: String(snapshot.height || 480)})]));
    } else {
      children.push(el("p", {class: "note"}, [snapshot.state === "saved" ? "Snapshot not verified." : "No snapshot."]));
    }
    children.push(el("p", {class: "reason"}, [opening ? opening.reason : "Opening observation not shown."]));
    children.push(el("p", {class: "note"}, [
      `First seen ${clock(incident.first_observed_utc)}; latest ${clock(incident.last_observed_utc)}. `
      + (rows.length ? `Alerts: ${rows.join(", ")}.` : "No alerts.")]));
    children.push(el("a", {class: "button", href: `/incidents/${incident.incident_id}${theme}`},
      [svgIcon("chevron"), "Open the full incident"]));
    pane.replaceChildren(...children);
    pane.hidden = false;
  }

  async function loadSelected() {
    clearTimeout(state.detailTimer);
    if (!state.selected) return;
    if (state.detail) state.detail.abort();
    const controller = new AbortController();
    state.detail = controller;
    const timeout = setTimeout(() => controller.abort(), 8000);
    const id = state.selected;
    try {
      const response = await fetch(`/incidents/${id}.json`, {cache: "no-store", credentials: "same-origin",
        redirect: "error", signal: controller.signal, headers: {Accept: "application/json"}});
      if (response.status === 404) {
        select(null);
        return;
      }
      if (response.status !== 200) throw new Error(`HTTP ${response.status}`);
      const text = await response.text();
      if (text.length > MAX_TEXT) throw new Error("too large");
      if (state.selected === id) renderPreview(JSON.parse(text));
    } catch (error) {
      // keep what is shown; the next refresh tries again
    } finally {
      clearTimeout(timeout);
      if (state.detail === controller) state.detail = null;
      if (state.selected === id) state.detailTimer = setTimeout(loadSelected, 10000);
    }
  }

  function select(id) {
    const before = state.selected;
    state.selected = id && INCIDENT.test(id) ? id : null;
    const pane = document.getElementById("inc-preview");
    if (!state.selected && pane) {
      pane.hidden = true;
      pane.replaceChildren();
      if (state.detail) state.detail.abort();
      clearTimeout(state.detailTimer);
    } else if (pane && state.selected !== before) {  // a steady placeholder while the first answer is on its way
      pane.replaceChildren(el("p", {class: "note"}, ["Loading the incident…"]));
      pane.hidden = false;
    }
    const here = location.pathname + location.search;
    history.replaceState(null, "", state.selected ? `${here}#incident-${state.selected}` : here);
    markSelected();
    if (state.selected) loadSelected();
  }

  document.addEventListener("click", (event) => {
    const peek = event.target.closest(".peek");
    if (peek && peek.dataset.select) {
      select(peek.dataset.select === state.selected ? null : peek.dataset.select);
      return;
    }
    if (event.target.closest("[data-close]")) select(null);
  });

  // ------------------------------------------------------------------ chat (D74): advisory questions about one frame

  // The conversation and the draft live only in this tab: never in a region, so updates leave them alone, and never in
  // storage. Answers are shown as text. Nothing here touches the freshness timers: an answer is not camera data.
  const chatForm = document.getElementById("chat-form");
  if (chatForm) {
    const box = document.getElementById("chat-q");
    const ask = document.getElementById("chat-ask");
    const note = document.getElementById("chat-note");
    const log = document.getElementById("chat-log");
    const token = chatForm.dataset.token || "";
    const servedBy = state.instance;  // the token belongs to the server that sent this page
    const LIMIT = Number(box.getAttribute("maxlength")) || 300;
    const JOB = /^[0-9a-f]{16}$/;
    // ``previous`` (beta.2 fix16): the question asked just before, whatever answered it. Sent with the next one so
    // that a follow-up to a request ("do it anyway", "what about tilt?") is read with that request; never shown to
    // the scene model, and no answer is ever sent with it.
    const chat = {pending: false, history: [], previous: ""};
    // The conversation scrolls inside its own bounded list; only this list is ever scrolled from here: never
    // scrollIntoView(), which would move the dashboard or the focused question box.
    // The view follows one exchange: the newest, or a card the reader asked again. Following shows that exchange
    // from its start: the view goes down until the exchange's end is in view, but never so far that its question
    // and the beginning of its answer are hidden (an answered exchange is usually taller than the list). A reader
    // who read on inside it is left where they are; one who went on to the very end of the list stays at its end
    // as it grows. A reader who scrolled up to an earlier exchange is left there through every answer and status
    // update. A new question returns to the newest exchange; asking a card again shows that card from its start.
    const reading = {following: true, asked: null, past: false, atEnd: false};
    const extent = () => Math.max(0, log.scrollHeight - log.clientHeight);
    const pad = () => parseFloat(getComputedStyle(log).paddingTop) || 0;  // the list's own padding, top as bottom
    const startOf = (exchange) => Math.max(0, exchange.getBoundingClientRect().top - log.getBoundingClientRect().top
      - log.clientTop + log.scrollTop - pad());
    // the position that brings an exchange's end to the foot of the list (for the newest: the list's very end)
    const low = (exchange) => (exchange === log.lastElementChild ? extent()
      : startOf(exchange) + 2 * pad() + exchange.offsetHeight - log.clientHeight);
    const followed = () => (reading.asked && reading.asked.isConnected ? reading.asked : log.lastElementChild);
    // What the next change is judged against: whether the reader had read on past the followed exchange's start,
    // and whether they were at the list's very end. Noted before a change, never read off after it: by then the
    // browser may have moved the view itself, to keep in place what is being read.
    const remember = () => {
      if (!log.clientHeight) return;  // no box (empty, or its panel is hidden): nothing to learn from it
      const exchange = followed();
      reading.past = !!exchange && log.scrollTop > startOf(exchange) + 1;
      reading.atEnd = extent() - log.scrollTop <= 8;
    };
    let owed = null;  // where the page itself has just put the view: the scroll event of that is still to come
    const put = (top) => {  // the page's own scroll of the list; true when the view really moved
      const from = log.scrollTop;
      log.scrollTop = top;
      if (log.scrollTop === from) return false;
      owed = log.scrollTop;
      return true;
    };
    // The list's box and its contents are each kept a whole number of CSS pixels. The list's height is a share of
    // the window (32svh) and its lines are 22.5 px high, so either can end on a fraction of a pixel; where the list
    // then lies on the page decides how each is rounded, and Chromium's compositor can count a scroll range one
    // pixel longer or shorter than the page's own. At the list's end every swipe and every turn of the wheel is
    // then taken by the list, which cannot move, and never reaches the page. The box is trimmed and the contents
    // are filled, each by less than a pixel (the two custom properties of .chat-log), in a frame of its own: never
    // inside the resize observation that asked for it.
    const wholePixels = () => {
      if (!log.clientHeight || !log.firstElementChild) return;
      const style = getComputedStyle(log);
      const trim = parseFloat(style.getPropertyValue("--log-trim")) || 0;
      const fill = parseFloat(style.getPropertyValue("--log-fill")) || 0;
      const part = (value) => { const over = value - Math.floor(value + 0.002); return over < 0.002 ? 0 : over; };
      // each as the stylesheet alone gives it: without the trim and the fill that are in effect now
      const box = log.getBoundingClientRect().height + trim
        - parseFloat(style.borderTopWidth) - parseFloat(style.borderBottomWidth);
      const contents = log.lastElementChild.getBoundingClientRect().bottom
        - log.firstElementChild.getBoundingClientRect().top
        + parseFloat(style.paddingTop) + parseFloat(style.paddingBottom) - fill;
      // Only a list whose contents overflow it has a scroll range to keep whole. One whose contents fit is left as
      // it is: trimming its box and filling its contents would make a range of a pixel where there was none.
      const over = contents - box > 0.002;
      const trimmed = over ? part(box) : 0, filled = over && part(contents) ? 1 - part(contents) : 0;
      if (Math.abs(trimmed - trim) < 0.002 && Math.abs(filled - fill) < 0.002) return;
      const atEnd = extent() - log.scrollTop <= 1;
      log.style.setProperty("--log-trim", `${trimmed}px`);
      log.style.setProperty("--log-fill", `${filled}px`);
      if (atEnd) put(extent());  // a reader at the list's very end stays there
    };
    let wholeDue = false;
    const keepWhole = () => {
      if (wholeDue) return;
      wholeDue = true;
      requestAnimationFrame(() => { wholeDue = false; wholePixels(); });
    };
    const follow = () => {
      keepWhole();
      if (!log.clientHeight) return;
      const exchange = followed();
      let moved = false;
      if (reading.following && exchange) {
        const end = extent();
        let target = log.scrollTop;
        if (!reading.past) target = Math.min(startOf(exchange), Math.max(target, low(exchange)));
        else if (reading.atEnd) target = end;
        target = Math.max(0, Math.min(end, target));
        if (Math.abs(log.scrollTop - target) > 1) moved = put(target);
      }
      // Where the page's own scroll has taken the view is judged at once, in the layout it was made in, as its
      // scroll event used to be: a card asked again is not followed further once the view has gone past its end.
      if (moved) settle();
      else remember();
    };
    // The reader's own scrolling: where they are now decides what is followed. Still at a card they asked again
    // (and not above where following puts it), that card; at the newest exchange or further down in it, the
    // newest; above it, nothing.
    // The page's own scroll is not the reader's, and it is judged where it is made (`follow`), not when its
    // scroll event comes. That event comes with the next frame, and by then the list may have been resized (a
    // window being resized; a frame delivers its scroll events before it reports its resizes): judged then,
    // against cards laid out anew and before that resize is followed, the view the page had put at the exchange's
    // start looked like a reader who has read on past it, or who is above it or at the very end, and it stopped
    // following (in a browser that does not keep the view in place itself). So the event of the page's own
    // scroll is not judged again, where it finds the view as the page put it, or at the list's end if that place
    // now lies past the end. Any other scroll event is the reader's, as before.
    const settle = (event) => {
      const scrolled = !!event && event.type === "scroll";
      const own = scrolled ? owed : null;  // a frame brings one scroll event: it is the one that was owed
      if (scrolled) owed = null;
      if (!log.clientHeight) return;
      const top = log.scrollTop;
      if (own !== null && Math.abs(top - Math.min(own, extent())) <= 1) return;
      const newest = log.lastElementChild;
      const at = (exchange) => top >= Math.min(startOf(exchange), low(exchange)) - 8;
      const asked = reading.asked && reading.asked.isConnected && reading.asked !== newest ? reading.asked : null;
      if (asked && at(asked) && top < startOf(asked) + pad() + asked.offsetHeight) {
        reading.following = true;
      } else {
        reading.asked = null;
        reading.following = !newest || at(newest);
      }
      remember();
    };
    log.addEventListener("scroll", settle, {passive: true});
    // "Earlier results" opened or closed moves what is below it with no scroll and no observed change: the
    // reader's place is judged anew, as after a scroll (opened above the newest exchange, they are reading there)
    log.addEventListener("toggle", settle, true);
    log.addEventListener("toggle", keepWhole, true);  // (a card's height changes with it, and nothing else tells)
    new MutationObserver(follow).observe(log, {childList: true, subtree: true, characterData: true});
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(follow).observe(log);
    const appendExchange = (exchange) => {
      Object.assign(reading, {following: true, asked: null, past: false});
      log.append(exchange);
      while (log.children.length > 12) log.firstElementChild.remove();
    };
    const showFromStart = (exchange) => {  // a card asked again: its new state and answer appear at its start
      Object.assign(reading, {following: true, asked: exchange === log.lastElementChild ? null : exchange});
      const start = startOf(exchange);
      if (log.scrollTop > start) put(start);
      remember();  // now, not at the scroll event: the card changes before that event is delivered
    };
    const STATES = {
      sending: "Sending your question…",
      waiting: "Waiting for the scene model; monitoring comes first…",
      answering: "The scene model is answering…",
    };
    const TITLES = {busy: "Busy", unavailable: "Unavailable", off: "Chat is off", no_fresh_frame: "No fresh frame",
                    timeout: "No answer in time", invalid: "Not sent", refused: "Refused", unknown: "Lost",
                    cancelled: "Cancelled", paused: "Paused", incomplete: "Incomplete",
                    picture_expired: "Picture no longer held"};
    const REASONS = {unknown: "the server no longer has this question; it may have restarted"};
    const GLYPHS = {sending: "clock", waiting: "clock", answering: "clock", answered: "check", busy: "warn",
                    no_fresh_frame: "warn", timeout: "warn", unavailable: "off", off: "off", unknown: "off",
                    cancelled: "warn", paused: "clock", incomplete: "warn", picture_expired: "warn"};

    const chatState = () => {
      const element = document.querySelector("[data-chat-state]");
      return element ? element.dataset.chatState : "off";
    };

    refreshAsk = () => {  // declared at the top, so that updates can call it
      const available = chatState() === "available";
      const restarted = state.instance !== servedBy;
      const text = box.value.trim();
      ask.disabled = chat.pending || !available || restarted || !text || text.length > LIMIT;
      for (const button of log.querySelectorAll("button[data-again], button[data-auto=start]")) {
        button.disabled = chat.pending || !available || restarted;  // part 28: one question at a time, as Ask
      }
      busy(ask, chat.pending);  // its edge circles while the question is on its way (session 114)
      const reason = restarted ? "The runtime restarted after this page was loaded: reload the page to ask."
        : !available ? "Chat is not available now: see the reason above."
          : chat.pending ? "One question at a time." : "";
      if (note.textContent !== reason) note.textContent = reason;
    };

    const line = (exchange, kind, text) => {
      let node = exchange.querySelector(`.${kind}`);
      if (!node) {
        node = el("p", {class: kind});
        exchange.append(node);
      }
      node.textContent = text;
      return node;
    };

    // The exchange's state, as a label with its icon (the text says it; the icon and the edge colour repeat it).
    const status = (exchange, state_, text) => {
      let node = exchange.querySelector(".status");
      if (node && exchange.dataset.state === state_ && node.textContent === text) return;  // unchanged: left alone
      exchange.dataset.state = state_;
      if (!node) {
        node = el("p", {class: "status"});
        exchange.append(node);
      }
      node.replaceChildren(svgIcon(GLYPHS[state_] || "crit"), text);
    };

    const number = (value) => (Number.isSafeInteger(value) && value >= 0 ? String(value) : "?");
    const seconds = (ms) => (Number.isSafeInteger(ms) && ms >= 0 ? `${(ms / 1000).toFixed(1)} s` : "an unknown time");

    // Which frame an answer describes, and how old it was. Historical unless the server says it was still live when
    // the answer was ready: an answer is never about the scene now. When the frame asked about was no longer live by
    // the time the question could start, the server sent the newest live one instead, and the label says so.
    const label = (document_, exchange_) => {
      const frame = document_.frame;
      if (!frame || typeof frame !== "object") return "";
      const replaced = document_.frame_replaced === true;
      const which = `the frame received at ${clock(frame.ingest_utc)} (stream epoch ${number(frame.stream_epoch)}, `
        + `frame ${number(frame.frame_seq)})`
        + (replaced ? ", sent in place of the frame asked about, which was no longer live:" : ",");
      const age = replaced ? `${seconds(frame.age_ms_when_sent)} old when sent`
        : `${seconds(frame.age_ms_when_asked)} old when asked`;
      if (document_.state !== "answered") return `About ${which} ${age}.`;
      // Part 28: asked again, the card says which picture this result is about: the same (held) one, or a new one.
      const again_ = document_.same_picture === true ? "The same picture again (the held one, not a new picture). "
        : exchange_ && exchange_.dataset.again === "latest" ? "A new picture (the latest), not the one before. " : "";
      const lead = document_.historical === false ? "About" : "Historical: about";
      return `${again_}${lead} ${which} ${age} and `
        + `${seconds(document_.age_ms_when_answered)} old when answered. It describes that frame only, not the scene now.`;
    };

    const numbers = (list, count) => Array.isArray(list) && list.length === count
      && list.every((v) => Number.isFinite(v)) ? list : null;
    const regionText = (region) => {
      const px = numbers(region.pixels, 4);
      const size = numbers(region.source_size, 2);
      const sent = numbers(region.sent_size, 2);
      const from = region.source === "main_stream" ? "the main stream's picture" : "the working picture (no larger one is recorded on this stream)";
      return `Region: recorded pixels ${px ? `${px[0]},${px[1]} to ${px[2]},${px[3]}` : "?"} of ${from}`
        + `${size ? ` (${size[0]} × ${size[1]})` : ""}, cut from that picture and sent as ${sent ? `${sent[0]} × ${sent[1]}` : "?"}. `
        + "It shows no more than was recorded.";
    };

    // Shows a server document on one exchange; true when the exchange is finished.
    const show = (exchange, document_, question) => {
      const state_ = typeof document_.state === "string" ? document_.state : "error";
      if (STATES[state_]) {
        status(exchange, state_, STATES[state_]);
        return false;
      }
      const fixed = document_.kind === "capability";
      if (state_ === "answered" && (fixed || document_.kind === "recorded") && typeof document_.answer === "string") {
        // Part 28: answered from the system's own records, not by the scene model and not from the picture. Shown as
        // text only; it never joins the context sent with a later question about the picture.
        // Beta.2 fix16: or answered by Sentinel's own fixed text about what this chat can do, when the message asked
        // it to do something. Neither the scene model, the picture nor the records were asked, and the card says so
        // in its own words: it is never shown as the model's answer and never joins the context either.
        status(exchange, "answered", fixed
          ? "Answered by Sentinel itself, from fixed text: what this chat can and cannot do. Not from the scene model, the picture or the records. Nothing was changed."
          : "Answered from recorded facts, not from the picture.");
        exchange.dataset.kind = fixed ? "capability" : "recorded";
        line(exchange, "answer", document_.answer.slice(0, 600));
        for (const [name, limit] of [["lines", 16], ["limits", 6]]) {
          const items = Array.isArray(document_[name]) ? document_[name].filter((t) => typeof t === "string") : [];
          let list = exchange.querySelector(`ul.${name}`);
          if (!list) {
            list = el("ul", {class: name});
            exchange.append(list);
          }
          list.replaceChildren(...items.slice(0, limit).map((text) => el("li", {}, [text.slice(0, 500)])));
          list.hidden = !items.length;
        }
        return true;
      }
      if (state_ === "answered" && typeof document_.answer === "string") {
        // Shortened: its time before the next scene check ran out, so it shows its complete sentences and may have
        // said more; what was left unfinished is shown apart, never dropped.
        status(exchange, "answered", document_.shortened === true
          ? "Answered, shortened: it had to stop before the next scene check and may have said more."
          : document_.cut_short === true ? "Answered (cut short at the answer limit)." : "Answered.");
        line(exchange, "answer", document_.answer.slice(0, 1200));
        if (typeof document_.unfinished === "string" && document_.unfinished) {
          line(exchange, "unfinished", `Left unfinished when it stopped: “${document_.unfinished.slice(0, 600)}…”`);
        }
        if (typeof document_.read_as === "string" && document_.read_as) {
          line(exchange, "readas", `Read as a follow-up to your earlier question: “${document_.read_as.slice(0, 400)}”`);
        }
        line(exchange, "frame", label(document_, exchange));
        if (document_.region && typeof document_.region === "object") {
          // Part 28: a region of a held picture. Never part of the context sent with a later question.
          line(exchange, "region", regionText(document_.region));
          return true;
        }
        // the context sent with the next question: the operator's questions and the model's own earlier statements
        // (never a recorded fact); the same question asked again replaces its own earlier entry
        chat.history = chat.history.filter((turn) => turn.question !== question);
        chat.history.push({question, answer: document_.answer.slice(0, 400)});
        chat.history = chat.history.slice(-2);
        return true;
      }
      const reason = typeof document_.reason === "string" ? document_.reason.slice(0, 300)
        : REASONS[state_] || "the question could not be answered";
      status(exchange, TITLES[state_] ? state_ : "error", `${TITLES[state_] || "Error"}: ${reason}.`);
      if (document_.frame) line(exchange, "frame", label(document_, exchange));
      return true;
    };

    // One bounded request; always an object. ``lost`` marks a request that did not get a readable answer.
    // ``given`` (optional): an AbortSignal of the caller's; aborted, the request ends as one that ran out of time.
    const request = async (url, options, ms, given) => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), ms);
      if (given) {
        if (given.aborted) controller.abort();
        else given.addEventListener("abort", () => controller.abort(), {once: true});
      }
      try {
        const response = await fetch(url, {cache: "no-store", credentials: "same-origin", redirect: "error",
          signal: controller.signal, ...options});
        const type = response.headers.get("Content-Type") || "";
        if (!type.startsWith("application/json")) return {state: "error", reason: `HTTP ${response.status}`};
        const text = await response.text();
        if (text.length > 20000) return {state: "error", reason: "the answer was too large"};
        const parsed = JSON.parse(text);
        return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed
          : {state: "error", reason: "the answer was not readable"};
      } catch (error) {
        const reason = error && error.name === "AbortError" ? "no answer in time"
          : error && error.name === "SyntaxError" ? "the answer was not readable" : "the connection failed";
        return {state: "error", reason, lost: true};
      } finally {
        clearTimeout(timer);
      }
    };

    // Part 28. One question to its end on one exchange: a new one, or the same card again ("Analyse again", "Try
    // again", an automatic refresh). ``extra`` is {again: {use, picture}} and/or {auto: true}; ``typed``: the question
    // came from the box, which is cleared once it is taken and gets it back if it ends without an answer. One at a
    // time: chat.pending covers manual and automatic questions alike, so they never overlap. Returns the last
    // document shown.
    const run = async (exchange, question, extra, typed) => {
      chat.pending = true;
      refreshAsk();
      status(exchange, "sending", STATES.sending);
      let shown = {state: "error", reason: "the question could not be sent"};
      try {
        // the question before this one goes with a question of its own only: a card asked again, an automatic
        // refresh or a region is that card's own question, not a follow-up to whatever was asked last
        const before = typed && chat.previous ? {previous: chat.previous} : {};
        let document_ = await request("/chat", {method: "POST", headers: {"Content-Type": "application/json",
          "X-Sentinel-Token": token}, body: JSON.stringify({question, history: chat.history, ...before, ...extra})}, 8000);
        const job = typeof document_.job === "string" && JOB.test(document_.job) ? document_.job : null;
        // Handed over, the box is cleared for the next question; one that was not taken stays in it, and one that
        // ends without an answer (cancelled, busy, ...) comes back into an empty box, to send again without retyping.
        if (typed && (job || document_.kind === "recorded" || document_.kind === "capability")) box.value = "";
        // a follow-up that was read with the request before it ("do it anyway") names nothing by itself: the
        // request stays the one a further follow-up ("yes or no?") belongs to
        if (typed && (job || document_.state === "answered")
          && !(document_.kind === "capability" && document_.followup === true)) chat.previous = question.slice(0, LIMIT);
        const started = performance.now();
        for (;;) {
          shown = document_;
          if (document_.lost && job) {  // a poll that got no answer: the question may still be answered
            status(exchange, "waiting", `No reply from the page server (${document_.reason}); still waiting…`);
          } else if (show(exchange, document_, question)) {
            break;
          } else if (!job) {
            shown = {state: "error", reason: "the answer was not readable"};
            show(exchange, shown, question);
            break;
          }
          if (performance.now() - started > 40000) {
            shown = {state: "timeout", reason: "no answer in time"};
            show(exchange, shown, question);
            break;
          }
          await new Promise((resolve) => setTimeout(resolve, 1000));
          document_ = await request(`/chat/${job}`, {headers: {"X-Sentinel-Token": token}}, 5000);
        }
      } finally {
        if (typed && exchange.dataset.state !== "answered" && !box.value.trim()) box.value = question;
        chat.pending = false;
        actions(exchange, shown);
        refreshAsk();
      }
      return shown;
    };

    // A card run again keeps its earlier results, the newest first, at most EARLIER of them: a bounded card, never an
    // endless list of repeated replies.
    const EARLIER = 4;
    const archive = (exchange) => {
      const answer = exchange.querySelector("p.answer");
      const frame = exchange.querySelector("p.frame");
      if (exchange.dataset.state !== "answered" || !answer) return;
      let earlier = exchange.querySelector("details.earlier");
      if (!earlier) {
        earlier = el("details", {class: "earlier"}, [el("summary", {}, ["Earlier results"]), el("ul", {})]);
        exchange.append(earlier);
      }
      const list = earlier.querySelector("ul");
      list.prepend(el("li", {}, [`${answer.textContent.slice(0, 300)} — ${frame ? frame.textContent.slice(0, 300) : ""}`]));
      while (list.children.length > EARLIER) list.lastElementChild.remove();
      earlier.querySelector("summary").textContent = `Earlier results (${list.children.length}, newest first)`;
      for (const name of ["unfinished", "readas"]) {
        const stale = exchange.querySelector(`p.${name}`);
        if (stale) stale.remove();
      }
    };

    // The card's own controls once a question about the picture has ended: answered, "Analyse again" on the same
    // (held) picture or on the latest one, and automatic refresh; not answered, "Try again" without retyping.
    const AUTO_MIN = Number(chatForm.dataset.autoMin) || 15;
    const AUTO_MAX = Number(chatForm.dataset.autoMax) || 120;
    const AUTO_DEFAULT = Number(chatForm.dataset.autoDefault) || 30;
    const auto = {exchange: null, every: 0, wait: 0, timer: null};
    const actions = (exchange, document_) => {
      if (exchange.dataset.kind === "recorded" || exchange.dataset.kind === "capability"
        || exchange.dataset.kind === "scan" || !exchange.isConnected) return;
      if (exchange.dataset.region) {  // a region of a held picture: only "Try again" on that same region
        let row = exchange.querySelector("div.again");
        if (exchange.dataset.state === "answered" || document_.state === "picture_expired") {
          if (row) row.remove();
          return;
        }
        if (!row) {
          row = el("div", {class: "again"});
          exchange.append(row);
        }
        row.replaceChildren(el("button", {type: "button", class: "ghost", "data-again": "region"}, ["Try again"]));
        return;
      }
      const answered = exchange.dataset.state === "answered";
      if (typeof document_.picture === "string" && JOB.test(document_.picture)) exchange.dataset.picture = document_.picture;
      else if (document_.state === "picture_expired") delete exchange.dataset.picture;
      let row = exchange.querySelector("div.again");
      if (!row) {
        row = el("div", {class: "again"});
        exchange.append(row);
      }
      const button = (use, text) => el("button", {type: "button", class: "ghost", "data-again": use}, [text]);
      const items = [];
      if (answered) {
        items.push(el("span", {class: "muted"}, ["Analyse again:"]));
        if (exchange.dataset.picture) items.push(button("same", "Same picture"));
        items.push(button("latest", "Latest picture"));
      } else {
        items.push(button("latest", document_.state === "picture_expired" ? "Use the latest picture" : "Try again"));
      }
      row.replaceChildren(...items);
      // the automatic refresh's line: running or paused with Stop; off with its interval and Start (answered cards
      // only); and, off, why it last stopped, which stays on the card whatever state it is in
      let line_ = exchange.querySelector("div.autorow");
      const stopped = exchange.dataset.autoNote || "";
      if (auto.exchange !== exchange && !answered && !stopped) {
        if (line_) line_.remove();
        return;
      }
      if (!line_) {
        line_ = el("div", {class: "autorow"});
        exchange.append(line_);
      }
      if (auto.exchange === exchange) {
        if (!line_.querySelector("button[data-auto=stop]")) {
          line_.replaceChildren(el("span", {class: "auto-state", role: "status"}, [""]),
            el("button", {type: "button", class: "ghost", "data-auto": "stop"}, ["Stop"]));
        }
      } else if (!answered) {
        line_.replaceChildren(el("span", {class: "auto-state", role: "status"}, [stopped]));
      } else {
        if (!line_.querySelector("select")) {
          const select = el("select", {class: "auto-every", "aria-label": "Seconds between automatic refreshes"});
          for (const seconds of [...new Set([AUTO_MIN, AUTO_DEFAULT, 60, AUTO_MAX])].filter(
            (n) => n >= AUTO_MIN && n <= AUTO_MAX).sort((x, y) => x - y)) {
            const option = el("option", {value: String(seconds)}, [`${seconds} s`]);
            if (seconds === AUTO_DEFAULT) option.selected = true;
            select.append(option);
          }
          line_.replaceChildren(el("span", {class: "muted"}, ["Auto-refresh (off): every"]),
            el("span", {class: "pick"}, [select]),
            el("button", {type: "button", class: "ghost", "data-auto": "start"}, ["Start"]),
            el("span", {class: "auto-state", role: "status"}, [""]));
        }
        autoSay(exchange, stopped);
      }
    };

    const again = (exchange, use, automatic) => {
      if (use === "region") {
        return run(exchange, exchange.dataset.question || "", {region: JSON.parse(exchange.dataset.region), history: []},
          false);
      }
      const extra = {again: use === "same" ? {use: "same", picture: exchange.dataset.picture} : {use: "latest"}};
      if (automatic) extra.auto = true;
      exchange.dataset.again = use;
      archive(exchange);
      return run(exchange, exchange.dataset.question || "", extra, false);
    };

    // Automatic refresh (part 28): off until started on one answered card; one cycle at a time, the next scheduled
    // only when the last has ended (no backlog); each cycle asks about the latest picture and updates that card in
    // place. It sends nothing while this tab is hidden, the page is not current, the camera is not fresh, chat is
    // paused or a question is being answered, and says why; busy answers back off up to AUTO_MAX; it stops, saying
    // so, on Stop, a restarted runtime, a closed card, or chat off or refused.
    const autoSay = (exchange, text) => {
      const node = exchange.querySelector(".auto-state");
      if (node && node.textContent !== text) node.textContent = text;
    };
    const stopAuto = (why) => {
      const exchange = auto.exchange;
      if (!exchange) return;
      clearTimeout(auto.timer);
      auto.exchange = null;
      auto.timer = null;
      exchange.dataset.auto = "off";
      exchange.dataset.autoNote = why;
      if (exchange.isConnected) {
        const line_ = exchange.querySelector("div.autorow");
        if (line_) line_.replaceChildren();
        actions(exchange, {state: exchange.dataset.state});
        refreshAsk();
      }
    };
    const pauseReason = () => {
      if (document.hidden) return "this tab is hidden";
      if (!(Number.isFinite(state.currentUntil) && performance.now() < state.currentUntil)) return "this page is not current";
      const row = document.querySelector("[data-chat-state]");
      if (row && row.dataset.chatState === "paused") return "chat is paused by the runtime (the Ask panel says why)";
      if (row && row.dataset.video && row.dataset.video !== "fresh") {
        return `the camera is ${row.dataset.video === "unknown" ? "not reporting" : row.dataset.video}`;
      }
      if (chat.pending) return "a question is being answered";
      return "";
    };
    const tick = async () => {
      const exchange = auto.exchange;
      if (!exchange) return;
      if (!exchange.isConnected) {
        stopAuto("");
        return;
      }
      if (state.instance !== servedBy) {
        stopAuto("Auto-refresh stopped: the runtime restarted.");
        return;
      }
      const now = chatState();
      if (now === "off" || now === "unavailable") {
        stopAuto(`Auto-refresh stopped: chat is ${now}.`);
        return;
      }
      const reason = pauseReason();
      if (reason) {
        exchange.dataset.auto = "paused";
        autoSay(exchange, `Auto-refresh paused: ${reason}. Nothing is sent meanwhile.`);
        auto.timer = setTimeout(tick, 1000);
        return;
      }
      exchange.dataset.auto = "running";
      autoSay(exchange, "Auto-refresh running: refreshing now…");
      const document_ = await again(exchange, "latest", true);
      if (auto.exchange !== exchange) return;  // stopped meanwhile
      const ended = typeof document_.state === "string" ? document_.state : "error";
      if (["off", "unavailable", "refused", "invalid", "unknown"].includes(ended)) {
        stopAuto(`Auto-refresh stopped: the last refresh was not accepted (${TITLES[ended] || ended}).`);
        return;
      }
      const backoff = ended !== "answered";
      auto.wait = backoff ? Math.min(AUTO_MAX, Math.max(auto.every, auto.wait * 2)) : auto.every;
      exchange.dataset.auto = "running";
      autoSay(exchange, `Auto-refresh running: every ${auto.every} s`
        + (backoff ? `; the last one was not answered, so the next try is in ${auto.wait} s.` : "."));
      auto.timer = setTimeout(tick, auto.wait * 1000);
    };
    const startAuto = (exchange) => {
      stopAuto("Auto-refresh stopped here: it was started on another question.");
      const select = exchange.querySelector("select.auto-every");
      const every = Math.min(AUTO_MAX, Math.max(AUTO_MIN, Number(select && select.value) || AUTO_DEFAULT));
      Object.assign(auto, {exchange, every, wait: every});
      delete exchange.dataset.autoNote;
      exchange.dataset.auto = "running";
      actions(exchange, {state: exchange.dataset.state});
      autoSay(exchange, `Auto-refresh running: every ${every} s.`);
      auto.timer = setTimeout(tick, every * 1000);
    };

    log.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-again], button[data-auto]");
      const exchange = button && button.closest("li.exchange");
      if (!button || button.disabled || !exchange) return;
      if (button.dataset.auto === "stop") stopAuto("Auto-refresh stopped.");
      else if (button.dataset.auto === "start") startAuto(exchange);
      else if (!chat.pending) {  // one at a time: a second click is nothing
        showFromStart(exchange);
        again(exchange, button.dataset.again, false);
      }
    });

    chatForm.addEventListener("submit", (event) => {
      event.preventDefault();
      refreshAsk();
      if (ask.disabled) return;
      const question = box.value.trim();
      const exchange = el("li", {class: "exchange", "data-question": question},
        [el("p", {class: "question"}, [question])]);
      appendExchange(exchange);
      run(exchange, question, {}, true);
    });
    // ---------------------------------------------------------------- part 28: zoom into a region, scan the room
    //
    // "Zoom" holds the newest live frame on the device (POST /chat/hold) and shows that held picture here; the viewer
    // drags a rectangle on it (or uses the arrow keys, the numbers, or a tracked person's own box) and asks about it.
    // The server cuts the rectangle from the held frame's recorded pixels: nothing is magnified in the browser, and
    // no coordinates are ever guessed. "Scan" asks about the held picture's four overlapping parts in turn, each as
    // its own question through every usual limit, on one card that says what was and was not analysed.
    const zoomOpen = document.getElementById("zoom-open");
    const scanOpen = document.getElementById("scan-open");
    const zoomPanel = document.getElementById("zoom-panel");
    if (zoomOpen && scanOpen && zoomPanel) {
      const surface = document.getElementById("zoom-surface");
      const canvas = document.getElementById("zoom-canvas");
      const marker = document.getElementById("zoom-box");
      const zoomNote = document.getElementById("zoom-note");
      const zoomAsk = document.getElementById("zoom-ask");
      const sizeNote = document.getElementById("zoom-size");
      const inputs = ["x1", "y1", "x2", "y2"].map((name) => document.getElementById(`zoom-${name}`));
      // ``unset``: why the four numbers are not the region (while they are being typed), or "" when they are.
      // ``loading``: the one held picture on its way (being held on the device, fetched and decoded), or null. While
      // it is set, Zoom and Scan stay off, through the page's own updates too (refreshZoom), so a second picture is
      // never asked for beside it. Closing the panel gives it up there and then (dropLoad), which also frees the
      // controls; whatever arrives for it afterwards is no longer the picture being waited for and changes nothing.
      const zoom = {pin: null, box: null, drag: null, unset: "", loading: null};
      const PICTURE_MS = 8000;  // the held picture is fetched and decoded within this, or it is given up
      const RESTARTED = "The runtime restarted while the held picture was on its way, so it is not shown.";
      const headers = {"Content-Type": "application/json", "X-Sentinel-Token": token};
      const sayZoom = (text) => {
        if (zoomNote.textContent !== text) zoomNote.textContent = text;
      };
      const clamp = (v) => Math.min(1, Math.max(0, v));
      const pixels = () => {  // the selection in the source's whole pixels, as the server maps it
        const [w, h] = zoom.pin.source_size;
        const [x1, y1, x2, y2] = zoom.box;
        return [Math.min(w - 1, Math.floor(x1 * w)), Math.min(h - 1, Math.floor(y1 * h)),
          Math.min(w, Math.ceil(x2 * w)), Math.min(h, Math.ceil(y2 * h))];
      };
      const saySize = (text) => {
        if (sizeNote.textContent !== text) sizeNote.textContent = text;
      };
      // Draws the region. ``write``: the region was set on the picture (a drag, the arrow keys, a tracked person's
      // box), so the four numbers follow it, all of them. Otherwise the numbers are left alone: they are the viewer's
      // own text while typed, and a field is never rewritten under them, by this or by the page's updates.
      const drawBox = (write) => {
        const usable = !!zoom.box && zoom.box[2] > zoom.box[0] && zoom.box[3] > zoom.box[1];
        marker.hidden = !usable;
        if (write) {
          zoom.unset = "";
          inputs.forEach((input, i) => {
            input.value = usable ? String(Math.round(zoom.box[i] * 100)) : "";
            input.removeAttribute("aria-invalid");
          });
        }
        let enough = false;
        if (usable) {
          const [x1, y1, x2, y2] = zoom.box;
          Object.assign(marker.style, {left: `${x1 * 100}%`, top: `${y1 * 100}%`, width: `${(x2 - x1) * 100}%`,
            height: `${(y2 - y1) * 100}%`});
          const [px1, py1, px2, py2] = pixels();
          const w = px2 - px1;
          const h = py2 - py1;
          enough = w >= zoom.pin.min_px && h >= zoom.pin.min_px;
          const from = zoom.pin.source === "main_stream" ? "main stream" : "working picture";
          if (!zoom.unset) {
            saySize(enough ? `${w} × ${h} recorded pixels (${from}).`
              : `${w} × ${h} recorded pixels: too small to analyse (at least ${zoom.pin.min_px} on a side).`);
          }
        } else if (!zoom.unset) {
          saySize("Drag on the picture to select a region.");
        }
        if (zoom.unset) saySize(zoom.unset);
        zoomAsk.disabled = !enough || !!zoom.unset || chat.pending;  // never asked while the numbers are not the region
      };
      const setBox = (box) => {
        zoom.box = [clamp(Math.min(box[0], box[2])), clamp(Math.min(box[1], box[3])),
          clamp(Math.max(box[0], box[2])), clamp(Math.max(box[1], box[3]))];
        drawBox(true);
      };
      // The four numbers as typed: each edge's fraction (NaN for a field that is empty or not from 0 to 100), and
      // which fields keep them from being a region (not a number, or left not below right, top not below bottom).
      const typedBox = () => {
        const values = inputs.map((input) => {
          const text = input.value.trim();
          const value = text === "" ? NaN : Number(text);
          return Number.isFinite(value) && value >= 0 && value <= 100 ? value / 100 : NaN;
        });
        const bad = values.map((value) => Number.isNaN(value));
        if (!bad[0] && !bad[2] && values[0] >= values[2]) bad[0] = bad[2] = true;
        if (!bad[1] && !bad[3] && values[1] >= values[3]) bad[1] = bad[3] = true;
        return {values, bad};
      };
      const dropLoad = () => {  // the picture on its way, if there is one, is no longer wanted
        const load = zoom.loading;
        if (!load) return;
        zoom.loading = null;
        load.controller.abort();  // its request (the hold, or the picture) ends here
        refreshAsk();
      };
      const closeZoom = (text) => {
        dropLoad();
        zoomPanel.hidden = true;
        zoom.pin = null;
        zoom.box = null;
        zoom.unset = "";
        canvas.width = canvas.height = 0;  // the held picture is not kept in this page either
        sayZoom(text || "");
      };
      // Holds the newest live frame: the held document, or (as text) why no picture was held. It says nothing on
      // the page itself: its caller does, if the answer is still the one it waits for. ``given``: a signal that
      // ends the request when the picture is given up, so that the next hold is not sent beside it.
      const hold = async (given) => {
        const held = await request("/chat/hold", {method: "POST", headers, body: "{}"}, 8000, given);
        if (held.state !== "held" || typeof held.picture !== "string" || !JOB.test(held.picture)
            || !numbers(held.source_size, 2) || !numbers(held.shown_size, 2)) {
          return `No picture was held: ${typeof held.reason === "string" ? held.reason.slice(0, 200) : "the request failed"}.`;
        }
        return held;
      };
      const discard = (bitmap) => {
        if (bitmap && typeof bitmap.close === "function") bitmap.close();
      };
      // The held picture, decoded, or null. It ends within PICTURE_MS, fetching and decoding together, and at once
      // when ``controller`` is aborted (the picture was given up); one decoded after that is closed, not kept.
      const heldBitmap = async (picture, controller) => {
        let timer = null;
        const over = new Promise((resolve) => {
          controller.signal.addEventListener("abort", () => resolve(null), {once: true});
          timer = setTimeout(() => controller.abort(), PICTURE_MS);
        });
        const made = (async () => {
          try {
            const response = await fetch(`/chat/picture/${picture}`, {cache: "no-store", credentials: "same-origin",
              redirect: "error", signal: controller.signal, headers: {"X-Sentinel-Token": token}});
            return response.ok ? await createImageBitmap(await response.blob()) : null;
          } catch (error) {
            return null;
          }
        })();
        const bitmap = await Promise.race([made, over]);
        clearTimeout(timer);
        if (!bitmap) made.then(discard);
        return bitmap;
      };
      const facts = (held) => `the frame received at ${clock(held.frame && held.frame.ingest_utc)} `
        + `(stream epoch ${number(held.frame && held.frame.stream_epoch)}, frame ${number(held.frame && held.frame.frame_seq)})`;

      zoomOpen.addEventListener("click", async () => {
        if (zoomOpen.disabled || zoom.loading || chat.pending) return;
        const load = {controller: new AbortController()};
        zoom.loading = load;
        refreshAsk();  // Zoom and Scan are off from here until this picture is shown or given up
        try {
          sayZoom("Holding the newest picture…");
          const held = await hold(load.controller.signal);
          if (zoom.loading !== load) return;  // given up meanwhile (the panel was closed): nothing of it is shown
          if (typeof held === "string" || state.instance !== servedBy) {
            sayZoom(typeof held === "string" ? held : RESTARTED);
            return;
          }
          const bitmap = await heldBitmap(held.picture, load.controller);
          if (zoom.loading !== load || state.instance !== servedBy) {
            discard(bitmap);  // given up, or the runtime restarted: what is shown stays as it is
            if (zoom.loading === load) sayZoom(RESTARTED);
            return;
          }
          if (!bitmap) {
            sayZoom("The held picture could not be shown, so no region can be selected.");
            return;
          }
          zoom.pin = held;
          canvas.width = bitmap.width;
          canvas.height = bitmap.height;
          canvas.getContext("2d").drawImage(bitmap, 0, 0);
          discard(bitmap);  // drawn: the canvas is the page's only copy
          document.getElementById("zoom-facts").textContent = `Held picture: ${facts(held)}, kept for at most `
            + `${number(held.keep_s)} s. A region is cut from ${held.source === "main_stream" ? "the main stream's picture"
              : "the working picture"} (${held.source_size[0]} × ${held.source_size[1]} recorded pixels).`;
          const people = document.getElementById("zoom-people");
          people.replaceChildren(...(Array.isArray(held.people) ? held.people : []).filter((p) => p && numbers(p.box, 4))
            .slice(0, 8).map((p) => el("button", {type: "button", class: "ghost", "data-track-box": JSON.stringify(p.box)},
              [`Track ${number(p.track_id)} (the tracker's box)`])));
          zoom.box = null;
          zoomPanel.hidden = false;
          sayZoom("");
          drawBox(true);  // nothing selected yet: the four numbers are empty
          surface.focus();
        } finally {
          if (zoom.loading === load) {  // still this picture's turn: it ends here (given up, dropLoad ended it)
            zoom.loading = null;
            refreshAsk();
          }
        }
      });
      const at = (event) => {
        const rect = surface.getBoundingClientRect();
        return [clamp((event.clientX - rect.left) / rect.width), clamp((event.clientY - rect.top) / rect.height)];
      };
      surface.addEventListener("pointerdown", (event) => {
        if (!zoom.pin) return;
        zoom.drag = at(event);
        surface.setPointerCapture(event.pointerId);
        setBox([...zoom.drag, ...zoom.drag]);
        event.preventDefault();
      });
      surface.addEventListener("pointermove", (event) => {
        if (zoom.drag) setBox([...zoom.drag, ...at(event)]);
      });
      for (const name of ["pointerup", "pointercancel"]) {
        surface.addEventListener(name, () => { zoom.drag = null; });
      }
      surface.addEventListener("keydown", (event) => {  // the keyboard's way: arrows move, Shift+arrows resize
        const step = {ArrowLeft: [-0.02, 0], ArrowRight: [0.02, 0], ArrowUp: [0, -0.02], ArrowDown: [0, 0.02]}[event.key];
        if (!step || !zoom.pin) return;
        event.preventDefault();
        const [x1, y1, x2, y2] = zoom.box || [0.35, 0.35, 0.65, 0.65];
        if (event.shiftKey) setBox([x1, y1, clamp(x2 + step[0]), clamp(y2 + step[1])]);
        else {
          const dx = Math.min(1 - x2, Math.max(-x1, step[0]));
          const dy = Math.min(1 - y2, Math.max(-y1, step[1]));
          setBox([x1 + dx, y1 + dy, x2 + dx, y2 + dy]);
        }
      });
      // Typing a number. The four fields become the region only when they are one together, exactly as shown: no
      // edge is swapped with its opposite, no field is rewritten, and the edges that were not edited keep the numbers
      // they show. Until then (a first digit, a cleared field) the marked region stays as it was and cannot be asked
      // about, so what is asked is always what the numbers say.
      inputs.forEach((input) => input.addEventListener("input", () => {
        if (!zoom.pin) return;
        const {values, bad} = typedBox();
        inputs.forEach((item, i) => {
          if (bad[i]) item.setAttribute("aria-invalid", "true");
          else item.removeAttribute("aria-invalid");
        });
        if (bad.some(Boolean)) {
          zoom.unset = "These numbers are not a region yet (each from 0 to 100, left below right, top below bottom): "
            + "nothing changes and nothing can be asked until they are.";
        } else {
          zoom.unset = "";
          zoom.box = values;
        }
        drawBox(false);
      }));
      zoomPanel.addEventListener("click", (event) => {
        const person = event.target.closest("button[data-track-box]");
        if (person && zoom.pin) setBox(JSON.parse(person.dataset.trackBox));
      });
      document.getElementById("zoom-cancel").addEventListener("click", () => closeZoom("Cancelled: nothing was asked."));
      zoomAsk.addEventListener("click", () => {
        if (zoomAsk.disabled || !zoom.pin || !zoom.box || zoom.unset || chat.pending) return;
        const typed = box.value.trim();
        const question = typed && typed.length <= LIMIT ? typed : "Describe this area.";
        const region = {picture: zoom.pin.picture, box: zoom.box.map((v) => Math.round(v * 1e6) / 1e6)};
        const exchange = el("li", {class: "exchange", "data-question": question, "data-region": JSON.stringify(region)},
          [el("p", {class: "question"}, [`${question} (a selected region of the held picture)`])]);
        appendExchange(exchange);
        closeZoom("");
        run(exchange, question, {region, history: []}, !!typed && question === typed);
      });

      // One question to its end without a card of its own (the scan's tiles); the last document.
      const askOnce = async (payload, limitMs) => {
        let document_ = await request("/chat", {method: "POST", headers, body: JSON.stringify(payload)}, 8000);
        const job = typeof document_.job === "string" && JOB.test(document_.job) ? document_.job : null;
        const started = performance.now();
        while (job && STATES[document_.state] || (document_.lost && job)) {
          if (performance.now() - started > limitMs) return {state: "timeout", reason: "no answer in time"};
          await new Promise((resolve) => setTimeout(resolve, 1000));
          document_ = await request(`/chat/${job}`, {headers: {"X-Sentinel-Token": token}}, 5000);
        }
        return document_;
      };
      const SCAN_QUESTION = "Describe what is visible in this part of the picture.";
      const SCAN_LIMIT_MS = (Number(chatForm.dataset.scanDeadline) || 120) * 1000;
      scanOpen.addEventListener("click", async () => {
        if (scanOpen.disabled || chat.pending || zoom.loading) return;
        chat.pending = true;  // the whole scan is one piece of work: no other question, manual or automatic, meanwhile
        refreshAsk();
        sayZoom("Holding the newest picture…");
        const answer = await hold();
        const held = typeof answer === "string" ? null : answer;
        if (!held) sayZoom(answer);
        const tiles = held && Array.isArray(held.tiles) ? held.tiles.filter((t) => t && typeof t.name === "string"
          && numbers(t.box, 4)).slice(0, 4) : [];
        if (!held || !tiles.length) {
          chat.pending = false;
          refreshAsk();
          return;
        }
        sayZoom("");
        const list = el("ul", {class: "lines tiles"});
        const stop = el("button", {type: "button", class: "ghost", "data-scan": "stop"}, ["Stop the scan"]);
        const exchange = el("li", {class: "exchange", "data-kind": "scan"},
          [el("p", {class: "question"}, ["Scan of the visible room (one held picture, four overlapping parts)"]), list,
            el("div", {class: "again"}, [stop])]);
        appendExchange(exchange);
        const rows = tiles.map((tile) => {
          const row = el("li", {"data-tile": tile.name, "data-state": "waiting"}, [`${tile.name}: waiting…`]);
          list.append(row);
          return row;
        });
        let stopped = "";
        stop.addEventListener("click", () => { stopped = "stopped by you"; });
        status(exchange, "answering", `Scanning ${facts(held)}: one part at a time; monitoring comes first…`);
        const began = performance.now();
        let analysed = 0;
        for (let i = 0; i < tiles.length; i += 1) {
          const row = rows[i];
          let result = null;
          while (!stopped && !result) {
            if (!exchange.isConnected) stopped = "the card was closed";
            else if (performance.now() - began > SCAN_LIMIT_MS) stopped = "the scan's time ran out";
            else if (state.instance !== servedBy) stopped = "the runtime restarted";
            else if (["off", "unavailable"].includes(chatState())) stopped = `chat is ${chatState()}`;
            if (stopped) break;
            if (chatState() !== "available") {  // paused by the runtime: wait, sending nothing
              row.textContent = `${tiles[i].name}: waiting (chat is paused by the runtime)…`;
              await new Promise((resolve) => setTimeout(resolve, 1000));
              continue;
            }
            row.textContent = `${tiles[i].name}: asking…`;
            const document_ = await askOnce({question: SCAN_QUESTION, region: {picture: held.picture,
              box: tiles[i].box, tile: tiles[i].name}}, 40000);
            if (document_.state === "busy" || document_.state === "paused") {
              row.textContent = `${tiles[i].name}: waiting for its turn (${String(document_.reason || "busy").slice(0, 120)})…`;
              await new Promise((resolve) => setTimeout(resolve, 1500));
            } else {
              result = document_;
            }
          }
          if (!result) break;  // stopped before this part was asked; a part already answered is still shown
          if (result.state === "answered" && typeof result.answer === "string") {
            analysed += 1;
            row.dataset.state = "answered";
            const px = result.region && numbers(result.region.pixels, 4);
            row.textContent = `${tiles[i].name}${px ? ` (recorded pixels ${px[0]},${px[1]} to ${px[2]},${px[3]})` : ""}: `
              + result.answer.slice(0, 600);
          } else {
            row.dataset.state = "failed";
            row.textContent = `${tiles[i].name}: not analysed (${String(result.reason || result.state || "no answer").slice(0, 200)}).`;
            if (result.state === "picture_expired") stopped = "the held picture is gone";
          }
          if (stopped) break;
        }
        for (const row of rows) {
          if (row.dataset.state === "waiting") {
            row.dataset.state = "skipped";
            row.textContent = `${row.dataset.tile}: not analysed (${stopped || "the scan ended"}).`;
          }
        }
        stop.remove();
        status(exchange, analysed ? "answered" : "cancelled", `Scan ended: ${analysed} of ${tiles.length} parts analysed`
          + `${stopped ? ` (${stopped})` : ""}.`);
        line(exchange, "frame", `Historical: about ${facts(held)}, one held picture. Each part was asked about by itself; `
          + "nothing here combines them. It covers what the camera saw in that picture: not areas out of view, and not "
          + "a camera movement.");
        chat.pending = false;
        refreshAsk();
      });
      const refreshZoom = () => {
        const off = chat.pending || !!zoom.loading || chatState() !== "available" || state.instance !== servedBy;
        zoomOpen.disabled = off;
        scanOpen.disabled = off;
        if (zoom.pin) drawBox(false);  // the Ask button only: a number being typed is left as it is
      };
      const refreshAskBefore = refreshAsk;
      refreshAsk = () => {
        refreshAskBefore();
        refreshZoom();
      };
    }

    box.addEventListener("input", () => refreshAsk());
    refreshAsk();
  }

  // ------------------------------------------------------------------ the Ask panel's information (part 35)

  // The ⓘ key beside the Ask heading opens the panel's explanations: while a mouse or a pen is over the key or the
  // card (a short delay lets it cross the gap between them), while the key has keyboard focus, and after a click or a
  // tap, which keeps the card open until a second click or tap, Escape, a press elsewhere or focus moving away. Escape
  // and a second press keep it closed until the pointer comes back or the key is focused again. Only the wrapper's
  // own attributes change: the runtime's reason inside is a region that updates refresh in place, so the card stays.
  const about = document.getElementById("chat-about");
  const aboutKey = document.getElementById("chat-info");
  if (about && aboutKey) {
    const by = {hover: false, focus: false, press: false, closed: false};
    let leaving = 0;
    const isOpen = () => about.hasAttribute("data-open");
    const settle = () => {
      clearTimeout(leaving);
      const open = !by.closed && (by.press || by.hover || by.focus);
      if (open === isOpen()) return;
      about.toggleAttribute("data-open", open);
      aboutKey.setAttribute("aria-expanded", open ? "true" : "false");
    };
    about.addEventListener("pointerenter", (event) => {
      if (event.pointerType === "touch") return;  // a tap is a press: hovering is for a mouse or a pen
      by.hover = true;
      by.closed = false;
      settle();
    });
    about.addEventListener("pointerleave", (event) => {
      if (event.pointerType === "touch") return;
      by.hover = false;
      clearTimeout(leaving);
      leaving = setTimeout(settle, 300);
    });
    const keyboardFocus = () => {  // a click or a tap that focuses the key is a press, not keyboard focus
      try {
        return aboutKey.matches(":focus-visible");
      } catch (error) {
        return true;
      }
    };
    aboutKey.addEventListener("focus", () => {
      by.focus = keyboardFocus();
      by.closed = false;
      settle();
    });
    about.addEventListener("focusout", (event) => {
      const to = event.relatedTarget instanceof Node ? event.relatedTarget : null;
      if (to && about.contains(to)) return;
      by.focus = false;
      // Focus moving on to another control ends a press too; focus going nowhere (a press on the card's own text,
      // or on the page around it, which the press below handles) does not.
      if (to) by.press = false;
      settle();
    });
    aboutKey.addEventListener("click", () => {
      const close = isOpen() && by.press;  // opened by hover or focus, a press keeps it open; pressed open, it closes
      by.press = !close;
      by.closed = close;
      settle();
    });
    document.addEventListener("pointerdown", (event) => {
      if (!isOpen() || about.contains(event.target)) return;
      by.press = false;
      by.hover = false;
      by.closed = true;
      settle();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !isOpen()) return;
      event.stopImmediatePropagation();  // Escape closes the card only, not the focus view or the drawer behind it
      by.press = false;
      by.closed = true;
      settle();
    });
  }

  // ------------------------------------------------------------------ feature controls (D99)

  // The operator's key is kept in this closure only: never in storage, a region, the address or a log; reloading the
  // page forgets it, and so does a runtime restart (its key is new). A switch can be used only while the key is
  // unlocked, this page is current (a stale page never acts on what it last saw), the runtime accepts changes and the
  // feature is switchable; one request at a time. The switches show the REQUESTED state; the actual state is the
  // server's, in the region, and updates with the page.
  const unlockForm = document.getElementById("controls-unlock");
  if (unlockForm) {
    const keyBox = document.getElementById("control-key");
    const unlocked = document.getElementById("controls-unlocked");
    const lock = document.getElementById("controls-lock");
    const note = document.getElementById("controls-note");
    const panel = document.querySelector('[data-region="features"]');
    const KEY = /^[A-Za-z2-7\s-]{24,40}$/;
    const ctl = {key: null, servedBy: null, sending: false, feature: null};
    const tell = (text) => {
      if (note.textContent !== text) note.textContent = text;
    };
    const meta = () => panel && panel.querySelector(".fmeta");
    const current = () => Number.isFinite(state.currentUntil) && performance.now() < state.currentUntil;
    const forget = (why) => {
      ctl.key = null;
      ctl.servedBy = null;
      if (why) tell(why);
    };
    const pageToken = () => state.token || unlockForm.dataset.token || "";

    refreshControls = () => {  // declared at the top, so that updates can call it
      const m = meta();
      const enabled = !!m && m.dataset.controls === "on";
      const accepting = !!m && m.dataset.accepting === "1";
      if (ctl.key && ctl.servedBy !== state.instance) {
        forget("The runtime restarted after these controls were unlocked: unlock them again with its new key.");
      }
      unlockForm.hidden = !enabled || !!ctl.key;
      unlocked.hidden = !enabled || !ctl.key;
      const live = current();
      for (const button of panel ? panel.querySelectorAll("button.switch") : []) {
        button.disabled = !(ctl.key && enabled && accepting && live && button.dataset.allowed === "1" && !ctl.sending);
        busy(button, ctl.sending && button.dataset.feature === ctl.feature);  // again after an update re-renders it
      }
      if (ctl.key && enabled && !live) tell("This page is not current: the switches wait for a current update.");
      else if (ctl.key && enabled && !accepting) tell("The runtime accepts changes only while it is running.");
      else if (ctl.key && note.dataset.stale === "1") tell("");
      note.dataset.stale = ctl.key && enabled && (!live || !accepting) ? "1" : "0";
    };

    const post = async (url, body, key, most) => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 8000);
      try {
        const response = await fetch(url, {method: "POST", cache: "no-store", credentials: "same-origin",
          redirect: "error", signal: controller.signal, body: JSON.stringify(body),
          headers: {"Content-Type": "application/json", "X-Sentinel-Token": pageToken(), "X-Sentinel-Control": key}});
        const type = response.headers.get("Content-Type") || "";
        const text = type.startsWith("application/json") ? await response.text() : "";
        const parsed = text && text.length < (most || 4000) ? JSON.parse(text) : null;
        return {status: response.status, doc: parsed && typeof parsed === "object" ? parsed : {}};
      } catch (error) {
        return {status: 0, doc: {reason: error && error.name === "AbortError" ? "no answer in time"
          : "the connection failed"}};
      } finally {
        clearTimeout(timer);
      }
    };
    const reason = (doc) => (typeof doc.reason === "string" ? doc.reason.slice(0, 200) : "");
    // the key, only while it is this runtime's, and the same POST (beta.2 S3: the zone editor's save)
    operator = {key: () => (ctl.key && ctl.servedBy === state.instance ? ctl.key : null), post};

    unlockForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const key = keyBox.value.trim();
      if (!KEY.test(key)) {
        tell("That is not a control key: six groups of four letters and digits.");
        return;
      }
      tell("Checking the key…");
      const submit = unlockForm.querySelector("button[type=submit]");
      busy(submit, true);
      const {status, doc} = await post("/features/unlock", {}, key);
      busy(submit, false);
      if (status === 200 && doc.state === "unlocked") {
        ctl.key = key;
        ctl.servedBy = state.instance;
        keyBox.value = "";
        tell("Unlocked. A switch asks the runtime for a change; the actual state below follows from the runtime.");
      } else {
        tell(status === 0 ? `Not checked: ${reason(doc)}.` : `Not unlocked: ${reason(doc) || `HTTP ${status}`}.`);
      }
      refreshControls();
    });
    lock.addEventListener("click", () => {
      forget("Locked: the key is forgotten in this tab.");
      refreshControls();
      keyBox.focus();
    });
    if (panel) {
      panel.addEventListener("click", async (event) => {
        const button = event.target.closest("button.switch");
        if (!button || button.disabled || !ctl.key) return;
        refreshControls();
        if (button.disabled) return;
        const feature = button.dataset.feature;
        const want = button.dataset.want;
        if (!/^[a-z_]{1,20}$/.test(feature) || (want !== "on" && want !== "off")) return;
        ctl.sending = true;
        ctl.feature = feature;
        refreshControls();
        tell(`Asking the runtime to turn ${want} ${feature.replace("_", " ")}…`);
        const {status, doc} = await post("/features", {feature, state: want}, ctl.key);
        ctl.sending = false;
        ctl.feature = null;
        if (status === 202) tell(`Requested: ${feature.replace("_", " ")} ${want} (change ${doc.change}). The actual `
          + "state below follows when the runtime applies it.");
        else if (status === 200) tell(`Already requested: ${feature.replace("_", " ")} ${want}.`);
        else if (status === 403 && doc.state === "refused" && /key/.test(reason(doc))) {
          forget("The key was refused (the runtime may have restarted): unlock again with its key.");
        } else tell(`Not changed: ${reason(doc) || (status ? `HTTP ${status}` : "no answer")}.`);
        refreshControls();
        if (status === 202) schedule(250);  // show the actual state soon
      });
    }
    setInterval(refreshControls, 1000);  // a page that stops being current disables the switches by itself
    refreshControls();
  }

  // ------------------------------------------------------------------ appearance (D96): applied in place, saved here

  const STORE = "sentinel.appearance";
  const PALETTES = (root.dataset.palettes || "").split(" ").filter(Boolean);

  function readSaved() {
    try {
      const saved = JSON.parse(window.localStorage.getItem(STORE) || "null");
      return saved && typeof saved === "object" && !Array.isArray(saved) ? saved : {};
    } catch (error) {
      return {};  // storage blocked: choices still apply to this view
    }
  }

  function save(changes) {
    try {
      window.localStorage.setItem(STORE, JSON.stringify({...readSaved(), ...changes}));
    } catch (error) {
      // not saved (private mode, blocked storage); the choice still applies to this page
    }
  }

  function current() {
    return {theme: root.dataset.theme || "auto", palette: root.dataset.palette || PALETTES[0] || "",
            density: root.dataset.density || "comfortable"};
  }

  function stripped(href) {  // a same-origin link without the address's appearance (the saved one applies instead)
    const url = new URL(href, location.href);
    if (url.origin !== location.origin) return null;
    for (const name of ["theme", "palette", "density"]) url.searchParams.delete(name);
    return url.pathname + url.search + url.hash;
  }

  function stripLinks() {
    for (const link of document.querySelectorAll("a[href^='/']")) {
      if (link.dataset.set) continue;
      const next = stripped(link.getAttribute("href"));
      if (next !== null && next !== link.getAttribute("href")) link.setAttribute("href", next);
    }
  }

  function markChoices() {
    const now = current();
    for (const control of document.querySelectorAll("[data-set]")) {
      if (control.dataset.value === now[control.dataset.set]) control.setAttribute("aria-current", "true");
      else control.removeAttribute("aria-current");
    }
  }

  function choose(kind, value) {
    if (kind === "theme" && ["auto", "light", "dark"].includes(value)) {
      if (value === "auto") delete root.dataset.theme;
      else root.dataset.theme = value;
    } else if (kind === "palette" && PALETTES.includes(value)) {
      if (value === PALETTES[0]) delete root.dataset.palette;
      else root.dataset.palette = value;
    } else if (kind === "density" && ["comfortable", "compact"].includes(value)) {
      if (value === "comfortable") delete root.dataset.density;
      else root.dataset.density = value;
    } else {
      return;
    }
    const now = current();
    save({theme: now.theme, palette: now.palette, density: now.density});
    // From now on the saved choice applies on every page of this server (appearance.js), so the address, the polled
    // source and the links stop carrying the address's appearance; nothing is reloaded.
    state.chosenInPlace = true;
    state.appearanceQuery = "";
    root.removeAttribute("data-pref");
    source = stripped(source) || source;
    const here = stripped(location.href);
    if (here !== null) history.replaceState(history.state, "", here);
    stripLinks();
    markChoices();
  }

  document.addEventListener("click", (event) => {
    const control = event.target.closest("[data-set]");
    if (!control || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    choose(control.dataset.set, control.dataset.value);
  });
  markChoices();

  // ------------------------------------------------------------------ viewing preferences (D100): this browser only

  // The live picture's size (fit, or its own pixels) and which optional panels show. Saved with the appearance; never
  // sent anywhere and never a feature change: hiding Ask does not turn chat off, and the picture is the same one.
  const OPTIONAL = ["chat", "health", "delivery"];
  const hidden = () => (root.dataset.hide || "").split(" ").filter((name) => OPTIONAL.includes(name));

  function markViewing() {
    const view = root.dataset.view === "actual" ? "actual" : "fit";
    for (const button of document.querySelectorAll("[data-view]")) {
      button.setAttribute("aria-pressed", button.dataset.view === view ? "true" : "false");
    }
    const hide = hidden();
    for (const button of document.querySelectorAll("button[data-panel]")) {
      const gone = hide.includes(button.dataset.panel);
      button.setAttribute("aria-pressed", gone ? "false" : "true");
      const word = button.querySelector(".pstate");
      if (word) word.textContent = gone ? ": hidden" : ": shown";
    }
  }

  function setHidden(list) {
    const unique = OPTIONAL.filter((name) => list.includes(name));
    if (unique.length) root.dataset.hide = unique.join(" ");
    else delete root.dataset.hide;
    save({hide: unique});
    markViewing();
  }

  document.addEventListener("click", (event) => {
    const view = event.target.closest("button[data-view]");
    if (view && (view.dataset.view === "fit" || view.dataset.view === "actual")) {
      if (view.dataset.view === "actual") root.dataset.view = "actual";
      else delete root.dataset.view;
      save({view: view.dataset.view});
      markViewing();
      return;
    }
    const panel = event.target.closest("button[data-panel]");
    if (panel && OPTIONAL.includes(panel.dataset.panel)) {
      const hide = hidden();
      setHidden(hide.includes(panel.dataset.panel) ? hide.filter((n) => n !== panel.dataset.panel)
        : [...hide, panel.dataset.panel]);
      return;
    }
    const show = event.target.closest("button[data-show]");
    if (show && OPTIONAL.includes(show.dataset.show)) {
      setHidden(hidden().filter((n) => n !== show.dataset.show));
      const target = document.getElementById(show.dataset.show);
      if (target) target.scrollIntoView({block: "start"});
    }
  });
  markViewing();

  // ------------------------------------------------------------------ the sidebar: rail, drawer, the section in view

  const sidebar = document.getElementById("sidebar");
  const menu = document.getElementById("menu");
  const scrim = document.getElementById("scrim");
  const railToggle = document.getElementById("rail-toggle");
  const narrow = window.matchMedia ? window.matchMedia("(max-width: 899px)") : {matches: false};

  function setRail(compact) {
    if (compact) root.dataset.rail = "compact";
    else delete root.dataset.rail;
    if (railToggle) {
      railToggle.setAttribute("aria-expanded", compact ? "false" : "true");
      railToggle.querySelector(".vh").textContent = compact ? "Expand the sidebar" : "Collapse the sidebar";
    }
  }
  if (railToggle) {
    setRail(root.dataset.rail === "compact");
    railToggle.addEventListener("click", () => {
      const compact = root.dataset.rail !== "compact";
      setRail(compact);
      save({rail: compact ? "compact" : "full"});
    });
  }

  function focusable() {
    return [...sidebar.querySelectorAll("a[href], button:not([disabled])")].filter((node) => node.offsetParent !== null);
  }

  function openDrawer() {
    if (!sidebar || !menu) return;
    root.classList.add("drawer-open");
    menu.setAttribute("aria-expanded", "true");
    if (scrim) scrim.hidden = false;
    const first = sidebar.querySelector(".nav a[aria-current]") || sidebar.querySelector(".nav a");
    if (first) first.focus();
  }

  function closeDrawer(returnFocus) {
    if (!root.classList.contains("drawer-open")) return;
    root.classList.remove("drawer-open");
    if (menu) menu.setAttribute("aria-expanded", "false");
    if (scrim) scrim.hidden = true;
    if (returnFocus && menu) menu.focus();
  }

  if (menu) menu.addEventListener("click", () => openDrawer());
  const drawerClose = document.getElementById("drawer-close");
  if (drawerClose) drawerClose.addEventListener("click", () => closeDrawer(true));
  if (scrim) scrim.addEventListener("click", () => closeDrawer(true));
  if (narrow.addEventListener) narrow.addEventListener("change", () => { if (!narrow.matches) closeDrawer(false); });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && root.classList.contains("drawer-open")) {
      event.preventDefault();
      event.stopImmediatePropagation();  // Escape closes the drawer only, not the focus view behind it
      closeDrawer(true);
      return;
    }
    if (event.key === "Tab" && root.classList.contains("drawer-open") && sidebar) {  // focus stays in the open drawer
      const nodes = focusable();
      if (!nodes.length) return;
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || !sidebar.contains(document.activeElement))) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  const sectionLinks = sidebar ? [...sidebar.querySelectorAll(".nav a[data-nav]")] : [];
  let heldUntil = 0;  // after a click, the chosen section stays marked while the page scrolls to it
  if (KIND === "status" && sectionLinks.length) {
    sidebar.addEventListener("click", (event) => {
      const link = event.target.closest(".nav a[data-nav]");
      if (!link) return;
      if (root.dataset.focus) leaveFocus(false);  // a section outside the focus view is shown again first
      markSection(link.dataset.nav);
      heldUntil = performance.now() + 1200;
      if (narrow.matches) closeDrawer(false);
    });
    const sections = sectionLinks.map((link) => document.getElementById(link.dataset.nav)).filter(Boolean);
    let pending = false;
    const spy = () => {
      pending = false;
      if (performance.now() < heldUntil) return;
      const line = window.innerHeight * 0.3;
      let shown = sections[0];
      let best = -Infinity;
      for (const section of sections) {  // the lowest top above the line; side by side, the first of them
        const top = section.getBoundingClientRect().top;
        if (section.offsetParent !== null && top <= line && top > best + 1) {
          shown = section;
          best = top;
        }
      }
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2) {
        shown = sections.filter((section) => section.offsetParent !== null).pop() || shown;
      }
      if (shown) markSection(shown.id);
    };
    window.addEventListener("scroll", () => {
      if (!pending) {
        pending = true;
        requestAnimationFrame(spy);
      }
    }, {passive: true});
    spy();
  }

  function markSection(id) {
    for (const link of sectionLinks) {
      if (link.dataset.nav === id) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
    }
  }

  // ------------------------------------------------------------------ Settings: Appearance and Features in a dialog
  //
  // Part 28. The page's own Appearance and Features sections (the same elements: one set of controls, the same region
  // for updates, the same unlock form) are moved into the Settings dialog, one shown at a time. The sidebar's
  // Appearance and Features open it instead of scrolling; so does an address ending in #settings or #features, and
  // the "Open Features" button of a warning kept on the page. A native modal dialog: the page behind is inert, Escape
  // and the close button close it, focus stays inside and returns to what opened it. Opening, switching and closing
  // change nothing else: no request is made, the typed key and the unlocked state stay as they are, and the page's
  // updates go on behind and inside it. Without script none of this runs and both sections stay on the page.
  const settingsDialog = document.getElementById("settings-dialog");
  const SETTINGS = ["settings", "features"];
  let openSettings = () => false;
  if (KIND === "status" && settingsDialog && typeof settingsDialog.showModal === "function") {
    const panel = document.getElementById("sd-panel");
    const tabs = [...settingsDialog.querySelectorAll("a[data-sd]")];
    const parts = SETTINGS.map((id) => document.getElementById(id)).filter(Boolean);
    let opener = null;
    for (const part of parts) {
      part.hidden = true;
      panel.append(part);
    }
    root.classList.add("sd");
    const select = (id) => {
      for (const part of parts) part.hidden = part.id !== id;
      for (const tab of tabs) {
        if (tab.dataset.sd === id) tab.setAttribute("aria-current", "true");
        else tab.removeAttribute("aria-current");
      }
      if (settingsDialog.dataset.section !== id) panel.scrollTop = 0;
      settingsDialog.dataset.section = id;
      panel.setAttribute("aria-labelledby", `h-${id}`);
    };
    const inside = () => [...settingsDialog.querySelectorAll(
      "a[href], button:not([disabled]), input:not([disabled]), select, textarea, summary, [tabindex]:not([tabindex='-1'])",
    )].filter((node) => node.offsetParent !== null);
    openSettings = (id, from) => {
      if (!parts.some((part) => part.id === id)) return false;
      select(id);
      if (!settingsDialog.open) {
        opener = from || null;
        settingsDialog.showModal();
        markSection(id);
        heldUntil = Infinity;  // the opened section stays marked in the sidebar while the dialog is open
      } else {
        markSection(id);
      }
      const tab = tabs.find((item) => item.dataset.sd === id);
      if (tab) tab.focus();
      return true;
    };
    settingsDialog.addEventListener("close", () => {
      heldUntil = 0;
      window.dispatchEvent(new Event("scroll"));  // the sidebar marks the section in view again
      if (SETTINGS.includes(location.hash.slice(1))) {
        history.replaceState(null, "", location.pathname + location.search);
      }
      // Focus returns to what opened the dialog. When that is gone or hidden (a warning's button that an update
      // removed meanwhile, the drawer's link, an address that opened it), it goes to a control that is in view and
      // opens the same thing: the menu button where the sidebar is a drawer, otherwise the sidebar's own link for
      // the section that was shown. Never left on the page body.
      const shown = (node) => !!node && node.isConnected && node.offsetParent !== null;
      const link = sectionLinks.find((item) => item.dataset.nav === settingsDialog.dataset.section);
      const back = [opener, menu, link].find(shown);
      opener = null;
      if (back) back.focus();
    });
    document.getElementById("sd-close").addEventListener("click", () => settingsDialog.close());
    settingsDialog.addEventListener("click", (event) => {
      const tab = event.target.closest("a[data-sd]");
      if (tab) {
        event.preventDefault();
        select(tab.dataset.sd);
        markSection(tab.dataset.sd);
      } else if (event.target === settingsDialog) {
        settingsDialog.close();  // a click on the dimmed page behind it
      }
    });
    settingsDialog.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();  // Escape closes the dialog only (the browser does), not the focus view behind it
        return;
      }
      const at = tabs.indexOf(document.activeElement);
      if (at >= 0 && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
        event.preventDefault();
        const next = tabs[(at + (event.key === "ArrowDown" ? 1 : tabs.length - 1)) % tabs.length];
        select(next.dataset.sd);
        markSection(next.dataset.sd);
        next.focus();
        return;
      }
      if (event.key === "Tab") {  // focus stays in the dialog, wrapping at both ends
        const items = inside();
        if (!items.length) return;
        const first = items[0];
        const last = items[items.length - 1];
        if (event.shiftKey && (document.activeElement === first || !settingsDialog.contains(document.activeElement))) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });
    document.addEventListener("click", (event) => {  // before the sidebar's own handler: these never scroll the page
      const link = event.target.closest('.nav a[data-nav="settings"], .nav a[data-nav="features"]');
      const button = link ? null : event.target.closest("button[data-open-settings]");
      const id = link ? link.dataset.nav : button ? button.dataset.openSettings : null;
      if (!id || !SETTINGS.includes(id)) return;
      event.preventDefault();
      event.stopPropagation();
      const drawer = root.classList.contains("drawer-open");
      if (drawer) closeDrawer(false);
      openSettings(id, drawer ? menu : link || button);
    }, true);
    const fromAddress = () => {
      const id = location.hash.slice(1);
      if (SETTINGS.includes(id)) openSettings(id, null);
    };
    window.addEventListener("hashchange", fromAddress);
    fromAddress();
  }

  // ------------------------------------------------------------------ the camera's focus view (D96)

  const focusToggle = document.getElementById("focus-toggle");
  let focusReturn = 0;

  function enterFocus() {
    focusReturn = window.scrollY;
    root.dataset.focus = "live";
    focusToggle.setAttribute("aria-pressed", "true");
    focusToggle.querySelector("span").textContent = "Exit focus";
    focusToggle.querySelector("use").setAttribute("href", "#i-shrink");
    window.scrollTo(0, 0);  // the freshness bar stays in view above the picture
    if (player) player.resume();
  }

  function leaveFocus(restore) {
    delete root.dataset.focus;
    focusToggle.setAttribute("aria-pressed", "false");
    focusToggle.querySelector("span").textContent = "Focus";
    focusToggle.querySelector("use").setAttribute("href", "#i-expand");
    if (restore) window.scrollTo(0, focusReturn);
  }

  if (focusToggle) {
    focusToggle.addEventListener("click", () => (root.dataset.focus ? leaveFocus(true) : enterFocus()));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && root.dataset.focus) {
        leaveFocus(true);
        focusToggle.focus();
      }
    });
  }

  // ------------------------------------------------------------------ filtering the loaded incidents (D96)

  const filterStatus = document.getElementById("f-status");
  const filterSeverity = document.getElementById("f-severity");
  const filterCount = document.getElementById("f-count");
  const filterEmpty = document.getElementById("f-empty");

  function filterIncidents() {
    if (!filterStatus || !filterSeverity) return;
    const wantStatus = filterStatus.value;
    const wantSeverity = filterSeverity.value;
    // this run's list only (the region's own list): the earlier runs' incidents below it are listed apart (beta.2)
    const items = [...document.querySelectorAll("[data-region=incidents] > .inc-list > li")];
    let shown = 0;
    for (const item of items) {
      const match = (!wantStatus || item.dataset.status === wantStatus)
        && (!wantSeverity || item.dataset.severity === wantSeverity);
      item.hidden = !match;
      if (match) shown += 1;
    }
    const filtering = Boolean(wantStatus || wantSeverity);
    const text = !items.length ? ""
      : filtering ? `Showing ${shown} of the ${items.length} loaded incidents (the latest only; older ones are not searched).`
        : `${items.length} loaded incidents (the latest only).`;
    if (filterCount && filterCount.textContent !== text) filterCount.textContent = text;
    if (filterEmpty) filterEmpty.hidden = !(filtering && items.length && !shown);
  }

  for (const control of [filterStatus, filterSeverity]) {
    if (control) control.addEventListener("change", filterIncidents);
  }
  filterIncidents();

  // ------------------------------------------------------------------ lifecycle

  document.addEventListener("visibilitychange", () => {
    // A browser may pause animations in a hidden tab and resume them on return: expire every claim at both edges, so
    // that only an update received after the return can make anything current again.
    expireNow();
    if (document.visibilityState === "visible") {
      update();
      if (player) player.resume();
    }
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
      expireNow();
      update();
      if (player) player.resume();
    }
  });
  document.addEventListener("resume", () => {
    expireNow();
    update();
    if (player) player.resume();
  });
  window.addEventListener("online", () => {
    update();
    if (player) player.resume();
  });

  setTimeout(() => root.classList.remove("enter"), 700);  // the entrance plays once, never on an update (D96)
  if (KIND === "status") {
    zoneLayer = makeZoneLayer();  // before the player: it reads each picture's marks
    zoneEditor = makeZoneEditor();
    if (zoneEditor) zoneEditor.refresh();
    player = makePlayer();
    if (player) player.run();
    const wanted = /^#incident-([A-Za-z0-9][A-Za-z0-9_-]{0,127})$/.exec(location.hash);
    if (wanted) select(wanted[1]);
  }
  schedule(EVERY);
})();
