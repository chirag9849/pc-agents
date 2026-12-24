/* Orchestrator homepage: today's dial for every agent; beside it (2026-11-22, owner) Tasks (overdue, today,
   up next), Mail today, Classes and Stocks from the overview's `home` block; then the agents and apps in named sections, and the closed System status. Public site: /api/state?agent=orchestrator + /api/ledger + the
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
  const isPing = (e) => SUI.isPing(e);
  const isNews = (e) => SUI.isNews(e);                             // stock news: the grey outer ring, background
  const pc = (evs) => SUI.pingCounts(evs);
  const fmtDay = (d) => (lk(d) ? d : new Date(d + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }));
  const CLOUD = !["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) || new URLSearchParams(location.search).has("live");

  const HIDDEN = [];

  const ABOUT = {
    guardian: { text: "My mail is sorted here, and every task gets time in my calendar.", page: "/guardian/", section: "My Day", port: 8781 },
    equity: { text: "See how my Indian and US stocks are doing, with the news about them.", page: "/equity/", section: "Money and Investing", port: 8784 },
  };

  // an agent added on the PC describes itself in its own words; on the page a visitor's words win
  const SAYS = {};

  // The homepage's sections, in the order shown, one line each (owner, 24 Dec 2026: this order; GitHub Uploads comes last,
  // from build.py). Each card names its section in ONE field, `section`: ABOUT / SAYS here, an added agent's own entry,
  // build.py APP_CARDS. A new name gets its own section after these; no name at all goes to DEFAULT_SECTION. My Day is
  // drawn in index.html, because the dial and the lists are part of it; its cards go under them.
  const SECTIONS = {
    "My Day": "",
    "AI Tools": "I built these to get more out of AI.",
    "Money and Investing": "See which stocks to watch.",
    "Jobs": "Find out what a role really involves before you apply.",
  };
  const DEFAULT_SECTION = "My Day";

  // A failed load says so and never looks like "all clear" (2026-12-22). The last good answer stays on the page.
  let badO = false, badT = false;                                  // the last try for the overview / today's log failed
  const CANT = "Can't load this right now.";
  let O = null, pages = null, T = null, L = null, dialObj = null;
  const SYS = { orchestrator: { short: "System", name: "System", color: "#ffb547" } };   // supervisor lines (not a ledger agent)
  // names, order and colours while neither the overview nor the log has loaded (the same as ledger.py AGENTS)
  const FALL = {
    guardian: { num: 1, name: "Outlook & Tasks Guardian", short: "Guardian", color: "#1e6cff" },
    equity: { num: 4, name: "Equity Intelligence", short: "Equity", color: "#7fd6a0" },
  };
  const seen = new Set();
  let replay = null, weekData = [], bubbleT = null, lastNowId = null;
  const DID = { ping: "alerted me", digest: "sent my digest", alert: "flagged something urgent", mail: "sorted an email",
    task: "added a task", merge: "merged two duplicate tasks", block: "booked time in my calendar",
    replan: "moved a booked block", done: "closed a task", restart: "restarted a service", health: "checked the system" };
  const SYSTEM = { restart: "The system restarted a part that had stopped", health: "The system checked itself" };
  const did = (e) => DID[e.kind] || "logged an update";
  const mins = (iso) => +iso.slice(11, 13) * 60 + +iso.slice(14, 16);
  const pad = (n) => String(Math.floor(n)).padStart(2, "0");
  // an answer with "redacted": false means the owner is signed in: his "⋯" menus show (SUI.acts.seen, a design rule)
  const getJSON = async (u) => { const r = await fetch(u, { cache: "no-store" }); if (!r.ok) throw new Error(r.status); const j = await r.json(); if (SUI.acts) SUI.acts.seen(j); return strip(j); };
  // every answer passes here once, so a HIDDEN agent reaches no part of the page (an overview, a day's log or the health)
  const shown = (id) => !HIDDEN.includes(id);
  function strip(j) {
    if (!j || !HIDDEN.length) return j;
    // by its key ("down:academic"), or by its name at the start of the title: a visitor's keys are scrambled
    const about = (i) => HIDDEN.some((id) => String(i.key || "").includes(id) || String(i.title || "").startsWith((FALL[id] || {}).short || id));
    if (Array.isArray(j.agents)) j.agents = j.agents.filter((a) => shown(a.id));
    else if (j.agents) j.agents = Object.fromEntries(Object.entries(j.agents).filter(([id]) => shown(id)));
    if (Array.isArray(j.events)) j.events = j.events.filter((e) => shown(e.agent));
    if (Array.isArray(j.needs_you)) j.needs_you = j.needs_you.filter((n) => shown(n.agent));
    if (j.home && !shown("academic")) j.home.academic = [];
    if (j.health) {
      if (Array.isArray(j.health.agents)) j.health.agents = j.health.agents.filter((a) => shown(a.id));
      if (Array.isArray(j.health.incidents)) j.health.incidents = j.health.incidents.filter((i) => !about(i));
    }
    return j;
  }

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
      if (!CLOUD) {
        try { O = await getJSON("/api/overview"); badO = false; } catch (e) { badO = true; renderAgents(); renderHome(); throw e; }
      } else {
        try { O = await getJSON("/api/state?agent=orchestrator"); badO = false; }
        catch (_) { badO = true; }
        if (SUI.acts && O) SUI.acts.notes("*", O.notes);           // the homepage's state carries every agent's notes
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
  async function loadToday() {
    try { T = await getJSON("/api/ledger"); badT = false; } catch (e) { badT = true; renderAgents(); throw e; }
    renderAgents(); renderNow(); return T;
  }

  // A visitor's copy says how many alerts and mails, never when (owner, 22 Dec 2026): no day, no replay, no "x min ago".
  const bare = () => !!(T && T.times_hidden === true);
  const word = (el, t) => { if (el && el.firstChild && el.firstChild.data !== t) el.firstChild.data = t; };
  function wording() {
    const b = bare();
    document.body.classList[b ? "add" : "remove"]("bare");       // index.html: no replay, no Now line, a shorter Tasks box
    word($("#now .lab"), b ? "Latest" : "Now"); word($("#bx-mail h3"), b ? "Mail " : "Mail today ");
  }

  // ---- Right now: one plain line on the latest thing that happened
  function renderNow() {
    wording();
    const finished = (x) => ["done", "ack", "replan"].includes(x.kind) && !(x.channels && x.channels.length);
    const evs = ((T && T.events) || []).filter((x) => (bare() ? !finished(x) : !x.untimed));      // a visitor's finished items come last, in no order
    // stock news stays out of this line, unless it is urgent (2026-12-22: an urgent alert was skipped for a system check)
    const key = evs.filter((x) => (!isNews(x) || x.priority === "high") && x.kind !== "ack");
    const e = key[key.length - 1] || evs[evs.length - 1];
    const tail = !O && badO ? " · can't load the agents' status" : "";       // what is wrong otherwise: System status
    const box = $("#now-text");
    if (!e) { box.replaceChildren(`All quiet so far${bare() ? "" : " today"}${tail}.`); return; }
    const gap = bare() ? 0 : Math.max(0, Math.round((mins(T.now) - mins(e.ts))));
    const ago = bare() ? "" : gap < 1 ? "just now" : gap < 60 ? `${gap} min ago` : `at ${hm(e.ts)}`;
    // a system line says what happened; a visitor, whose title is hidden, gets one plain sentence and no blur
    const own = SYSTEM[e.kind], b = (...x) => h("b", { style: "font-weight:500" }, ...x);
    box.replaceChildren(...(own ? (e.title && !SUI.locked(e.title) ? [b("System"), ": ", e.title] : [b(own)])
      : [b(`${short(e.agent)} ${did(e)}`), ": ", txt(e.title || "")]),
      h("span", { class: "ago" }, ago ? ago + tail : tail.replace(/^ · /, "")));
    if (lastNowId && lastNowId !== e.id) { $("#now").classList.remove("flash"); void $("#now").offsetWidth; $("#now").classList.add("flash"); }
    lastNowId = e.id;
  }

  // ---- pop-up on the dial next to the ping that just happened
  function showBubble(e) {
    const b = $("#bubble"), box = $(".dialbox");
    b.style.setProperty("--c", tint(e.agent) || "#1e6cff");
    b.replaceChildren(h("div", { class: "bt" }, h("i"), `${e.ts ? hm(e.ts) + " · " : ""}${short(e.agent)} ${did(e)}`), h("div", {}, e.title));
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

  // on another day only the dial moves, the boxes beside it stay today's: the day is named in the dial's own box (#day)
  async function loadDial(day) {
    if (replay) return;
    try {
      L = day && T && day === T.day ? T : await getJSON("/api/ledger" + (day ? `?day=${day}` : ""));
      const opts = { events: L.events, agents: L.agents, day: L.day, now: L.now, onPick: pick, untimed: L.times_hidden === true };
      dialObj ? dialObj.update(opts) : (dialObj = SUI.dial($("#dial"), opts));
      $("#day").textContent = L.day === L.now.slice(0, 10) ? "Today" : fmtDay(L.day);
      if (!replay) $("#rp-day").setAttribute("aria-label", dayLabel());
      const i = L.days.indexOf(L.day);
      $("#prev").disabled = i <= 0;
      $("#next").disabled = i < 0 || i >= L.days.length - 1;
      $("#dial-cant").textContent = ""; bubbleFresh(); markWeek();
    } catch (_) { /* restarting */ }
  }

  // the shipped agents (ABOUT) plus any the overview lists, e.g. one added with the suite's "Add an agent"
  const known = (x) => shown(x) && (!!ABOUT[x] || (O ? (O.agents || []).some((o) => o.id === x) : !!SAYS[x]));
  const ids = () => {
    const a = (T && T.agents) || (L && L.agents) || {};
    const k = Object.keys(a).filter(known);
    for (const o of (O && O.agents) || []) if (o.id && !k.includes(o.id)) k.push(o.id);
    const num = (x) => (a[x] || {}).num || ov(x).num || (FALL[x] || {}).num || 9;
    // nothing loaded: the agents this copy of the site has a page for, so none goes missing
    const all = Object.keys(FALL).filter((x) => shown(x) && (pages && Object.keys(pages).length ? pages[x] : ABOUT[x]));
    return (k.length ? k : all).sort((x, y) => num(x) - num(y));
  };
  const meta = (id) => ((T && T.agents) || (L && L.agents) || {})[id] || SYS[id] || FALL[id] || {};
  const tint = (id) => SUI.agentColor(meta(id).color);
  const ov = (id) => ((O && O.agents) || []).find((a) => a.id === id) || {};
  const name = (id) => meta(id).name || id;
  const short = (id) => meta(id).short || id;

  // a ping that just happened pops up on the dial (the ping list beside the dial made way for the boxes, 2026-11-22)
  function bubbleFresh() {
    const list = L.events.filter(isPing);
    const first = !seen.size;
    const fresh = !first && !replay && !bare() && T && L.day === T.day
      && list.filter((e) => !isNews(e) && !seen.has(e.id) && mins(T.now) - mins(e.ts) < 15).pop();
    list.forEach((e) => seen.add(e.id));
    if (fresh) setTimeout(() => showBubble(fresh), 50);
  }
  function pick(e) { if (!replay) showBubble(e); }

  // ---- agents
  function pageFor(id) {
    if (!shown(id)) return null;
    if (!CLOUD) { const o = ov(id); return o.online ? (o.url_local || `http://127.0.0.1:${(ABOUT[id] || o).port}/`) : null; }
    return pages && pages[id] ? pages[id] : null;
  }
  // App cards (a site's own extra pages). The site's build.py writes them as JSON into #app-cards (name, text, status, href,
  // color, section); the PC homepage has no such slot, so none show. 2026-12-13 (owner: "it says apps and agents again ... a lot of
  // text dumping"): one kind of card for both; one status dot (its word is the dot's title), no "Open" link (the card is the link). An app that
  // needs an invite says so in words, because a grey dot reads as "paused" (24 Dec 2026).
  const APPS = (() => {
    try { const j = JSON.parse((document.getElementById("app-cards") || {}).textContent || "[]"); return Array.isArray(j) ? j : []; }
    catch (_) { return []; }
  })();
  const dot = (word, off) => h("span", { class: "st" + (off ? " off" : ""), title: word, "aria-label": word, role: "img" }, h("i"));
  const appCard = (a) => h(a.href ? "a" : "div", { class: "sui-panel ag app", href: a.href || null, style: `--c:${a.color || "var(--sui-grey)"}` },
    h("div", { class: "row" }, h("h3", {}, String(a.name || "")), !a.status ? null
      : /invite/i.test(String(a.status)) ? h("span", { class: "sui-tag ghost" }, String(a.status)) : dot(String(a.status), /paus/i.test(String(a.status)))),
    h("p", {}, String(a.text || "")));
  // capitals do not matter: an agent added before 24 Dec 2026 says "My day"
  const sectionOf = (v) => (typeof v === "string" && v && !lk(v) ? Object.keys(SECTIONS).find((s) => s.toLowerCase() === v.toLowerCase()) || v : DEFAULT_SECTION);
  // one line about the alerts, in words; three large numbers said the same thing (24 Dec 2026)
  function countLine(c) {
    const day = bare() ? "" : " today", all = c.news && c.news === c.pings;
    if (!c.pings) return `No alerts${day}`;
    return `${c.pings} ${all ? "news alert" : "alert"}${c.pings === 1 ? "" : "s"}${day}${c.news && !all ? ` (${c.news} ${c.news === 1 ? "is" : "are"} news)` : ""}, `
      + (c.open ? `${c.open} open` : c.pings === 1 ? "handled" : "all handled");
  }
  const slug = (s) => "s-" + s.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  let jumped = false;
  function renderAgents() {
    const evs = (T && T.events) || [];
    const agentCards = ids().map((id) => {
      const o = ov(id), mine = evs.filter((e) => e.agent === id);
      const unsure = !O && badO;                               // no answer about it: a grey dot, never "Active"
      const on = o.online !== false && !(o.status || "").toLowerCase().includes("paus");
      const c = pc(mine);
      const link = pageFor(id);
      const sec = (ABOUT[id] || {}).section || (SAYS[id] || {}).section || ov(id).section;
      return [sec, h(link ? "a" : "div", { class: "sui-panel ag", href: link, style: `--c:${tint(id) || "#1e6cff"}` },
        h("div", { class: "row" }, h("h3", {}, name(id)), dot(unsure ? "Status can't load" : on ? "Active" : "Paused", unsure || !on)),
        h("p", {}, (ABOUT[id] || {}).text || (SAYS[id] || {}).text || ov(id).what || ""),
        h("p", { class: "cnt" }, T ? countLine(c) : badT ? "Can't load today's counts." : "Loading today's counts…"))];
    });
    renderSections([...APPS.map((a) => [a.section, appCard(a)]), ...agentCards]);
  }
  // [section, card] pairs into named sections; My Day's cards go under the dial and the lists
  function renderSections(cards) {
    const by = new Map(Object.keys(SECTIONS).map((s) => [s, []]));
    for (const [sec, el] of cards) {
      const s = sectionOf(sec);
      if (!by.has(s)) by.set(s, []);
      by.get(s).push(el);
    }
    $("#myday-cards").replaceChildren(...by.get("My Day"));
    const used = [...by].filter(([s, els]) => els.length && s !== "My Day");
    $("#agents").replaceChildren(...used.map(([s, els]) =>
      h("section", { class: "grp", id: slug(s), "aria-labelledby": slug(s) + "-h" },
        h("h2", { id: slug(s) + "-h" }, s), SECTIONS[s] ? h("p", {}, SECTIONS[s]) : null, h("div", { class: "cards" }, els))));
    // an address that names a section (/#s-jobs): the section is built here, after the browser looked for it
    if (!jumped && used.length) {
      jumped = true;
      const t = location.hash.startsWith("#s-") && document.getElementById(location.hash.slice(1));
      if (t) t.scrollIntoView();
    }
  }

  // ---- System status: health, costs and the apps' counts, closed at the bottom of the page (owner, 24 Dec 2026). The closed
  // line says "1 problem" when something is wrong, and nothing otherwise.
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
    const box = $("#sys");
    if (!hl && !co && !apps.length) { box.hidden = true; return; }
    box.hidden = false;
    let bad = 0;
    const rows = [];
    if (hl) {
      const push = (siteHealth && siteHealth.last_push) || (hl.publisher && hl.publisher.last_push);
      const inc = hl.incidents || [];
      // an agent whose task the owner disabled is paused on purpose: grey "paused", like its card, never red "down"
      // (or the supervisor says it is switched off on purpose: `off`, 2026-12-13)
      const paused = (a) => !a.up && (a.off === true || (a.task_state || "").toLowerCase() === "disabled");
      const off = new Set((hl.agents || []).filter(paused).map((a) => "down:" + a.id));
      const since = (iso) => (lk(iso) || !iso || iso.slice(0, 10) === (O && O.day) ? hm(iso) : fmtDay(iso.slice(0, 10)) + " " + hm(iso));
      const open = inc.filter((i) => !off.has(i.key));
      // an agent that is down and has its own incident is one problem, not two
      bad = open.length + (hl.agents || []).filter((a) => !a.up && !paused(a) && !open.some((i) => i.key === "down:" + a.id)).length;
      rows.push(h("div", { class: "row" }, h("b", {}, "Health"),
        ...(hl.agents || []).map((a) => h("span", { class: "hs" + (a.up ? "" : paused(a) ? " paused" : " down"), title: a.last_check ? `Checked ${hm(a.last_check)}` : "" },
          h("i"), a.short, a.up ? null : paused(a) ? " paused" : " down")),
        push ? h("span", { class: "dim" }, `updated ${agoTxt(agoMin(push))}`) : null,
        ...open.map((i) => h("span", { class: "warn" }, i.title + (i.since ? ` · since ${since(i.since)}` : "")))));
    }
    if (co) {
      if (typeof co.usd_inr === "number" && co.usd_inr > 0) fx = co.usd_inr;
      rows.push(h("div", { class: "row" }, h("b", {}, "Costs"),
        h("span", {}, `${money(co.today_usd, co.today_inr)} today`), h("span", {}, `${money(co.month_usd, co.month_inr)} this month`)));
    }
    if (apps.length) {
      rows.push(h("div", { class: "row", id: "sys-apps" }, h("b", {}, "Apps today"),
        ...apps.map((a) => h("span", {}, `${a.name} ${typeof a.label === "string" ? a.label : a.bucket}`))));
    }
    $("#sys-rows").replaceChildren(...rows);
    $("#sys-bad").replaceChildren(...(bad ? [h("i"), `${bad} ${bad === 1 ? "problem" : "problems"}`] : []));
  }

  // ---- week
  async function loadWeek() {
    if (!T || bare()) return;              // a visitor's list has no other days
    const days = T.days.filter((d) => d <= T.day).slice(-7);
    const sets = await Promise.all(days.map((d) => (d === T.day ? T : getJSON(`/api/ledger?day=${d}`).catch(() => null))));
    weekData = days.map((d, i) => ({ day: d, events: (sets[i] && sets[i].events) || [] }));
    // the "This week" panel was removed; the week's events stay for Replay week
    markWeek();
  }
  function markWeek() { document.querySelectorAll(".wk").forEach((b) => b.setAttribute("aria-current", String(!!L && b.dataset.day === L.day))); }

  // ---- beside the dial: Tasks (overdue, today, up next) | Mail today, Classes, Stocks.
  // From the overview's `home` block; on the site visitors get the same lists with the details blurred.
  const HOME_ACAD_DAYS = 7;
  const linkTo = (id) => pageFor(id) || null;
  const row = (link, kids, cls = "") => h(link ? "a" : "div", { class: "it" + cls, href: link }, ...kids);
  const pr = (p) => (lk(p) ? h("span", { class: "pr" }, p) : p === "P1" ? h("span", { class: "pr p1", title: "High priority" }, "High") : null);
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
    t.replaceChildren(text, ...(undo ? [h("button", { type: "button", onclick: undo }, "Undo")] : []));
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
      m.received ? h("span", { class: "w" }, hm(m.received)) : null,       // a visitor's copy has no arrival time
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
    // an agent that is not running gives empty lists: the box says so, never "nothing due"
    const quiet = (id, t) => empty(ov(id).online === false ? `${short(id)} is not running, so this can't load.` : t);
    const here = (id) => !O || !O.agents || O.agents.some((a) => a.id === id);       // a HIDDEN one never is
    $("#bx-acad").style.display = shown("academic") && here("academic") ? "" : "none";
    if (!H) {
      // an older overview without the home block: show what needs me, so the boxes are never blank
      const n = (O && O.needs_you) || [];
      const wait = O && Array.isArray(O.needs_you) ? "" : O || badO ? CANT : "Connecting…";
      head("tasks", n.length || "", "guardian"); head("mail", "", "guardian"); head("acad", "", "academic"); head("stocks", "", "equity");
      $("#tasks").replaceChildren(...(n.length ? n.map((x) => row(linkTo(x.agent), [h("span", { class: "tt" }, x.title),
        h("span", { class: "w" + (x.level === "warn" ? " warn" : "") }, x.when || ""),
        x.learned && x.learned.note ? h("span", { class: "sub why" }, x.learned.note) : null])) : [empty(wait || "Nothing waiting.")]));
      ["#mail", "#acad", "#stocks"].forEach((s) => $(s).replaceChildren(empty(wait || "–")));
      return;
    }
    if (typeof H.usd_inr === "number" && H.usd_inr > 0) fx = H.usd_inr;
    // Tasks: overdue, today, up next
    const tk = H.tasks || {}, keep = (x) => !gone.has(x.ref);
    const od = (tk.overdue || []).filter(keep), td = (tk.today || []).filter(keep), nx = (tk.next || []).filter(keep);
    const g = linkTo("guardian");
    const trow = (t, warn, section) => addChoices(row(g, [h("span", { class: "tt" }, pr(t.priority), t.title),
      h("span", { class: "w" + (warn ? " warn" : "") }, t.when || "")]), t, TASK_CHOICES(t, section), "Choices for this task");
    head("tasks", od.length + td.length + nx.length || "", "guardian");   // every row below it
    const tl = [];
    if (od.length) tl.push(sec("Overdue", od.length, true), ...od.map((t) => trow(t, true, "overdue")));
    tl.push(sec("Today", td.length), ...(td.length ? td.map((t) => trow(t, false, "today")) : [quiet("guardian", "Nothing due today.")]));
    if (nx.length || ov("guardian").online !== false) tl.push(sec("Up next", nx.length), ...(nx.length ? nx.map((t) => trow(t, false, "next")) : [empty(tk.after_today === false ? "Nothing after today." : "Nothing more in the next 3 days.")]));
    $("#tasks").replaceChildren(...tl);
    // Mail today: the important ones (overview), open first, then the rest; the number is all of today's mail
    const ml = (H.mail || []).filter((m) => !gone.has(m.ref));
    // the rest of today's mail sits below, dimmed (blurred for visitors), so the box is never empty
    const rest = (H.mail_rest || []).filter((m) => !gone.has(m.ref));
    const guest = O.times_hidden === true, other = Math.max(H.mail_other || 0, rest.length), ofToday = guest ? "" : " today";
    // a visitor's rows are blurred: enough of them to fill the box, never a cut-off list (the number above is the full one)
    const room = !guest ? Infinity : innerWidth <= 1400 ? 5 : 12, top = ml.slice(0, room), low = rest.slice(0, Math.max(0, room - top.length));
    head("mail", ml.length + other || "", "guardian");
    $("#mail").replaceChildren(...(ml.length ? [sec("Important", ml.length), ...top.map((m) => mailRow(m, g))] : [other ? empty(`No important mail yet${ofToday}.`) : quiet("guardian", `No mail yet${ofToday}.`)]),
      ...(low.length ? [sec("Other", other), ...low.map((m) => mailRow(m, g, true))]
        : other ? [h("div", { class: "more" }, `${other} other ${other === 1 ? "mail" : "mails"}${ofToday}, not important`)] : []));
    // Classes: due in the next week
    const ac = H.academic || [];
    head("acad", ac.length || "", "academic");
    $("#acad").replaceChildren(...(ac.length ? ac.map((a) => row(linkTo("academic"), [
      h("span", { class: "tt" }, a.course ? h("span", { class: "from" }, a.course) : null, a.title),
      h("span", { class: "w" }, a.when || hm(a.due))]))
      : [quiet("academic", `Nothing due in the next ${HOME_ACAD_DAYS} days.`)]));
    // Stocks: only big or worrying moves on what I own
    const sk = H.equity || [];
    head("stocks", sk.length || "", "equity");
    const pct = (v) => (typeof v === "number" ? (v > 0 ? "+" : "") + v.toFixed(1) + "%" : "");
    $("#stocks").replaceChildren(...(sk.length ? sk.map((e) => row(linkTo("equity"), [
      h("span", { class: "tt" }, h("span", { class: "sym" }, e.symbol), e.title),
      h("span", { class: "chg" + (e.chg_pct > 0 ? " good" : e.chg_pct < 0 ? " bad" : "") }, pct(e.chg_pct))]))
      : [empty(H.equity_waiting ? "Waiting for Equity." : "No big moves today.")]));
    if (O.times_hidden === true) renderCounts(O.how_many || {}, quiet);
  }
  // "Hide the times": a visitor's overview has counts where the task and class lists were. The PC lists at
  // most 8 overdue, 8 of today, 6 up next and 5 assessments (overview.py), so a full list reads "8+".
  function renderCounts(c, quiet) {
    const n = (v) => (Number.isInteger(v) && v > 0 ? v : 0), cap = (v, max) => (n(v) >= max ? `${max}+` : String(n(v)));
    const od = n(c.tasks_overdue), td = n(c.tasks_today), nx = n(c.tasks_next), due = shown("academic") ? n(c.academic_7d) : 0;
    head("tasks", od + td + nx ? od + td + nx + (od >= 8 || td >= 8 || nx >= 6 ? "+" : "") : "", "guardian");
    const fig = (label, v, warn) => h("div", { class: warn ? "warn" : null }, h("b", {}, v), h("span", {}, label));
    $("#tasks").replaceChildren(od + td + nx ? h("div", { class: "figs" }, od ? fig("Overdue", cap(od, 8), true) : null, fig("Today", cap(td, 8)), fig("Up next", cap(nx, 6)),
      empty("Sign in to see the times.")) : quiet("guardian", "Nothing due today."));
    head("acad", due ? cap(due, 5) : "", "academic");
    if (due) $("#acad").replaceChildren(empty(`${cap(due, 5)} due in the next ${HOME_ACAD_DAYS} days.`));
  }

  // ---- controls + live updates
  // ---- replay: plays today (or the last 7 days) on the dial, on a loop, until stopped
  const DUR = { day: 16000, week: 6500 };
  const RP_START = 6 * 60, RP_END = 24 * 60;  // design note: replays run 06:00 to midnight
  let replay0 = null;
  // the day on the dial
  const dayLabel = () => (!L || !T || L.day === T.day ? "Replay today" : `Replay ${fmtDay(L.day)}`);
  // the long words on a wide screen, the short ones on a phone, where the five controls share the dial's top line (index.html, .lg / .sm)
  const rpText = (id, lg, sm) => $(id).replaceChildren("▶ ", h("span", { class: "lg" }, lg), h("span", { class: "sm" }, sm));
  function startReplay(mode) {
    if (!T || bare()) return;
    const sel = L && L.day !== T.day ? { day: L.day, events: L.events } : { day: T.day, events: T.events };
    const days = mode === "day" || !weekData.length ? [sel] : weekData;
    replay0 = sel.day;                        // Stop brings the dial back to this day
    replay = { mode, days, i: 0, t0: performance.now(), shown: new Set(), lastCount: -1 };
    document.body.classList.add("replaying");
    const btn = $("#rp-" + mode);
    btn.setAttribute("aria-pressed", "true"); btn.textContent = "■"; btn.setAttribute("aria-label", "Stop the replay");
    replay.timer = setInterval(tick, 60);
  }
  function stopReplay(restore = true) {
    if (!replay) return;
    clearInterval(replay.timer);
    replay = null;
    document.body.classList.remove("replaying");
    $("#rp-day").setAttribute("aria-pressed", "false");
    $("#rp-week").setAttribute("aria-pressed", "false"); rpText("#rp-week", "Replay week", "7 days"); $("#rp-week").setAttribute("aria-label", "Replay week");
    $("#bubble").classList.remove("show");
    const back = replay0 || (T && T.day);
    replay0 = null;
    rpText("#rp-day", "Replay day", "Replay");
    if (restore && back) loadDial(back);
    else $("#rp-day").setAttribute("aria-label", dayLabel());
  }
  function tick() {
    const r = replay, d = r.days[r.i], dur = DUR[r.mode];
    const frac = Math.min(1, (performance.now() - r.t0) / dur);
    const start = RP_START, end = d.day === T.day ? Math.max(RP_START + 1, mins(T.now)) : RP_END;
    const m = Math.min(1439, start + frac * Math.max(1, end - start));
    const iso = `${d.day}T${pad(m / 60)}:${pad(m % 60)}:00+05:30`;
    const evs = d.events.filter((e) => e.untimed || e.ts <= iso);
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
    catch (_) {
      $("#now-text").replaceChildren(T ? "Can't load the dial right now." : "Can't load today's alerts right now.");
      if (!dialObj) { $("#day").textContent = "Today"; $("#dial-cant").textContent = "Can't load the dial right now."; }
    }
    live();
    poll(() => { loadOverview(); refreshToday(); }, CLOUD ? 30000 : 15000);
    poll(loadSiteHealth, CLOUD ? 5 * 60000 : 60000);
    poll(loadWeek, 10 * 60000);
  })();
})();
