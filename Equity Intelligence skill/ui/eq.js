/* Equity Intelligence, owner-approved page pattern (_shared/sui/REDESIGN.md, 2026-11-22), adapted for a long-term
   investor: a calm header line, a jump bar that never hides, two boxes on the left (Holdings by market,
   then News and briefs), the selected stock in full on the right; on phones it opens under its row.
   No circles: nothing here is "done"; the main action is selecting a stock. Owner actions (a design rule,
   _shared/OWNER_ACTIONS.md): Review my position, Mute news / Unmute news, a note; optimistic with a 5 s undo, then
   POST /api/owner/act (same path on the PC and the site). Visitors on the site (state redacted: true) get the same
   layout read-only, without his position, thesis, digests and reviews: a stock he owns looks like one he does not. Decision support, not advice: this page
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
  const money = (v, c, d = 2) => (L(v) ? v : !isNum(v) ? "–" : c === "points" ? money(v, "", d) + " points" : cur(c) + v.toLocaleString(c === "INR" ? "en-IN" : "en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const rnd0 = (v, d = 2) => (isNum(v) && Number(Math.abs(v).toFixed(d)) === 0 ? 0 : v);      // -0.04 at one decimal is 0.0, neither up nor down
  const signed = (v, d = 2) => (L(v) ? v : !isNum(v) ? "–" : `${rnd0(v, d) > 0 ? "+" : rnd0(v, d) < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`);
  const move = (v, d = 2) => h("span", { class: "mv" + (isNum(v) ? (rnd0(v, d) > 0 ? " up" : rnd0(v, d) < 0 ? " dn" : "") : "") }, signed(v, d));
  const tip = (el, title, cls) => { el.title = title; if (cls) el.classList.add(cls); return el; };
  // the view's stance: warn for "look at this" words, light blue for adding, neutral for holding
  const stanceKind = (st) => (L(st) ? "" : /review|trim|sell|exit|cut|reduce/i.test(st) ? "warn" : /add|buy/i.test(st) ? "add" : "");
  let D0 = null;                                          // the last data drawn: is India's market open right now?
  const indiaOpen = () => !!(D0 && D0.mk.some((x) => x.key === "india" && x.m.open));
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
  const newest = (ds) => ds.filter((d) => d && !L(d)).sort().pop() || "";
  const behind = (d, top) => (d && !L(d) && d < top ? h("span", { class: "pri" }, `Price of ${dayOf(d).replace(/^\w+ /, "")}`) : null);   // a row older than the rest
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
    const A = (s.assets && typeof s.assets === "object") ? s.assets : null;
    const assets = A ? arr(A.items).filter((a) => a && a.symbol) : [];
    return { mk, all, fresh, old, briefs, A, assets, newsN: fresh.reduce((n, g) => n + g.ns.length, 0) };
  }

  /* ---------------- header + jump bar ---------------- */
  const INTRO = "One word for each stock and fund I follow, and the reasons. The word comes from the fixed checks of this page, the same for all; \u201cwe\u201d and \u201cour\u201d mean those checks, not a broker. Decision support, not advice.";
  function header(D) {
    $("#sum").textContent = INTRO;
    const nav = $("#splits"); nav.replaceChildren();
    const secs = [...D.mk.map((x) => [x.key, x.m.name || x.key, x.stocks.length, x.stocks.some(big)]),
      ["assets", "Assets", D.assets.length, false],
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
    if (narrow()) {                                        // a phone: the tapped heading goes to the top and nothing opens; the last group gets the room it needs below it
      let pad = $("#jpad");
      if (!pad) { pad = h("div", { id: "jpad", "aria-hidden": "true" }); document.body.append(pad); }
      pad.style.height = "0";
      const doc = document.scrollingElement, short = g.getBoundingClientRect().top + doc.scrollTop + innerHeight - doc.scrollHeight;
      pad.style.height = `${Math.max(0, Math.ceil(short))}px`;
      g.scrollIntoView({ behavior: "smooth", block: "start" });
      return mark(key);
    }
    box.scrollTo({ top: g.offsetTop - box.offsetTop, behavior: "smooth" });
    if (box.scrollHeight <= box.clientHeight + 1) { const q = g.getBoundingClientRect(); if (q.top < 0 || q.top > innerHeight / 2) g.scrollIntoView({ behavior: "smooth", block: "start" }); }      // the list shows every row: the page moves
    else { const bx = box.closest(".box"), q = bx.getBoundingClientRect(); if (q.top < 0 || q.bottom > innerHeight) bx.scrollIntoView({ behavior: "smooth", block: "start" }); }      // a box that is cut off goes to the top, so its rows show
    const first = g.nextElementSibling && g.nextElementSibling.dataset && g.nextElementSibling.dataset.ref;
    const it = items.find((x) => x.ref === first); if (it) select(it);
    mark(key);
  }
  const indexMove = (m) => {                              // "Nifty 50 +0.4%", nothing when its move is not known
    const b = m.benchmark || {}, v = benchMove(b), n = shortName(b.name || b.symbol);
    return n && isNum(v) ? h("span", { class: "ao", title: `${T1D}${asOf(b) ? ", " + asOf(b) : ""}` }, ` · ${n} `, move(v, 1)) : null;
  };
  const mark = (key) => document.querySelectorAll("#splits button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.k === key)));
  function spy(box) {
    if (box.scrollHeight <= box.clientHeight + 1) {      // no scroll of its own: the tab follows the row he picked
      const row = box.querySelector(".eqrow.sel"); let g = row && row.previousElementSibling;
      while (g && !(g.matches(".grp") && g.id)) g = g.previousElementSibling;
      if (g) return mark(g.id.slice(2));
    }
    const top = box.scrollTop + 8;
    let cur = null;
    box.querySelectorAll(".grp[id]").forEach((g) => { if (g.offsetTop - box.offsetTop <= top) cur = g.id.slice(2); });
    mark(cur || (box.querySelector(".grp[id]") || { id: "g-" }).id.slice(2));
  }

  /* ---------------- the short card (design note, messages 308 and 329 to 332): the same shape for every asset and stock.
     The signal and why; how strong the case is, split by check; the worth in 3 years; what the brokers expect; for and
     against; what would change it; what changed. Everything longer is in one closed "Full research" fold ---------------- */
  const SIGK = { "Buy": "buy", "Buy slowly": "buy", "Watch": "watch", "Hold": "hold", "Reduce": "sell", "Sell": "sell", "Small share only": "hold", "No signal yet": "none", "Not scored": "none" };
  const whole = (v) => (L(v) ? v : !isNum(v) ? "–" : `${Math.round(v) > 0 ? "+" : Math.round(v) < 0 ? "−" : ""}${Math.abs(Math.round(v))}%`);
  const cardOf = (s) => (s.card && typeof s.card === "object" && s.card.signal ? s.card : null);
  const wide1 = (o) => o && isNum(o.low_pct) && isNum(o.high_pct) && Math.round(o.low_pct) !== Math.round(o.high_pct);   // several forecasts
  const retText = (o) => (!o ? "no forecast" : wide1(o) ? `${whole(o.low_pct)} to ${whole(o.high_pct)}` : whole(o.mid_pct));
  const caseOf = (C) => (C && C.case && typeof C.case === "object" ? C.case : {});   // an older copy of the data has none
  // a visitor's copy hides his own signal for a stock; the one the public facts give is shown instead
  const sigOf = (C) => (L(C.signal) && caseOf(C).signal ? caseOf(C).signal : C.signal);
  const whyOf = (C) => (L(C.signal) && caseOf(C).why ? caseOf(C).why : C.meaning);
  const LINE = (C, k) => (L(C.signal) || !C[k] ? caseOf(C)[k] : C[k]);          // "If you don't own it" and "If you own it"
  const wordWaits = (C) => sigOf(C) === "Buy slowly" && !!caseOf(C).wait;            // today's checks alone make it no buy: the word waits, nobody buys (card.steady)
  const sigChip = (C, sm) => h("span", { class: `sig ${wordWaits(C) ? "watch" : SIGK[sigOf(C)] || ""}${sm ? " sm" : ""}` }, sigOf(C));
  const T_OWN = "How much of what we check holds, not the odds of a profit.";      // said once, next to the number
  const T_FIRM = "How good the business and its price look together, mostly the business. Not the odds of a profit.";
  const T_HIGH = (K) => (K.kind === "company" && K.signal === "Hold" && K.strength >= 70 ? ` It can be ${K.strength} and still say Hold: the price is not low enough yet.` : "");
  const BANDS = [["85 to 100", "Buy slowly"], ["45 to 84", "Hold"], ["20 to 44", "Reduce"], ["0 to 19", "Sell"]];              // said once, on top of the list (case.py BANDS)
  const both = (C) => L(C.signal) || C.signal === caseOf(C).signal;     // his own reasons can turn the word; the number then stays with the facts
  const own = (K, cls) => (isNum(K.strength) ? h("span", { class: "own" + (cls || " two"), "aria-label": `Score: ${K.strength} out of 100` },
    h("span", { class: "meter" }, h("i", { style: `width:${K.strength}%` })), h("span", { class: "pc" }, h("b", {}, String(K.strength)), " / 100"), !cls && besideRow(K) ? h("span", { class: "wy" }, besideRow(K)) : null) : h("span", { class: "own no" + (cls || "") }, K.signal ? [h("span", {}, "Not scored"), K.unscored ? h("span", { class: "wy" }, K.unscored) : null] : null));
  const besideRow = (K) => (K.kind === "company" && K.beside && !/^Good, but/.test(K.tag || "") ? K.beside : "");      // not twice where the reason on the row says it already
  function rowCard(s) {                                   // the one line under a name in the lists
    const C = cardOf(s), K = caseOf(C);
    if (!C) return null;
    return h("div", { class: "rc" }, sigChip(C, true),
      h("span", { class: "rm" }, both(C) && K.tag ? K.tag : String(whyOf(C) || "").split(/(?<=[.!?])\s+(?=[A-Z])/)[0]),
      both(C) ? own(K, " in") : null, both(C) && besideRow(K) ? h("span", { class: "bl" }, besideRow(K)[0].toUpperCase() + besideRow(K).slice(1)) : null);           // a narrow screen shows it on this line, a wide one in its own column
  }
  const num = (v, unit) => {                              // 4100, "$ an ounce" -> $4,100 an ounce
    if (L(v)) return v;
    const m = /^(\$|Rs|INR|USD)?\s*(.*)$/.exec(unit || ""), us = m[1] === "$" || m[1] === "USD", rs = m[1] === "Rs" || m[1] === "INR";
    const n = isNum(v) ? v.toLocaleString(us ? "en-US" : "en-IN", { maximumFractionDigits: v < 100 ? 2 : 0 }) : "–";
    return (us ? "$" : rs ? "₹" : "") + n;
  };
  const tail = (unit) => { const t = String(unit || "").replace(/^(\$|Rs|INR|USD)\s*/, ""); return t ? " " + t : ""; };
  // whose forecast it is and how many, in the same sentence as the number (message D, 22 Dec 2026)
  const whoSays = (o, K) => {
    const fs = arr(o.forecasts).filter((f) => f.who && !L(f.who)), n = o.n || fs.length, few = NUMS[n] || String(n);
    if (!n) return "";
    const kind = metal(K) ? "bank" : "broker", names = fs.slice(0, n > 4 ? 2 : 4).map((f) => f.who), rest = n - names.length;
    return n === 1 ? `, says one ${kind} only${names[0] ? ` (${names[0]})` : ""}` : `, say ${few} ${kind}s${names.length ? ` (${rest > 0 ? names.join(", ") + ` and ${rest} more` : names.slice(0, -1).join(", ") + " and " + names[names.length - 1]})` : ""}`;
  };
  const NUMS = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
  const HOPE = "Brokers are usually too hopeful.", CARE = (K) => (metal(K) ? "Forecasts like these are often far off." : HOPE);
  function moveText(o, K) {                               // "Up. From about $3,616 an ounce now to between ..., say five banks (...)."
    const word = { up: "Up", down: "Down", flat: "About the same" }[o.direction];
    const to = !L(o.low) && o.low !== o.high ? ["between ", num(o.low, o.unit), " and ", num(o.high, o.unit)] : ["about ", num(o.mid, o.unit)];
    return h("p", { class: "tx" }, word ? word + ". " : null, "From about ", num(o.base, o.unit), tail(o.unit),
      o.base_date ? ` on ${longDay(o.base_date)}` : " now", " to ", ...to, o.by && o.by !== o.horizon ? ` by ${/^(end|about)/.test(o.by) ? "the " : ""}${o.by}` : o.horizon === "no set date" ? ", with no set date" : ` in ${o.horizon}`, ownTarget(o) ? "" : whoSays(o, K), ".");
  }
  const srcLine = (p) => h("span", { class: "cite" }, p.own && p.source ? "Our estimate, using figures from " : null, p.source ? ext(p.url, p.source) : null, p.source && p.date ? ", " : "",
    p.date ? h("span", { class: "nw" }, L(p.date) ? p.date : longDay(p.date)) : null);
  const ownTarget = (o) => !!o && o.horizon === "no set date";   // his own target is the only one on record (card.py)
  const MARK = (p) => p.say || (p.marks == null ? "Not checked" : p.marks >= 1 ? "Passed" : p.marks > 0 ? "Half" : "No");
  const markCls = (p) => (p.marks == null ? "u" : p.marks >= 1 ? "y" : p.marks > 0 ? "h" : p.must ? "f" : "n");
  const srcOf = (q) => (Array.isArray(q) ? h("span", {}, ...q.flatMap((x, i) => [i ? " " : null, srcOf(x)])) : q && q.publisher ? srcLine({ source: q.publisher, url: q.url, date: q.date, own: q.own }) : null);
  function strengthBox(C, K) {                            // the figure and its bar: one part for each check, as wide as its weight
    const parts = arr(K.parts).filter((p) => p.weight > 0), out = h("div", { class: "ckx", "aria-live": "polite" });
    const lost = (p) => (1 - (p.marks || 0)) * p.weight + (p.must && !p.marks ? 100 : 0);
    const show = (p, b) => {
      bar.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      out.replaceChildren(...[h("p", { class: "tx" }, h("b", {}, p.name + ": "), h("b", { class: "mk " + markCls(p) }, MARK(p) + ". "), p.found, p.when ? " " + p.when : "", " ", srcOf(p.source)),
        K.grey ? null : h("p", { class: "cite" }, `This check counts ${Math.round(p.weight)} of 100${p.must ? ". It is one of the key checks" : ""}.`)].filter(Boolean));
    };
    const bar = h("div", { class: "cbar", role: "group", "aria-label": "The checks behind the figure" }, ...parts.map((p) => {
      const b = h("button", { type: "button", class: markCls(p), style: `flex-grow:${p.weight}`, title: `${p.name}: ${MARK(p).toLowerCase()}`, "aria-label": `${p.name}: ${MARK(p).toLowerCase()}`, "aria-pressed": "false" }, h("i", {}));
      b.onclick = () => show(p, b); b.onmouseenter = () => show(p, b); b.onfocus = () => show(p, b);
      return b;
    }));
    const worst = parts.length ? parts.reduce((a, p) => (lost(p) > lost(a) ? p : a)) : null;
    const sign = [...arr(K.failed), ...arr(K.unknown)].find((x) => !parts.some((p) => p.id === x.id || p.name === x.name));   // a warning sign is not a part of the bar
    if (sign) out.replaceChildren(h("p", { class: "tx" }, arr(K.failed).includes(sign) ? [h("b", { class: "mk f" }, sign.name + ". "), sign.found, sign.when ? " " + sign.when : ""] : sign.found));
    else if (worst) show(worst, bar.children[parts.indexOf(worst)]);
    return h("div", { class: "sc-s str" + (K.grey ? " grey" : "") }, h("h3", {}, "Score"),
      K.grey ? h("p", { class: "tx" }, K.cap_why, " The checks below may change, and its worth is hidden until then.")
        : h("p", { class: "tx dim" }, both(C) ? "" : `On the facts alone this is ${K.signal}. `, wordWaits(C) ? "Follow the lines above: the word waits. " : "", K.kind === "company" ? T_FIRM : T_OWN, both(C) ? T_HIGH(K) : ""),
      h("div", { class: "strow" + (K.grey ? " one" : "") }, K.grey ? null : h("span", { class: "pct" }, String(K.strength), h("i", {}, " / 100")), h("div", { class: "bw" }, K.beside ? h("p", { class: "bes" }, K.beside[0].toUpperCase() + K.beside.slice(1) + ".") : null, bar,
        h("p", { class: "cite" }, "Each part is one check. Wider parts count more. Tap one to read it."))),
      out);
  }
  const SAYS = (p) => p.say || (p.marks == null ? "Not checked" : p.marks >= 1 ? "Yes" : p.marks > 0 ? "Partly" : "No");
  const fiveRows = (rows) => arr(rows).map((p) => h("details", {},     // a bank, a utility, a lending arm, gold, silver: a few figures, each opens to say what it means
    h("summary", {}, h("span", {}, p.name, p.label ? h("span", { class: "cite" }, p.label) : null), h("b", { class: "mk " + (p.marks === 0 ? "f" : p.marks === 1 ? "y" : "") }, p.found || SAYS(p))),
    h("p", { class: "tx" }, p.why, p.text ? " " + p.text : "", " ", srcOf(p.source))));
  const metal = (K) => K.kind === "gold" || K.kind === "silver";
  const fiveBox = (K) => h("div", { class: "five" }, ...fiveRows(K.five),
    h("p", { class: "cite" }, metal(K) ? "It earns nothing by itself, so a number out of 100 would mislead. Tap a line to read it." : [K.never || "The checks for other companies do not fit it, so there is no score.", " Tap a line to read it."]));
  function worthBox(W, name, src) {                       // over 3 years: the bad, middle and good case, with today's price on it, each figure under its mark
    if (!isNum(W.middle)) return h("p", { class: "tx dim" }, W.missing || "Its worth has not been worked out yet.");
    const m = (v) => money(v, W.currency, W.middle < 100 ? 2 : 0), xs = [W.bad, W.good, W.price].filter(isNum), lo = Math.min(...xs), hi = Math.max(...xs), pad = (hi - lo) * 0.06 || 1;
    const pos = (v) => ((v - lo + pad) / (hi - lo + 2 * pad)) * 100, at = (v) => `${pos(v).toFixed(1)}%`, room = narrow() ? 27 : 17;
    const label = (k, v, row, c) => { const x = pos(v); return h("span", { class: [c, x < room / 2 ? "l" : x > 100 - room / 2 ? "r" : ""].filter(Boolean).join(" ") || null, style: (x > 100 - room / 2 ? `right:${(100 - x).toFixed(1)}%` : `left:${x.toFixed(1)}%`) + `;top:${row * 38}px` }, h("i", {}, k), h("b", {}, m(v))); };
    const ends = [];                                       // the last mark on each line of labels: one too close goes a line lower
    const under = [["Bad case", W.bad], ["Fair price", W.middle], ["Good case", W.good]].filter((r) => isNum(r[1])).map(([k, v]) => {
      let row = ends.findIndex((x) => pos(v) - x >= room); if (row < 0) row = ends.length;
      ends[row] = pos(v);
      return label(k, v, row);
    });
    return h("div", { class: "worth" },
      isNum(W.price) ? h("div", { class: "wl", style: "height:38px" }, label("Price today", W.price, 0, "now")) : null,
      h("div", { class: "wb", role: "img", "aria-label": `Worth: bad case ${m(W.bad)}, fair price ${m(W.middle)}, good ${m(W.good)}. Price today ${isNum(W.price) ? m(W.price) : "not known"}` },
        h("span", { class: "band", style: `left:${at(W.bad)};right:calc(100% - ${at(W.good)})` }), h("span", { class: "mid", style: `left:${at(W.middle)}` }),
        isNum(W.price) ? h("span", { class: "now", style: `left:${at(W.price)}` }) : null),
      h("div", { class: "wl", style: `height:${ends.length * 38}px` }, ...under),
      h("p", { class: "cite" }, W.assume || "Our own estimate.", W.unsure ? " A rough guess: our good case is more than twice our bad case." : ""),
      h("details", { class: "drv" }, h("summary", {}, "What this estimate rests on"), h("ul", { class: "sc-p" }, ...arr(W.drives).map((t) => h("li", {}, t)),
        h("li", {}, src && src.publisher ? srcOf({ ...src, own: true }) : `Our estimate, using the results of ${name || "the company"}`, ". Good case: its old growth goes on, but at most 20% a year."),
        isNum(W.price) && isNum(W.bad) && W.price < W.bad ? h("li", {}, "Even the bad case is above the price: more often a sign of a weak estimate than of a bargain.") : null)));
  }
  const howScored = (K) => (K.grey ? [] : [...arr(K.parts).filter((p) => p.weight === 0).map((p) => `${p.name}, not in the score: ${p.found}`), K.cap_why,      // what explains the number itself, not the part he tapped
    arr(K.failed).length ? K.chance_line : "", K.left_out ? K.left_out + (K.arm ? " " + K.arm.say : "") : ""].filter(Boolean));
  function shortCard(C, st, company, name) {
    // a visitor's copy of a stock has no outlook and no history of its signal: both can rest on his own target
    const sec = (t, ...b) => h("div", { class: "sc-s" }, h("h3", {}, t), ...b), o = ownTarget(C.outlook) && !owner() ? null : C.outlook, mine = ownTarget(o), K = caseOf(C), ch = C.changed || K.changed;
    const pick = (k) => (arr(K[k]).length ? arr(K[k]) : arr(C[k])).slice(0, 2);
    const side = (t, xs) => (xs.length ? sec(t, h("ul", { class: "sc-p" }, ...xs.map((p) => h("li", {}, p.text, " ", srcOf(p))))) : null);
    const change = [K.buy_if ? ["Would make it a better buy: ", K.buy_if] : null, K.sell_if ? [sigOf(C) === "Sell" ? "Would confirm the sell: " : "Would count against it: ", K.sell_if] : null, K.turn ? ["Would turn the word: ", K.turn] : null, ...arr(C.watch).filter((w) => !company || !L(w)).map((w) => [w])].filter(Boolean).slice(0, 3);
    const size = (out) => (K.share && !metal(K) && out === (sigOf(C) === "Buy slowly" && !wordWaits(C)) ? " " + K.share : "");      // how much of it, next to the line that lets him have it
    return h("section", { class: "scard", "aria-label": "Short view" }, ...[
      h("div", { class: "sc-top" }, sigChip(C), h("p", { class: "tx" }, whyOf(C)), K.held && K.sure && both(C) ? h("p", { class: "tx dim" }, K.sure) : null, LINE(C, "if_own") ? h("dl", { class: "ifs" }, h("dt", {}, "If you don't own it"), h("dd", {}, LINE(C, "if_out"), size(true)),
          h("dt", {}, "If you own it"), h("dd", {}, LINE(C, "if_own"), size(false), K.own_why && LINE(C, "if_own") === K.if_own ? h("span", { class: "why2" }, K.own_why) : null)) : null, K.note && K.note.text ? h("p", { class: "tx dim" }, K.note.text, " ", srcOf(K.note.source)) : null),
      isNum(K.strength) || K.grey ? strengthBox(C, K) : arr(K.five).length ? sec(K.judged[0].toUpperCase() + K.judged.slice(1), fiveBox(K)) : null,
      K.price_line ? sec("Price against its own past", h("p", { class: "tx" }, K.price_line)) : null,
      company && isNum(K.strength) ? sec("What one share may be worth", worthBox(K.worth || {}, name, (arr(K.parts).find((p) => p.id === "worth") || {}).source)) : null,
      pick("for").length || pick("against").length ? h("div", { class: "sc-2" }, side("Good signs", pick("for")), side("Bad signs", pick("against"))) : null,
      company && !owner() ? null : o ? sec(mine ? "My own target" : "The next 12 months, as the forecasters see it", moveText(o, K),
        h("p", { class: "cite" }, mine ? o.text : ["That is ", retText(o), o.cost_pct ? " after the fund's yearly cost. " : o.income_pct && !L(o.income_pct) ? " with the income it pays. " : ". ", CARE(K), " Their view, not ours.", o.differs ? "" : " It never changes the word."]), o.differs ? h("p", { class: "cite" }, o.differs) : null)
        : isNum(K.strength) || K.grey ? sec("The next 12 months", h("p", { class: "tx dim" }, "No recent forecast is on record.")) : null,
      change.length ? sec("What would change this view", h("ul", { class: "sc-p" }, ...change.map((w) => h("li", {}, ...w)))) : null,
      sec("What changed", ...whatChanged(ch, K.news, (ch && ch.since) || (K.changed && K.changed.since))),
      h("p", { class: "cite sc-n" }, "Decision support, not advice.", K.as_of ? ` Company figures checked ${longDay(K.as_of)}.` : "", st && st.state === "failed" ? " " + st.text : "")].flat().filter(Boolean));
  }
  function whatChanged(ch, news, since) {                        // the newest news of the company first, then the word, and since when it is scored last
    const day = (d) => (d ? h("b", { class: "wd" }, longDay(d) + ": ") : null), same = ch && news && ch.text === news.text;
    const word = ch && (ch.from || ch.text && !same) ? h("p", { class: "tx" }, day(ch.date), ch.from ? ["The word went from ", h("b", {}, ch.from), " to ", h("b", {}, ch.to), ". "] : null, ch.text || null, ch.source ? [" ", h("span", { class: "cite" }, ext(ch.url, ch.source))] : null) : null;
    return [news && news.text ? h("p", { class: "tx" }, day(news.date), news.text, " ", srcOf({ ...news.source, date: null })) : null, word,
      ch && ch.from ? null : since ? h("p", { class: news || word ? "cite" : "tx" }, `First scored on ${longDay(since)}.${dayOf(since) === "today" ? "" : " The word has not changed since."}`)
        : word ? null : h("p", { class: news ? "cite" : "tx" }, "The word has not changed since the first look.")].filter(Boolean);
  }
  function beforeAct() {                                  // once on the page, for shares, funds, gold and property trusts alike
    if ($("#before")) return;
    $("main.pane").before(h("section", { class: "box eqchance", id: "before", "aria-label": "Before you act" }, h("details", {}, h("summary", {}, h("h2", {}, "Before you act"), h("span", { class: "tx" }, "Emergency cash first. Nothing here is for money you need within 5 years.")),
      h("div", { class: "cw" }, h("ul", { class: "sc-p" }, ...["Money you need within 5 years does not belong in shares, share funds, property trusts, gold or silver: any of them can fall by a third or more, and stay down for years.",
        "Keep your emergency cash first. Only invest what is left.", "Tax takes a part of any gain, and usually more when you sell early. The rates differ for shares, gold and trusts, so check today's before you sell.",
        "US shares are priced in dollars. When the rupee gets stronger you lose a part of the gain; when it gets weaker you win a little."].map((t) => h("li", {}, t)))))));
  }
  const NO_THESIS = /^No thesis recorded/;                // an empty sentence: left out
  const ranged = (r) => r && (isNum(r.low) && isNum(r.high) || L(r.low) || L(r.high));
  function moreBox(C, signs) {                               // first in the fold: every check in words, the research in short, every forecast
    const K = caseOf(C), o = C.outlook, fs = o ? arr(o.forecasts) : [];
    return [C.what ? [h("h4", {}, "What this is"), h("p", { class: "tx" }, C.what)] : null,
      arr(K.closes).length && both(C) ? [h("h4", {}, "Small changes that would turn the word"), h("ul", { class: "sc-p" }, ...K.closes.map((x) => h("li", {}, x.replace(/^Could easily change: (.)/, (m, a) => a.toUpperCase()))))] : null,
      K.sure && !K.held && both(C) && !arr(K.closes).some((x) => x === K.sure) ? h("p", { class: "tx" }, K.sure) : null,
      howScored(K).length ? [h("h4", {}, "About the score"), h("ul", { class: "sc-p" }, ...howScored(K).map((t) => h("li", {}, t)))] : null,
      ...[["More good signs", K.for], ["More bad signs", K.against]].map(([t, xs]) => (arr(xs).length > 2 ? [h("h4", {}, t), h("ul", { class: "sc-p" }, ...arr(xs).slice(2).map((p) => h("li", {}, p.text, " ", srcOf(p))))] : null)),
      signs || null,
      K.legal ? [h("h4", {}, "Court cases, inquiries and disputed bills"), h("ul", { class: "sc-p" }, ...(arr(K.legal.rows).length ? K.legal.rows.map((m) => h("li", {}, h("b", {}, m.label + ". "), m.text, " ", srcOf(m.source))) : [h("li", {}, "None found.")])),
        h("p", { class: "cite" }, `Searched on ${longDay(K.legal.on)}: ${K.legal.where}.`), isNum(K.strength) && K.legal.rule ? h("details", { class: "drv" }, h("summary", {}, "How they count in the score"), h("p", { class: "cite" }, K.legal.rule)) : null] : null,
      K.arm && arr(K.arm.rows).length ? [h("h4", {}, "Its loan business, checked like a bank"), h("div", { class: "five" }, ...fiveRows(K.arm.rows))] : null,
      K.not_rare ? h("p", { class: "tx" }, h("b", {}, "Why it is not a rare chance. "), K.not_rare) : null,
      K.label ? h("p", { class: "tx" }, h("b", {}, "Price level, for information: "), K.label) : null,
      C.thesis && !L(C.thesis) && !NO_THESIS.test(C.thesis) ? [h("h4", {}, C.kind || K.kind && K.kind !== "company" ? "Our view today" : "Thesis today", C.as_of ? h("span", { class: "cite" }, " · ", longDay(C.as_of)) : null), h("p", { class: "tx" }, C.thesis)] : null,
      arr(C.points).length ? [h("h4", {}, "Key points from the research"), h("ul", { class: "sc-p" }, ...arr(C.points).slice(0, 3).map((p) => h("li", {}, p.text, " ", srcLine(p))))] : null,
      C.risk && !L(C.risk) ? [h("h4", {}, "What could go wrong"), h("p", { class: "tx" }, C.risk)] : null,
      fs.length && !L(fs[0].value) ? [h("h4", {}, "Every forecast used"), h("ul", { class: "sc-f" }, ...fs.map((f) => h("li", {},
        h("b", {}, f.who), h("span", {}, num(f.value, o.unit)), h("span", {}, whole(f.pct)), srcLine(f)))), o.text && !ownTarget(o) ? h("p", { class: "cite" }, L(o.text) ? o.text : o.text.replace(HOPE + " ", "")) : null] : null].flat(2).filter(Boolean);
  }
  /* the rare chance block, on top of the page: at most two names, or why there is none and the closest ones */
  function chanceBox(s) {
    let box = $("#chance");
    if (!box) { box = h("section", { class: "box eqchance", id: "chance", "aria-label": "New money today" }); $("main.pane").before(box); }   // an old cached index.html has none
    const c = s.chance, A = s.assets ? arr(s.assets.items) : [];
    beforeAct();
    box.hidden = c === undefined;                         // data from before this block existed
    if (box.hidden) return;
    const here = new Set([...MKS.flatMap((k) => arr(s.markets && s.markets[k] && s.markets[k].stocks)), ...A].map((x) => x.symbol));   // the others have no card
    const go = (sym, text) => { if (!here.has(sym)) return h("b", {}, text); const b = h("button", { type: "button", class: "gsel2" }, text); b.onclick = () => { const it = items.find((x) => x.st.symbol === sym); if (it) select(it, true); }; return b; };
    const ok = c ? arr(c.pass) : [], near = c ? arr(c.near) : [], back = c ? arr(c.held_back) : [];
    const idx = A.find((a) => a.kind === "index"), IK = caseOf(idx && cardOf(idx));
    const nm = (a) => shortName(a.name) || a.symbol, first = (a) => nm(a) + (a.kind === "index" ? " (a fund holding India's 50 largest companies)" : ""), and = (xs) => (xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs[0]);
    const funds = A.filter((a) => cardOf(a) && sigOf(cardOf(a)) === "Buy slowly" && !wordWaits(cardOf(a))).map(first), rare = ok.filter((p) => !back.includes(p.symbol)).map((p) => p.name);
    const stocks = !c ? "No stock could be judged yet." : rare.length ? `Rare chance: ${and(rare)}, a small part, in three parts.` : ok.length ? `${and(ok.map((p) => p.name))} passes every check, but there is fresh bad news to look at first.` : "No single stock is a rare chance.";
    const lead = funds.length ? `${and(funds)}, slowly. ${stocks}` : rare.length ? `${stocks} No fund here is a buy.` : `Nothing on this page is a buy. ${stocks}`;     // his real question first; every word from today's data
    const was = box.querySelector("details"), open = was ? was.open : ok.length > 0;       // closed, unless there is one to look at
    box.replaceChildren(h("details", open ? { open: "" } : {}, h("summary", {}, h("h2", {}, "New money today"), h("span", { class: "tx" }, lead)),
      h("div", { class: "cw" }, ...(ok.length ? ok.map((p) => h("p", { class: "tx" }, go(p.symbol, p.name), `. ${p.why}`, back.includes(p.symbol) ? h("b", {}, " Wait: there is fresh bad news to look at first.") : null))
        : [h("p", { class: "tx" }, c && c.crash ? "The whole market is down, and in a crash no single company qualifies. " : "", "A rare chance is an excellent company whose price fell hard for a reason that can pass. ", c ? "No stock is one today" : "No stock could be judged yet", idx && IK.signal === "Buy slowly" && !IK.wait ? [", so new money goes to an index fund first: ", go(idx.symbol, nm(idx)), "."] : "."),
          near.length ? h("div", { class: "near" }, ...near.map((p) => h("p", { class: "tx" }, h("span", { class: "dim" }, "Close, but no: "), go(p.symbol, p.name), ". ", p.why,
            p.change ? h("span", { class: "chg" }, "Would change it: ", p.change) : null))) : null,
          h("p", { class: "cite" }, "A big fall alone is no reason to buy. In a crash of the whole market the answer is always the index fund."),
          h("details", { class: "drv" }, h("summary", {}, "Why a big fall is not enough"), h("p", { class: "cite" }, "In our own past test of 33 such cases, 11 beat the whole market after 3 years.")),
          c && c.date ? h("p", { class: "cite" }, `Searched ${longDay(c.date)}. `, c.missed) : null]).filter(Boolean))));
  }

  /* ---------------- Holdings box ---------------- */
  function stockRow(x) {
    const s = x.st, m = x.m, ns = arr(s.news).filter((n) => n && n.title);
    const latest = ns.slice().sort((a, b) => String(b.at || "").localeCompare(String(a.at || "")))[0];
    const note = owner() ? noteOf(s.ref) : "";
    const tags = [];
    if (s.pending) tags.push(h("span", { class: "plan" }, "Just added"));
    if (owner() && waitingFor(s.ref)) tags.push(h("span", { class: "plan" }, "Waiting for the PC"));
    if (big(s)) tags.push(h("span", { class: "pri p1" }, "Big move"));
    if (behind(s.last_date, x.top)) tags.push(behind(s.last_date, x.top));
    if (s.muted) tags.push(h("span", { class: "pri" }, "News muted"));
    if (s.review && s.review.view) tags.push(h("span", { class: "plan" }, "Review ready"));
    else if (s.review_requested) tags.push(h("span", { class: "plan" }, "Review asked"));
    const r = h("div", { class: "row eqrow", tabindex: "-1", "data-ref": s.ref },
      h("div", {},
        h("div", { class: "t" }, h("span", { class: "nm" }, s.name || s.symbol), s.name && s.name !== s.symbol ? [" ", h("span", { class: "tk" }, s.symbol)] : null),
        rowCard(s) || (latest && !s.pending ? h("div", { class: "pv" }, latest.title)
          : h("div", { class: "pv" }, s.pending ? "Fetching price and news." : "No headlines.")),
        note ? h("div", { class: "pv nt" }, "Note: ", note) : null,
        tags.length ? h("div", { class: "m" }, ...tags) : null),
      h("div", { class: "eqr" },
        owner() ? h("span", { class: "hov" },
          h("button", { type: "button", class: "ib", "data-a": s.muted ? "unmutestock" : "mutestock", title: s.muted ? "News pings for this stock back on (M)" : "No news pings for this stock (M)" }, s.muted ? "Unmute" : "Mute news"),
          h("button", { type: "button", class: "ib", "data-a": "review", title: "Ask for a long-term view of this stock in a digest within about 15 minutes (R)" }, "Review")) : null,
        h("span", { class: "nums" }, own(cardOf(s) && both(cardOf(s)) ? caseOf(cardOf(s)) : {}),
          h("span", { class: "px", title: `Price, ${asOf(s) || "latest"}` }, money(priceOf(s), m.currency)),
          tip(move(moveOf(s), 1), T1D), tip(move(s.chg_7d_pct, 1), T7D), tip(move(s.chg_1m_pct, 1), T1M, "c1m"))));
    r.querySelectorAll(".ib").forEach((b) => b.onclick = (e) => { e.stopPropagation(); select(x); act(x, b.dataset.a); });
    return r;
  }
  function holdings(D) {
    const box = $("#list"), keep = box.scrollTop;
    box.replaceChildren();
    if (!$("#legend")) box.before(h("div", { class: "eqlegend", id: "legend" }));   // an old cached index.html has none
    const how = $("#legend details"), wasOpen = !!(how && how.open);       // a refresh never closes what he opened
    $("#legend").replaceChildren(h("span", { class: "ln" }, "The word follows the score out of 100: ", ...BANDS.flatMap(([n, w], i) => [i ? " · " : "", h("span", { class: "nw" }, h("b", {}, n), " " + w)]), ". Hold means keep it, don't buy more."),
      h("details", { class: "drv", open: wasOpen ? "" : null }, h("summary", {}, "How the word is chosen"), h("p", {}, "One company alone needs more than the number for a buy: it must be a rare chance, an excellent company whose price fell hard for a reason that can pass. Under 45 is Reduce only when the business has failed two key checks, has one of the two strongest warnings, or has an open inquiry into its accounts; otherwise the score stops at 45. Some are judged without a score.")));
    for (const { key, m, stocks } of D.mk) {
      if (!stocks.length) continue;
      const ao = groupAsOf(stocks);                       // the column heads say what each number is
      box.append(h("div", { class: "grp eqgrp", id: "g-" + key },
        h("span", { class: "gl" }, `${m.name || key} · ${m.open ? "open" : "closed"}`, ao ? h("span", { class: "ao" }, ` · prices ${ao}`) : null, indexMove(m)),
        h("span", { class: "cols" }, h("span", { class: "own" }),
          h("span", { title: `Price in ${m.currency || "the market's currency"}, ${ao || "latest"}` }, `Price ${cur(m.currency)}`.trim()),
          h("span", { title: T1D }, "1D"), h("span", { title: T7D }, "7D"), h("span", { title: T1M, class: "c1m" }, "1M"))));
      const top = newest(stocks.map((st) => st.last_date));
      stocks.forEach((st) => box.append(bind({ st, m, key, ref: st.ref, top })));
    }
    if (!box.children.length) box.append(h("div", { class: "empty" }, "No stocks yet."));
    $("#n-hold").textContent = D.all.length ? `${D.all.length} ${D.all.length === 1 ? "stock" : "stocks"}` : "";
    box.scrollTop = keep;
    box.onscroll = () => { spyBox = "list"; spy(box); };
  }
  function bind(x) {
    const r = stockRow(x);
    items.push(x);
    r.onclick = () => tap(x);
    if (sel && sel.ref === x.ref) r.classList.add("sel");
    return r;
  }

  /* ---------------- Assets box (2026-12-13): India's gold, silver, REITs and indices. 2026-12-22: the case for and
     against each one comes first and is always there; the price rules are a separate "Price check" ---------------- */
  const ST = { on: "on", off: "off", na: "na" };
  const STYPE = { primary: "first-hand", official: "official", news: "news", broker: "broker", company: "company" };
  const unitOf = (a) => (a.kind === "index" ? "points" : "INR");        // an index has a level, not a price
  const trustName = (n) => String(n || "").replace(/ REIT$/, "");      // its group already says "Property trusts"
  function assetRow(x) {
    const a = x.st, tags = [];
    if (a.pending) tags.push(h("span", { class: "plan" }, "Waiting for prices"));
    else if (behind(a.price_date, x.top)) tags.push(behind(a.price_date, x.top));
    else if (a.stale) tags.push(h("span", { class: "pri" }, "Old price"));
    const r = h("div", { class: "row eqrow", tabindex: "-1", "data-ref": a.ref },
      h("div", {}, h("div", { class: "t" }, h("span", { class: "nm" }, trustName(shortName(a.name)) || a.symbol), a.name && a.name !== a.symbol ? [" ", h("span", { class: "tk" }, a.symbol)] : null), rowCard(a),
        tags.length ? h("div", { class: "m" }, ...tags) : null),
      h("div", { class: "eqr" }, h("span", { class: "nums" }, own(caseOf(cardOf(a))),
        h("span", { class: "px", title: a.price_date ? `Close ${a.price_date}` : "" }, a.kind === "index" && isNum(a.price) ? [money(a.price, ""), h("span", { class: "pu" }, " points")] : money(a.price, "INR")),
        tip(move(a.chg_pct, 1), T1D), tip(move(a.chg_1m_pct, 1), T1M, "c1m"), tip(move(a.chg_1y_pct, 1), "1Y: vs the close 1 year ago"))));
    items.push(x);
    r.onclick = () => tap(x);
    if (sel && sel.ref === x.ref) r.classList.add("sel");
    return r;
  }
  function assetsBox(D) {
    const box = $("#alist"), keep = box.scrollTop;
    box.replaceChildren();
    const A = D.A;
    $("#alegend").replaceChildren(A ? "Only compare scores of the same kind: a fund, a property trust and a company are scored on different checks." : "");
    let last = null;
    const top = newest(D.assets.map((a) => a.price_date));
    D.assets.forEach((a, i) => {
      if (a.group !== last) {
        last = a.group;
        box.append(h("div", { class: "grp eqgrp", id: i === 0 ? "g-assets" : null },
          h("span", { class: "gl" }, a.group || "Assets"),
          i === 0 ? h("span", { class: "cols" }, h("span", { class: "own" }), h("span", { title: "Rupees for one unit; the Nifty 50 is an index, in points" }, "Price"), h("span", { title: T1D }, "1D"), h("span", { title: T1M, class: "c1m" }, "1M"), h("span", {}, "1Y")) : null));
      }
      box.append(assetRow({ st: a, m: { currency: "INR" }, key: "assets", ref: a.ref, asset: true, top }));
    });
    if (!D.assets.length) box.append(h("div", { class: "empty" }, "No assets yet."));
    $("#n-assets").textContent = D.assets.length ? `${D.assets.length} watched` : "";
    box.scrollTop = keep;
    box.onscroll = () => { spyBox = "alist"; spy(box); };
  }
  /* the year's closes (line) with the 200-day average (dashed); numbers only, so it blurs nothing */
  function assetChart(a) {
    const ys = arr(a.closes).filter(isNum), ma = arr(a.ma_series);
    if (ys.length < 5) return null;
    const NS = "http://www.w3.org/2000/svg", W = 600, H = 170, P = 6;
    const vals = ys.concat(ma.filter(isNum));
    const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
    const X = (i) => (P + (i / (ys.length - 1)) * (W - 2 * P)).toFixed(1), Y = (v) => (H - P - ((v - lo) / span) * (H - 2 * P)).toFixed(1);
    const el = (n, at) => { const e = document.createElementNS(NS, n); for (const k in at) e.setAttribute(k, at[k]); return e; };
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "achart", preserveAspectRatio: "none", role: "img",
      "aria-label": `${a.name}: closing price for a year with its ${(a.rules.find((r) => r.id === "trend") || {}).label || "200-day average"}` });
    svg.append(el("polyline", { points: ys.map((v, i) => `${X(i)},${Y(v)}`).join(" "), class: "pl", fill: "none", "vector-effect": "non-scaling-stroke" }));
    let seg = [];
    const flush = () => { if (seg.length > 1) svg.append(el("polyline", { points: seg.join(" "), class: "ml", fill: "none", "vector-effect": "non-scaling-stroke" })); seg = []; };
    ma.forEach((v, i) => (isNum(v) ? seg.push(`${X(i)},${Y(v)}`) : flush()));
    flush();
    return h("figure", { class: "afig" }, svg,
      h("figcaption", { class: "cite" }, h("span", {}, `${longDay(a.from)} to ${longDay(a.to)}`),
        h("span", {}, "solid: close · dashed: ", String((a.rules.find((r) => r.id === "trend") || {}).label || "").replace(/^Under the /, "")),
        h("span", {}, `${money(lo, unitOf(a))} to ${money(hi, unitOf(a))}`)));
  }
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const longDay = (d) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || "")); const n = m ? null : /^(\d{4})-(\d{2})$/.exec(String(d || "")); return m ? `${+m[3]} ${MON[m[2] - 1]} ${m[1]}` : n ? `${MON[n[2] - 1]} ${n[1]}` : d || ""; };   // sources can be a year old
  const srcDate = (q) => (q.date ? longDay(q.date) : "date not given");
  /* The research behind an asset, in the same shape as a company's (message D, 22 Dec 2026). Its own lean and confidence stay on
     record but are not shown: one card, one verdict */
  function caseSigns(a) {
    const C = a.case, S = Object.fromEntries(arr(C && C.sources).map((q) => [q.id, q]));
    const from = (p) => h("span", { class: "cite" }, ...arr(p.source_ids).map((id) => S[id]).filter(Boolean).flatMap((q, i) => [i ? " · " : null, ext(q.url, q.publisher), ", ", srcDate(q)]), p.from ? ` · checked ${longDay(p.from)}` : null);
    return !C ? null : [["Good signs", C.for], ["Bad signs", C.against]].map(([title, ps]) => (arr(ps).length ? [h("h4", {}, title), h("ul", { class: "sc-p cpts" }, ...arr(ps).map((p) =>
      h("li", {}, h("b", {}, String(p.title || "").replace(/\.$/, "") + ". "), p.text, " ", p.quote ? null : from(p),
        p.quote ? [p.quote_words ? h("span", { class: "tx qw" }, p.quote_words) : null, h("span", { class: "cq" }, "\u201c", p.quote, "\u201d ", from(p))] : null)))] : null)).flat();
  }
  function caseBlock(a) {
    const C = a.case, st = a.case_status || {};
    const note = st.text ? h("p", { class: "cnote" + (st.state === "failed" ? " warn" : "") }, st.text) : null;
    if (!C) return h("div", { class: "acase" }, note || h("p", { class: "dim" }, "No research has been written yet."));
    const S = Object.fromEntries(arr(C.sources).map((q) => [q.id, q]));
    const lines = (title, xs) => (arr(xs).length ? [h("h4", {}, title), h("ul", { class: "sc-p" }, ...arr(xs).map((q) => h("li", {}, q)))] : []);
    return h("div", { class: "acase" }, ...[note, ...lines("What would change this view", C.change_mind), ...lines("What we could not find or check", C.gaps),
      ...(arr(C.facts).length ? [h("h4", {}, "Key figures"), h("ul", { class: "cfacts" }, ...arr(C.facts).map((f) => {
        const q = S[f.source_id];
        return h("li", {}, h("span", { class: "fl" }, f.label), h("span", { class: "fv" }, f.value),
          h("span", { class: "cite" }, f.period, q ? [f.period ? " · " : null, ext(q.url, q.publisher)] : null, f.from ? [" · checked ", longDay(f.from)] : null));
      }))] : []),
      h("p", { class: "cite" }, "Research written ", longDay(C.as_of), C.by === "agent" ? " by this agent." : " by cloud research."),
      fold("asrc", "Sources", arr(C.sources).length, h("ul", { class: "pts" }, ...arr(C.sources).map((q) =>
        h("li", {}, ext(q.url, q.title), h("span", { class: "cite" }, " · ", q.publisher, `, ${STYPE[q.type] || "source"}, `, srcDate(q)))))),
      arr(a.case_history).length ? fold("ahist", "Earlier versions", arr(a.case_history).length, ...arr(a.case_history).map((v) =>
        h("div", { class: "rs" }, h("div", { class: "cite" }, longDay(v.as_of), " · replaced ", longDay(v.replaced)),
          h("p", { class: "tx" }, v.text), h("ul", { class: "pts" }, ...arr(v.changed).map((q) => h("li", {}, q)))))) : null].filter(Boolean));
  }
  function assetDetail(x) {
    const a = x.st, wrap = h("div", { class: "eqd" }, h("h2", { class: "d-h" }, trustName(a.name) || a.symbol),
      h("p", { class: "d-sub" }, [a.symbol, a.group, "NSE"].filter(Boolean).join(" · "), a.price_date ? ` · ${dayOf(a.price_date) === "today" && indiaOpen() ? "price" : "close"} ${dayOf(a.price_date)}${a.price_from ? ` on the ${a.price_from}` : ""}` : ""));
    if (caseOf(cardOf(a)).about) wrap.append(h("p", { class: "tx dim about" }, caseOf(cardOf(a)).about));
    const C = cardOf(a);
    const full = (...b) => fold("full", "Full research", null, ...(C ? moreBox(C, caseSigns(a)) : []), ...b);
    if (a.pending) { wrap.append(...[C ? shortCard(C, a.case_status) : null, full(caseBlock(a), h("p", { class: "dim" }, "Price check: waiting for the first price."))].filter(Boolean)); return wrap; }
    wrap.append(h("div", { class: "eqpx" }, h("span", { class: "big" }, money(a.price, unitOf(a))),
      h("span", { class: "chg", title: T1D }, h("i", {}, "1D"), move(a.chg_pct)),
      h("span", { class: "chg", title: T1M }, h("i", {}, "1M"), move(a.chg_1m_pct)),
      h("span", { class: "chg" }, h("i", {}, "1Y"), move(a.chg_1y_pct)),
      a.stale ? h("span", { class: "pri" }, "Old price") : null), ...(C ? [shortCard(C, a.case_status)] : []));
    const sg = a.signal || {}, ch = assetChart(a);
    const blk = h("section", { class: "eqview", "aria-label": "Price check" },
      h("div", { class: "vh" }, h("h3", {}, "Price check")),
      h("p", { class: "tx pcn" }, "This is about price only. It is not a reason to buy on its own."),
      h("div", { class: "vs" }, h("span", { class: "stance" }, sg.on ? "Price signal on" : "Price signal off"),
        h("span", { class: "cite" }, sg.on ? `${sg.since ? "since " + when(sg.since) : ""}${sg.held ? ", fading" : ""}` : `It turns on when ${sg.need} of the rules below are on.`)),
      h("ul", { class: "arules" }, ...arr(a.rules).map((r) => h("li", { class: "ar " + (ST[r.state] || "na") },
        h("span", { class: "dot", title: r.state === "on" ? "On" : r.state === "off" ? "Off" : "Not available" }),
        h("span", { class: "rl" }, h("b", {}, r.label), h("span", { class: "tx" }, r.reason))))));
    if (ch) blk.append(ch);
    if (a.kind === "reit" && D_A && D_A.bond_note) blk.append(h("p", { class: "cite" }, D_A.bond_note));
    if (ranged({ low: a.low52, high: a.high52 })) blk.append(h("div", { class: "r52row" }, h("i", {}, "52 weeks, closing prices"), h("span", { class: "rng" }, ...range52({ range52: { low: a.low52, high: a.high52 }, now: { price: a.price } }, unitOf(a)))));
    wrap.append(full(caseBlock(a), blk));
    return wrap;
  }
  let D_A = null;

  /* ---------------- News and briefs box ---------------- */
  function newsBox(D) {
    const box = $("#nlist"), keep = box.scrollTop;
    box.replaceChildren();
    if (D.briefs.length) {
      box.append(h("div", { class: "grp", id: "g-briefs" }, h("span", {}, "Briefs · after each close"), h("span", {}, String(D.briefs.length))));
      for (const { m, b } of D.briefs) {
        box.append(h("div", { class: "eqbrief" },
          h("div", { class: "bh" }, h("span", {}, `${m.name} brief`), b.at ? h("span", {}, when(b.at)) : null),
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
    const none = !box.children.length, next = D.mk.map((x) => ({ at: x.m.next_brief_at, name: x.m.name })).filter((x) => x.at && !L(x.at)).sort((a, b) => a.at.localeCompare(b.at))[0];
    if (owner() && next) box.prepend(h("div", { class: "empty" }, `Next brief ${when(next.at)} (${next.name}).`));
    else if (none) box.append(h("div", { class: "empty" }, "No headlines in the last days."));
    box.closest(".box").hidden = none && !owner();        // a visitor sees no empty box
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
  /* On a phone the open card is one step in the browser's history, so Back closes it instead of leaving the page */
  const stepped = () => !!(history.state && history.state.eqCard);
  const step = () => { if (narrow() && !stepped()) history.pushState({ ...(history.state || {}), eqCard: 1 }, ""); };
  function shut() {
    const row = document.querySelector(".eqrow.sel");
    sel = null;
    document.querySelectorAll(".inline-detail").forEach((e) => e.remove());
    document.querySelectorAll(".eqrow.sel").forEach((r) => r.classList.remove("sel"));
    if (row) row.scrollIntoView({ block: "nearest" });
  }
  addEventListener("popstate", () => { if (narrow() && !stepped() && document.querySelector(".inline-detail")) shut(); });
  function tap(x) {                                       // on a phone a second tap on the open row closes its card
    spyBox = x.asset ? "alist" : "list"; spy(document.getElementById(spyBox));      // the tab follows the row he picked
    if (!narrow() || !sel || sel.ref !== x.ref || !document.querySelector(".inline-detail")) { step(); return select(x); }
    shut();
    if (stepped()) history.back();
  }
  function below() {                                      // "More below" while the right side has more than it shows
    const box = $("#detail");
    let m = box.querySelector(":scope > .dmore");
    if (!m) { m = h("div", { class: "dmore", "aria-hidden": "true" }, h("span", {}, "More below \u25BE")); box.append(m); }
    const end = Math.min(innerHeight - 14, $(".lcol") ? Math.max($(".lcol").getBoundingClientRect().bottom, 0) || innerHeight : innerHeight);
    box.style.maxHeight = narrow() ? "" : Math.max(360, Math.min(innerHeight - 26, end - Math.max(12, box.getBoundingClientRect().top))) + "px";       // its head and its foot both stay on the screen
    m.classList.toggle("off", box.scrollHeight - box.clientHeight - box.scrollTop < 60);
  }
  addEventListener("scroll", () => { if (!narrow() && sel) below(); }, { passive: true });
  let linked = false;
  function select(x, reveal) {
    if (adding) closeAdd();
    const same = !!(sel && sel.ref === x.ref);              // a re-render of the same stock keeps where he had scrolled
    sel = x;
    if (!same) folds.full = linked;                        // a card always opens with its Full research closed, except from a link to its digest
    linked = false;
    document.querySelectorAll(".eqrow").forEach((r) => r.classList.toggle("sel", r.dataset.ref === x.ref));
    const d = detail(x);
    if (narrow()) {
      document.querySelectorAll(".inline-detail").forEach((e) => e.remove());
      const row = document.querySelector(`.eqrow[data-ref="${CSS.escape(x.ref)}"]`);
      d.classList.add("inline-detail"); d.onclick = (e) => e.stopPropagation();
      if (row) { row.append(d); if (reveal) step(); if (reveal) row.scrollIntoView({ behavior: "smooth", block: "start" }); }
    } else {
      const keep = same ? $("#detail").scrollTop : 0;
      $("#detail").replaceChildren(d);
      $("#detail").scrollTop = keep;
      $("#detail").onscroll = below; below();
      new ResizeObserver(below).observe(d);
      if (reveal) { const row = document.querySelector(`.eqrow[data-ref="${CSS.escape(x.ref)}"]`); row && row.scrollIntoView({ block: "nearest" }); }
    }
  }
  function cite(p, lead = " · ") {                          // "Reuters, 3 Dec": no comma when only the date is known
    if (!p || !(p.source || p.date)) return null;
    const link = p.url && /^https?:\/\//.test(p.url), who = p.source || (link ? "source" : "");
    return h("span", { class: "cite" }, lead, link ? h("a", { href: p.url, target: "_blank", rel: "noopener" }, who) : who,
      who && p.date ? ", " : "", p.date ? (L(p.date) ? p.date : fmtDay(String(p.date).slice(0, 10))) : "");
  }
  const ptItem = (p) => h("li", {}, typeof p === "string" || L(p) ? p : (p && p.text) || "", p && typeof p === "object" ? cite(p) : null);
  const pts = (a) => (arr(a).length ? h("ul", { class: "pts" }, ...arr(a).map(ptItem)) : null);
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
  const folds = { full: false, digest: false, research: false, news: false, own: false }, showAll = {};
  function fold(key, title, count, ...body) {
    const d = h("details", { class: "eqfold", "data-fold": key, open: folds[key] ? "" : null },
      h("summary", {}, h("span", { class: "st" }, title), count ? h("span", { class: "sc" }, String(count)) : null),
      h("div", { class: "fb" }, ...body));
    d.addEventListener("toggle", () => { folds[key] = d.open; });
    if (key === "full") d.firstChild.addEventListener("click", () => { if (!d.open) setTimeout(() => d.scrollIntoView({ block: "start", behavior: "smooth" }), 60); });      // what he opened starts at the top of what he sees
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
    if (none) { stance = "No view yet"; why = "No thesis recorded yet."; }
    else if (T.intact === false) { stance = "Review"; why = "The latest evidence no longer supports the thesis."; }
    else if (!n) { stance = "Hold"; why = "The thesis still holds."; }
    else { stance = "Review"; why = `The thesis still holds, but ${n} point${n > 1 ? "s have" : " has"} turned shaky.`; }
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
    if (!D) return [h("p", { class: "dim" }, s.digest_time ? `No digest yet. Next around ${s.digest_time}.` : "No digest yet.")];
    const st = DSTAT[D.status];
    return [
      h("div", { class: "dgh" }, st ? h("span", { class: "dgs" + (/weak|risk|broken/.test(D.status) ? " warn" : "") }, st) : null,
        D.at ? h("span", { class: "cite" }, when(D.at), s.digest_time ? ` · its time: ${s.digest_time}` : "") : null),      // a visitor's copy has neither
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
    if (!r || !arr(r.reports).length || L(r.consensus)) return [];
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
  const OWN_TARGET = "My own target";                      // core.py position_view's word for it
  /* He owns shares of it: a quantity above 0, or, when he gave none, a buy price (card.py _held is the same rule). */
  const held = (s) => { const p = s.position; return !!p && (p.qty != null ? L(p.qty) || p.qty > 0 : p.avg_cost != null); };
  const editLabel = (s) => (held(s) ? "Edit my position and thesis" : s.position ? "Edit my target and thesis" : "Add my position and thesis");
  /* A visitor's copy has no blurred part: whatever is locked is left out, and so is a heading with nothing under it */
  function dropLocked(root) {
    if (owner()) return root;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), hit = [];
    for (let n = w.nextNode(); n; n = w.nextNode()) if (SUI.hasLock(n.data) || n.parentElement.closest(".sui-locked")) hit.push(n);
    const heads = [...root.querySelectorAll("h3, h4")].filter((t) => t.nextElementSibling);
    hit.forEach((n) => { const el = n.parentElement && n.parentElement.closest("li, p, .rs, .kv, .dgh, div"); if (el && el !== root) el.remove(); });
    root.querySelectorAll("ul").forEach((u) => { if (!u.children.length) u.remove(); });
    if (hit.length) heads.forEach((t) => { if (!t.nextElementSibling || /^H[34]$/.test(t.nextElementSibling.tagName)) (t.closest(".sc-s, .vsec") || t).remove(); });
    return root;
  }
  function detail(x) {
    const d = dropLocked(x.asset ? assetDetail(x) : stockDetail(x)), f = d.querySelector('[data-fold="full"]');
    if (f && !f.querySelector(".eqfold") && f.querySelector(".fb").textContent.trim().length < 300) f.remove();        // a fold with next to nothing in it
    return d;
  }
  function stockDetail(x) {
    const s = fx(x.st), m = x.m, c = m.currency, T = s.thesis || null, own = owner();
    const brief = m.brief || {}, micro = arr(brief.micro).find((y) => y && y.symbol === s.symbol);
    const ao = asOf(s);
    const sub = [s.symbol, L(s.sector) ? s.sector : String(s.sector || "").replace("FMCG", "Everyday goods"), m.name].filter((v) => v && !L(v)).join(" · ");
    const wrap = h("div", { class: "eqd" },
      h("h2", { class: "d-h" }, s.name || s.symbol),
      h("p", { class: "d-sub" }, sub, ao ? ` · price ${ao}` : ""),
      h("div", { class: "eqpx" }, h("span", { class: "big" }, money(priceOf(s), c)),
        h("span", { class: "chg", title: T1D }, h("i", {}, "1D"), move(moveOf(s))),
        h("span", { class: "chg", title: T7D }, h("i", {}, "7D"), move(s.chg_7d_pct)),
        h("span", { class: "chg", title: T1M }, h("i", {}, "1M"), move(s.chg_1m_pct)),
        big(s) ? h("span", { class: "pri p1" }, "Big move") : null));
    const C = cardOf(s), rest = [];                       // `rest` goes behind the one "Full research" fold
    const P = owner() && s.position;
    if (P && P.avg_cost) wrap.append(h("p", { class: "cite" }, "You own this. Your cost is ", money(P.avg_cost, c, 0), " and your return so far is ", move(P.return_pct, 1), "."));
    if (C) wrap.append(shortCard(C, null, true, s.name || s.symbol));
    if (C) rest.push(...moreBox(C));
    rest.push(spark(s.history_1m || s.history),
      ...(ranged(s.range52) ? [h("div", { class: "r52row" }, h("i", {}, (s.range52 || {}).closing ? "52 weeks, closing prices" : "52 weeks, day's low to day's high"), h("span", { class: "rng" }, ...range52(s, c)))] : []));

    /* a-d: my position now (always open) */
    const v = viewOf(s), has = held(s), nowT = has ? "My position now" : "Where this stock stands";
    const blk = h("section", { class: "eqview", "aria-label": nowT },
      h("div", { class: "vh" }, h("h3", {}, nowT), h("span", { class: "nb" }, "Decision support, not advice")),
      h("div", { class: "vs" }, C ? null : h("span", { class: "stance " + stanceKind(v.stance) }, v.stance),   // the card's signal is the one word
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
    if (v.why && !(C && NO_THESIS.test(v.why))) blk.append(h("div", { class: "vsec" }, h("h4", {}, "Why"), h("p", { class: "tx" }, v.why)));
    if (s.review && s.review.view) {
      blk.append(h("div", { class: "vsec review" }, h("h4", {}, has ? "Latest review of my position" : "Latest review"),
        h("p", { class: "rv" }, s.review.view),
        h("p", { class: "cite" }, (s.review.from === "digest" ? "From the stock digest" : `From the ${m.name} brief`) + (s.review.at ? `, ${when(s.review.at)}` : ""))));
    } else if (s.review_requested && own) {
      blk.append(h("p", { class: "why" }, h("b", {}, "Review asked"), "A digest comes within 15 minutes."));
    }
    const sh = v.shaky.slice().sort(byDate);
    if (sh.length) blk.append(h("div", { class: "vsec" }, h("h4", {}, "What's become shaky", h("span", { class: "n" }, String(sh.length))),
      h("ul", { class: "pts" }, ...capped("shaky", sh.map(ptItem)))));
    const er = v.er;
    if (er) blk.append(h("div", { class: "vsec" }, h("h4", {}, er.basis === OWN_TARGET ? "To my own target" : C ? "To the analysts' target" : "Expected return"),
      h("div", { class: "er" },
        h("span", { class: "erp" }, move(er.pct, 1)),
        h("span", { class: "tx" }, "to ", money(er.target, er.currency || c), er.basis && er.basis !== OWN_TARGET ? [" · ", er.basis] : null),
        (() => { const lead = [er.analysts != null && !L(er.analysts) ? `${er.analysts} analysts` : null, er.rating && !L(er.rating) ? er.rating : null].filter(Boolean).join(" · ");
          return h("p", { class: "cite" }, lead, cite(er, lead ? " · " : "")); })())));
    if (own && (!C || blk.children.length > 2)) rest.push(blk);                              // a visitor sees no such block for any stock: the heading alone would say which he owns

    const mine = [];                                      // his buttons and note come after the card and the fold
    if (own) {
      const acts = h("div", { class: "acts" },
        h("button", { type: "button", class: "btn primary", "data-a": "review", title: `Asks for a long-term view of this ${has ? "position" : "stock"} in a digest within about 15 minutes` },
          s.review_requested && !(s.review && s.review.view) ? "Review asked" : has ? "Review my position" : "Review this stock", h("kbd", {}, "R")),
        h("button", { type: "button", class: "btn", "data-a": s.muted ? "unmutestock" : "mutestock" },
          s.muted ? "Unmute news for this stock" : "Mute news for this stock", h("kbd", {}, "M")));
      acts.querySelectorAll(".btn").forEach((b) => b.onclick = () => act(x, b.dataset.a));
      const ed = h("button", { type: "button", class: "btn", title: has ? "Change your price, quantity, target or thesis for this stock" : "Add a price, quantity, target or thesis for this stock" }, editLabel(s));
      ed.onclick = () => openAdd({ ref: s.ref, stock: s.symbol, market: x.key, name: s.name });
      acts.append(ed);
      for (const [k, label, tt] of [has ? ["buy", "Buy more", "Record shares you bought: the quantity goes up and your average price is worked out"]
        : ["buy", "Record a buy", "Record the shares you bought: this stock then counts as yours"],
        has ? ["sell", "Sell some", "Record shares you sold: the quantity goes down, your average price stays"] : null,
        ["remove", "Remove", "Take this stock off your list (its thesis is kept under Removed)"]].filter(Boolean))
        acts.append(h("button", { type: "button", class: "btn" + (k === "remove" ? " warnbtn" : ""), "data-ctl": k, title: tt,
          "aria-expanded": String(!!ctl && ctl.ref === s.ref && ctl.kind === k) }, label));
      acts.querySelectorAll("[data-ctl]").forEach((b) => b.onclick = () => openCtl(x, b.dataset.ctl));
      mine.push(acts, ctlPanel(x));
      const nt = h("div", { class: "note" }, h("label", { for: "note-in" }, "Note"),
        h("textarea", { id: "note-in", rows: "1", placeholder: "Add a note" }),
        h("div", { class: "hint" }, "The agent reads this."));
      const ta = $("textarea", nt); ta.value = noteOf(s.ref);
      ta.onkeydown = (e) => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); saveNote(x, ta.value); ta.blur(); }
        if (e.key === "Escape") { ta.value = noteOf(s.ref); ta.blur(); }
      };
      ta.onblur = () => { if (stale) setTimeout(render, 0); };
      mine.push(nt);
    }

    /* a design rule: the stock's analyst digest, then research (the reader's newest read, targets chart, broker actions) */
    if (own && (s.digest || s.digest_time)) rest.push(fold("digest", "Analyst digest", null, ...digestBox(s)));       // written against his thesis
    /* e: latest research and news, newest first, 3 shown */
    const R = arr(s.research).filter((r) => r && typeof r === "object").sort(byDate), p0 = priceOf(s);
    if (!own) { if (readBox(s).length) rest.push(fold("research", "Latest research", null, ...readBox(s))); }      // broker actions are read only for a stock with a thesis
    else if (R.length || readBox(s).length) rest.push(fold("research", "Latest research", R.length, ...readBox(s), targetsChart(R, p0, c),
      ...(R.length ? capped("research", R.map((r) => h("div", { class: "rs" },
        h("div", { class: "rt" }, h("b", {}, r.broker || "Broker"),
          r.rating && r.rating !== "not stated" ? h("span", { class: "rating" }, r.rating) : null,
          r.target != null ? h("span", {}, "target ", money(r.target, r.currency || c, 0),
            isNum(upTo(r.target, p0)) ? h("span", { class: "cite" }, ` (${signed(upTo(r.target, p0), 1)} from today)`) : null) : null,
          r.date ? h("span", { class: "cite" }, dayOf(r.date)) : null),
        r.view ? h("div", { class: "v" }, r.view) : null,
        r.source ? h("div", { class: "cite" }, r.url && /^https?:\/\//.test(r.url) ? h("a", { href: r.url, target: "_blank", rel: "noopener" }, r.source + " ›") : r.source) : null)))
        : [])));
    const N = arr(s.news).filter((y) => y && y.title).sort(byDate);
    if (N.length || micro && micro.text) rest.push(fold("news", "News", N.length,
      micro && micro.text ? h("p", { class: "why lb" }, h("b", {}, "Last brief"), micro.text) : null,
      ...(N.length ? capped("news", N.map((y) => {
        const url = typeof y.url === "string" && /^https?:\/\//.test(y.url) ? y.url : null;
        return h("div", { class: "ni" },
          h(url ? "a" : "span", { class: "link", href: url, target: url ? "_blank" : null, rel: url ? "noopener" : null }, y.title),
          h("div", { class: "cite" }, [y.source, when(y.at)].filter(Boolean).join(" · ")),
          y.material && y.why ? h("div", { class: "v" }, y.why) : null);
      })) : [])));

    /* f: why I own it (closed by default) */
    if (T && own) {
      const auth = T.status === "owner" ? T.authorship : (T.adopted && T.adopted.line) || T.authorship;
      const noThesis = T.status === "none" && !arr(T.why_own).length;
      const lbl = T.label && !L(T.label) ? T.label : "My thesis";
      rest.push(fold("own", "Why I own it", null,
        h("p", { class: "cite own-by" }, lbl, auth ? [" · ", auth] : null),
        noThesis ? h("p", { class: "dim" }, own ? "No thesis yet." : "No thesis yet.") : pts(T.why_own),
        T.liked_since ? [h("h4", {}, "When I liked it"), h("p", { class: "tx" }, T.liked_since)] : null,
        arr(T.holds).length ? [h("h4", {}, "What still holds"), pts(T.holds)] : null,
        T.sell_if ? [h("h4", {}, "What would make me sell"), h("p", { class: "tx" }, T.sell_if)] : null,
        T.my_note ? [h("h4", {}, "My note"), h("p", { class: "tx" }, T.my_note)] : null,
        T.last_change && T.last_change.note ? h("p", { class: "cite" }, `Updated ${when(T.last_change.at)}: `, T.last_change.note) : null));
    }
    wrap.append(fold("full", "Full research", null, ...rest.filter(Boolean)), ...mine.filter(Boolean));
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
      h("p", { class: "d-sub", id: "addsub" }, "Only the stock is needed."),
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
    );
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
    $("#addsub", F).textContent = edit ? `${adding.name || adding.stock}: fill only what you want to change.`
      : "Only the stock is needed.";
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

  /* ---------------- stock controls (owner only, OWNER_ACTIONS.md section 12, 2026-12-13) ----------------
     Buy more / Sell some (action position) and Remove (removestock) on a stock's panel; "Add back" (restorestock) in the
     folded Removed list. These edit his tracking records only: no money moves anywhere. On the site the PC applies the
     change a few seconds later: the page says "Waiting for the PC" and reads the answer from the next state (`results`,
     matched by a one-off `req`). Three reads at most, plus the live push. The remove form is the one confirm. */
  let ctl = null;                                         // the open form: {ref, kind: buy|sell|remove, step, vals}
  const waits = new Map();                                // req -> {ref, action, at, late}
  let stkMsg = null, stkT = [];                           // the last answer: {ref, text, kind: ok|err|wait}
  const waitingFor = (ref) => [...waits.values()].some((w) => w.ref === ref);
  const istToday = () => new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10);
  const heldOf = (s) => (s.position && isNum(s.position.qty) ? s.position.qty : null);
  const fmtQty = (n) => Number(n).toLocaleString("en-IN", { maximumFractionDigits: 4 });
  function openCtl(x, kind) {
    const same = ctl && ctl.ref === x.st.ref && ctl.kind === kind;
    ctl = same ? null : { ref: x.st.ref, kind, step: "form", vals: { date: istToday() } };
    if (stkMsg && stkMsg.ref === x.st.ref && stkMsg.kind !== "wait") stkMsg = null;
    render();
    const f = document.querySelector(".eqctl input"); if (f && ctl) f.focus({ preventScroll: true });
  }
  function ctlPanel(x) {
    const s = x.st, box = h("div", { class: "eqctl", "data-ref": s.ref });
    const w = [...waits.values()].find((y) => y.ref === s.ref);
    if (w) { box.append(h("p", { class: "addmsg wait", role: "status" }, w.late ? "Still waiting for the PC. It is queued and applies once the PC picks it up." : "Waiting for the PC. It applies in a few seconds.")); return box; }
    if (stkMsg && stkMsg.ref === s.ref) box.append(h("p", { class: "addmsg " + stkMsg.kind, role: "status" }, stkMsg.text));
    if (!ctl || ctl.ref !== s.ref) return box;
    box.append(ctlForm(x));
    return box;
  }
  function ctlForm(x) {
    const s = x.st, c = x.m.currency, k = ctl.kind, held = heldOf(s), v = ctl.vals;
    const inp = (name, label, ph, type = "number") => field(label, h("input", { name, type, value: v[name] || "", placeholder: ph || "",
      ...(type === "number" ? { inputmode: "decimal", min: "0", step: "any" } : { max: istToday() }),
      oninput: (e) => { v[name] = e.target.value; } }));
    const err = h("p", { class: "addmsg err", role: "alert", id: "ctlerr" });
    const f = h("form", { class: "eqform ctlform", novalidate: "", autocomplete: "off" });
    const cancel = h("button", { type: "button", class: "btn", "data-x": "1" }, "Cancel");
    cancel.onclick = () => { ctl = null; render(); };
    if (k === "remove") {
      f.append(h("h3", { class: "ctlh" }, `Remove ${s.symbol} from your list?`),
        h("p", { class: "d-sub" }, "No more pings or digests, and it leaves this page. Its thesis is kept under Removed, so you can add it back. Nothing is sold or ordered."),
        h("div", { class: "fgrid" }, inp("sell_price", "Sold at (optional)", "price per share"), inp("sell_date", "Sold on (optional)", "", "date")),
        err, h("div", { class: "acts" }, h("button", { type: "submit", class: "btn primary warnbtn", "data-go": "1" }, "Remove"), cancel));
      f.onsubmit = (e) => { e.preventDefault(); submitCtl(x, null); };
      return f;
    }
    if (k === "sell" && held == null) {
      f.append(h("h3", { class: "ctlh" }, "Sell some"), h("p", { class: "addmsg err" }, `No quantity is recorded for ${s.symbol}, so I can't sell some of it. Use "${editLabel(s)}" to enter how many you hold first.`), h("div", { class: "acts" }, cancel));
      return f;
    }
    if (ctl.step === "decide") {
      const keep = h("button", { type: "button", class: "btn primary", "data-keep": "1" }, "Keep it as a watch"),
        drop = h("button", { type: "button", class: "btn warnbtn", "data-drop": "1" }, "Remove it too"),
        back = h("button", { type: "button", class: "btn", "data-back": "1" }, "Back");
      keep.onclick = () => submitCtl(x, false); drop.onclick = () => submitCtl(x, true);
      back.onclick = () => { ctl.step = "form"; render(); };
      f.append(h("h3", { class: "ctlh" }, `That is all of your ${s.symbol}`),
        h("p", { class: "d-sub" }, "Keep it on your list as a watch with no quantity, or remove it from your list too (its thesis is kept under Removed)?"),
        h("div", { class: "acts" }, keep, drop, back));
      return f;
    }
    f.append(h("h3", { class: "ctlh" }, k === "buy" ? `Buy more ${s.symbol}` : `Sell some ${s.symbol}`),
      h("p", { class: "d-sub" }, k === "buy"
        ? "Record shares you bought. The quantity goes up and your average buy price is worked out from both."
        : `Record shares you sold. The quantity goes down; your average buy price stays.${held != null ? ` You hold ${fmtQty(held)}.` : ""}`),
      h("div", { class: "fgrid" }, inp("qty", "Quantity", "shares"), inp("price", `${k === "buy" ? "Bought" : "Sold"} at (${cur(c) || "price"})`, "price per share"),
        inp("date", k === "buy" ? "Bought on" : "Sold on", "", "date")),
      err, h("div", { class: "acts" }, h("button", { type: "submit", class: "btn primary", "data-go": "1" }, k === "buy" ? "Add to my position" : "Record the sale"), cancel));
    f.onsubmit = (e) => { e.preventDefault(); submitCtl(x, null); };
    return f;
  }
  function ctlArgs(x) {
    const k = ctl.kind, v = ctl.vals, bad = [], a = {};
    const num = (n, label, need) => {
      const t = String(v[n] || "").trim();
      if (!t) { if (need) bad.push(`${label} is needed`); return; }
      const y = Number(t.replace(/,/g, ""));
      if (!Number.isFinite(y) || y <= 0 || y >= 1e9) bad.push(`${label} must be a positive number`); else a[n] = y;
    };
    const day = (n, label, need) => {
      const d = String(v[n] || "").trim();
      if (!d) { if (need) bad.push(`${label} is needed`); return; }
      if (/^\d{4}-\d{2}-\d{2}$/.test(d) && !isNaN(Date.parse(d + "T12:00:00Z")) && d >= "1950-01-01" && d <= new Date(Date.now() + 5.5 * 3600e3 + 864e5).toISOString().slice(0, 10)) a[n] = d;
      else bad.push(`${label} must be a real date, not in the future`);
    };
    if (k === "remove") { num("sell_price", "Sold at", false); day("sell_date", "Sold on", false); }
    else { a.op = k; num("qty", "Quantity", true); num("price", k === "buy" ? "Bought at" : "Sold at", true); day("date", k === "buy" ? "Bought on" : "Sold on", true); }
    return bad.length ? bad.join(". ") + "." : a;
  }
  function submitCtl(x, remove) {
    if (!ctl) return;
    const a = ctlArgs(x), e = document.querySelector("#ctlerr");
    if (typeof a === "string") { if (e) e.textContent = a; return; }
    const held = heldOf(x.st);
    if (ctl.kind === "sell") {
      if (held != null && a.qty > held + 1e-9) { if (e) e.textContent = `You hold ${fmtQty(held)}; you can't sell ${fmtQty(a.qty)}.`; return; }
      if (held != null && Math.abs(a.qty - held) < 1e-9) {
        if (remove == null) { ctl.step = "decide"; render(); return; }          // asks once: keep as a watch or remove it too
        if (remove) a.remove = true;
      }
    }
    sendStk(x.st.ref, ctl.kind === "remove" ? "removestock" : "position", a, x.st.name || x.st.symbol);
  }
  async function sendStk(ref, action, args, name) {
    const req = rnd();
    const body = { agent: AGENT, ref, action, args: Object.assign({}, args, { req, title: String(name).slice(0, 160) }) };
    stkMsg = { ref, text: "Sending…", kind: "wait" };
    document.querySelectorAll(".eqctl button, .eqremoved button").forEach((b) => { b.disabled = true; });
    let r = null, j = {};
    try {
      r = await fetch("/api/owner/act", { method: "POST", headers: { "content-type": "application/json" }, credentials: "same-origin",
        cache: "no-store", body: JSON.stringify(body) });
      j = await r.json().catch(() => ({}));
    } catch (_) { /* offline */ }
    if (!r) { stkMsg = { ref, text: "Couldn't reach the agent. Check the connection and try again.", kind: "err" }; return render(); }
    if (CLOUD && r.ok && j.queued) {                      // the site: the PC applies it, the answer comes with the next state
      waits.set(req, { ref, action, at: Date.now(), late: false });
      stkMsg = null; ctl = null;
      stkT.forEach(clearTimeout);
      stkT = [8000, 20000, 45000].map((ms) => setTimeout(load, ms));
      stkT.push(setTimeout(() => { const w = waits.get(req); if (w) { w.late = true; render(); } }, 180000));
      return render();
    }
    if (r.status === 401) stkMsg = { ref, text: "Sign in again, then try again.", kind: "err" };
    else if (r.status === 429) stkMsg = { ref, text: "Too many changes this hour; wait a bit.", kind: "err" };
    else return finishStk(ref, r.ok && j.ok !== false, j.detail || j.error);
    render();
  }
  function finishStk(ref, ok, detail) {
    stkMsg = { ref, text: detail || (ok ? "Done." : "Couldn't do that. Try again."), kind: ok ? "ok" : "err" };
    if (ok) { ctl = null; toast(stkMsg.text, false); setTimeout(load, CLOUD ? 0 : 400); }
    render();
  }
  function checkStk() {                                   // the site: answers of queued changes arrive in `results`
    if (!waits.size || !S) return;
    for (const [req, w] of [...waits]) {
      const got = arr(S.results).find((y) => y && y.req === req);
      if (!got) continue;
      waits.delete(req);
      finishStk(w.ref, !!got.ok, got.detail);
    }
    if (!waits.size) { stkT.forEach(clearTimeout); stkT = []; }
  }
  function removedBox() {                                 // the folded "Removed" list: owner only, never for a visitor
    const box = $("#removedbox"), list = owner() ? arr(S.removed).filter((r) => r && r.symbol) : [];
    box.hidden = !list.length && !waits.size;
    if (box.hidden) return box.replaceChildren();
    const open = box.open;
    box.replaceChildren(h("summary", { class: "boxh" }, `Removed `, h("span", {}, list.length ? String(list.length) : "")),
      h("p", { class: "eqlegend" }, "Off your list: no pings, no digest. Add back keeps the thesis you had."),
      h("div", { class: "list" }, ...list.map((r) => {
        const w = [...waits.values()].find((y) => y.ref === r.ref);
        const add = h("button", { type: "button", class: "btn", "data-restore": r.symbol, disabled: w ? "" : null }, "Add back");
        add.onclick = () => sendStk(r.ref, "restorestock", {}, r.name || r.symbol).then(() => {});
        return h("div", { class: "row eqrow remrow" },
          h("div", {}, h("div", { class: "t" }, h("span", { class: "tk" }, r.symbol), " ", h("span", { class: "nm" }, r.name || "")),
            h("div", { class: "pv" }, [r.market === "us" ? "US" : r.market === "india" ? "India" : "", r.removed ? `removed ${fmtDay(r.removed)}` : ""].filter(Boolean).join(" · ")),
            w ? h("p", { class: "addmsg wait" }, w.late ? "Still waiting for the PC. It is queued." : "Waiting for the PC")
              : stkMsg && stkMsg.ref === r.ref ? h("p", { class: "addmsg " + stkMsg.kind }, stkMsg.text) : null),
          h("div", { class: "eqr" }, add));
      })));
    box.open = open;
  }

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
    $("#dialbtn").textContent = open ? "Hide the dial" : SUI.dialLabel();
    if (open && !dial) dial = P.dayPanel(day, { agent: AGENT });
  };

  /* ---------------- load + render ---------------- */
  let stale = false;                                      // a state arrived while he was typing a note: draw it after
  function render() {
    if (!S) return;
    if (document.activeElement && (document.activeElement.id === "note-in" || (document.activeElement.closest && document.activeElement.closest(".eqctl")))
      && document.activeElement.matches("textarea, input")) { stale = true; return; }
    stale = false;
    document.documentElement.classList.toggle("eq-owner", owner());
    const D = D0 = model(S);
    items = [];
    D_A = D.A;
    header(D); chanceBox(S); holdings(D); removedBox(); assetsBox(D); newsBox(D);
    const box = document.getElementById(spyBox); if (box) spy(box);
    $("#addbtn").hidden = !owner();
    if (adding && !owner()) closeAdd();
    if (adding) { placeForm(); return; }               // the open form stays (and keeps what he typed) across new states
    const still = sel && items.find((x) => x.ref === sel.ref);
    const first = items[0];                               // the first of the list, for everyone: the tab and the marked row agree
    if (still) select(still);
    else if (first && !narrow()) { select(first); spyBox = first.asset ? "alist" : "list"; spy(document.getElementById(spyBox)); }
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
      S = st; render(); checkWait(); checkStk(); fromHash();
    } catch (_) {
      if (!S) {
        const no = h("span", { class: "warn" }, "Can't load the prices right now."), why = " Trying again soon.";
        $("#sum").replaceChildren(no, why);
        for (const [box, what] of [["#list", "the stocks"], ["#alist", "the assets"], ["#nlist", "the news"]])
          if ($(box)) $(box).replaceChildren(h("div", { class: "empty" }, `Can't load ${what} right now.`));
      }
    }
  }
  /* A phone ping opens /equity/#digest-<TICKER> (the stock's analyst digest) or #stock-<TICKER> (the stock). Once the
     data is in: select the stock, open the digest fold, scroll it into view, a short highlight. Unknown stock or
     digest: the page shows as usual, no error. A visitor who is not signed in has no digest: the stock's fold opens. */
  if (stepped()) history.replaceState({ ...history.state, eqCard: 0 }, "");      // after a reload no card is open
  let hashDone = "";
  function hashTarget() {
    const m = /^#(digest|stock|asset)-(.+)$/.exec(location.hash || "");
    if (!m) return null;
    try { return { part: m[1], sym: decodeURIComponent(m[2]) }; } catch (_) { return null; }
  }
  function fromHash() {
    const t = hashTarget();
    if (!t || hashDone === location.hash || !items.length) return;
    const it = items.find((x) => x.st && x.st.symbol === t.sym && (t.part === "asset") === !!x.asset);
    if (!it) return;
    hashDone = location.hash;
    if (t.part === "digest") linked = folds.full = folds.digest = true;
    select(it, true);
    if (t.part !== "digest") return;
    const f = document.querySelector('.eqfold[data-fold="digest"]');
    if (!f) return;
    f.open = true;
    f.scrollIntoView({ block: "start", behavior: "smooth" });
    f.classList.add("hit");
    setTimeout(() => f.classList.remove("hit"), 2600);
  }
  addEventListener("hashchange", fromHash);
  addEventListener("scrollend", () => { if (!narrow() && sel) below(); });
  let wasNarrow = narrow();
  addEventListener("resize", () => { if (!narrow() && sel) below(); if (narrow() !== wasNarrow) { wasNarrow = narrow(); render(); } });
  P.live({ onEvents: () => dial && dial.refresh(), onState: (a) => { if (!a || a === AGENT) load(); } });
  load();
  P.poll(load, CLOUD ? 120000 : 30000);                    // a design rule: never under a minute on the site
})();
