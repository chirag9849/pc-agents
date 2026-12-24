/* Shared behaviour for every agent page: helpers, the red LIVE badge, and the day panel
   (dial + pings list, pop-up on each new ping, Replay today, previous/next day).
   SUI.page.dayPanel(host, {agent}) ; SUI.page.live({onEvents, onState}) ; SUI.page.h(...)
   Titles come from mail and portals: nodes are built with textContent only. */
(function () {
  const CLOUD = !["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) || new URLSearchParams(location.search).has("live");
  // the PC dashboards show the owner's "⋯" menus too, posting to the agent's own /api/owner/act
  if (!CLOUD) document.documentElement.classList.add("sui-local");
  const acts = () => window.SUI && SUI.acts;
  // hidden values on the public site (U+2063 ...) render blurred: SUI.text (sui.js); plain text otherwise
  const txt = (c) => (window.SUI && SUI.text ? SUI.text(c) : document.createTextNode(String(c)));
  function h(tag, attrs = {}, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "style") el.style.cssText = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) el.append(c instanceof Node ? c : txt(c));
    return el;
  }
  const lk = (v) => window.SUI && SUI.locked && SUI.locked(v);         // a hidden value (public site) passes through, drawn blurred
  const hm = (iso) => (lk(iso) ? iso : iso ? String(iso).slice(11, 16) : "");
  const fmtDay = (d) => (lk(d) ? d : new Date(d + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }));
  const mins = (iso) => +iso.slice(11, 13) * 60 + +iso.slice(14, 16);
  const pad = (n) => String(Math.floor(n)).padStart(2, "0");
  const isPing = (e) => (e.channels && e.channels.length) || e.unsent;      // the same rule as SUI.isPing (dial.js)
  const isLow = (e) => e.priority === "low";        // routine stock news (roundups, briefs): listed last, no pop-up
  const DID = { ping: "alerted me", digest: "sent my digest", alert: "flagged something urgent", mail: "sorted an email",
    task: "added a task", merge: "merged duplicate tasks", block: "booked time", replan: "moved a booked block", done: "closed a task" };
  // Plain groups for the list beside the dial. An event may name its own group (e.group).
  const GROUPS = ["Urgent", "Deadlines", "Reminders", "New", "News", "Summaries ready", "Booked time", "Emails", "Tasks", "Done", "Updates", "Routine news"];
  function groupOf(e) {
    const t = e.title || "", d = e.detail || "";
    if (e.group && GROUPS.includes(e.group)) return e.group;
    if (isLow(e)) return "Routine news";
    if (e.kind === "alert" || e.priority === "high") return "Urgent";
    if (e.kind === "digest" || /^(summary ready|lecture summary|full analysis ready|revision pack|first draft|flashcards|tonight's brief)/i.test(t)) return "Summaries ready";
    if (/^(reminder|cold-call|tomorrow's prep|up next)/i.test(t) || /^up next/i.test(d)) return "Reminders";
    if (/^(deadline|due |submitted|new assignment)|closes within/i.test(t) || /^deadline/i.test(d)) return "Deadlines";
    if (e.kind === "block" || e.kind === "replan") return "Booked time";
    if (e.kind === "mail") return "Emails";
    if (/^(positive|negative|neutral)\b/i.test(d)) return "News";
    if (/^new\b/i.test(t) || /^new /i.test(d)) return "New";
    if (e.kind === "done") return "Done";
    if (e.kind === "task" || e.kind === "merge") return "Tasks";
    return "Updates";
  }
  // One plain sentence per event.
  function sentence(e) {
    const t = e.title || "";
    if (e.kind === "block" && !/^(review|draft|booked)/i.test(t)) return "Booked time: " + t;
    if (e.kind === "block" && /^draft:/i.test(t)) return "Booked time to draft " + t.slice(6).trim();
    if (e.kind === "replan") return "Moved a missed block: " + t;
    if (e.kind === "merge") return "Merged a duplicate: " + t;
    if (e.kind === "done" && !/^(submitted|full analysis|done)/i.test(t)) return "Done: " + t;
    if (e.kind === "task" && /^from mail/i.test(e.detail || "")) return "New task: " + t;
    if (e.kind === "ping" && /^new role/i.test(e.detail || "")) return "New role: " + t;
    return t;
  }
  // an answer with "redacted": false means the owner is signed in: his "⋯" menus show (SUI.acts.seen)
  const getJSON = async (u) => { const r = await fetch(u, { cache: "no-store" }); if (!r.ok) throw new Error(r.status); const j = await r.json(); if (acts()) acts().seen(j); return j; };

  // ---- request budget (2026-11-21): the public site sits on Cloudflare's free 100,000 requests/day.
  // On the public site a poll is skipped while the tab is hidden, stretched to LIVE_POLL_MS while the
  // live WebSocket is up (pushes bring the news), and run once when the tab is shown again.
  // On the PC (127.0.0.1) nothing changes: a plain setInterval.
  const LIVE_POLL_MS = 5 * 60000;
  let liveUp = false;
  function poll(fn, ms) {
    if (!CLOUD) return setInterval(fn, ms);
    let last = Date.now();
    const run = () => { last = Date.now(); fn(); };
    document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() - last >= ms) run(); });
    return setInterval(() => {
      if (document.hidden || Date.now() - last < (liveUp ? Math.max(ms, LIVE_POLL_MS) : ms)) return;
      run();
    }, ms);
  }

  // ---- LIVE badge (element #live with an inner span) ----------------------------------
  function setLive(on, text) {
    const b = document.getElementById("live");
    if (!b) return;
    b.className = "sui-live" + (on ? "" : " off");
    b.lastChild.textContent = text || (on ? "Live" : "Offline");
  }
  function live(handlers = {}) {
    if (!CLOUD || !("WebSocket" in window)) { setLive(true); return; }
    let wait = 1000;
    const pend = { state: new Set(), events: false, list: [], timer: null };
    const flush = () => {                         // hidden tab: keep it pending until it is shown
      pend.timer = null;
      if (document.hidden) return;
      const states = [...pend.state], evs = pend.events ? pend.list.splice(0) : null;
      pend.state.clear(); pend.events = false;
      if (handlers.onState) states.forEach((a) => handlers.onState(a || undefined));
      if (evs && handlers.onEvents) handlers.onEvents(evs);
    };
    document.addEventListener("visibilitychange", () => { if (!document.hidden && (pend.state.size || pend.events)) flush(); });
    const open = () => {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live`);
      let beat;
      ws.onopen = () => { wait = 1000; liveUp = true; setLive(true); beat = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000); };
      ws.onmessage = (m) => {
        let d; try { d = JSON.parse(m.data); } catch (_) { return; }
        if (d.type === "events") { pend.events = true; pend.list.push(...(d.events || [])); }
        else if (d.type === "state") pend.state.add(d.agent || null);
        else if (d.type === "resync") { pend.state.add(null); pend.events = true; }
        else return;
        if (!pend.timer) pend.timer = setTimeout(flush, 2000);       // a burst of pushes = one reload
      };
      ws.onclose = () => { clearInterval(beat); liveUp = false; setLive(false, "Reconnecting"); setTimeout(open, wait); wait = Math.min(30000, wait * 2); };
    };
    open();
  }

  // ---- day panel ---------------------------------------------------------------------
  function dayPanel(host, opts) {
    const agent = opts.agent;
    const title = document.createTextNode("Today");
    const head = h("h2", {}, title,
      h("span", { class: "right" },
        h("button", { class: "sui-btn rp", "aria-pressed": "false" }, "▶ Replay today"),
        h("button", { class: "sui-btn", "aria-label": "Previous day" }, "‹"),
        h("span", { class: "sui-tag" }, ""),
        h("button", { class: "sui-btn", "aria-label": "Next day" }, "›")));
    // a visitor's list says what kinds of alert there were, never when (owner, 22 Dec 2026): no day, no replay, no times
    const untimed = () => !!(L && L.times_hidden === true);
    const [rpBtn, prevBtn, dayTag, nextBtn] = head.querySelector(".right").children;
    const dialEl = h("div"), bubble = h("div", { class: "bubble" }), keys = h("div", { class: "keys" });
    const list = h("div", { class: "sui-panel pings", "aria-live": "polite" });
    host.replaceChildren(head, h("div", { class: "day" }, h("div", { class: "sui-panel dialbox" }, dialEl, bubble, keys), list));

    let L = null, today = null, dial = null, replay = null, bubbleT = null;
    const seen = new Set();
    const color = () => SUI.agentColor(((L && L.agents && L.agents[agent]) || {}).color) || "#1e6cff";

    function showBubble(e) {
      bubble.style.setProperty("--c", color());
      bubble.replaceChildren(h("div", { class: "bt" }, `${e.ts ? hm(e.ts) + " · " : ""}${DID[e.kind] || "update"}`), h("div", {}, e.title));
      const box = bubble.parentElement.getBoundingClientRect(), n = dialEl.querySelector(".ping.newest");
      let x = box.width / 2 - 125, y = 14;
      if (n) { const r = n.getBoundingClientRect(); x = r.right - box.left + 10; y = r.top - box.top - 12; if (x + 255 > box.width) x = r.left - box.left - 262; }
      bubble.style.left = Math.max(8, Math.min(box.width - 258, x)) + "px";
      bubble.style.top = Math.max(8, Math.min(box.height - 90, y)) + "px";
      bubble.classList.add("show");
      clearTimeout(bubbleT);
      bubbleT = setTimeout(() => bubble.classList.remove("show"), replay ? 1700 : 7000);
    }
    // The day's events in plain groups (Deadlines, Reminders, New, Summaries ready, ...), newest first.
    function renderList(evs, isLive) {
      const bare = untimed();
      if (bare) isLive = false;                                               // no "it just came in"
      const rows = evs.filter((e) => e.kind !== "ack").slice().reverse();     // acks only mark their ping "handled"
      const first = !seen.size;
      const fresh = isLive && !first && rows.find((e) => isPing(e) && !isLow(e) && !seen.has(e.id) && mins(L.now) - mins(e.ts) < 15);
      const groups = new Map(GROUPS.map((g) => [g, []]));
      for (const e of rows) groups.get(groupOf(e)).push(e);
      const out = [];
      for (const [g, list_] of groups) {
        if (!list_.length) continue;
        out.push(h("div", { class: "gh" }, h("b", {}, g), h("span", {}, String(list_.length))));
        for (const e of list_.slice(0, 12)) {
          const isNew = !first && !bare && !seen.has(e.id); seen.add(e.id);
          const low = isLow(e), done = SUI.isHandled && SUI.isHandled(e, evs);
          const row = h("div", { class: "pg" + (bare ? " bare" : "") + (isNew ? " fresh" : "") + (isPing(e) ? " ping" : "") + (low ? " low" : "") + (done ? " done" : ""), id: `pg-${e.id}` },
            bare ? null : h("span", { class: "tm" }, e.untimed ? "" : hm(e.ts)),
            h("div", {}, h("div", { class: "ti" }, sentence(e), done ? h("span", { class: "tag ok" }, "handled") : null),
              e.detail && !low ? h("div", { class: "k" }, e.detail) : null));
          // the owner's menu on a ping: Done / Snooze / Stop pinging me about this / Note, on the ping's ref
          if (isPing(e) && e.ref && SUI.actions && !replay) SUI.actions(row, { agent: e.agent || agent, ref: e.ref, set: "ping", item: e, title: sentence(e), noteAt: row.lastChild });
          out.push(row);
        }
      }
      rows.forEach((e) => seen.add(e.id));
      list.replaceChildren(...(out.length ? out : [h("div", { class: "empty" }, bare ? "Nothing yet." : "Nothing yet today.")]));
      if (fresh) setTimeout(() => showBubble(fresh), 50);
    }
    function pick(e) {
      const row = document.getElementById("pg-" + e.id);
      if (row) { row.scrollIntoView({ block: "nearest", behavior: "smooth" }); row.classList.add("hl"); setTimeout(() => row.classList.remove("hl"), 1500); }
    }
    function draw(evs, now) {
      const o = { events: evs, agents: L.agents, day: L.day, now, onPick: pick, rings: [agent], untimed: untimed() };      // only this agent's ring, in its own colour
      dial ? dial.update(o) : (dial = SUI.dial(dialEl, o));
    }
    async function load(day) {
      if (replay) return;
      try {
        const qs = new URLSearchParams({ agent });
        if (day) qs.set("day", day);
        L = await getJSON("/api/ledger?" + qs);
        L.events = L.events.filter((e) => !e.agent || e.agent === agent);      // some local servers send every agent
        if (!day || day === L.now.slice(0, 10)) today = L;
        title.data = untimed() ? "Alerts" : "Today";
        head.lastChild.hidden = untimed();
        draw(L.events, L.now);
        dayTag.textContent = L.day === L.now.slice(0, 10) ? "Today" : fmtDay(L.day);
        const i = L.days.indexOf(L.day);
        prevBtn.disabled = i <= 0; nextBtn.disabled = i < 0 || i >= L.days.length - 1;
        const c = SUI.pingCounts(L.events);
        keys.textContent = `${c.pings} alert${c.pings === 1 ? "" : "s"} · ${c.handled} handled · ${c.open} open` + (c.news && c.news < c.pings ? ` · ${c.news} stock news` : "") +
          ` · ${c.quiet} done quietly`;
        renderList(L.events, L.day === L.now.slice(0, 10));
      } catch (_) { /* restarting */ }
    }
    function stop(restore = true) {
      if (!replay) return;
      clearInterval(replay.timer); replay = null;
      rpBtn.textContent = "▶ Replay today"; rpBtn.setAttribute("aria-pressed", "false");
      if (restore) load();
    }
    rpBtn.addEventListener("click", () => {
      if (replay) return stop();
      if (!today || untimed()) return;
      const d = today, first = d.events.length ? mins(d.events[0].ts) : 360, start = Math.min(360, first), end = mins(d.now);
      replay = { t0: performance.now(), shown: new Set(), last: -1 };
      rpBtn.textContent = "■ Stop"; rpBtn.setAttribute("aria-pressed", "true");
      replay.timer = setInterval(() => {
        const frac = Math.min(1, (performance.now() - replay.t0) / 14000);
        const m = Math.min(1439, start + frac * Math.max(1, end - start));
        const iso = `${d.day}T${pad(m / 60)}:${pad(m % 60)}:00+05:30`;
        const evs = d.events.filter((e) => e.untimed || e.ts <= iso);
        L = d; draw(evs, iso); dayTag.textContent = "Today · " + iso.slice(11, 16);
        if (evs.length !== replay.last) {
          replay.last = evs.length; renderList(evs, false);
          const nw = evs.filter((e) => isPing(e) && !isLow(e) && !replay.shown.has(e.id)); nw.forEach((e) => replay.shown.add(e.id));
          if (nw.length) showBubble(nw[nw.length - 1]);
        }
        if (frac >= 1) { replay.t0 = performance.now(); replay.shown = new Set(); replay.last = -1; }   // loop
      }, 60);
    });
    prevBtn.addEventListener("click", () => { stop(false); const i = L.days.indexOf(L.day); if (i > 0) load(L.days[i - 1]); });
    nextBtn.addEventListener("click", () => { stop(false); const i = L.days.indexOf(L.day); if (i >= 0 && i < L.days.length - 1) load(L.days[i + 1]); });
    load();
    poll(() => { if (!L || L.day === (today && today.day)) load(); }, 30000);
    return { refresh: () => { if (!L || !today || L.day === today.day) load(); } };
  }

  // ---- side panel: SUI.page.drawer(nodes) opens it; Esc, the background or ✕ closes it
  let drawerEl = null, drawerBg = null;
  function drawer(...kids) {
    if (!drawerEl) {
      drawerEl = h("aside", { class: "drawer", role: "dialog", "aria-modal": "true" });
      drawerBg = h("div", { class: "drawer-bg", onclick: () => closeDrawer() });
      document.documentElement.append(drawerEl, drawerBg);      // outside body: body styles can't shift a fixed panel
      document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
    }
    drawerEl.replaceChildren(h("button", { class: "sui-btn x", "aria-label": "Close", onclick: () => closeDrawer() }, "✕"), ...kids.flat(3).filter((k) => k != null && k !== false));
    drawerEl.scrollTop = 0;
    requestAnimationFrame(() => { drawerEl.classList.add("open"); drawerBg.classList.add("open"); });
  }
  function closeDrawer() { if (drawerEl) { drawerEl.classList.remove("open"); drawerBg.classList.remove("open"); } }

  window.SUI = window.SUI || {};
  window.SUI.page = { CLOUD, h, hm, fmtDay, getJSON, live, setLive, poll, dayPanel, DID, drawer, closeDrawer };
})();
