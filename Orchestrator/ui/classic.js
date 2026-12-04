/* Orchestrator homepage: today's dial for every agent; beside it (2026-11-22, owner) Tasks (overdue, today,
   up next), Mail today, Classes and Stocks from the overview's `home` block; the agents and the week below. Public site: /api/state?agent=orchestrator + /api/ledger + the
   /api/live WebSocket. On the PC (127.0.0.1:8780): /api/overview + /api/ledger.
   View-only everywhere. Titles come from mail and portals: textContent only. */
(() => {
  const $ = (s) => document.querySelector(s);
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
  const hm = (iso) => (lk(iso) ? iso : iso ? iso.slice(11, 16) : "");
  const HANDLED = ["mail", "task", "merge", "block", "replan", "done"];
  const isPing = (e) => e.channels && e.channels.length;
  const isNews = (e) => SUI.isNews(e);                             // stock news: the grey outer ring, background
  const pc = (evs) => SUI.pingCounts(evs);
  const fmtDay = (d) => (lk(d) ? d : new Date(d + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }));
  const CLOUD = !["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) || new URLSearchParams(location.search).has("live");

  const ABOUT = {
    guardian: { text: "Watches Outlook and Google Tasks, and books time in my calendar to get things done.", page: "/guardian/", port: 8781 },
    equity: { text: "Watches my India and US stocks and pings me when news changes how one is valued.", page: "/equity/", port: 8784 },
  };

  let O = null, pages = null, T = null, L = null, dialObj = null;
  const SYS = { orchestrator: { short: "System", name: "System", color: "#ffb547" } };   // supervisor lines (not a ledger agent)
  const seen = new Set();
  let replay = null, weekData = [], bubbleT = null, lastNowId = null;
  const DID = { ping: "pinged me", digest: "sent my digest", alert: "flagged something urgent", mail: "sorted an email",
    task: "added a task", merge: "merged two duplicate tasks", block: "booked time in my calendar",
    replan: "moved a booked block", done: "closed a task", restart: "restarted a service", health: "checked the system" };
  const did = (e) => DID[e.kind] || "logged an update";
  const mins = (iso) => +iso.slice(11, 13) * 60 + +iso.slice(14, 16);
  const pad = (n) => String(Math.floor(n)).padStart(2, "0");
  // an answer with "redacted": false means the owner is signed in: his "⋯" menus show (SUI.acts.seen, a design rule)
  const getJSON = async (u) => { const r = await fetch(u, { cache: "no-store" }); if (!r.ok) throw new Error(r.status); const j = await r.json(); if (SUI.acts) SUI.acts.seen(j); return j; };

  // ---- live badge + clock (ticks every second)
  let connected = false;
  function setLive(on, text) {
    connected = on;
    $("#live").className = "sui-live" + (on ? "" : " off");
    $("#live-t").textContent = text || (on ? "Live" : "Offline");
  }
  setInterval(() => {
    const ist = new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(11, 19);
    $("#clock").textContent = ist + " IST";
  }, 1000);

  // ---- data
  async function loadOverview() {
    try {
      if (!CLOUD) O = await getJSON("/api/overview");
      else {
        try { O = await getJSON("/api/state?agent=orchestrator"); }
        catch (_) { O = { agents: [], needs_you: [] }; }
        if (SUI.acts) SUI.acts.notes("*", O.notes);           // the homepage's state carries every agent's notes
        if (!pages) { try { pages = await getJSON("/pages.json"); } catch (_) { pages = {}; } }
      }
      if (!CLOUD) setLive(true);
      if (!CLOUD) timelineLink(O.timeline);
      renderAgents(); renderHome(); renderSys(); if (T) renderNow();
    } catch (_) { if (!CLOUD) setLive(false); }
  }
  // the cross-app timeline (2026-12-04): a link on the PC homepage only. The site never has it: CLOUD pages skip this,
  // and the field comes only from the PC's own /api/overview (not /api/state, which the site mirrors)
  function timelineLink(href) {
    const right = document.querySelector(".top .right");
    if (!right || $("#tl-link") || href !== "/timeline/") return;
    const a = document.createElement("a");
    a.id = "tl-link"; a.href = href; a.className = "clock"; a.textContent = "Timeline ›";
    a.style.textDecoration = "none";
    right.prepend(a);
  }
  async function loadToday() { T = await getJSON("/api/ledger"); renderAgents(); renderNow(); return T; }

  // ---- Right now: one plain line on the latest thing that happened
  function renderNow() {
    const evs = (T && T.events) || [];
    const key = evs.filter((x) => !isNews(x) && x.kind !== "ack");
    const e = key[key.length - 1] || evs[evs.length - 1];
    const running = ((O && O.agents) || []).filter((a) => a.online).length;
    const tail = O && O.agents && O.agents.length ? ` · ${running} of ${ids().length} agents active` : "";
    const box = $("#now-text");
    if (!e) { box.replaceChildren(`All quiet so far today${tail}.`); return; }
    const gap = Math.max(0, Math.round((mins(T.now) - mins(e.ts))));
    const ago = gap < 1 ? "just now" : gap < 60 ? `${gap} min ago` : `at ${hm(e.ts)}`;
    box.replaceChildren(h("b", { style: "font-weight:500" }, `${short(e.agent)} ${did(e)}`), ": ", txt(e.title || ""),
      h("span", { class: "ago" }, ago + tail));
    if (lastNowId && lastNowId !== e.id) { $("#now").classList.remove("flash"); void $("#now").offsetWidth; $("#now").classList.add("flash"); }
    lastNowId = e.id;
  }

  // ---- pop-up on the dial next to the ping that just happened
  function showBubble(e) {
    const b = $("#bubble"), box = $(".dialbox");
    b.style.setProperty("--c", meta(e.agent).color || "#1e6cff");
    b.replaceChildren(h("div", { class: "bt" }, h("i"), `${hm(e.ts)} · ${short(e.agent)} ${did(e)}`), h("div", {}, e.title));
    const br = box.getBoundingClientRect(), n = document.querySelector("#dial .ping.newest");
    let x = br.width / 2 - 125, y = 16;
    if (n) {
      const r = n.getBoundingClientRect();
      x = r.right - br.left + 10; y = r.top - br.top - 12;
      if (x + 255 > br.width) x = r.left - br.left - 262;
    }
    b.style.left = Math.max(8, Math.min(br.width - 258, x)) + "px";
    b.style.top = Math.max(8, Math.min(br.height - 90, y)) + "px";
    b.classList.add("show");
    clearTimeout(bubbleT);
    bubbleT = setTimeout(() => b.classList.remove("show"), replay ? 1700 : 7000);
  }

  async function loadDial(day) {
    if (replay) return;
    try {
      L = day && T && day === T.day ? T : await getJSON("/api/ledger" + (day ? `?day=${day}` : ""));
      const opts = { events: L.events, agents: L.agents, day: L.day, now: L.now, onPick: pick };
      dialObj ? dialObj.update(opts) : (dialObj = SUI.dial($("#dial"), opts));
      $("#day").textContent = L.day === L.now.slice(0, 10) ? "Today" : fmtDay(L.day);
      if (!replay) $("#rp-day").textContent = "▶ " + dayLabel();
      const i = L.days.indexOf(L.day);
      $("#prev").disabled = i <= 0;
      $("#next").disabled = i < 0 || i >= L.days.length - 1;
      renderKeys(); bubbleFresh(); markWeek();
    } catch (_) { /* restarting */ }
  }

  // the shipped agents (ABOUT) plus any the overview lists, e.g. one added with the suite's "Add an agent"
  const known = (x) => !!ABOUT[x] || ((O && O.agents) || []).some((o) => o.id === x);
  const ids = () => {
    const a = (T && T.agents) || (L && L.agents) || {};
    const k = Object.keys(a).filter(known);
    for (const o of (O && O.agents) || []) if (o.id && !k.includes(o.id)) k.push(o.id);
    const num = (x) => (a[x] || {}).num || ov(x).num || 9;
    return (k.length ? k : Object.keys(ABOUT)).sort((x, y) => num(x) - num(y));
  };
  const meta = (id) => ((T && T.agents) || (L && L.agents) || {})[id] || SYS[id] || {};
  const ov = (id) => ((O && O.agents) || []).find((a) => a.id === id) || {};
  const name = (id) => meta(id).name || id;
  const short = (id) => meta(id).short || id;

  // ---- dial key + pings list
  function renderKeys() {
    // ring order comes from the dial itself, so the legend always matches it (outer ring first)
    const order = SUI.dialRings((T && T.agents) || (L && L.agents) || {}).filter((id) => known(id) || meta(id).short);
    const inner = order.filter((id) => id !== "equity");
    const sep = (i) => (i < inner.length - 1 ? ", " : "");
    $("#keys").replaceChildren(h("span", { class: "legend" },
      order.includes("equity") ? [h("i", { class: "grey" }), "Outer ring: stock news · "] : null,
      "inner rings: ", ...inner.map((id, i) => h("span", { class: "nm" }, h("i", { style: `background:${meta(id).color}` }), short(id), sep(i))),
      " · bars: booked time"));
  }
  // a ping that just happened pops up on the dial (the ping list beside the dial made way for the boxes, 2026-11-22)
  function bubbleFresh() {
    const list = L.events.filter(isPing);
    const first = !seen.size;
    const fresh = !first && !replay && T && L.day === T.day
      && list.filter((e) => !isNews(e) && !seen.has(e.id) && mins(T.now) - mins(e.ts) < 15).pop();
    list.forEach((e) => seen.add(e.id));
    if (fresh) setTimeout(() => showBubble(fresh), 50);
  }
  function pick(e) { if (!replay) showBubble(e); }

  // ---- agents
  function pageFor(id) {
    if (!CLOUD) { const o = ov(id); return o.online ? (o.url_local || `http://127.0.0.1:${(ABOUT[id] || o).port}/`) : null; }
    return pages && pages[id] ? pages[id] : null;
  }
  // App cards after the agents (2026-12-04, owner: show Relay and Relay Memory "as an agent only"). The site's build.py
  // writes them as JSON into #app-cards (name, text, status, href, color); the PC homepage has no such slot, so none show.
  const APPS = (() => {
    try { const j = JSON.parse((document.getElementById("app-cards") || {}).textContent || "[]"); return Array.isArray(j) ? j : []; }
    catch (_) { return []; }
  })();
  const appCard = (a) => h(a.href ? "a" : "div", { class: "sui-panel ag app", href: a.href || null, style: `--c:${a.color || "var(--sui-grey)"}` },
    h("div", { class: "row" }, h("h3", {}, String(a.name || "")), a.status ? h("span", { class: "st note" }, String(a.status)) : null),
    h("p", {}, String(a.text || "")),
    a.href ? h("span", { class: "open" }, "Open ›") : null);
  function renderAgents() {
    const evs = (T && T.events) || [];
    $("#agents").replaceChildren(...ids().map((id) => {
      const o = ov(id), mine = evs.filter((e) => e.agent === id);
      const on = o.online !== false && !(o.status || "").toLowerCase().includes("paus");
      const c = pc(mine);
      const link = pageFor(id);
      return h(link ? "a" : "div", { class: "sui-panel ag", href: link, style: `--c:${meta(id).color || "#1e6cff"}` },
        h("div", { class: "row" }, h("h3", {}, name(id)),
          h("span", { class: "st" + (on ? "" : " off") }, h("i"), on ? "Active" : "Paused")),
        h("p", {}, (ABOUT[id] || {}).text || ov(id).what || ""),
        h("div", { class: "n" },
          h("div", {}, h("b", {}, c.pings), h("span", {}, c.news && c.news < c.pings ? `Pings today · ${c.news} stock news` : c.news ? "Stock news today" : "Pings today")),
          h("div", {}, h("b", {}, c.handled), h("span", {}, "Handled")),
          h("div", {}, h("b", { class: c.open ? "open" : "" }, c.open), h("span", {}, "Open"))),
        link ? h("span", { class: "open" }, "Open ›") : null);
    }), ...APPS.map(appCard));
  }

  // ---- health + costs: two slim lines under the agent cards
  // costs in rupees: the overview's *_inr fields, else dollars at its usd_inr rate
  let fx = 88;
  const money = (v, inr) => {
    if (v == null && inr == null) return "–";
    if (SUI.locked && (SUI.locked(inr) || SUI.locked(v))) return SUI.locked(inr) ? inr : v;
    const r = typeof inr === "number" ? inr : typeof v === "number" ? v * fx : null;
    if (r == null) return String(inr != null ? inr : v);
    return r === 0 ? "₹0" : "₹" + (r >= 100 ? Math.round(r).toLocaleString("en-IN") : r >= 1 ? r.toFixed(2) : parseFloat(r.toPrecision(2)));
  };
  const agoMin = (iso) => { if (!iso) return null; const t = Date.parse(iso); return isNaN(t) ? null : Math.max(0, Math.round((Date.now() - t) / 60000)); };
  const agoTxt = (m) => (m == null ? "" : m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.floor(m / 60)} h ago`);
  let siteHealth = null;
  async function loadSiteHealth() {
    if (!CLOUD) return;
    try { siteHealth = await getJSON("/api/health"); renderSys(); } catch (_) { /* keep the PC's view */ }
  }
  // the other apps on the PC today (2026-12-04): one count per app, never what was said or read. The PC and the signed-in
  // owner get the PC's fixed words after the name ("heard 12 voice commands"); a visitor's copy holds only the name and a count bucket ("10+")
  const appsToday = () => {
    const ap = O && O.apps_today;
    return ap && Array.isArray(ap.apps) ? ap.apps.filter((a) => a && typeof a.name === "string" && (typeof a.label === "string" || typeof a.bucket === "string")) : [];
  };
  function renderSys() {
    const hl = O && O.health, co = O && O.costs, apps = appsToday();
    let box = document.getElementById("sys");
    if (!hl && !co && !apps.length) { if (box) box.hidden = true; return; }
    if (!box) {                      // an older cached index.html has no slot: make one under the cards
      box = h("div", { id: "sys", class: "sui-sys" });
      $("#agents").after(box);
    }
    box.hidden = false;
    const rows = [];
    if (hl) {
      const push = (siteHealth && siteHealth.last_push) || (hl.publisher && hl.publisher.last_push);
      const inc = hl.incidents || [];
      // an agent whose task the owner disabled is paused on purpose: grey "paused", like its card, never red "down"
      const paused = (a) => !a.up && (a.task_state || "").toLowerCase() === "disabled";
      const off = new Set((hl.agents || []).filter(paused).map((a) => "down:" + a.id));
      const since = (iso) => (lk(iso) || !iso || iso.slice(0, 10) === (O && O.day) ? hm(iso) : fmtDay(iso.slice(0, 10)) + " " + hm(iso));
      const open = inc.filter((i) => !off.has(i.key));
      rows.push(h("div", { class: "row" }, h("b", {}, "Health"),
        ...(hl.agents || []).map((a) => h("span", { class: "hs" + (a.up ? "" : paused(a) ? " paused" : " down"), title: a.last_check ? `Checked ${hm(a.last_check)}` : "" },
          h("i"), a.short, a.up ? null : paused(a) ? " paused" : " down")),
        push ? h("span", {}, `site updated ${agoTxt(agoMin(push))}`) : null,
        hl.checked_at ? h("span", { class: "dim" }, `checked ${hm(hl.checked_at)}`) : null,
        open.length ? open.map((i) => h("span", { class: "warn" }, `${i.title} · since ${since(i.since)}`))
          : (hl.agents || []).some((a) => !a.up && !paused(a)) ? null : h("span", { class: "dim" }, "no problems")));
    }
    if (co) {
      if (typeof co.usd_inr === "number" && co.usd_inr > 0) fx = co.usd_inr;
      const paid = (co.agents || []).filter((a) => a.month_usd > 0);
      const per = co.per_handled_today != null ? `${money(co.per_handled_today, co.per_handled_today_inr)} per handled ping today`
        : co.per_handled_month != null ? `${money(co.per_handled_month, co.per_handled_month_inr)} per handled ping this month` : "no handled pings yet";
      rows.push(h("div", { class: "row" }, h("b", {}, "Costs"),
        h("span", {}, `today ${money(co.today_usd, co.today_inr)}`), h("span", {}, `this month ${money(co.month_usd, co.month_inr)}`),
        ...paid.map((a) => h("span", { class: "dim" }, `${meta(a.id).short || a.short} ${money(a.today_usd, a.today_inr)} / ${money(a.month_usd, a.month_inr)}`)),
        h("span", {}, per)));
    }
    if (apps.length) {
      rows.push(h("div", { class: "row", id: "sys-apps" }, h("b", {}, "Apps"),
        ...apps.map((a) => h("span", {}, `${a.name} ${typeof a.label === "string" ? a.label : a.bucket}`)),
        h("span", { class: "dim" }, "today")));
    }
    box.replaceChildren(...rows);
  }

  // ---- week
  async function loadWeek() {
    if (!T) return;
    const days = T.days.filter((d) => d <= T.day).slice(-7);
    const sets = await Promise.all(days.map((d) => (d === T.day ? T : getJSON(`/api/ledger?day=${d}`).catch(() => null))));
    weekData = days.map((d, i) => ({ day: d, events: (sets[i] && sets[i].events) || [] }));
    const week = weekData.map((w) => ({ day: w.day, evs: w.events.filter(isPing), c: pc(w.events) }));
    const max = Math.max(1, ...week.map((w) => w.evs.length));
    $("#week").replaceChildren(...week.map((w) => h("button", { class: "wk", "data-day": w.day, onclick: () => { stopReplay(false); loadDial(w.day); },
      "aria-label": `${fmtDay(w.day)}: ${w.c.pings} pings, ${w.c.handled} handled`, title: `${w.c.pings} pings · ${w.c.handled} handled · ${w.c.news} stock news` },
      h("span", { class: "c" }, w.c.pings),
      h("span", { class: "col" },
        w.c.news ? h("i", { class: "low", style: `height:${(w.c.news / max) * 120}px`, title: `Stock news: ${w.c.news}` }) : null,
        ...ids().map((id) => {
          const n = w.evs.filter((e) => e.agent === id && !isNews(e)).length;
          return n ? h("i", { style: `height:${(n / max) * 120}px;background:${meta(id).color}`, title: `${short(id)}: ${n}` }) : null;
        })),
      h("span", { class: "d" }, w.day === T.day ? "Today" : fmtDay(w.day).split(" ")[0]))));
    markWeek();
  }
  function markWeek() { document.querySelectorAll(".wk").forEach((b) => b.setAttribute("aria-current", String(!!L && b.dataset.day === L.day))); }

  // ---- beside the dial: Tasks (overdue, today, up next) | Mail today, Classes, Stocks.
  // From the overview's `home` block; on the site visitors get the same lists with the details blurred.
  const HOME_ACAD_DAYS = 7;
  const linkTo = (id) => pageFor(id) || null;
  const row = (link, kids, cls = "") => h(link ? "a" : "div", { class: "it" + cls, href: link }, ...kids);
  const pr = (p) => (p ? h("span", { class: "pr" + (p === "P1" ? " p1" : "") }, p) : null);
  const sec = (label, n, warn) => h("div", { class: "sec" + (warn ? " warn" : "") }, label, h("b", {}, n));
  function head(id, n, page) {
    $("#n-" + id).textContent = n == null ? "" : n;
    const a = $("#go-" + id), u = linkTo(page);
    if (u) a.href = u; else a.removeAttribute("href");
    a.hidden = !u;
  }
  const empty = (t) => h("div", { class: "empty" }, t);
  // ---- task and mail choices on hover (design note: "when I hover on them, give me an option to remove, mark as not
  // important, or ... snooze"; tasks too, same day). Owner only: the PC page, or signed in on the site. Each choice waits 5 s
  // with Undo, then goes to POST /api/owner/act (Guardian's mail actions, OWNER_ACTIONS.md §4); the row leaves at once.
  const gone = new Map();                     // ref -> time hidden here (until the overview catches up)
  const isOwner = () => !CLOUD || document.documentElement.classList.contains("sui-owner");
  if (!CLOUD) document.documentElement.classList.add("home-local");
  const tomorrowDay = () => { const d = new Date(Date.now() + 5.5 * 3600e3); d.setUTCDate(d.getUTCDate() + 1);
    return d.toISOString().slice(0, 10); };
  // tasks: Guardian's task actions
  const TASK_CHOICES = (t, section) => [
    { a: "done", t: "✓ Done", tip: "Done (also in Google Tasks)", say: "Marked done" },
    section !== "next" ? { a: "due", t: "Tomorrow", tip: "Move it to tomorrow (also in Google Tasks)", say: "Moved to tomorrow",
      args: () => ({ date: tomorrowDay() }) } : null,
    t.at ? null : { a: "book", t: "Book time", tip: "Find time for it in my calendar", say: "Booking time", keep: true },
    { a: "hide", t: "Hide", tip: "Off my lists and no pings; the Google Task stays", say: "Hidden" },
  ].filter(Boolean);
  function addChoices(el, item, list, label) {
    if (!item.ref || lk(item.ref)) return el;
    el.append(h("span", { class: "hc", role: "group", "aria-label": label },
      ...list.map((c) => h("button", { type: "button", title: c.tip,
        onclick: (ev) => { ev.preventDefault(); ev.stopPropagation(); choose(item, c, el); } }, c.t))));
    el.classList.add("acts");
    return el;
  }
  // 2026-11-22: no Snooze on mail (owner: snoozing an email that isn't a task makes no sense); Make task is the way
  // to come back to one later, and the task can then move to Tomorrow.
  const MAIL_CHOICES = (m) => [
    { a: "done", t: "✓ Done", tip: "Handled: leave it here, dimmed", say: "Marked done", keep: true },
    { a: "notimportant", t: "Not important", tip: "Guardian learns it; it leaves this box", say: "Marked not important" },
    { a: "maketask", t: "Make task", tip: "Add it to my tasks", say: "Made a task", keep: true },
    m.pinned ? { a: "unpin", t: "Unpin", tip: "Unpin it in Outlook", say: "Unpinned in Outlook", keep: true }
      : { a: "pin", t: "Pin", tip: "Pin it in Outlook", say: "Pinned in Outlook", keep: true },
  ];
  let pendAct = null;
  function homeToast(text, undo) {
    let t = document.getElementById("htoast");
    if (!t) { t = h("div", { id: "htoast", class: "htoast", role: "status", "aria-live": "polite" }); document.body.append(t); }
    t.replaceChildren(text, undo ? h("button", { type: "button", onclick: undo }, "Undo") : null);
    t.classList.add("on"); clearTimeout(t._t); t._t = setTimeout(() => t.classList.remove("on"), undo ? 5000 : 2400);
  }
  async function sendAct(body) {
    try {
      const r = await fetch("/api/owner/act", { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin",
        cache: "no-store", body: JSON.stringify(body) });
      if (r.ok) { homeToast(CLOUD ? "Saved; the PC applies it in a few seconds" : "Saved"); setTimeout(loadOverview, CLOUD ? 9000 : 3000); return; }
      if (r.status === 401 && SUI.signIn) setTimeout(SUI.signIn, 300);
      throw new Error(r.status === 401 ? "Sign in again" : r.status === 409 ? "Can't do that for this email" : "Couldn't save");
    } catch (e) { gone.delete(body.ref); renderHome(); homeToast(e.message || "Couldn't save"); }
  }
  function choose(m, c, rowEl) {
    if (!isOwner()) return;
    if (pendAct) { clearTimeout(pendAct.timer); pendAct.fire(); }             // the previous choice goes now
    const body = { agent: "guardian", ref: m.ref, action: c.a, args: c.args ? c.args() : {} };
    if (c.keep) { if (c.a === "done") rowEl.classList.add("done"); }        // pin / make task / book: the row stays as is
    else { gone.set(m.ref, Date.now()); renderHome(); }
    const fire = () => { pendAct = null; sendAct(body); };
    pendAct = { fire, timer: setTimeout(fire, 5000) };
    homeToast(c.say, () => { if (!pendAct) return; clearTimeout(pendAct.timer); pendAct = null; gone.delete(m.ref); rowEl.classList.remove("done"); renderHome(); homeToast("Undone"); });
  }
  function mailRow(m, link, low) {
    const el = row(link, [
      h("span", { class: "tt" }, m.important ? h("i", { class: "imp", title: "Important" }) : null, m.pinned ? h("span", { class: "pin", title: "Pinned in Outlook" }, "📌") : null,
        m.sender ? h("span", { class: "from" }, m.sender) : null, m.subject),
      h("span", { class: "w" }, hm(m.received)),
      m.preview ? h("span", { class: "sub" }, m.preview) : null,
      // the learned order (owner's yes, 3 Dec: "you can reorder them"): one plain line saying why this mail moved
      m.learned_note ? h("span", { class: "sub why" }, m.learned_note) : null], (m.handled ? " done" : "") + (low ? " low" : ""));
    return addChoices(el, m, MAIL_CHOICES(m).filter((c) => !(m.handled && c.a === "done") && !(low && c.a === "notimportant")),
      "Choices for this email");
  }
  for (const [r, t] of gone) if (Date.now() - t > 120000) gone.delete(r);

  function renderHome() {
    const H = (O && O.home) || null;
    // a box shows only when its agent is here: a copy without the Academic agent has no Classes box (2026-12-02)
    const here = (id) => !O || !O.agents || O.agents.some((a) => a.id === id);
    $("#bx-acad").style.display = here("academic") ? "" : "none";
    if (!H) {
      // an older overview without the home block: show what needs me, so the boxes are never blank
      const n = (O && O.needs_you) || [];
      head("tasks", n.length || "", "guardian"); head("mail", "", "guardian"); head("acad", "", "academic"); head("stocks", "", "equity");
      $("#tasks").replaceChildren(...(n.length ? n.map((x) => row(linkTo(x.agent), [h("span", { class: "tt" }, x.title),
        h("span", { class: "w" + (x.level === "warn" ? " warn" : "") }, x.when || ""),
        x.learned && x.learned.note ? h("span", { class: "sub why" }, x.learned.note) : null])) : [empty(O ? "Nothing waiting." : "Connecting…")]));
      ["#mail", "#acad", "#stocks"].forEach((s) => $(s).replaceChildren(empty(O ? "–" : "Connecting…")));
      return;
    }
    if (typeof H.usd_inr === "number" && H.usd_inr > 0) fx = H.usd_inr;
    // Tasks: overdue, today, up next
    const tk = H.tasks || {}, keep = (x) => !gone.has(x.ref);
    const od = (tk.overdue || []).filter(keep), td = (tk.today || []).filter(keep), nx = (tk.next || []).filter(keep);
    const g = linkTo("guardian");
    const trow = (t, warn, section) => addChoices(row(g, [h("span", { class: "tt" }, pr(t.priority), t.title),
      h("span", { class: "w" + (warn ? " warn" : "") }, t.when || "")]), t, TASK_CHOICES(t, section), "Choices for this task");
    head("tasks", od.length + td.length, "guardian");
    const tl = [];
    if (od.length) tl.push(sec("Overdue", od.length, true), ...od.map((t) => trow(t, true, "overdue")));
    tl.push(sec("Today", td.length), ...(td.length ? td.map((t) => trow(t, false, "today")) : [empty("Nothing due today.")]));
    tl.push(sec("Up next", nx.length), ...(nx.length ? nx.map((t) => trow(t, false, "next")) : [empty("Nothing booked next.")]));
    $("#tasks").replaceChildren(...tl);
    // Mail today: only the important ones (overview), open first; the rest is just counted
    const ml = (H.mail || []).filter((m) => !gone.has(m.ref));
    head("mail", ml.length || "", "guardian");
    // the rest of today's mail sits below, dimmed (blurred for visitors), so the box is never empty
    const rest = (H.mail_rest || []).filter((m) => !gone.has(m.ref));
    const other = Math.max(H.mail_other || 0, rest.length);
    $("#mail").replaceChildren(...(ml.length ? [sec("Important", ml.length), ...ml.map((m) => mailRow(m, g))] : [empty(other ? "No important mail yet today." : "No mail yet today.")]),
      ...(rest.length ? [sec("Other", other), ...rest.map((m) => mailRow(m, g, true))]
        : other ? [h("div", { class: "more" }, `${other} other ${other === 1 ? "mail" : "mails"} today, not important`)] : []));
    // Classes: due in the next week
    const ac = H.academic || [];
    head("acad", ac.length || "", "academic");
    $("#acad").replaceChildren(...(ac.length ? ac.map((a) => row(linkTo("academic"), [
      h("span", { class: "tt" }, a.course ? h("span", { class: "from" }, a.course) : null, a.title),
      h("span", { class: "w" }, a.when || hm(a.due))]))
      : [empty(`Nothing due in the next ${HOME_ACAD_DAYS} days.`)]));
    // Stocks: only big or worrying moves on what I own
    const sk = H.equity || [];
    head("stocks", sk.length || "", "equity");
    const pct = (v) => (typeof v === "number" ? (v > 0 ? "+" : "") + v.toFixed(1) + "%" : "");
    $("#stocks").replaceChildren(...(sk.length ? sk.map((e) => row(linkTo("equity"), [
      h("span", { class: "tt" }, h("span", { class: "sym" }, e.symbol), e.title),
      h("span", { class: "chg " + (e.level || "") }, pct(e.chg_pct))]))
      : [empty("No big moves today.")]));
  }

  // ---- controls + live updates
  // ---- replay: plays today (or the last 7 days) on the dial, on a loop, until stopped
  const DUR = { day: 16000, week: 6500 };
  const RP_START = 6 * 60, RP_END = 24 * 60;  // design note: replays run 06:00 to midnight
  let replay0 = null;
  // the day on the dial
  const dayLabel = () => (!L || !T || L.day === T.day ? "Replay today" : `Replay ${fmtDay(L.day)}`);
  function startReplay(mode) {
    if (!T) return;
    const sel = L && L.day !== T.day ? { day: L.day, events: L.events } : { day: T.day, events: T.events };
    const days = mode === "day" || !weekData.length ? [sel] : weekData;
    replay0 = sel.day;                        // Stop brings the dial back to this day
    replay = { mode, days, i: 0, t0: performance.now(), shown: new Set(), lastCount: -1 };
    document.body.classList.add("replaying");
    const btn = $("#rp-" + mode);
    btn.setAttribute("aria-pressed", "true"); btn.textContent = "■ Stop";
    replay.timer = setInterval(tick, 60);
  }
  function stopReplay(restore = true) {
    if (!replay) return;
    clearInterval(replay.timer);
    replay = null;
    document.body.classList.remove("replaying");
    $("#rp-day").setAttribute("aria-pressed", "false");
    $("#rp-week").setAttribute("aria-pressed", "false"); $("#rp-week").textContent = "▶ Replay week";
    $("#bubble").classList.remove("show");
    const back = replay0 || (T && T.day);
    replay0 = null;
    if (restore && back) loadDial(back);
    else $("#rp-day").textContent = "▶ " + dayLabel();
  }
  function tick() {
    const r = replay, d = r.days[r.i], dur = DUR[r.mode];
    const frac = Math.min(1, (performance.now() - r.t0) / dur);
    const start = RP_START, end = d.day === T.day ? Math.max(RP_START + 1, mins(T.now)) : RP_END;
    const m = Math.min(1439, start + frac * Math.max(1, end - start));
    const iso = `${d.day}T${pad(m / 60)}:${pad(m % 60)}:00+05:30`;
    const evs = d.events.filter((e) => e.ts <= iso);
    dialObj.update({ events: evs, agents: T.agents, day: d.day, now: iso, onPick: pick });
    $("#day").textContent = `${d.day === T.day ? "Today" : fmtDay(d.day)} · ${iso.slice(11, 16)}`;
    $("#rpbar").style.width = ((r.i + frac) / r.days.length) * 100 + "%";
    if (evs.length !== r.lastCount) {
      r.lastCount = evs.length;
      L = { day: d.day, days: T.days, now: iso, agents: T.agents, events: evs };
      const fresh = evs.filter((e) => isPing(e) && !isNews(e) && !r.shown.has(e.id));
      fresh.forEach((e) => r.shown.add(e.id));
      if (fresh.length) showBubble(fresh[fresh.length - 1]);
    }
    if (frac >= 1) {
      r.i += 1; r.t0 = performance.now(); r.lastCount = -1;
      if (r.i >= r.days.length) { r.i = 0; r.shown = new Set(); }      // loop
    }
  }
  $("#rp-day").addEventListener("click", () => { const on = replay && replay.mode === "day"; stopReplay(on); if (!on) startReplay("day"); });
  $("#rp-week").addEventListener("click", () => { const on = replay && replay.mode === "week"; stopReplay(on); if (!on) startReplay("week"); });

  $("#prev").addEventListener("click", () => { stopReplay(false); const i = L.days.indexOf(L.day); if (i > 0) loadDial(L.days[i - 1]); });
  $("#next").addEventListener("click", () => { stopReplay(false); const i = L.days.indexOf(L.day); if (i >= 0 && i < L.days.length - 1) loadDial(L.days[i + 1]); });

  async function refreshToday() {
    try { const was = !L || (T && L.day === T.day); await loadToday(); if (was) loadDial(T.day); } catch (_) {}
  }
  // ---- request budget (2026-11-21): the site sits on Cloudflare's free 100,000 requests/day. Pushes are
  // batched (2 s), held while the tab is hidden, and polls are skipped while hidden and stretched to
  // LIVE_POLL_MS while the WebSocket is up. On the PC (127.0.0.1) the polls run as before.
  const LIVE_POLL_MS = 5 * 60000;
  let liveUp = false;
  const pend = { overview: false, today: false, week: false, timer: null };
  function flush() {
    pend.timer = null;
    if (document.hidden) return;
    const o = pend.overview, t = pend.today, w = pend.week;
    pend.overview = pend.today = pend.week = false;
    if (o) loadOverview();
    if (t) refreshToday().then(() => { if (w) loadWeek(); });
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden && (pend.overview || pend.today)) flush(); });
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
  function live() {
    if (!CLOUD || !("WebSocket" in window)) return;
    let ws, wait = 1000, beat;
    const open = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live`);
      ws.onopen = () => { wait = 1000; liveUp = true; setLive(true); beat = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000); };
      ws.onmessage = (m) => {
        let d; try { d = JSON.parse(m.data); } catch (_) { return; }
        if (d.type === "events") pend.today = true;
        else if (d.type === "state") { if (d.agent !== "orchestrator") return; pend.overview = true; }   // the homepage shows only the overview
        else if (d.type === "resync") { pend.overview = pend.today = pend.week = true; }
        else return;
        if (!pend.timer) pend.timer = setTimeout(flush, 2000);       // a burst of pushes = one reload
      };
      ws.onclose = () => { clearInterval(beat); liveUp = false; setLive(false, "Reconnecting"); setTimeout(open, wait); wait = Math.min(30000, wait * 2); };
    };
    open();
  }

  (async () => {
    loadOverview(); loadSiteHealth();
    try { await loadToday(); await loadDial(T.day); loadWeek(); }
    catch (_) { $("#now-text").replaceChildren("Can't reach the agents right now."); }
    live();
    poll(() => { loadOverview(); refreshToday(); }, CLOUD ? 30000 : 15000);
    poll(loadSiteHealth, CLOUD ? 5 * 60000 : 60000);
    poll(loadWeek, 10 * 60000);
  })();
})();
