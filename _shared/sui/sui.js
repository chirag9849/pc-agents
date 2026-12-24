/* SUI — shared motion for every sub-agent app.
   SUI.blocks(canvas): the sliding stepped-gradient rows from Jarvis's Sui island
   (island._sui_frame): rows of black -> navy -> blue -> white bands in 7 flat steps,
   each row sliding at its own speed, fading out towards the text so words sit on black.
   SUI.streak(el): the diagonal blue light that sweeps across when a result arrives. */
(function () {
  const BLACK = [4, 5, 9], NAVY = [8, 22, 70], BLUE = [30, 108, 255], WHITE = [238, 242, 250];
  const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  // Light theme (theme.js, data-theme="light"): the same bands run pale blue -> blue -> navy on the off-white page.
  const LBG = [244, 247, 252], LPALE = [173, 196, 244], LNAVY = [8, 22, 70];
  const light = () => document.documentElement.getAttribute("data-theme") === "light";
  function ramp(v) {                      // _sui_ramp
    v = clamp(v, 0, 1);
    const L = light();
    let c = mix(L ? LBG : BLACK, L ? LPALE : NAVY, clamp(v / 0.35, 0, 1));
    c = mix(c, BLUE, clamp((v - 0.35) / 0.35, 0, 1));
    return mix(c, L ? LNAVY : WHITE, clamp((v - 0.7) / 0.3, 0, 1));
  }
  const stepped = (v, n) => Math.floor(clamp(v, 0, 0.999) * n) / (n - 1);

  function blocks(canvas, opt = {}) {
    const o = Object.assign({ rowH: 14, steps: 7, level: 0.35, fadeFrom: "left", cell: 6 }, opt);
    const ctx = canvas.getContext("2d");
    const speeds = [0.35, -0.5, 0.25, -0.3];
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0, w = 0, h = 0, dpr = 1;
    function size() {
      dpr = Math.min(2, devicePixelRatio || 1);
      w = canvas.clientWidth; h = canvas.clientHeight;
      canvas.width = Math.max(1, Math.round(w * dpr)); canvas.height = Math.max(1, Math.round(h * dpr));
    }
    function draw(t) {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const isL = light();
      ctx.fillStyle = isL ? "rgb(244,247,252)" : "rgb(4,5,9)"; ctx.fillRect(0, 0, w, h);
      const rows = Math.max(3, Math.round(h / o.rowH)), rh = h / rows, gap = 1;
      for (let i = 0; i < rows; i++) {
        const sp = speeds[i % 4];
        for (let x = 0; x < w; x += o.cell) {
          const phase = ((x / (w * 0.5) + t * sp + i * 0.37) % 1 + 1) % 1;
          let fade = o.fadeFrom === "left" ? clamp(x / (w * 0.9), 0, 1)
                   : o.fadeFrom === "right" ? clamp(1 - x / (w * 0.9), 0, 1) : 1;
          const v = stepped(Math.abs(Math.sin(Math.PI * phase)) * (0.55 + 0.6 * o.level), o.steps) * fade;
          const c = ramp(v);
          ctx.fillStyle = `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`;
          ctx.fillRect(x, Math.ceil(i * rh), o.cell, Math.max(1, Math.ceil(rh - gap)));
        }
      }
      // dot grid with a slow travelling light
      const step = 5, cx = 0.5 + 0.45 * Math.sin(t * 0.5);
      for (let y = 2; y < h; y += step) for (let x = 2; x < w; x += step) {
        const g = 0.16 + 0.5 * Math.exp(-((x / w - cx) ** 2) / 0.0144);
        ctx.fillStyle = `rgba(${isL ? "11,20,48" : "238,242,250"},${(g * 0.35).toFixed(3)})`;
        ctx.fillRect(x, y, 1, 1);
      }
    }
    function loop(ms) { draw(ms / 1000); if (!reduce) raf = requestAnimationFrame(loop); }
    size(); new ResizeObserver(() => { size(); if (reduce) draw(0); }).observe(canvas);
    document.addEventListener("sui-theme", () => { if (reduce) draw(0); });
    reduce ? draw(0) : (raf = requestAnimationFrame(loop));
    return { set level(v) { o.level = v; }, stop() { cancelAnimationFrame(raf); } };
  }

  function streak(el) {
    const s = document.createElement("div");
    s.style.cssText = "position:absolute;inset:0;pointer-events:none;background:linear-gradient(115deg,transparent 42%,rgba(30,108,255,.55) 50%,transparent 58%);background-size:300% 100%;background-position:100% 0;transition:background-position .9s cubic-bezier(.2,.7,.2,1)";
    if (getComputedStyle(el).position === "static") el.style.position = "relative";
    el.appendChild(s);
    requestAnimationFrame(() => requestAnimationFrame(() => { s.style.backgroundPosition = "0 0"; }));
    setTimeout(() => s.remove(), 1000);
  }

  // ---- Locked values (site login, a design rule, _shared/cloud/LOGIN_CONTRACT.md) -------------------
  // On the public site a hidden value arrives as a STRING that starts with U+2063 followed by filler
  // of the same shape ("⁣Lorem ipsum", "⁣0000.00"). It is drawn blurred: the visitor sees that
  // something is there, the owner sees it after signing in. On the PC no such strings exist, so
  // SUI.text(v) is a plain text node there.
  const MARK = "⁣", END = "⁤";
  const locked = (v) => typeof v === "string" && v.charCodeAt(0) === 0x2063;
  const hasLock = (v) => typeof v === "string" && v.indexOf(MARK) >= 0;
  function lockSpan(filler) {
    const s = document.createElement("span");
    s.className = "sui-locked";
    s.setAttribute("role", "img");                  // hover label: lockTip below
    s.setAttribute("aria-label", "Hidden. Sign in to see the details");
    s.textContent = String(filler).split(MARK).join("").split(END).join("") || "Hidden";
    return s;
  }
  // Inside a longer string a masked part runs from the mark to the next separator (" · ", "|", a new
  // line, another mark, an optional U+2064 end mark) or the end; a number-shaped one stops at the
  // first character that isn't a digit, "." or ",". Over-blurring a word is fine; showing filler isn't.
  function lockParts(str) {
    const out = [];
    let i = 0;
    while (i < str.length) {
      const j = str.indexOf(MARK, i);
      if (j < 0) { out.push(str.slice(i)); break; }
      if (j > i) out.push(str.slice(i, j));
      let k = j + 1;
      if (/[0-9]/.test(str[k] || "")) while (k < str.length && /[0-9.,]/.test(str[k])) k++;
      else while (k < str.length && str[k] !== MARK && str[k] !== END && str[k] !== "\n" && str[k] !== "|" &&
        !(str[k] === "·" && str[k - 1] === " ")) k++;
      if (str[k - 1] === " " && str[k] === "·") k--;                  // keep the space before " · "
      out.push({ locked: str.slice(j + 1, k) });
      i = str[k] === END ? k + 1 : k;
    }
    return out;
  }
  // A node for any value: plain text, or the blurred span (whole value or the masked parts of it).
  function text(v) {
    const s = String(v);
    if (!hasLock(s)) return document.createTextNode(s);
    if (locked(s) && !/[⁣⁤\n|]|\s·\s/.test(s.slice(1))) return lockSpan(s);
    const f = document.createDocumentFragment();
    for (const p of lockParts(s)) f.append(typeof p === "string" ? document.createTextNode(p) : lockSpan(p.locked));
    return f;
  }
  // For attributes (title, aria-label): never show filler there.
  const plain = (v) => (hasLock(v) ? lockParts(String(v)).map((p) => (typeof p === "string" ? p : "hidden")).join("") : v);
  // Number helpers: fmt(v) for a real number, the masked string passed through for a hidden one
  // (it renders blurred wherever it lands), "–" for nothing.
  const fmtNum = (v, fmt) => (locked(v) ? v : v == null || v === "" ? "–" : fmt(Number(v)));
  const isNum = (v) => typeof v === "number" && isFinite(v);

  // Hovering a blurred value shows a lock and "Sign in to see the details". One tip for the page,
  // placed under the value; not blurred itself (a tooltip inside the blurred span would be).
  let lockTip = null;
  function showLockTip(l) {
    if (!lockTip) {
      lockTip = document.createElement("div");
      lockTip.className = "sui-locktip";
      lockTip.setAttribute("aria-hidden", "true");
      lockTip.innerHTML = '<svg width="12" height="12" viewBox="0 0 20 20" aria-hidden="true"><rect x="3.5" y="8.5" width="13" height="10" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M6.5 8.5V6a3.5 3.5 0 0 1 7 0v2.5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg><span>Sign in to see the details</span>';
      document.body.appendChild(lockTip);
    }
    const r = l.getBoundingClientRect();
    lockTip.hidden = false;
    const w = lockTip.offsetWidth, hgt = lockTip.offsetHeight;
    let x = Math.max(8, Math.min(window.innerWidth - w - 8, r.left + Math.min(r.width, 160) / 2 - w / 2));
    let y = r.bottom + 6;
    if (y + hgt > window.innerHeight - 8) y = r.top - hgt - 6;
    lockTip.style.left = x + "px";
    lockTip.style.top = y + "px";
  }
  if (typeof document !== "undefined") {
    document.addEventListener("mouseover", (e) => {
      const l = e.target && e.target.closest && e.target.closest(".sui-locked");
      if (l) showLockTip(l); else if (lockTip) lockTip.hidden = true;
    });
    document.addEventListener("scroll", () => { if (lockTip) lockTip.hidden = true; }, true);
  }

  window.SUI = Object.assign(window.SUI || {}, { ramp, stepped, blocks, streak,
    MARK, locked, hasLock, lockSpan, lockParts, text, plain, fmtNum, isNum });
})();

/* ---- Owner actions and notes (a design rule, _shared/OWNER_ACTIONS.md, 2026-11-22) -------------------
   SUI.actions(row, {agent, ref, set, item, title, at, noteAt}) adds a small "⋯" menu button to an item
   row with that section's actions (contract §4). Picking one POSTs /api/owner/act {agent, ref, action,
   args}; the row changes at once (struck through, dimmed, a note, a small flag) and the next state
   push confirms it. Actions that need input (snooze until, due date, remind hours, note text) open a
   small dialog. A toast says "Saved; the PC applies it in a few seconds".
   Who sees it: only the signed-in owner on the public site (html.sui-owner, set by owner.js or by a
   state/ledger answer with "redacted": false) and the PC dashboards (html.sui-local, set by
   agentpage.js). For visitors the buttons and notes stay hidden by CSS: nothing new for them.
   - set: task | mail | role | assess | course | stock | ping (the ping rows beside the dials)
   - at: where the button goes (default: the row's top-right corner); noteAt: where flags and the note
     go (default: the end of the row).
   SUI.acts.notes(agent, notes) gives the page's notes ({ref: text | {text, at}}) from its state;
   SUI.acts.seen(json) marks the page as the owner's when an answer says "redacted": false.
   Text is set with textContent only. */
(function () {
  const S = window.SUI;
  const LOCAL = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) && !new URLSearchParams(location.search).has("live");
  const AGENTS = ["guardian", "placement", "academic", "equity"];
  const HTML = document.documentElement;
  const TTL = 15 * 60000;                // an optimistic change shows until the state confirms it, at most 15 min
  const NOTE_MAX = 1000;

  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) n.append(c instanceof Node ? c : S.text(c));
    return n;
  };

  // ---- times (the owner lives in IST) ------------------------------------------------------------
  const IST = 5.5 * 3600e3;
  const istDay = (ms, add = 0) => { const d = new Date(ms + IST); d.setUTCDate(d.getUTCDate() + add); return d.toISOString().slice(0, 10); };
  const isoIST = (ms) => new Date(ms + IST).toISOString().slice(0, 19) + "+05:30";
  const tomorrow9 = () => istDay(Date.now(), 1) + "T09:00:00+05:30";
  const fmtWhen = (iso) => { const d = new Date(iso); return isNaN(d) ? String(iso) : d.toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }); };
  const fmtDate = (ymd) => { const d = new Date(ymd + "T12:00:00"); return isNaN(d) ? ymd : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }); };
  const localInput = (ms) => { const d = new Date(ms - new Date(ms).getTimezoneOffset() * 60000); return d.toISOString().slice(0, 16); };

  // ---- the actions (contract §4) ------------------------------------------------------------------
  // fx: what the row shows at once. done = struck through, dim = greyed, undim = undo a dim.
  // flag: a small label on the row (text, or a function of the args). clear: the flags an undo removes.
  const A = {
    done: { label: "Done", action: "done", fx: "done", flag: "Done" },
    submitted: { label: "Mark submitted", action: "done", fx: "done", flag: "Submitted" },
    snooze1h: { label: "Snooze 1 h", action: "snooze", args: () => ({ until: isoIST(Date.now() + 3600e3) }), flag: () => "Snoozed until " + fmtWhen(Date.now() + 3600e3).replace(/^.*, /, "") },
    snoozeTm: { label: "Snooze to tomorrow", action: "snooze", args: () => ({ until: tomorrow9() }), flag: "Snoozed to tomorrow 09:00" },
    snoozeAt: { label: "Snooze until…", action: "snooze", input: "until", flag: (a) => "Snoozed until " + fmtWhen(a.until) },
    due: { label: "Change due date", action: "due", input: "due", flag: (a) => (a.date ? "Due " + fmtDate(a.date) : "No due date") },
    book: { label: "Book time", action: "book", flag: "Booking time", clear: ["nobook"] },
    nobook: { label: "Never book this", action: "nobook", flag: "Won't book", clear: ["book"] },
    hide: { label: "Hide", action: "hide", fx: "dim", flag: "Hidden", clear: ["unhide"] },
    unhide: { label: "Show again", action: "unhide", fx: "undim", flag: "Shown again", clear: ["hide"] },
    notimportant: { label: "Not important", action: "notimportant", fx: "dim", flag: "Not important" },
    maketask: { label: "Make a task", action: "maketask", flag: "Making a task" },
    ignoresender: { label: "Ignore this sender", action: "ignoresender", fx: "dim", flag: "Sender ignored" },
    notinterested: { label: "Not interested", action: "notinterested", fx: "dim", flag: "Not interested" },
    interested: { label: "Interested again", action: "interested", fx: "undim", clear: ["notinterested"] },
    applied: { label: "Mark applied", action: "applied", flag: "Applied" },
    decode: { label: "Decode", action: "decode", flag: "Decode asked", clear: ["skip"] },
    skip: { label: "Skip decoding", action: "skip", flag: "Not decoding", clear: ["decode"] },
    remind: { label: "Remind me before the deadline", action: "remind", input: "remind", flag: (a) => `Reminder ${a.hours} h before` },
    mutecourse: { label: "Mute this course", action: "mutecourse", flag: "Course muted" },
    unmutecourse: { label: "Unmute this course", action: "unmutecourse", clear: ["mutecourse"] },
    mutestock: { label: "Mute news for this stock", action: "mutestock", flag: "News muted" },
    unmutestock: { label: "Unmute news for this stock", action: "unmutestock", clear: ["mutestock"] },
    review: { label: "Review my position", action: "review", flag: "Review asked" },
    mute: { label: "Stop pinging me about this", action: "mute", args: () => ({ scope: "this" }), flag: "No more pings", clear: ["unmute"] },
    muteSimilar: { label: "Stop pinging me about things like this", action: "mute", args: () => ({ scope: "similar" }), flag: "No more pings like this", clear: ["unmute"] },
    unmute: { label: "Ping me about this again", action: "unmute", clear: ["mute"] },
    note: { label: "Note…", action: "note", input: "note" },
  };
  const yes = (v) => v === true || v === "true";
  const decodable = (r) => !["done", "queued", "approved", "running"].includes(r.decode_status);
  const SETS = {
    task: (t) => [t.status === "done" ? null : "done", "snooze1h", "snoozeTm", "snoozeAt", "due",
      yes(t.book) || t.booking === "tapped" ? null : "book", yes(t.nobook) || t.booking === "never" ? null : "nobook",
      yes(t.hidden) ? "unhide" : "hide", yes(t.muted) ? "unmute" : "mute", "note"],
    mail: (m) => [yes(m.important) ? "notimportant" : null, m.task_id ? null : "maketask", "ignoresender", yes(m.muted) ? "unmute" : "mute", "note"],
    role: (r) => [yes(r.not_interested) || yes(r.notinterested) ? "interested" : "notinterested", yes(r.applied) ? null : "applied",
      decodable(r) ? "decode" : null, decodable(r) && !r.decode_status ? "skip" : null, "remind", yes(r.muted) ? "unmute" : "mute", "note"],
    assess: (a) => [a.status === "submitted" || a.status === "done" ? null : "submitted", "snooze1h", "snoozeTm", "snoozeAt", yes(a.muted) ? "unmute" : "mute", "note"],
    course: (c) => [yes(c.muted) ? "unmutecourse" : "mutecourse", "note"],
    stock: (s) => [yes(s.muted) || yes(s.news_muted) ? "unmutestock" : "mutestock", "review", "note"],
    ping: () => ["done", "snooze1h", "snoozeTm", "mute", "muteSimilar", "note"],
  };

  // ---- notes from the state + optimistic changes ----------------------------------------------
  const NOTES = {};                     // agent -> {ref: text}
  let P = new Map();                    // "agent|ref" -> {fx, flags: {action: text}, note, at}
  try { P = new Map(JSON.parse(sessionStorage.getItem("sui.acts") || "[]")); } catch (_) {}
  const saveP = () => { try { sessionStorage.setItem("sui.acts", JSON.stringify([...P])); } catch (_) {} };
  const fresh = (e) => e && Date.now() - e.at < TTL;
  const noteText = (v) => (v == null ? "" : typeof v === "string" ? v : v.text || "");
  function stateNote(agent, ref) {
    const own = NOTES[agent] || {}, all = NOTES["*"] || {};
    const v = noteText(ref in own ? own[ref] : all[ref]);
    return v && !S.hasLock(v) ? v : "";             // a masked note (visitor copy) is never shown
  }
  function noteOf(agent, ref) {
    const e = P.get(agent + "|" + ref);
    return fresh(e) && e.note != null ? e.note : stateNote(agent, ref);
  }
  // notes(agent, {ref: text}) from an agent's state; notes("*", map) for the homepage, whose state carries
  // every agent's notes (a flat {ref: text}, or {agent: {ref: text}}).
  function notes(agent, map) {
    if (!agent) return;
    map = map && typeof map === "object" && !Array.isArray(map) ? map : {};
    if (agent === "*" && Object.keys(map).some((k) => AGENTS.includes(k) && map[k] && typeof map[k] === "object" && !("text" in map[k]))) {
      for (const a of AGENTS) notes(a, map[a] || {});
      return;
    }
    NOTES[agent] = map;
    for (const [k, e] of P) {           // the state now carries the note we saved: stop overriding it
      if (e.note == null || (agent !== "*" && !k.startsWith(agent + "|"))) continue;
      const [a, ...r] = k.split("|");
      if (stateNote(a, r.join("|")) === e.note) { e.note = null; saveP(); }
    }
  }
  const dialLabel = () => (HTML.classList.contains("sui-visitor") ? "Alerts dial" : "Today's dial");
  function seen(json) {
    if (json && json.redacted === false && !LOCAL) HTML.classList.add("sui-owner");
    // a visitor's alerts carry no time and no day (owner, 22 Dec 2026), so the dial's button names none
    if (json && typeof json.redacted === "boolean" && !LOCAL) {
      HTML.classList.toggle("sui-visitor", json.redacted);
      const b = document.getElementById("dialbtn"), d = document.getElementById("day");
      if (b && b.getAttribute("aria-expanded") !== "true") b.textContent = dialLabel();
      if (d && d.hasAttribute("aria-label")) d.setAttribute("aria-label", dialLabel());
    }
    return json;
  }

  // ---- the row -----------------------------------------------------------------------------------
  function paint(row) {
    const o = row._act;
    if (!o) return;
    const e = P.get(o.key), on = fresh(e);
    row.classList.toggle("sui-acted-done", !!(on && e.fx === "done"));
    row.classList.toggle("sui-acted-dim", !!(on && e.fx === "dim"));
    const flags = on ? Object.values(e.flags || {}).filter(Boolean) : [];
    const note = noteOf(o.agent, o.ref);
    let box = o.box;
    if (!flags.length && !note) { if (box) box.remove(); o.box = null; return; }
    if (!box) { box = o.box = el("div", { class: "sui-actx" }); o.noteAt.append(box); }
    box.replaceChildren(...[
      flags.length ? el("div", { class: "fl" }, ...flags.map((f) => el("span", {}, f))) : null,
      note ? el("div", { class: "sui-note" }, el("b", {}, "Note"), el("span", {}, note)) : null].filter(Boolean));
  }
  const rowsOf = (key) => [...document.querySelectorAll(".sui-actrow")].filter((r) => r._act && r._act.key === key);
  const repaint = (key) => rowsOf(key).forEach(paint);

  function actions(row, o) {
    if (!row || !o || !o.ref || !AGENTS.includes(o.agent) || S.locked(o.ref)) return row;
    const ref = String(o.ref).slice(0, 160);
    const key = o.agent + "|" + ref;
    if (row._act) { row._act.box && row._act.box.remove(); row._act.btn && row._act.btn.remove(); }
    const btn = el("button", { type: "button", class: "sui-act" + (o.at ? "" : " abs"), "aria-haspopup": "menu", "aria-expanded": "false",
      "aria-label": "Actions", title: "Actions" }, "⋯");
    row._act = { ...o, ref, key, btn, box: null, noteAt: o.noteAt || row };
    row.classList.add("sui-actrow");
    if (!o.at) row.classList.add("sui-actpad");
    btn.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); menu && menu.btn === btn ? closeMenu(true) : openMenu(btn, row._act); });
    btn.addEventListener("keydown", (ev) => {
      ev.stopPropagation();                                     // Enter on a stock card opens it: not from here
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); openMenu(btn, row._act, ev.key === "ArrowUp" ? -1 : 0); }
    });
    for (const t of ["pointerdown", "mousedown", "touchstart"]) btn.addEventListener(t, (ev) => ev.stopPropagation(), { passive: true });
    (o.at || row).append(btn);
    paint(row);
    return row;
  }

  // ---- the menu ------------------------------------------------------------------------------------
  let menu = null;
  function closeMenu(focusBtn) {
    if (!menu) return;
    const { node, btn } = menu;
    menu = null;
    node.remove();
    btn.setAttribute("aria-expanded", "false");
    if (focusBtn && btn.isConnected) btn.focus();
  }
  function openMenu(btn, o, focusAt = 0) {
    closeMenu(false);
    // what he just did counts before the state confirms it (e.g. "Interested again" right after "Not interested")
    const e = P.get(o.key), f = fresh(e) ? e.flags || {} : {}, it = Object.assign({}, o.item || {});
    if (f.notinterested) it.not_interested = true;
    if (f.hide) it.hidden = true;
    if (f.unhide) it.hidden = false;
    if (f.book) { it.book = true; it.nobook = false; it.booking = "tapped"; }
    if (f.nobook) { it.nobook = true; it.book = false; it.booking = "never"; }
    if (f.applied) it.applied = true;
    if (f.mute || f.mutestock || f.mutecourse) it.muted = true;
    if (f.decode || f.skip) it.decode_status = f.decode ? "approved" : "skipped";
    if (f.done) it.status = o.set === "assess" ? "submitted" : "done";
    const ids = (SETS[o.set] || SETS.ping)(it).filter(Boolean);
    const node = el("div", { class: "sui-actmenu", role: "menu", "aria-label": "Actions" });
    const items = ids.map((id) => el("button", { type: "button", role: "menuitem", tabindex: "-1", class: id === "note" ? "sep" : null,
      onclick: (ev) => { ev.stopPropagation(); closeMenu(true); choose(o, A[id], btn); } },
      id === "note" && noteOf(o.agent, o.ref) ? "Edit note…" : A[id].label));
    node.append(...items);
    node.addEventListener("keydown", (ev) => {
      const i = items.indexOf(document.activeElement);
      const go = (j) => { ev.preventDefault(); items[(j + items.length) % items.length].focus(); };
      if (ev.key === "ArrowDown") go(i + 1);
      else if (ev.key === "ArrowUp") go(i - 1);
      else if (ev.key === "Home") go(0);
      else if (ev.key === "End") go(items.length - 1);
      else if (ev.key === "Escape") { ev.preventDefault(); closeMenu(true); }
      else if (ev.key === "Tab") closeMenu(false);
    });
    node.addEventListener("click", (ev) => ev.stopPropagation());
    document.body.append(node);
    menu = { node, btn };
    btn.setAttribute("aria-expanded", "true");
    const r = btn.getBoundingClientRect(), mw = node.offsetWidth, mh = node.offsetHeight;
    const vw = document.documentElement.clientWidth, vh = window.innerHeight;
    node.style.left = Math.max(8, Math.min(vw - mw - 8, r.right - mw)) + "px";
    node.style.top = (r.bottom + 4 + mh <= vh - 8 ? r.bottom + 4 : Math.max(8, r.top - mh - 4)) + "px";
    (items[focusAt < 0 ? items.length - 1 : 0] || node).focus();
  }
  document.addEventListener("pointerdown", (ev) => { if (menu && !menu.node.contains(ev.target) && ev.target !== menu.btn) closeMenu(false); }, true);
  window.addEventListener("resize", () => closeMenu(false));
  document.addEventListener("scroll", (ev) => { if (menu && !menu.node.contains(ev.target)) closeMenu(false); }, true);

  // ---- the small dialog (snooze until, due date, remind hours, note) --------------------------
  let dlg = null, dlgBtn = null;
  function dialog(o, def, btn) {
    if (!dlg) {
      dlg = el("dialog", { class: "sui-login sui-actdlg" });
      dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
      dlg.addEventListener("close", () => { if (dlgBtn && dlgBtn.isConnected) dlgBtn.focus(); });
      document.body.append(dlg);
    }
    dlgBtn = btn;
    const id = "sui-actin";
    const err = el("div", { class: "err", role: "alert", "aria-live": "assertive" });
    const cancel = el("button", { class: "sui-btn", type: "button", onclick: () => dlg.close() }, "Cancel");
    let input, extra = null, read, title = def.label.replace("…", "");
    const cur = o.item || {};
    if (def.input === "note") {
      const had = noteOf(o.agent, o.ref);
      title = had ? "Edit note" : "Note";
      input = el("textarea", { id, rows: "4", maxlength: String(NOTE_MAX), placeholder: "Only you see it. The agent reads it." });
      input.value = had;
      const left = el("div", { class: "cnt" });
      const count = () => { left.textContent = `${input.value.length} / ${NOTE_MAX}`; };
      input.addEventListener("input", count); count();
      extra = [left, had ? el("button", { class: "sui-btn", type: "button", onclick: () => { dlg.close(); run(o, def, { text: "" }); } }, "Delete note") : null];
      read = () => { const t = input.value.trim(); if (!t) return had ? { text: "" } : "Write a note."; return { text: t.slice(0, NOTE_MAX) }; };
    } else if (def.input === "until") {
      input = el("input", { id, type: "datetime-local", required: "" });
      input.value = localInput(Date.parse(tomorrow9()));
      input.min = localInput(Date.now());
      read = () => { const t = Date.parse(input.value); return isNaN(t) ? "Pick a date and time." : t <= Date.now() ? "Pick a time in the future." : { until: isoIST(t) }; };
    } else if (def.input === "due") {
      input = el("input", { id, type: "date" });
      const d = typeof cur.due === "string" && /^\d{4}-\d\d-\d\d/.test(cur.due) ? cur.due.slice(0, 10) : istDay(Date.now(), 1);
      input.value = d;
      extra = [el("button", { class: "sui-btn", type: "button", onclick: () => { dlg.close(); run(o, def, { date: "" }); } }, "No due date")];
      read = () => (/^\d{4}-\d\d-\d\d$/.test(input.value) ? { date: input.value } : "Pick a date.");
    } else {                                                     // remind: hours before the deadline
      input = el("input", { id, type: "number", min: "1", max: "336", step: "1", inputmode: "numeric" });
      input.value = "24";
      read = () => { const n = Math.round(Number(input.value)); return n >= 1 && n <= 336 ? { hours: n } : "Between 1 and 336 hours."; };
    }
    const label = { note: "Your note", until: "Snooze until", due: "Due date", remind: "Hours before the deadline" }[def.input];
    const form = el("form", { novalidate: "" },
      el("div", { class: "hd" }, el("b", {}, title), el("button", { class: "sui-btn x", type: "button", "aria-label": "Close", onclick: () => dlg.close() }, "✕")),
      o.title ? el("div", { class: "what" }, o.title) : null,
      el("label", { for: id }, label), input, err,
      el("div", { class: "row" }, el("button", { class: "sui-btn primary", type: "submit" }, "Save"), ...(extra || []), cancel));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const v = read();
      if (typeof v === "string") { err.textContent = v; input.focus(); return; }
      dlg.close();
      run(o, def, v);
    });
    dlg.replaceChildren(form);
    dlg.setAttribute("aria-label", title);
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    input.focus();
    if (input.select && def.input !== "note") try { input.select(); } catch (_) {}
  }

  function choose(o, def, btn) {
    if (def.input) return dialog(o, def, btn);
    run(o, def, def.args ? def.args() : {});
  }

  // ---- save -------------------------------------------------------------------------------------
  async function run(o, def, args) {
    const before = P.has(o.key) ? JSON.parse(JSON.stringify(P.get(o.key))) : null;
    const e = fresh(P.get(o.key)) ? P.get(o.key) : { fx: null, flags: {}, note: null };
    e.at = Date.now();
    if (def.fx === "done" || def.fx === "dim") e.fx = def.fx;
    if (def.fx === "undim") e.fx = null;
    for (const c of def.clear || []) delete e.flags[c];
    if (def.flag) e.flags[def.action] = typeof def.flag === "function" ? def.flag(args) : def.flag;
    if (def.action === "done" && def.flag) e.flags = { done: def.flag };
    if (def.action === "note") e.note = args.text;
    P.set(o.key, e); saveP(); repaint(o.key);
    let r = null;
    const title = typeof o.title === "string" && !S.hasLock(o.title) ? o.title.trim().slice(0, 160) : "";
    try {
      r = await fetch("/api/owner/act", { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin", cache: "no-store",
        body: JSON.stringify({ agent: o.agent, ref: o.ref, action: def.action, args: Object.assign({}, args, title ? { title } : null) }) });
    } catch (_) { /* offline */ }
    if (r && r.ok) {
      toast(def.action === "note" && !args.text ? "Note deleted; the PC applies it in a few seconds"
        : LOCAL ? "Saved" : "Saved; the PC applies it in a few seconds");
      return true;
    }
    before ? P.set(o.key, before) : P.delete(o.key);
    saveP(); repaint(o.key);
    const st = r && r.status;
    let why = "";
    if (st === 400) try { why = String((await r.json()).error || "").slice(0, 200); } catch (_) {}
    toast(st === 401 ? "Sign in again" : st === 429 ? "Too many changes, wait a bit" : why ? "Couldn't save: " + why : "Couldn't save", st === 401 ? "signin" : "error");
    return false;
  }

  // ---- toast ------------------------------------------------------------------------------------
  let toastEl = null, toastT = null;
  function toast(msg, kind) {
    if (!toastEl) { toastEl = el("div", { class: "sui-toast", role: "status", "aria-live": "polite" }); document.body.append(toastEl); }
    toastEl.className = "sui-toast show" + (kind ? " " + (kind === "signin" ? "error" : kind) : "");
    toastEl.replaceChildren(...[el("span", {}, msg),
      kind === "signin" && S.signIn ? el("button", { type: "button", onclick: () => { toastEl.classList.remove("show"); S.signIn(); } }, "Sign in") : null].filter(Boolean));
    clearTimeout(toastT);
    toastT = setTimeout(() => toastEl.classList.remove("show"), kind ? 6000 : 3500);
  }

  // refs per contract §1, for items whose state has no `ref` yet
  const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60);
  const REF = {
    task: (t) => t.ref || (t.id ? "task:" + t.id : ""),
    mail: (m) => m.ref || (m.id ? "mail:" + m.id : ""),
    role: (r) => r.ref || (r.id || r.job_id ? "role:" + (r.job_id || r.id) : ""),
    assess: (a, code) => a.ref || (a.id ? "assess:" + a.id : code && a.title && !S.hasLock(a.title) ? `assess:${code}:${slug(a.title)}` : ""),
    course: (c) => c.ref || (c.code ? "course:" + c.code : ""),
    stock: (s) => s.ref || (s.symbol ? "stock:" + s.symbol : ""),
  };

  window.SUI = Object.assign(window.SUI || {}, { actions, dialLabel, acts: { notes, seen, toast, ref: REF, sets: SETS, local: LOCAL } });
})();
