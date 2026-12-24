/* SUI.dial — the orchestrator's day dial. A 24-hour face (00:00 at the top), from the outside in:
   ping rings  = one ring per agent, outermost first: stock news (Equity, muted grey), then
                 Placement, Academic, any new agent, Guardian (bright, in each agent's colour)
   booked ring = time an agent booked (events with a span)
   quiet ring  = things handled quietly (mail triaged, tasks created, merged, re-planned, closed)
   centre      = the day's counts; a "now" hand when the day is today.
   A visitor's copy says how many alerts, never when (`untimed: true`, owner 22 Dec 2026): no hours, no hand, the pings
   evenly spaced around their ring.
   SUI.dial(el, {events, agents, day, now, onPick, rings, untimed}) -> {update(opts)}. `rings` = agent ids,
   outermost first (default: every agent in `agents`, in SUI.dialRings order). A one-ring dial (an
   agent's own page) draws that agent in its own colour, news included. Text is set with
   textContent only (titles come from mail). */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const KIND = { ping: "Alerted you", mail: "Triaged mail", task: "Created task", merge: "Merged duplicate",
    block: "Booked time", replan: "Re-planned", done: "Closed task", digest: "Sent digest", alert: "Raised alert",
    ack: "You acted on it", restart: "Restarted a service", health: "System check" };
  const txt = (v) => (window.SUI && SUI.text ? SUI.text(v) : document.createTextNode(String(v)));
  const el = (tag, attrs = {}, parent) => {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (parent) parent.appendChild(n);
    return n;
  };
  // A ping is any event that reached the owner. News = stock news (every Equity ping, plus any
  // "low" routine line): background, drawn grey on the outermost ring. A ping is handled when it
  // has an outcome, or the owner later closed / snoozed / rescheduled the same item.
  const isPing = (e) => !!((e.channels && e.channels.length) || e.unsent);   // unsent: sent, but it did not arrive (ledger.is_ping)
  const isLow = (e) => e.priority === "low";
  const isNews = (e) => e.agent === "equity" || e.priority === "low";
  const isAck = (e) => e.kind === "ack";
  function isHandled(e, all) {
    if (!isPing(e)) return false;
    if (e.outcome || e.handled) return true;       // handled: worked out by the site, whose visitors get no times to compare
    // design note: long-term investor; stock news is read, not acted on. Equity pings count as
    // handled unless one asks him to change a position (needs_decision).
    if (e.agent === "equity" && !e.needs_decision) return true;
    return !!(e.ref && (all || []).some((x) => x.ref === e.ref && x.ts > e.ts &&
      (x.kind === "ack" || x.kind === "done" || (x.kind === "replan" && /snoozed|by you/i.test(x.detail || "")))));
  }
  function counts(evs) {
    const p = evs.filter(isPing), news = p.filter(isNews).length, hd = p.filter((e) => isHandled(e, evs)).length;
    return { pings: p.length, news, low: news, key: p.length - news, handled: hd, open: p.length - hd,
      quiet: evs.filter((e) => ["mail", "task", "merge", "block", "replan", "done"].includes(e.kind)).length };
  }
  // Ring order, outermost first: news, Placement, Academic, any new agent, Guardian (innermost).
  const ORDER = ["equity", "placement", "academic"];
  function dialRings(agents) {
    const ids = Array.isArray(agents) ? agents : Object.keys(agents || {});
    const num = (id) => (!Array.isArray(agents) && agents && agents[id] && agents[id].num) || 99;
    const extra = ids.filter((id) => !ORDER.includes(id) && id !== "guardian").sort((a, b) => num(a) - num(b));
    return ORDER.filter((id) => ids.includes(id)).concat(extra, ids.includes("guardian") ? ["guardian"] : []);
  }
  const LABEL = { equity: "News" };
  // Academic's near-white is invisible on the light theme: the same role's variable is near-black there
  const agentColor = (c) => (/^#eef2fa$/i.test(c || "") ? "var(--sui-white)" : c);
  const mins = (iso) => +iso.slice(11, 13) * 60 + +iso.slice(14, 16);
  const ang = (m) => (m / 1440) * 2 * Math.PI - Math.PI / 2;
  const pt = (r, m) => [r * Math.cos(ang(m)), r * Math.sin(ang(m))];
  function arc(r, m0, m1) {
    if (m1 <= m0) m1 = m0 + 5;
    const [x0, y0] = pt(r, m0), [x1, y1] = pt(r, m1);
    return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 ${m1 - m0 > 720 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  }
  // geometry (viewBox -128..128)
  const R_OUT = 105, R_IN = 75, R_BOOK = 63, R_HUB = 40, LABEL_AT = 170;   // ring labels start at 02:50 (quiet hours)
  let seq = 0;

  function dial(host, opts) {
    host.classList.add("sui-dial");
    const svg = el("svg", { viewBox: "-128 -128 256 256", role: "img" }, host);
    const uid = "sdr" + (++seq);
    const tip = document.createElement("div");
    tip.className = "sui-dial-tip";
    tip.hidden = true;
    host.appendChild(tip);
    let o = opts, drawnW = 0;

    function show(e, x, y) {
      tip.replaceChildren();
      const t = document.createElement("div");
      t.className = "t";
      t.textContent = !e.ts ? KIND[e.kind] || e.kind : `${e.ts.slice(11, 16)}${e.span ? `  ·  ${e.span[0].slice(11, 16)}–${e.span[1].slice(11, 16)}` : ""}  ·  ${KIND[e.kind] || e.kind}`;
      const b = document.createElement("div");
      b.className = "b";
      b.append(txt(e.title || ""));                 // hidden titles (public site) render blurred
      tip.append(t, b);
      if (e.detail) { const d = document.createElement("div"); d.className = "d"; d.append(txt(e.detail)); tip.append(d); }
      if (e.channels && e.channels.length) { const c = document.createElement("div"); c.className = "c"; c.textContent = "Reached you via " + e.channels.join(", "); tip.append(c); }
      tip.hidden = false;
      const r = host.getBoundingClientRect();
      tip.style.left = Math.min(r.width - 230, Math.max(0, x - r.left + 12)) + "px";
      tip.style.top = Math.max(0, y - r.top + 12) + "px";
    }
    function hook(node, e) {
      node.setAttribute("tabindex", "0");
      node.classList.add("mark");
      const on = (ev) => { const b = node.getBoundingClientRect(); show(e, ev.clientX ?? b.right, ev.clientY ?? b.bottom); };
      node.addEventListener("mouseenter", on);
      node.addEventListener("focus", on);
      node.addEventListener("mouseleave", () => (tip.hidden = true));
      node.addEventListener("blur", () => (tip.hidden = true));
      node.addEventListener("click", () => o.onPick && o.onPick(e));
    }

    const isSmall = () => { const w = host.clientWidth; return w > 0 && w < 560 && innerWidth <= 860; };
    function draw() {
      svg.replaceChildren();
      const small = isSmall(), fs = small ? 12.5 * 256 / host.clientWidth : 0;     // --fs: 12.5 screen px in drawing units
      drawnW = small ? host.clientWidth : 0;
      host.classList.toggle("small", small);
      host.style.setProperty("--fs", fs.toFixed(2));
      const evs = o.events || [], agents = o.agents || {}, color = (a) => agentColor(agents[a] && agents[a].color) || (a === "orchestrator" ? "#ffb547" : "#1e6cff");   // orchestrator = system lines
      let rings = o.rings && o.rings.length ? o.rings.slice() : dialRings(agents);
      if (!rings.length) rings = dialRings([...new Set(evs.filter(isPing).map((e) => e.agent).filter(Boolean))]);
      if (!rings.length) rings = ["guardian"];
      const multi = rings.length > 1, step = multi ? (R_OUT - R_IN) / (rings.length - 1) : 0;
      const radius = {}; rings.forEach((id, i) => (radius[id] = multi ? R_OUT - i * step : 90));
      const dotR = multi ? Math.min(4.2, step * 0.42) : 4.6;
      host.classList.toggle("names", multi && step >= 14);      // room between the rings: larger names, on a phone too (no key repeats them)
      const free = o.untimed === true, spot = new Map();       // no times: each ring's pings share it evenly, clear of its name
      if (free) for (const id of [...rings, null]) {
        const on = evs.filter((e) => isPing(e) && (radius[e.agent] ? e.agent : null) === id);
        on.forEach((e, i) => spot.set(e, (LABEL_AT + 230 + ((i + 0.5) * 1180) / on.length) % 1440));
      }
      const minOf = (e) => (free ? spot.get(e) : mins(e.ts));
      const muted = (e) => multi && isNews(e);      // news is background only next to other agents
      // face, hour ticks and labels (outside every ring)
      el("circle", { r: 117, class: "face" }, svg);
      if (!free) el("title", {}, el("path", { d: arc(R_BOOK, 9 * 60, 22 * 60 + 30), class: "work" }, svg)).textContent = "Working hours";
      for (const r of [R_BOOK, 50]) el("circle", { r, class: "track" }, svg);
      for (let h = free ? 24 : 0; h < 24; h++) {
        const [x0, y0] = pt(116, h * 60), [x1, y1] = pt(h % 3 ? 113.5 : 111, h * 60);
        el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: h % 3 ? "tick" : "tick major" }, svg);
        if (h % 3 === 0) {
          const [lx, ly] = pt(small ? 126 : 122.5, h * 60);
          const t = el("text", { x: lx, y: ly + (small ? fs * 0.34 : 2.2), class: "hour" }, svg);
          t.textContent = String(h).padStart(2, "0");
        }
      }
      // one faint track per agent ring, with its name along the ring in the quiet hours (02:50-04:40)
      rings.forEach((id, i) => {
        const r = radius[id], grey = multi && id === "equity";
        el("circle", { r, class: "ring" + (grey ? " news" : ""), stroke: grey ? "" : color(id) }, svg);
        const pid = `${uid}-${i}`;
        el("path", { id: pid, d: arc(r - 1.75, LABEL_AT, LABEL_AT + 200), class: "rpath" }, svg);
        const t = el("text", { class: "rlabel" + (grey ? " news" : ""), fill: grey ? "" : color(id), style: grey ? "" : `--rc:${color(id)}` }, svg);
        const tp = el("textPath", { href: "#" + pid }, t);
        tp.textContent = (LABEL[id] && multi ? LABEL[id] : (agents[id] && agents[id].short) || id).toUpperCase();
      });
      // booked time
      for (const e of evs.filter((e) => e.span && (e.kind === "block" || e.kind === "replan"))) {
        if (e.span[0].slice(0, 10) !== o.day) continue;
        const m0 = mins(e.span[0]), m1 = e.span[1].slice(0, 10) === o.day ? mins(e.span[1]) : 1439;
        hook(el("path", { d: arc(R_BOOK, m0, m1), class: "block", stroke: color(e.agent) }, svg), e);
      }
      // quiet work. "ack" lines are the owner acting on a ping (ACK CONTRACT, ledger.py): they only
      // mark that ping handled, so they are never drawn as the agent's own quiet work.
      // untimed: a visitor's copy has no time, so it is counted, never placed ("Hide the times", 22 Dec 2026)
      for (const e of evs.filter((e) => !isPing(e) && e.kind !== "block" && !isAck(e) && !e.untimed)) {
        const m = mins(e.ts), [x0, y0] = pt(46, m), [x1, y1] = pt(54, m);
        hook(el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: `quiet k-${e.kind}` }, svg), e);
      }
      // pings, each on its agent's ring. News (outer ring) first: small, grey, still. Then the pings
      // that matter on top: open ones glow and pulse, handled ones sit still and dimmer, urgent ones
      // get a halo, the latest one today blinks.
      const pingEvs = evs.filter(isPing), rOf = (e) => radius[e.agent] || radius[rings[rings.length - 1]];
      for (const e of pingEvs.filter(muted)) {
        const m = minOf(e), [x, y] = pt(rOf(e), m), done = isHandled(e, evs), hi = e.priority === "high" || e.kind === "alert";
        const cls = `np${done ? " done" : ""}${hi ? " high" : ""}`;
        const n = e.kind === "digest"
          ? el("rect", { x: x - 1.9, y: y - 1.9, width: 3.8, height: 3.8, class: cls + " digest" }, svg)
          : el("circle", { cx: x, cy: y, r: hi ? 2.7 : 2.1, class: cls }, svg);
        hook(n, e);
      }
      let lastPing = null;
      for (const e of pingEvs.filter((e) => !muted(e))) {
        const m = minOf(e), [x, y] = pt(rOf(e), m), done = isHandled(e, evs), hi = e.priority === "high" || e.kind === "alert";
        if (hi && !done) el("circle", { cx: x, cy: y, r: dotR + 3, class: "halo", stroke: color(e.agent) }, svg);
        const cls = `ping k-${e.kind}${done ? " done" : " open"}${hi ? " high" : ""}`, s = dotR * 0.85;
        const n = e.kind === "digest"
          ? el("rect", { x: x - s, y: y - s, width: 2 * s, height: 2 * s, class: cls + " digest" }, svg)
          : el("circle", { cx: x, cy: y, r: hi ? dotR + 0.6 : dotR, class: cls, fill: e.kind === "alert" ? "" : color(e.agent) }, svg);
        hook(n, e);
        if (!lastPing || e.ts >= lastPing.ts) lastPing = { n, ts: e.ts };
      }
      const today = !free && o.now && o.now.slice(0, 10) === o.day;
      if (lastPing && today) lastPing.n.classList.add("newest");
      // now hand
      if (today) {
        const m = mins(o.now), [x, y] = pt(114, m), [x2, y2] = pt(R_HUB - 4, m);
        el("line", { x1: x2, y1: y2, x2: x, y2: y, class: "now" }, svg);
        el("circle", { cx: x, cy: y, r: 2.2, class: "nowdot" }, svg);
      }
      // centre
      const c = counts(evs);
      el("circle", { r: R_HUB, class: "hub" }, svg);
      const line = (y, cls, s) => { el("text", { y, class: cls }, svg).textContent = s; };
      const news = multi && c.news, word = c.pings === 1 ? "ALERT" : "ALERTS";
      const among = (w) => (c.news === c.pings ? `all ${w}` : `${c.news} ${c.news === 1 ? "is" : "are"} ${w}`);   // part of the number above, never added to it
      if (small) {
        const y0 = news ? -13 : -8;
        line(y0, "big", c.pings); line(y0 + 11, "lab", word);
        line(y0 + 22, "lab2", `${c.handled} handled`); line(y0 + 33, "lab2", `${c.open} open`);
        if (news) line(y0 + 44, "lab3", c.news === c.pings ? "all news" : `(${c.news} news)`);
      } else {
        line(-4, "big", c.pings); line(8, "lab", word); const s = `${c.handled} handled · ${c.open} open`; line(18.5, "lab2" + (s.length > 18 ? " long" : ""), s);
        if (news) line(27.5, "lab3", among("stock news"));
      }
      svg.setAttribute("aria-label", `${free ? "" : o.day + ": "}${c.pings} alert${c.pings === 1 ? "" : "s"}${multi && c.news ? ` (${among("stock news")})` : ""}, ${c.handled} handled, ${c.open} open`);
    }
    draw();
    // a turned phone or a resized window: draw again only when the small dial's size changes
    if (window.ResizeObserver) new ResizeObserver(() => { if ((isSmall() ? host.clientWidth : 0) !== drawnW) draw(); }).observe(host);
    return { update(next) { o = Object.assign({}, o, next); draw(); } };
  }

  window.SUI = Object.assign(window.SUI || {}, { dial, dialRings, agentColor, KIND, isPing, isLow, isNews, isAck, isHandled, pingCounts: counts });
})();
