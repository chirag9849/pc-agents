/* Equity Intelligence, owner-approved page pattern (_shared/sui/REDESIGN.md, 2026-11-22), adapted for a long-term
   investor: a calm header line, a jump bar that never hides, two boxes on the left (Holdings by market,
   then News and briefs), the selected stock in full on the right; on phones it opens under its row.
   No circles: nothing here is "done"; the main action is selecting a stock. Owner actions (a design rule,
   _shared/OWNER_ACTIONS.md): Review my position, Mute news / Unmute news, a note; optimistic with a 5 s undo, then
   POST /api/owner/act (same path on the PC and the site). Visitors on the site (state redacted: true) get the same
   layout read-only, with his position, thesis and notes blurred (SUI.text). Decision support, not advice: this page
   never says what to buy or sell. News and research text is data: nodes are built with textContent only. */
(() => {
  const P = SUI.page, { h, hm, fmtDay, CLOUD } = P;   // hm: "11:11" from an ISO time
  const $ = (s, el = document) => el.querySelector(s);
  const AGENT = "equity";
  const STATE = CLOUD ? "/api/state?agent=equity" : "/api/state";
  const MKS = ["india", "us"];
  const BIG = 3;                                          // a "big" day move, in %
  let S = null, sel = null, items = [], pending = null, dial = null;
  const over = new Map();                                 // ref -> {fx: {muted|review_requested}, at}: optimistic until the state agrees

  const owner = () => !CLOUD || !!(S && S.redacted === false);
  const narrow = () => matchMedia("(max-width: 860px)").matches;
  const L = (v) => SUI.locked(v);
  const isNum = (v) => SUI.isNum(v);
  const arr = (v) => (Array.isArray(v) ? v : v == null || v === "" ? [] : [v]);
  const cur = (c) => (c === "INR" ? "₹" : c === "USD" ? "$" : "");
  const money = (v, c, d = 2) => (L(v) ? v : !isNum(v) ? "–" : cur(c) + v.toLocaleString(c === "INR" ? "en-IN" : "en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const signed = (v, d = 2) => (L(v) ? v : !isNum(v) ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`);
  const move = (v, d = 2) => h("span", { class: "mv" + (isNum(v) ? (v > 0 ? " up" : v < 0 ? " dn" : "") : "") }, signed(v, d));
  const tip = (el, title, cls) => { el.title = title; if (cls) el.classList.add(cls); return el; };
  // the view's stance: warn for "look at this" words, light blue for adding, neutral for holding
  const stanceKind = (st) => (L(st) ? "" : /review|trim|sell|exit|cut|reduce/i.test(st) ? "warn" : /add|buy/i.test(st) ? "add" : "");
  const priceOf = (s) => (s.now && s.now.price != null ? s.now.price : s.last);
  const moveOf = (s) => (s.now && s.now.chg_pct != null ? s.now.chg_pct : s.chg_pct);
  const benchMove = (b) => (b.now && b.now.chg_pct != null ? b.now.chg_pct : b.chg_pct);
  const shortName = (n) => String(n || "").replace(/\s*\([^)]*\)\s*$/, "");
  const noteOf = (ref) => { const v = ((S && S.notes) || {})[ref]; return v == null ? "" : typeof v === "string" ? v : v.text || ""; };
  const big = (s) => isNum(moveOf(s)) && Math.abs(moveOf(s)) >= BIG;
  const fx = (s) => Object.assign({}, s, (over.get(s.ref) || {}).fx);
  const today = () => String((S && S.generated_at) || new Date().toISOString()).slice(0, 10);
  function when(iso) {                                    // "Today 10:45", "Yesterday 17:00", "Fri 20 Nov 18:44"
    if (!iso) return "";
    if (L(iso)) return iso;
    const d = String(iso).slice(0, 10), t = String(iso).slice(11, 16);
    const y = new Date(Date.parse(today() + "T12:00:00Z") - 864e5).toISOString().slice(0, 10);
    return `${d === today() ? "Today" : d === y ? "Yesterday" : fmtDay(d)}${t ? " " + t : ""}`;
  }
  const ago = (iso) => (L(iso) || !iso ? Infinity : (Date.parse(S.generated_at || Date()) - Date.parse(iso)) / 36e5);
  const dayOf = (d) => (!d ? "" : L(d) ? d : String(d).slice(0, 10) === today() ? "today" : fmtDay(String(d).slice(0, 10)));
  // what a price is: "live 11:11", "delayed 11:11" or "close Tue 24 Nov" (a stock or a benchmark)
  function asOf(s) {
    const n = (s && s.now) || {}, f = n.freshness;
    if ((f === "live" || f === "delayed") && n.at) return `${f} ${hm(n.at)}`;
    return s && s.last_date ? `close ${dayOf(s.last_date)}` : "";
  }
  function groupAsOf(stocks) {                            // the most common as-of label in a market
    const c = new Map();
    stocks.forEach((s) => { const a = asOf(s); if (a) c.set(a, (c.get(a) || 0) + 1); });
    return [...c].sort((a, b) => b[1] - a[1]).map((x) => x[0])[0] || "";
  }
  const T1D = "1D: the latest session vs the previous close", T7D = "7D: vs the close 7 days ago", T1M = "1M: vs the close 1 month ago";

  /* ---------------- what goes where ---------------- */
  function model(s) {
    const M = s.markets || {};
    const mk = MKS.filter((k) => M[k]).map((k) => ({ key: k, m: M[k], stocks: arr(M[k].stocks).map(fx) }));
    const all = mk.flatMap((x) => x.stocks.map((st) => ({ st, m: x.m, key: x.key })));
    // news: one group per stock, newest stock first; headlines older than 3 days fold into one "Older" group
    const fresh = [], old = [];
    for (const { st, m } of all) {
      const ns = arr(st.news).filter((n) => n && n.title).sort((a, b) => String(b.at || "").localeCompare(String(a.at || "")));
      const f = ns.filter((n) => ago(n.at) <= 72), o = ns.filter((n) => ago(n.at) > 72);
      if (f.length) fresh.push({ st, m, ns: f });
      o.forEach((n) => old.push({ st, m, n }));
    }
    fresh.sort((a, b) => String(b.ns[0].at || "").localeCompare(String(a.ns[0].at || "")));
    old.sort((a, b) => String(b.n.at || "").localeCompare(String(a.n.at || "")));
    const briefs = mk.filter((x) => x.m.brief && x.m.brief.headline).map((x) => ({ key: x.key, m: x.m, b: x.m.brief }))
      .sort((a, b) => String(b.b.at || "").localeCompare(String(a.b.at || "")));
    return { mk, all, fresh, old, briefs, newsN: fresh.reduce((n, g) => n + g.ns.length, 0) };
  }

  /* ---------------- header + jump bar ---------------- */
  function header(D) {
    const bits = [];
    for (const { m } of D.mk) {
      const b = m.benchmark || {};
      if (!b.name && !b.symbol) continue;
      const ao = asOf(b);
      bits.push(`<b>${esc(shortName(b.name || b.symbol))} ${esc(signed(benchMove(b)))}</b> 1D${ao ? ` (${esc(ao)})` : ""}`);
    }
    const bigN = D.all.filter((x) => big(x.st)).length;
    if (bigN) bits.push(`<span class="warn">${bigN} holding${bigN > 1 ? "s" : ""} moved more than ${BIG}%</span>`);
    else if (D.all.length) bits.push(`no holding moved more than ${BIG}%`);
    const next = D.mk.map((x) => ({ at: x.m.next_brief_at, name: x.m.name })).filter((x) => x.at && !L(x.at)).sort((a, b) => a.at.localeCompare(b.at))[0];
    if (next) bits.push(`next brief ${esc(when(next.at))} (${esc(next.name)})`);
    const sum = $("#sum");
    sum.innerHTML = bits.join(" · ") || "Waiting for the first price check";
    const nav = $("#splits"); nav.replaceChildren();
    const secs = [...D.mk.map((x) => [x.key, x.m.name || x.key, x.stocks.length, x.stocks.some(big)]),
      ["briefs", "Briefs", D.briefs.length, false], ["news", "News", D.newsN, false]];
    secs.forEach(([key, label, n, hot]) => {
      if (!n) return;
      const b = h("button", { type: "button", "data-k": key, title: `Jump to ${label}` }, label, h("span", { class: "c" + (hot ? " hot" : "") }, String(n)));
      b.onclick = () => jump(key);
      nav.append(b);
    });
  }
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let spyBox = "list";
  function jump(key) {
    const g = document.getElementById("g-" + key);
    if (!g) return;
    const box = g.closest(".list");
    spyBox = box.id;
    box.scrollTo({ top: g.offsetTop - box.offsetTop, behavior: "smooth" });
    if (narrow()) g.scrollIntoView({ behavior: "smooth" });
    else box.closest(".box").scrollIntoView({ behavior: "smooth", block: "nearest" });
    const first = g.nextElementSibling && g.nextElementSibling.dataset && g.nextElementSibling.dataset.ref;
    const it = items.find((x) => x.ref === first); if (it) select(it);
    mark(key);
  }
  const mark = (key) => document.querySelectorAll("#splits button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.k === key)));
  function spy(box) {
    const top = box.scrollTop + 8;
    let cur = null;
    box.querySelectorAll(".grp[id]").forEach((g) => { if (g.offsetTop - box.offsetTop <= top) cur = g.id.slice(2); });
    mark(cur || (box.querySelector(".grp[id]") || { id: "g-" }).id.slice(2));
  }

  /* ---------------- Holdings box ---------------- */
  function stockRow(x) {
    const s = x.st, m = x.m, ns = arr(s.news).filter((n) => n && n.title);
    const latest = ns.slice().sort((a, b) => String(b.at || "").localeCompare(String(a.at || "")))[0];
    const note = owner() ? noteOf(s.ref) : "";
    const tags = [];
    if (s.pending) tags.push(h("span", { class: "plan" }, "Just added"));
    if (big(s)) tags.push(h("span", { class: "pri p1" }, "Big move"));
    if (s.muted) tags.push(h("span", { class: "pri" }, "News muted"));
    if (s.review && s.review.view) tags.push(h("span", { class: "plan" }, "Review ready"));
    else if (s.review_requested) tags.push(h("span", { class: "plan" }, "Review asked"));
    if (owner() && s.position) tags.push(h("span", { class: "pos" }, "My position"));
    const V = s.view && typeof s.view === "object" ? s.view : null;   // the agent's own view (not the page's fallback)
    if (V && V.stance && !L(V.stance)) tags.push(h("span", { class: "stance sm " + stanceKind(V.stance) }, V.stance));
    const r = h("div", { class: "row eqrow", tabindex: "-1", "data-ref": s.ref },
      h("div", {},
        h("div", { class: "t" }, h("span", { class: "tk" }, s.symbol), " ", h("span", { class: "nm" }, s.name || "")),
        note ? h("div", { class: "pv nt" }, "Note: ", note)
          : latest ? h("div", { class: "pv" }, latest.title)
          : h("div", { class: "pv" }, s.pending ? "The agent is fetching its price and news." : "No headlines in the last few days."),
        tags.length ? h("div", { class: "m" }, ...tags) : null),
      h("div", { class: "eqr" },
        owner() ? h("span", { class: "hov" },
          h("button", { type: "button", class: "ib", "data-a": s.muted ? "unmutestock" : "mutestock", title: s.muted ? "News pings for this stock back on (M)" : "No news pings for this stock (M)" }, s.muted ? "Unmute" : "Mute news"),
          h("button", { type: "button", class: "ib", "data-a": "review", title: "Ask for a long-term view of this position in a digest within about 15 minutes (R)" }, "Review")) : null,
        h("span", { class: "nums" },
          h("span", { class: "px", title: `Price, ${asOf(s) || "latest"}` }, money(priceOf(s), m.currency)),
          tip(move(moveOf(s), 1), T1D), tip(move(s.chg_7d_pct, 1), T7D), tip(move(s.chg_1m_pct, 1), T1M, "c1m"))));
    r.querySelectorAll(".ib").forEach((b) => b.onclick = (e) => { e.stopPropagation(); select(x); act(x, b.dataset.a); });
    return r;
  }
  function holdings(D) {
    const box = $("#list"), keep = box.scrollTop;
    box.replaceChildren();
    if (!$("#legend")) box.before(h("p", { class: "eqlegend", id: "legend" }));   // an old cached index.html has none
    $("#legend").replaceChildren(h("b", {}, "1D"), " latest session vs the previous close · ", h("b", {}, "7D"), " vs 7 days ago · ",
      h("b", {}, "1M"), " vs 1 month ago · ", h("span", { class: "mv up" }, "green"), " up, ", h("span", { class: "mv dn" }, "red"), " down");
    for (const { key, m, stocks } of D.mk) {
      if (!stocks.length) continue;
      const ao = groupAsOf(stocks);                       // the column heads say what each number is
      box.append(h("div", { class: "grp eqgrp", id: "g-" + key },
        h("span", { class: "gl" }, `${m.name || key} · ${m.open ? "open" : "closed"}`, ao ? h("span", { class: "ao" }, ` · prices ${ao}`) : null),
        h("span", { class: "cols" },
          h("span", { title: `Price in ${m.currency || "the market's currency"}, ${ao || "latest"}` }, `Price ${cur(m.currency)}`.trim()),
          h("span", { title: T1D }, "1D"), h("span", { title: T7D }, "7D"), h("span", { title: T1M, class: "c1m" }, "1M"))));
      stocks.forEach((st) => box.append(bind({ st, m, key, ref: st.ref })));
    }
    if (!box.children.length) box.append(h("div", { class: "empty" }, "No holdings yet.", h("small", {}, "Stocks listed in the agent's config show here with today's price.")));
    $("#n-hold").textContent = D.all.length ? `${D.all.length} ${D.all.length === 1 ? "stock" : "stocks"}` : "";
    box.scrollTop = keep;
    box.onscroll = () => { spyBox = "list"; spy(box); };
  }
  function bind(x) {
    const r = stockRow(x);
    items.push(x);
    r.onclick = () => select(x);
    if (sel && sel.ref === x.ref) r.classList.add("sel");
    return r;
  }

  /* ---------------- News and briefs box ---------------- */
  function newsBox(D) {
    const box = $("#nlist"), keep = box.scrollTop;
    box.replaceChildren();
    if (D.briefs.length) {
      box.append(h("div", { class: "grp", id: "g-briefs" }, h("span", {}, "Briefs · after each close"), h("span", {}, String(D.briefs.length))));
      for (const { m, b } of D.briefs) {
        box.append(h("div", { class: "eqbrief" },
          h("div", { class: "bh" }, h("span", {}, `${m.name} brief`), h("span", {}, when(b.at))),
          h("div", { class: "bt" }, b.headline),
          arr(b.macro).length ? h("ul", {}, ...arr(b.macro).slice(0, 2).map((t) => h("li", {}, t))) : null));
      }
    }
    D.fresh.forEach(({ st, m, ns }, i) => {
      const g = h("div", { class: "grp", id: i === 0 ? "g-news" : null },
        h("button", { type: "button", class: "gsel", title: `Show ${st.symbol}` }, `${st.symbol} · ${st.name || ""}`), h("span", {}, String(ns.length)));
      g.firstChild.onclick = () => { const it = items.find((x) => x.ref === st.ref); if (it) select(it, true); };
      box.append(g, ...ns.map((n) => newsRow(n, m)));
    });
    if (D.old.length) {
      const g = h("div", { class: "grp", id: D.fresh.length ? null : "g-news" }, h("span", {}, "Older headlines"), h("button", { type: "button" }, `Show ${D.old.length}`));
      const body = h("div", { hidden: "" }, ...D.old.map(({ st, n, m }) => newsRow(n, m, st.symbol)));
      g.lastChild.onclick = () => { body.hidden = !body.hidden; g.lastChild.textContent = body.hidden ? `Show ${D.old.length}` : "Hide"; };
      box.append(g, body);
    }
    if (!box.children.length) box.append(h("div", { class: "empty" }, "No briefs or headlines yet.", h("small", {}, "Headlines land here every 15 minutes; a brief after each market's close.")));
    $("#n-news").textContent = D.newsN ? `${D.newsN} in the last 3 days` : "";
    box.scrollTop = keep;
    box.onscroll = () => { spyBox = "nlist"; spy(box); };
  }
  function newsRow(n, m, sym) {
    const url = typeof n.url === "string" && /^https?:\/\//.test(n.url) ? n.url : null;
    return h(url ? "a" : "div", { class: "row eqnews", href: url, target: url ? "_blank" : null, rel: url ? "noopener" : null },
      h("div", {},
        h("div", { class: "nt2" }, sym ? h("span", { class: "tk" }, sym + " ") : null, n.title),
        h("div", { class: "m" }, n.source ? h("span", {}, n.source) : null, n.material ? h("span", { class: "pri" }, "Material") : null)),
      h("span", { class: "when" }, when(n.at)));
  }

  /* ---------------- the selected stock ---------------- */
  function select(x, reveal) {
    if (adding) closeAdd();
    const same = !!(sel && sel.ref === x.ref);              // a re-render of the same stock keeps where he had scrolled
    sel = x;
    document.querySelectorAll(".eqrow").forEach((r) => r.classList.toggle("sel", r.dataset.ref === x.ref));
    const d = detail(x);
    if (narrow()) {
      document.querySelectorAll(".inline-detail").forEach((e) => e.remove());
      const row = document.querySelector(`.eqrow[data-ref="${CSS.escape(x.ref)}"]`);
      d.classList.add("inline-detail"); d.onclick = (e) => e.stopPropagation();
      if (row) { row.append(d); if (reveal) row.scrollIntoView({ behavior: "smooth", block: "start" }); }
    } else {
      const keep = same ? $("#detail").scrollTop : 0;
      $("#detail").replaceChildren(d);
      $("#detail").scrollTop = keep;
      if (reveal) { const row = document.querySelector(`.eqrow[data-ref="${CSS.escape(x.ref)}"]`); row && row.scrollIntoView({ block: "nearest" }); }
    }
  }
  const cite = (p, lead = " · ") => (p && (p.source || p.date) ? h("span", { class: "cite" }, lead,
    p.url && /^https?:\/\//.test(p.url) ? h("a", { href: p.url, target: "_blank", rel: "noopener" }, p.source || "source") : (p.source || ""),
    p.date ? `, ${L(p.date) ? p.date : fmtDay(String(p.date).slice(0, 10))}` : "") : null);
  const ptItem = (p) => h("li", {}, typeof p === "string" || L(p) ? p : (p && p.text) || "", p && typeof p === "object" ? cite(p) : null);
  const pts = (a) => (arr(a).length ? h("ul", { class: "pts" }, ...arr(a).map(ptItem)) : h("p", { class: "dim" }, "Nothing recorded yet."));
  function range52(s, c) {
    const r = s.range52 || {}, p = priceOf(s);
    if (!isNum(r.low) || !isNum(r.high)) return [L(r.low) || L(r.high) ? h("span", {}, money(r.low, c), " – ", money(r.high, c)) : "Not available yet"];
    const bar = h("span", { class: "r52", title: "Where today's price sits in the 52-week range" });
    if (r.high > r.low && isNum(p)) bar.append(h("i", { style: `left:${(Math.max(0, Math.min(1, (p - r.low) / (r.high - r.low))) * 100).toFixed(1)}%` }));
    return [h("span", { class: "px" }, money(r.low, c)), bar, h("span", { class: "px" }, money(r.high, c))];
  }
  function spark(hist) {
    const NS = "http://www.w3.org/2000/svg", w = 300, ht = 46;
    const ys = arr(hist).map((p) => p && p.close).filter(isNum);
    if (ys.length < 2) return null;
    const lo = Math.min(...ys), hi = Math.max(...ys), span = hi - lo || 1;
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${w} ${ht}`); svg.setAttribute("class", "spark"); svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("role", "img"); svg.setAttribute("aria-label", "Price over the last month");
    const pl = document.createElementNS(NS, "polyline");
    pl.setAttribute("points", ys.map((y, i) => `${((i / (ys.length - 1)) * (w - 4) + 2).toFixed(1)},${(ht - 4 - ((y - lo) / span) * (ht - 8)).toFixed(1)}`).join(" "));
    pl.setAttribute("fill", "none"); pl.setAttribute("stroke-width", "1.5"); pl.setAttribute("vector-effect", "non-scaling-stroke");
    svg.append(pl);
    return svg;
  }
  /* The stock page, top to bottom: price line; MY POSITION NOW (stance, why, what's become shaky,
     expected return) always open; the owner's buttons and note; then folds: Latest research, News (newest 3, "Show
     all"), Why I own it (closed). Fold states are kept across re-renders and stocks (the page re-reads every 30 s). */
  const folds = { digest: true, research: true, news: true, own: false }, showAll = {};
  function fold(key, title, count, ...body) {
    const d = h("details", { class: "eqfold", open: folds[key] ? "" : null },
      h("summary", {}, h("span", { class: "st" }, title), count ? h("span", { class: "sc" }, String(count)) : null),
      h("div", { class: "fb" }, ...body));
    d.addEventListener("toggle", () => { folds[key] = d.open; });
    return d;
  }
  function capped(key, nodes, n = 3) {                    // the newest n, the rest behind "Show all N"
    if (nodes.length <= n) return nodes;
    const more = h("div", { hidden: showAll[key] ? null : "" }, ...nodes.slice(n));
    const word = () => (showAll[key] ? "Show fewer" : `Show all ${nodes.length}`);
    const b = h("button", { type: "button", class: "more" }, word());
    b.onclick = () => { showAll[key] = !showAll[key]; more.hidden = !showAll[key]; b.textContent = word(); };
    return [...nodes.slice(0, n), more, b];
  }
  const byDate = (a, b) => String((b && (b.date || b.at)) || "").localeCompare(String((a && (a.date || a.at)) || ""));
  const upTo = (target, p) => (isNum(target) && isNum(p) && p > 0 ? (target / p - 1) * 100 : null);
  // the agent's view of my position (state `view`, written by the backend); until it exists, derived from the thesis
  function viewOf(s) {
    const V = s.view && typeof s.view === "object" ? s.view : null, T = s.thesis || {}, own = owner();
    const te = T.expected_return || null, ve = V && V.expected_return && typeof V.expected_return === "object" ? V.expected_return : null;
    const e = ve || te, p = priceOf(s);
    const er = e && (e.target != null || e.pct != null || e.upside_pct != null) ? {
      target: e.target, currency: e.currency, basis: e.basis, source: e.source, url: e.url, date: e.date,
      analysts: e.analysts != null ? e.analysts : te && !ve ? te.analysts : null, rating: e.rating,
      pct: upTo(e.target, p) != null ? upTo(e.target, p) : e.pct != null ? e.pct : e.upside_pct } : null;
    if (V && V.stance) return { stance: V.stance, why: V.why, shaky: arr(V.shaky != null ? V.shaky : T.shaky), er, updated: V.updated, derived: false };
    const sh = arr(T.shaky), n = sh.length, none = !T.status || (T.status === "none" && !arr(T.why_own).length);
    let stance, why;
    if (none) { stance = "No view yet"; why = "No thesis recorded yet, so there is nothing to test the news against."; }
    else if (T.intact === false) { stance = "Review"; why = "The latest evidence no longer supports the thesis; re-check the reasons I own it."; }
    else if (!n) { stance = "Hold"; why = "The thesis still holds and nothing has turned shaky."; }
    else { stance = "Review"; why = `The thesis still holds, but ${n} point${n > 1 ? "s have" : " has"} turned shaky; check them against why I own it.`; }
    if (!own && !none) { stance = "⁣Xxxxx"; why = "⁣" + why.replace(/\S/g, "x"); }   // visitors: blurred like the thesis
    return { stance, why, shaky: sh, er, derived: true };
  }
  /* a design rule (2026-12-02): analyst targets on record (dots) against today's price (line), last 90 days */
  function targetsChart(R, p, c) {
    const cut = new Date(Date.now() - 90 * 864e5).toISOString().slice(0, 10);
    const pts = R.filter((r) => isNum(r.target) && String(r.date || "") >= cut).slice(0, 14);
    if (pts.length < 2 || !isNum(p)) return null;
    const ts = pts.map((r) => r.target), vals = ts.concat([p]);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = (hi - lo) * 0.08 || hi * 0.05; lo -= pad; hi += pad;
    const NS = "http://www.w3.org/2000/svg", W = 300, H = 40, X = (v) => (((v - lo) / (hi - lo)) * (W - 8) + 4).toFixed(1);
    const el = (n, a) => { const e = document.createElementNS(NS, n); for (const k in a) e.setAttribute(k, a[k]); return e; };
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "tgt", role: "img", "aria-label": "Analyst targets against today's price" });
    svg.append(el("line", { x1: 4, x2: W - 4, y1: 22, y2: 22, class: "ax" }));
    pts.forEach((r) => {
      const d = el("circle", { cx: X(r.target), cy: 22, r: 4, class: "dot" }), t = el("title", {});
      t.textContent = `${r.broker || "Analyst"}, ${r.date}: ${money(r.target, r.currency || c, 0)}`;
      d.append(t); svg.append(d);
    });
    svg.append(el("line", { x1: X(p), x2: X(p), y1: 6, y2: 38, class: "px" }));
    const avg = ts.reduce((a, b) => a + b, 0) / ts.length;
    return h("div", { class: "tgtw" }, svg, h("p", { class: "cite" },
      `${pts.length} analyst targets in 90 days (dots) against today's price (line): `, money(Math.min(...ts), c, 0), " to ",
      money(Math.max(...ts), c, 0), ", average ", money(avg, c, 0), ` (${signed(upTo(avg, p), 1)} from today)`));
  }
  const ext = (u, txt) => (typeof u === "string" && /^https?:\/\//.test(u) ? h("a", { href: u, target: "_blank", rel: "noopener" }, txt) : txt);
  const DSTAT = { intact: "Thesis intact", strengthening: "Thesis strengthening", weakening: "Thesis weakening",
    at_risk: "Thesis at risk", broken: "Thesis broken", no_thesis: "No thesis on record" };
  function digestBox(s) {
    const D = s.digest && typeof s.digest === "object" ? s.digest : null;
    if (!D) return [h("p", { class: "dim" }, s.digest_time ? `No digest yet. This stock's digest comes around ${s.digest_time} when there is something to say, and at least every few days.` : "No digest yet.")];
    const st = DSTAT[D.status];
    return [
      h("div", { class: "dgh" }, st ? h("span", { class: "dgs" + (/weak|risk|broken/.test(D.status) ? " warn" : "") }, st) : null,
        h("span", { class: "cite" }, when(D.at), s.digest_time ? ` · its time: ${s.digest_time}` : "")),
      h("p", { class: "dgt" }, D.title),
      D.take ? h("p", { class: "tx" }, D.take) : null,
      arr(D.points).length ? h("ul", { class: "pts" }, ...arr(D.points).filter((q) => q && q.text).map((q) =>
        h("li", {}, q.text, q.source ? h("span", { class: "cite" }, " · ", ext(q.url, q.source + " ›")) : null))) : null,
      ...[["Analysts", D.analysts], ["Large move", D.move], ["Macro", D.macro], ["Watch next", D.watch]]
        .filter((kv) => kv[1]).map(([k, v]) => h("p", { class: "why" }, h("b", {}, k), v)),
    ];
  }
  function readBox(s) {                                   // the research reader's newest read (web search, a design rule)
    const r = s.research_read && typeof s.research_read === "object" ? s.research_read : null;
    if (!r || !arr(r.reports).length) return [];
    return [h("div", { class: "rread" },
      h("h4", {}, "What the latest reports say", h("span", { class: "cite" }, " · read ", when(r.at))),
      r.consensus ? h("p", { class: "tx" }, r.consensus) : null,
      ...arr(r.reports).map((x) => h("div", { class: "rs" },
        h("div", { class: "rt" }, h("b", {}, x.broker || "Analyst"), x.rating ? h("span", { class: "rating" }, x.rating) : null,
          isNum(x.target) || L(x.target) ? h("span", {}, "target ", money(x.target, x.currency, 0)) : null,
          x.date ? h("span", { class: "cite" }, dayOf(x.date)) : null),
        h("ul", { class: "pts" }, ...arr(x.points).map((q) => h("li", {}, q))),
        h("div", { class: "cite" }, ext(x.url, (x.title || "Source") + " ›")))))];
  }
  function detail(x) {
    const s = fx(x.st), m = x.m, c = m.currency, T = s.thesis || null, own = owner();
    const brief = m.brief || {}, micro = arr(brief.micro).find((y) => y && y.symbol === s.symbol);
    const ao = asOf(s);
    const sub = [s.symbol, s.sector, m.name].filter((v) => v && !L(v)).join(" · ");
    const wrap = h("div", { class: "eqd" },
      h("h2", { class: "d-h" }, s.name || s.symbol),
      h("p", { class: "d-sub" }, sub, ao ? ` · price ${ao}` : ""),
      h("div", { class: "eqpx" }, h("span", { class: "big" }, money(priceOf(s), c)),
        h("span", { class: "chg", title: T1D }, h("i", {}, "1D"), move(moveOf(s))),
        h("span", { class: "chg", title: T7D }, h("i", {}, "7D"), move(s.chg_7d_pct)),
        h("span", { class: "chg", title: T1M }, h("i", {}, "1M"), move(s.chg_1m_pct)),
        big(s) ? h("span", { class: "pri p1" }, "Big move") : null),
      spark(s.history_1m || s.history),
      h("div", { class: "r52row" }, h("i", {}, "52 weeks"), h("span", { class: "rng" }, ...range52(s, c))));

    /* a-d: my position now (always open) */
    const v = viewOf(s);
    const blk = h("section", { class: "eqview", "aria-label": "My position now" },
      h("div", { class: "vh" }, h("h3", {}, "My position now"), h("span", { class: "nb" }, "Decision support, not advice")),
      h("div", { class: "vs" }, h("span", { class: "stance " + stanceKind(v.stance) }, v.stance),
        v.derived ? h("span", { class: "cite" }, "from my thesis")
          : v.updated ? h("span", { class: "cite" }, "updated ", L(v.updated) ? v.updated : when(v.updated)) : null));
    if (s.position) {                                     // his own holding: owner only, blurred for visitors (masked values)
      const p = s.position, kv = (k, ...val) => h("span", { class: "kv" }, h("i", {}, k), h("b", {}, ...val));
      blk.append(h("div", { class: "hold" },
        kv("My cost", money(p.avg_cost, c, 0), p.cost_note && !L(p.cost_note) && /approx/i.test(p.cost_note) ? " approx." : ""),
        kv("Return", move(p.return_pct, 1)),
        p.target != null ? kv("My target", money(p.target, c, 0), p.to_target_pct != null ? h("span", { class: "cite" }, " · ",
          L(p.to_target_pct) ? p.to_target_pct : `${Math.abs(p.to_target_pct).toFixed(1)}% ${p.to_target_pct >= 0 ? "to go" : "past it"}`) : null) : null,
        kv("Bought", p.buy_date ? (L(p.buy_date) ? p.buy_date : fmtDay(String(p.buy_date).slice(0, 10))) : (p.buy_date_note || "date not given")),
        p.qty != null ? kv("Quantity", L(p.qty) ? p.qty : isNum(p.qty) ? p.qty.toLocaleString("en-IN") : "–",
          p.value != null ? h("span", { class: "cite" }, " · worth ", money(p.value, c, 0)) : null) : null));
    }
    blk.append(h("div", { class: "vsec" }, h("h4", {}, "Why"), h("p", { class: "tx" }, v.why || "No reason recorded yet.")));
    if (s.review && s.review.view) {
      blk.append(h("div", { class: "vsec review" }, h("h4", {}, "Latest review of my position"),
        h("p", { class: "rv" }, s.review.view),
        h("p", { class: "cite" }, s.review.from === "digest" ? `From the stock digest, ${when(s.review.at)}` : `From the ${m.name} brief, ${when(s.review.at)}`)));
    } else if (s.review_requested && own) {
      blk.append(h("p", { class: "why" }, h("b", {}, "Review asked"), "A digest for this stock with a long-term view of this position comes within about 15 minutes."));
    }
    const sh = v.shaky.slice().sort(byDate);
    blk.append(h("div", { class: "vsec" }, h("h4", {}, "What's become shaky", sh.length ? h("span", { class: "n" }, String(sh.length)) : null),
      sh.length ? h("ul", { class: "pts" }, ...capped("shaky", sh.map(ptItem))) : h("p", { class: "dim" }, T ? "Nothing has turned shaky." : "Nothing recorded yet.")));
    const er = v.er;
    blk.append(h("div", { class: "vsec" }, h("h4", {}, "Expected return"),
      er ? h("div", { class: "er" },
        h("span", { class: "erp" }, move(er.pct, 1)),
        h("span", { class: "tx" }, "to ", money(er.target, er.currency || c), er.basis ? [" · ", er.basis] : null),
        (() => { const lead = [er.analysts != null && !L(er.analysts) ? `${er.analysts} analysts` : null, er.rating && !L(er.rating) ? er.rating : null].filter(Boolean).join(" · ");
          return h("p", { class: "cite" }, lead, cite(er, lead ? " · " : "")); })())
        : h("p", { class: "dim" }, "No sourced target yet.")));
    wrap.append(blk);

    if (own) {
      const acts = h("div", { class: "acts" },
        h("button", { type: "button", class: "btn primary", "data-a": "review", title: "Asks for a long-term view of this position in a digest within about 15 minutes" },
          s.review_requested && !(s.review && s.review.view) ? "Review asked" : "Review my position", h("kbd", {}, "R")),
        h("button", { type: "button", class: "btn", "data-a": s.muted ? "unmutestock" : "mutestock" },
          s.muted ? "Unmute news for this stock" : "Mute news for this stock", h("kbd", {}, "M")));
      acts.querySelectorAll(".btn").forEach((b) => b.onclick = () => act(x, b.dataset.a));
      const ed = h("button", { type: "button", class: "btn", title: "Change your price, quantity, target or thesis for this stock" }, "Edit my position and thesis");
      ed.onclick = () => openAdd({ ref: s.ref, stock: s.symbol, market: x.key, name: s.name });
      acts.append(ed);
      wrap.append(acts);
      if (s.muted) wrap.append(h("p", { class: "hint2" }, "No news pings for this stock. It stays on this page."));
      const nt = h("div", { class: "note" }, h("label", { for: "note-in" }, "Note"),
        h("textarea", { id: "note-in", rows: "1", placeholder: "Add a note. Enter saves, Shift+Enter for a new line" }),
        h("div", { class: "hint" }, "The agent reads this before it judges news or writes a brief. \"Ignore\" mutes this stock's news."));
      const ta = $("textarea", nt); ta.value = noteOf(s.ref);
      ta.onkeydown = (e) => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); saveNote(x, ta.value); ta.blur(); }
        if (e.key === "Escape") { ta.value = noteOf(s.ref); ta.blur(); }
      };
      ta.onblur = () => { if (stale) setTimeout(render, 0); };
      wrap.append(nt);
    }

    /* a design rule: the stock's analyst digest, then research (the reader's newest read, targets chart, broker actions) */
    wrap.append(fold("digest", "Analyst digest", null, ...digestBox(s)));
    /* e: latest research and news, newest first, 3 shown */
    const R = arr(s.research).filter((r) => r && typeof r === "object").sort(byDate), p0 = priceOf(s);
    wrap.append(fold("research", "Latest research", R.length, ...readBox(s), targetsChart(R, p0, c),
      ...(R.length ? capped("research", R.map((r) => h("div", { class: "rs" },
        h("div", { class: "rt" }, h("b", {}, r.broker || "Broker"),
          r.rating && r.rating !== "not stated" ? h("span", { class: "rating" }, r.rating) : null,
          r.target != null ? h("span", {}, "target ", money(r.target, r.currency || c, 0),
            isNum(upTo(r.target, p0)) ? h("span", { class: "cite" }, ` (${signed(upTo(r.target, p0), 1)} from today)`) : null) : null,
          r.date ? h("span", { class: "cite" }, dayOf(r.date)) : null),
        r.view ? h("div", { class: "v" }, r.view) : null,
        r.source ? h("div", { class: "cite" }, r.url && /^https?:\/\//.test(r.url) ? h("a", { href: r.url, target: "_blank", rel: "noopener" }, r.source + " ›") : r.source) : null)))
        : [h("p", { class: "dim" }, "No broker actions found yet.")])));
    const N = arr(s.news).filter((y) => y && y.title).sort(byDate);
    wrap.append(fold("news", "News", N.length,
      micro && micro.text ? h("p", { class: "why lb" }, h("b", {}, "Last brief"), micro.text) : null,
      ...(N.length ? capped("news", N.map((y) => {
        const url = typeof y.url === "string" && /^https?:\/\//.test(y.url) ? y.url : null;
        return h("div", { class: "ni" },
          h(url ? "a" : "span", { class: "link", href: url, target: url ? "_blank" : null, rel: url ? "noopener" : null }, y.title),
          h("div", { class: "cite" }, [y.source, when(y.at)].filter(Boolean).join(" · ")),
          y.material && y.why ? h("div", { class: "v" }, y.why) : null);
      })) : [h("p", { class: "dim" }, "No headlines in the last few days.")])));

    /* f: why I own it (closed by default) */
    if (T) {
      const auth = T.status === "owner" ? T.authorship : (T.adopted && T.adopted.line) || T.authorship;
      const noThesis = T.status === "none" && !arr(T.why_own).length;
      const lbl = T.label && !L(T.label) ? T.label : "My thesis";
      wrap.append(fold("own", "Why I own it", null,
        h("p", { class: "cite own-by" }, lbl, auth ? [" · ", auth] : null),
        noThesis ? h("p", { class: "dim" }, own ? "No thesis yet. Use Edit my position and thesis to add yours." : "No thesis yet.") : pts(T.why_own),
        T.liked_since ? [h("h4", {}, "When I liked it"), h("p", { class: "tx" }, T.liked_since)] : null,
        noThesis && !arr(T.holds).length ? null : [h("h4", {}, "What still holds"), pts(T.holds)],
        T.sell_if ? [h("h4", {}, "What would make me sell"), h("p", { class: "tx" }, T.sell_if)] : null,
        T.my_note ? [h("h4", {}, "My note"), h("p", { class: "tx" }, T.my_note)] : null,
        T.last_change && T.last_change.note ? h("p", { class: "cite" }, `Updated ${when(T.last_change.at)}: `, T.last_change.note) : null));
    }
    wrap.append(h("p", { class: "src" }, "Prices from Yahoo Finance · news from Google News · targets and views from the sources named"));
    return wrap;
  }

  /* ---------------- actions: optimistic, 5 s undo, then sent ---------------- */
  const FX = { mutestock: { muted: true, news_muted: true }, unmutestock: { muted: false, news_muted: false }, review: { review_requested: true } };
  const WORD = { mutestock: "News muted for", unmutestock: "News back on for", review: "Review asked for" };
  function act(x, action) {
    if (!owner() || !FX[action]) return;
    if (action === "review" && fx(x.st).review_requested && !(x.st.review && x.st.review.view)) return toast("Already asked: it comes with the next digest", false);
    flush();
    const ref = x.st.ref, before = over.get(ref);
    over.set(ref, { fx: Object.assign({}, before && before.fx, FX[action]), at: Date.now() });
    render();
    pending = { body: { agent: AGENT, ref, action, args: { title: `${x.st.name || x.st.symbol} (${x.st.symbol})`.slice(0, 160) } },
      timer: setTimeout(flush, 5000), ref, before };
    toast(`${WORD[action]} ${x.st.symbol}`, true);
  }
  function flush() {
    if (!pending) return;
    const p = pending; pending = null; clearTimeout(p.timer);
    post(p.body).then(() => setTimeout(load, CLOUD ? 4000 : 800))
      .catch((e) => { p.before ? over.set(p.ref, p.before) : over.delete(p.ref); render(); toast(e.message, false); });
  }
  function undo() {
    if (!pending) return;
    clearTimeout(pending.timer);
    pending.before ? over.set(pending.ref, pending.before) : over.delete(pending.ref);
    pending = null; render(); toast("Undone", false);
  }
  function saveNote(x, text) {
    const t = text.trim().slice(0, 1000), ref = x.st.ref;
    if (t === noteOf(ref)) return;
    S.notes = S.notes || {}; if (t) S.notes[ref] = t; else delete S.notes[ref];
    render();
    post({ agent: AGENT, ref, action: "note", args: { text: t, title: `${x.st.name || x.st.symbol} (${x.st.symbol})`.slice(0, 160) } })
      .then(() => toast(t ? "Note saved" : "Note removed", false)).catch((e) => toast(e.message, false));
  }
  async function post(body) {
    const r = await fetch("/api/owner/act", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    if (r.ok) return r.json().catch(() => ({}));
    throw new Error(r.status === 401 ? "Sign in again" : r.status === 429 ? "Too many changes, wait a bit" : "Couldn't save");
  }
  let tt = null;
  function toast(text, canUndo) {
    const t = $("#toast"); t.replaceChildren(document.createTextNode(text));
    if (canUndo) { const b = h("button", { type: "button" }, "Undo"); b.onclick = undo; t.append(b); }
    t.classList.add("on"); clearTimeout(tt); tt = setTimeout(() => t.classList.remove("on"), canUndo ? 5000 : 2200);
  }

  /* ---------------- + Add stock (owner only; action addstock on stock:new, _shared/OWNER_ACTIONS.md) ----------------
     The form opens in the right-hand panel (on phones: in a box above the lists). Only the stock is required; the
     agent finds the real listing, adds it, stores his figures as his position and his thesis as his own, then
     refreshes. On the PC the agent answers at once; on the site the PC applies it a few seconds later, and the page
     reads the result from the next state (`added`, matched by a one-off `req` id). */
  let adding = null, formEl = null, waitReq = null, waitT = [];
  const rnd = () => Array.from(crypto.getRandomValues(new Uint8Array(10)), (b) => "abcdefghijklmnopqrstuvwxyz"[b % 26]).join("");
  const field = (label, input, hint) => h("label", { class: "f" }, h("span", { class: "fl" }, label), input, hint ? h("span", { class: "fh" }, hint) : null);
  function buildForm() {
    const today = new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10);
    const f = h("form", { class: "eqform", novalidate: "", autocomplete: "off" },
      h("h2", { class: "d-h", id: "addh" }, "Add a stock"),
      h("p", { class: "d-sub", id: "addsub" }, "The agent finds the listing, adds it to your holdings and watches its news. Only the stock is needed; fill in whatever else you like."),
      field("Stock", h("input", { name: "stock", type: "text", maxlength: "80", required: "", placeholder: "Company or ticker: Zomato, ETERNAL, AAPL", spellcheck: "false" })),
      h("div", { class: "f" }, h("span", { class: "fl" }, "Market"),
        h("div", { class: "seg", role: "radiogroup", "aria-label": "Market" },
          ...[["", "Auto"], ["india", "India"], ["us", "US"]].map(([v, t]) => h("label", {}, h("input", { type: "radio", name: "market", value: v, checked: v === "" ? "" : null }), h("span", {}, t))))),
      h("div", { class: "fgrid" },
        field("Bought at", h("input", { name: "buy_price", type: "number", inputmode: "decimal", min: "0", step: "any", placeholder: "price per share" })),
        field("Quantity", h("input", { name: "qty", type: "number", inputmode: "decimal", min: "0", step: "any", placeholder: "shares" })),
        field("Bought on", h("input", { name: "buy_date", type: "date", max: today })),
        field("Holding until", h("input", { name: "target", type: "number", inputmode: "decimal", min: "0", step: "any", placeholder: "my target price" }))),
      field("My thesis: why I own it", h("textarea", { name: "thesis", rows: "4", maxlength: "1500", placeholder: "In your own words. A blank line starts a new point." })),
      field("What would make me sell", h("textarea", { name: "sell_if", rows: "2", maxlength: "500", placeholder: "For example: the demerger is called off, or margins fall below 40%" })),
      field("Note", h("input", { name: "note", type: "text", maxlength: "200", placeholder: "One line" })),
      h("div", { class: "acts" },
        h("button", { type: "submit", class: "btn primary", id: "addgo" }, "Add", h("kbd", {}, "Enter")),
        h("button", { type: "button", class: "btn", id: "addx" }, "Close", h("kbd", {}, "Esc"))),
      h("p", { class: "addmsg", id: "addmsg", role: "status", "aria-live": "polite" }),
      h("p", { class: "cite" }, "Your prices, quantity and thesis stay private: visitors to the site see them blurred. Decision support, not advice."));
    f.onsubmit = (e) => { e.preventDefault(); submitAdd(); };
    f.querySelector("#addx").onclick = () => { closeAdd(); render(); };
    f.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); closeAdd(); render(); } };
    f.addEventListener("change", (e) => { if (e.target.name === "market") curHints(); });
    return f;
  }
  function curHints() {
    const mk = (formEl.querySelector("input[name=market]:checked") || {}).value || (adding && adding.market) || "";
    const sym = mk === "india" ? "₹" : mk === "us" ? "$" : "₹ or $";
    formEl.querySelector("input[name=buy_price]").placeholder = `${sym} per share`;
    formEl.querySelector("input[name=target]").placeholder = `my target, ${sym}`;
  }
  function placeForm() {
    if (!formEl) formEl = buildForm();
    const box = $("#addbox");
    if (narrow()) { box.hidden = false; if (formEl.parentNode !== box) box.replaceChildren(formEl); }
    else { box.hidden = true; if (formEl.parentNode !== $("#detail")) $("#detail").replaceChildren(formEl); $("#detail").scrollTop = 0; }
    $("#addbtn").setAttribute("aria-expanded", "true");
  }
  function openAdd(pre) {
    if (!owner()) return;
    adding = Object.assign({ ref: "stock:new" }, pre || {});
    if (!formEl) formEl = buildForm();
    const F = formEl, edit = adding.ref !== "stock:new";
    if (edit || F.dataset.mode === "edit") { F.reset(); msg(""); }
    F.dataset.mode = edit ? "edit" : "new";
    $("#addh", F).textContent = edit ? `Edit ${adding.stock}` : "Add a stock";
    $("#addsub", F).textContent = edit ? `${adding.name || adding.stock}: fill only what you want to change. Empty boxes leave what is there.`
      : "The agent finds the listing, adds it to your holdings and watches its news. Only the stock is needed; fill in whatever else you like.";
    const st = F.querySelector("input[name=stock]");
    st.value = edit ? adding.stock : st.value; st.readOnly = edit;
    F.querySelectorAll("input[name=market]").forEach((r) => { r.disabled = edit; if (edit) r.checked = r.value === adding.market; });
    $("#addgo", F).firstChild.textContent = edit ? "Save" : "Add";
    sel = null;
    document.querySelectorAll(".eqrow.sel").forEach((r) => r.classList.remove("sel"));
    document.querySelectorAll(".inline-detail").forEach((e) => e.remove());
    placeForm(); curHints();
    (narrow() ? $("#addbox") : $("#detail")).scrollIntoView({ behavior: "smooth", block: "nearest" });
    setTimeout(() => (edit ? F.querySelector("input[name=buy_price]") : st).focus({ preventScroll: true }), 30);
  }
  function closeAdd() {
    adding = null;
    $("#addbox").hidden = true; $("#addbox").replaceChildren();
    $("#addbtn").setAttribute("aria-expanded", "false");
  }
  function msg(text, kind) { if (!formEl) return; const m = $("#addmsg", formEl); m.className = "addmsg" + (kind ? " " + kind : ""); m.replaceChildren(...[text].flat()); }
  function busy(on) { if (formEl) { $("#addgo", formEl).disabled = on; formEl.classList.toggle("busy", on); } }
  function argsOf() {
    const F = formEl, v = (n) => (F.elements[n] && F.elements[n].value || "").trim(), a = {}, bad = [];
    a.stock = v("stock").replace(/\s+/g, " ");
    if (!a.stock) bad.push("Type the company or ticker");
    const mk = (F.querySelector("input[name=market]:checked") || {}).value || "";
    if (mk) a.market = mk;
    for (const [n, label] of [["buy_price", "Bought at"], ["qty", "Quantity"], ["target", "Holding until"]]) {
      if (!v(n)) continue;
      const x = Number(v(n).replace(/,/g, ""));
      if (!Number.isFinite(x) || x <= 0 || x >= 1e9) bad.push(`${label} must be a positive number`); else a[n] = x;
    }
    if (v("buy_date")) {
      const d = v("buy_date"), ok = /^\d{4}-\d{2}-\d{2}$/.test(d) && !isNaN(Date.parse(d + "T12:00:00Z")) && d <= new Date(Date.now() + 5.5 * 3600e3 + 864e5).toISOString().slice(0, 10);
      if (ok) a.buy_date = d; else bad.push("Bought on must be a real date, not in the future");
    }
    for (const n of ["thesis", "sell_if", "note"]) if (v(n)) a[n] = v(n);
    a.req = rnd();
    a.title = a.stock.slice(0, 160);
    return bad.length ? bad.join(". ") + "." : a;
  }
  async function submitAdd() {
    if (!formEl || formEl.classList.contains("busy")) return;
    const a = argsOf();
    if (typeof a === "string") return msg(a, "err");
    const ref = adding ? adding.ref : "stock:new";
    busy(true);
    msg(ref === "stock:new" ? "Adding… the agent is looking it up." : "Saving…", "wait");
    let r = null, j = {};
    try {
      r = await fetch("/api/owner/act", { method: "POST", headers: { "content-type": "application/json" }, credentials: "same-origin",
        cache: "no-store", body: JSON.stringify({ agent: AGENT, ref, action: "addstock", args: a }) });
      j = await r.json().catch(() => ({}));
    } catch (_) { /* offline */ }
    if (!r) { busy(false); return msg("Couldn't reach the agent. Check the connection and try again.", "err"); }
    if (CLOUD && r.ok && j.queued) {                     // the site: the PC applies it, the result comes with the next state
      waitReq = a.req;
      busy(false);
      msg("Sent. The agent on the PC is looking it up; the answer shows here in a few seconds.", "wait");
      waitT.forEach(clearTimeout);
      waitT = [8000, 20000, 45000].map((ms) => setTimeout(load, ms));      // three reads at most, plus the live push
      waitT.push(setTimeout(() => { if (waitReq === a.req) { waitReq = null; msg("Still waiting for the PC. It is queued and shows on this page once the PC picks it up.", "wait"); } }, 180000));
      return;
    }
    busy(false);
    if (r.status === 401) return msg("Sign in again, then add it.", "err");
    if (r.status === 429) return msg("Too many changes this hour; wait a bit.", "err");
    done(j, r.ok, j.error || j.detail);
  }
  function done(j, ok, why) {
    busy(false);
    if (!ok) return msg(why ? (j.outcome === "not found" ? "Couldn't find it. " : "") + why : "Couldn't add it. Try again.", "err");
    const sym = j.symbol, name = j.name || (j.title || "").split(" · ")[1] || "";
    const mk = j.market === "us" ? "US" : j.market === "india" ? "India" : "";
    const head = j.outcome === "added" ? `Added as ${sym}${name ? " · " + name : ""}${mk ? " (" + mk + ")" : ""}.`
      : j.outcome === "updated" ? `${sym} was already there; updated.` : j.outcome === "already there" ? `${sym} is already there; nothing to change.` : j.detail || "Done.";
    const show = sym ? h("button", { type: "button", class: "link", onclick: () => { closeAdd(); load().then(() => { const it = items.find((x) => x.st.symbol === sym); if (it) select(it, true); }); } }, `Show ${sym} ›`) : null;
    msg([head + " ", j.detail && j.outcome !== "already there" ? h("span", { class: "cite" }, j.detail + " ") : null, show].filter(Boolean), "ok");
    if (j.outcome === "added" || j.outcome === "updated") {
      ["buy_price", "qty", "buy_date", "target", "thesis", "sell_if", "note"].forEach((n) => { formEl.elements[n].value = ""; });
      if (!adding || adding.ref === "stock:new") formEl.elements.stock.value = "";
      toast(head, false);
      if (!CLOUD) setTimeout(load, 600);
    }
  }
  function checkWait() {                                  // the site: the result of a queued add arrives in the state
    if (!waitReq || !S) return;
    const got = arr(S.added).find((y) => y && y.req === waitReq);
    if (!got) return;
    waitReq = null; waitT.forEach(clearTimeout); waitT = [];
    done({ ...got, title: got.symbol ? `${got.symbol} · ${got.name || ""}` : "" }, !!got.ok, got.detail);
  }
  $("#addbtn").onclick = () => (adding && adding.ref === "stock:new" ? (closeAdd(), render()) : openAdd());

  /* ---------------- keyboard ---------------- */
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("textarea, input, select") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (/^[1-4]$/.test(e.key)) { const b = document.querySelectorAll("#splits button")[+e.key - 1]; if (b) jump(b.dataset.k); return; }
    const i = sel ? items.findIndex((x) => x.ref === sel.ref) : -1;
    if (e.key === "j" || e.key === "ArrowDown") { if (items[i + 1]) { e.preventDefault(); select(items[i + 1], true); } }
    else if (e.key === "k" || e.key === "ArrowUp") { if (items[i - 1]) { e.preventDefault(); select(items[i - 1], true); } }
    else if (e.key === "a" && owner()) { e.preventDefault(); openAdd(); }
    else if (!sel || !owner()) return;
    else if (e.key === "r") act(sel, "review");
    else if (e.key === "m") act(sel, fx(sel.st).muted ? "unmutestock" : "mutestock");
    else if (e.key === "n") { e.preventDefault(); const ta = document.querySelector("#note-in"); ta && ta.focus(); }
    else if (e.key === "z" && pending) undo();
  });

  /* ---------------- Today's dial (expands in place; loads the ledger only when opened) ---------------- */
  $("#dialbtn").onclick = () => {
    const day = $("#day"), open = day.hidden;
    day.hidden = !open; $("#dialbtn").setAttribute("aria-expanded", String(open));
    $("#dialbtn").textContent = open ? "Hide the dial" : "Today's dial";
    if (open && !dial) dial = P.dayPanel(day, { agent: AGENT });
  };

  /* ---------------- load + render ---------------- */
  let stale = false;                                      // a state arrived while he was typing a note: draw it after
  function render() {
    if (!S) return;
    if (document.activeElement && document.activeElement.id === "note-in") { stale = true; return; }
    stale = false;
    document.documentElement.classList.toggle("eq-owner", owner());
    const D = model(S);
    items = [];
    header(D); holdings(D); newsBox(D);
    const box = document.getElementById(spyBox); if (box) spy(box);
    $("#addbtn").hidden = !owner();
    if (adding && !owner()) closeAdd();
    if (adding) { placeForm(); return; }               // the open form stays (and keeps what he typed) across new states
    const still = sel && items.find((x) => x.ref === sel.ref);
    if (still) select(still);
    else if (items[0] && !narrow()) select(items[0]);
    else { sel = null; $("#detail").replaceChildren(); }
  }
  async function load() {
    if (pending) return;
    try {
      const st = await P.getJSON(STATE);
      if (!st || typeof st !== "object") throw new Error("empty");
      // optimistic flags stay until the state agrees, or two minutes pass (the site waits for the PC's next push)
      const stocks = MKS.flatMap((k) => arr(st.markets && st.markets[k] && st.markets[k].stocks));
      for (const [ref, o] of [...over]) {
        const s = stocks.find((y) => y.ref === ref);
        if (!s || Date.now() - o.at > 120000 || Object.entries(o.fx).every(([k, v]) => !!s[k] === v)) over.delete(ref);
      }
      S = st; render(); checkWait();
    } catch (_) {
      if (!S) {
        $("#sum").textContent = CLOUD ? "Waiting for the first price check from the PC." : "Can't reach the Equity agent right now.";
        $("#list").replaceChildren(h("div", { class: "empty" }, "No prices yet.", h("small", {}, "They show here as soon as the agent answers.")));
      }
    }
  }
  let wasNarrow = narrow();
  addEventListener("resize", () => { if (narrow() !== wasNarrow) { wasNarrow = narrow(); render(); } });
  P.live({ onEvents: () => dial && dial.refresh(), onState: (a) => { if (!a || a === AGENT) load(); } });
  load();
  P.poll(load, CLOUD ? 120000 : 30000);                    // a design rule: never under a minute on the site
})();
