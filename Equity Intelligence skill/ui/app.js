/* Equity Intelligence: ticker strip, stats, the day dial (pings live there), one dense table per
   market, the daily brief, and a stock view (Now, Price, Thesis, Research, News) in the side panel.
   Reads /api/state (local) or /api/state?agent=equity (public site). News and research text is
   untrusted: built with textContent only (SUI.page.h). */
(() => {
  const { h, hm, CLOUD, getJSON, live, poll, dayPanel, fmtDay, drawer } = SUI.page;
  const $ = (s) => document.querySelector(s);
  const NS = "http://www.w3.org/2000/svg";
  if (!CLOUD) $("#back").remove();
  // a browser may still hold the older page without the filter bar: add it
  if (!$("#filter")) { const fb = document.createElement("div"); fb.className = "fbar"; fb.id = "filter"; const at = $("#m-india"); at.parentNode.insertBefore(fb, at); }
  const STATE = CLOUD ? "/api/state?agent=equity" : "/api/state";
  let S = null;

  async function load() {
    try { S = await getJSON(STATE); if (SUI.acts) SUI.acts.notes("equity", S.notes); render(); }
    catch (_) { $("#checked").textContent = CLOUD ? "Waiting for the first check" : "Service offline"; }
  }
  const cur = (c) => (c === "INR" ? "₹" : c === "USD" ? "$" : "");
  // Public site: a hidden number arrives as a masked string (SUI.locked); it is passed through and drawn blurred.
  const hidden = (...vs) => vs.some((v) => SUI.locked && SUI.locked(v));
  const arr = (v) => (Array.isArray(v) ? v : v == null || v === "" ? [] : [v]);
  const num = (v, c, d = 2) => (v == null ? "–" : hidden(v) ? v : cur(c) + Number(v).toLocaleString(c === "INR" ? "en-IN" : "en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const sign = (v, d = 2) => (hidden(v) ? v : `${v > 0 ? "+" : ""}${Number(v).toFixed(d)}%`);
  const pct = (v, d = 2) => (v == null ? h("span", {}, "–") : hidden(v) ? h("span", {}, v) : h("span", { class: v > 0 ? "up" : v < 0 ? "down" : "" }, sign(v, d)));
  const day = (iso) => (SUI.locked(iso) ? iso : iso ? fmtDay(String(iso).slice(0, 10)) : "");
  const FR = { live: "Live", delayed: "Delayed", "last close": "Last close", unavailable: "Unavailable" };
  const frTag = (f) => h("span", { class: "fr " + (f || "").replace(" ", "-") }, FR[f] || "–");
  const priceOf = (s) => (s.now && s.now.price != null ? s.now.price : s.last);
  const moveOf = (s) => (s.now && s.now.chg_pct != null ? s.now.chg_pct : s.chg_pct);

  function rangeBar(s) {
    const r = s.range52 || {}, p = priceOf(s);
    const bar = h("span", { class: "r52", title: hidden(r.low, r.high) ? "52-week range hidden" : r.low != null ? `52-week range ${r.low} to ${r.high}` : "52-week range unavailable" });
    if (SUI.isNum(r.low) && SUI.isNum(r.high) && r.high > r.low && SUI.isNum(p)) {
      const x = Math.max(0, Math.min(1, (p - r.low) / (r.high - r.low)));
      bar.append(h("i", { style: `left:${(x * 100).toFixed(1)}%` }));
    }
    return bar;
  }

  function spark(hist, w = 90, ht = 24) {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${w} ${ht}`); svg.setAttribute("width", w); svg.setAttribute("height", ht);
    const all = arr(hist).map((p) => p && p.close).filter((v) => v != null), ys = all.filter(SUI.isNum);
    if (ys.length < 2) {                                 // hidden prices (public site): a flat, dim placeholder line
      if (all.length) { const l = document.createElementNS(NS, "line"); l.setAttribute("x1", 2); l.setAttribute("x2", w - 2); l.setAttribute("y1", ht / 2); l.setAttribute("y2", ht / 2);
        l.setAttribute("stroke", "rgba(150,160,182,.35)"); l.setAttribute("stroke-dasharray", "2 3"); svg.append(l); }
      return svg;
    }
    const lo = Math.min(...ys), hi = Math.max(...ys), span = hi - lo || 1;
    const line = document.createElementNS(NS, "polyline");
    line.setAttribute("points", ys.map((y, i) => `${(i / (ys.length - 1)) * (w - 4) + 2},${ht - 3 - ((y - lo) / span) * (ht - 6)}`).join(" "));
    line.setAttribute("fill", "none"); line.setAttribute("stroke-width", "1.5");
    line.setAttribute("stroke", ys[ys.length - 1] >= ys[0] ? "#4fd18b" : "#ff6b6b");
    svg.append(line);
    return svg;
  }

  // full price chart with min/max and first/last dates
  function chart(hist, c) {
    const W = 600, H = 150, L = 4, R = 64, T = 10, B = 20;
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("class", "chart"); svg.setAttribute("preserveAspectRatio", "none");
    const raw = arr(hist).filter((p) => p && p.close != null), pts = raw.filter((p) => SUI.isNum(p.close));
    if (pts.length < 2) {
      const t = document.createElementNS(NS, "text"); t.setAttribute("x", 8); t.setAttribute("y", 20);
      t.textContent = raw.length ? "Price history hidden · sign in to see it" : "Price history unavailable"; svg.append(t);
      if (raw.length) { const l = document.createElementNS(NS, "line"); l.setAttribute("x1", L); l.setAttribute("x2", W - R); l.setAttribute("y1", H / 2); l.setAttribute("y2", H / 2);
        l.setAttribute("stroke", "rgba(150,160,182,.3)"); l.setAttribute("stroke-dasharray", "4 4"); l.setAttribute("vector-effect", "non-scaling-stroke"); svg.append(l); }
      return svg;
    }
    const ys = pts.map((p) => p.close), lo = Math.min(...ys), hi = Math.max(...ys), span = hi - lo || 1;
    const X = (i) => L + (i / (pts.length - 1)) * (W - L - R), Y = (v) => T + (1 - (v - lo) / span) * (H - T - B);
    const up = ys[ys.length - 1] >= ys[0], col = up ? "#4fd18b" : "#ff6b6b";
    const mk = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
    for (const v of [hi, lo]) svg.append(mk("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "rgba(255,255,255,.08)", "stroke-dasharray": "3 3" }));
    const area = `M${X(0)},${H - B} ` + pts.map((p, i) => `L${X(i)},${Y(p.close)}`).join(" ") + ` L${X(pts.length - 1)},${H - B} Z`;
    svg.append(mk("path", { d: area, fill: up ? "rgba(79,209,139,.08)" : "rgba(255,107,107,.08)" }));
    svg.append(mk("polyline", { points: pts.map((p, i) => `${X(i)},${Y(p.close)}`).join(" "), fill: "none", stroke: col, "stroke-width": 1.8, "vector-effect": "non-scaling-stroke" }));
    const lab = (x, y, t, a = "start") => { const e = mk("text", { x, y, "text-anchor": a }); e.textContent = t; svg.append(e); };
    lab(W - R + 6, Y(hi) + 4, num(hi, c)); lab(W - R + 6, Y(lo) + 4, num(lo, c));
    lab(L, H - 5, day(pts[0].d)); lab(W - R, H - 5, day(pts[pts.length - 1].d), "end");
    return svg;
  }

  const cite = (p) => (p.source || p.date ? h("span", { class: "cite" }, " · ",
    p.url ? h("a", { href: p.url, target: "_blank", rel: "noopener" }, p.source || "source") : (p.source || ""), p.date ? `, ${day(p.date)}` : "") : null);

  function openStock(s, m) {
    const n = s.now || {}, T = s.thesis, er = T && T.expected_return;
    const sec = (id, title, ...kids) => h("section", { id: "eq-" + id }, h("h4", {}, title), ...kids);
    const nav = h("nav", { class: "tabs" }, ...[["Now", "now"], ["Price", "price"], ["My thesis", "thesis"], ["Research", "research"], ["News", "news"]].map(([t, id]) =>
      h("a", { href: "#", onclick: (e) => { e.preventDefault(); document.getElementById("eq-" + id).scrollIntoView({ behavior: "smooth" }); } }, t)));

    // Now
    const hl = arr(n.highlights);
    const now = sec("now", "Now",
      h("div", { class: "cite" }, n.highlights_at ? `Updated ${day(n.highlights_at)} ${hm(n.highlights_at)}` : ""),
      hl.length ? h("ul", {}, ...hl.map((x) => h("li", {}, x))) : h("div", { class: "empty" }, "Highlights arrive with the next update while the market is open."));

    // Price
    const box = h("div", {});
    const seg = h("div", { class: "seg" });
    const show = (k) => { box.replaceChildren(chart(k === "7d" ? s.history : s.history_1m || s.history, m.currency)); [...seg.children].forEach((b) => b.setAttribute("aria-pressed", b.dataset.k === k)); };
    seg.append(...[["7d", "7 days"], ["1m", "1 month"]].map(([k, t]) => h("button", { "data-k": k, onclick: () => show(k) }, t)));
    const r = s.range52 || {};
    const price = sec("price", "Price", seg, box,
      h("div", { class: "rng" }, h("span", {}, "52 weeks"), h("span", {}, num(r.low, m.currency)), rangeBar(s), h("span", {}, num(r.high, m.currency))),
      h("dl", { class: "facts" },
        h("dt", {}, "Today"), h("dd", {}, pct(moveOf(s))), h("dt", {}, "7 days"), h("dd", {}, pct(s.chg_7d_pct)),
        h("dt", {}, "1 month"), h("dd", {}, pct(s.chg_1m_pct))));
    show("1m");

    // Thesis
    const pts = (a) => (a && a.length ? h("ul", {}, ...arr(a).map((p) => h("li", {}, typeof p === "string" ? p : p.text, typeof p === "string" ? null : cite(p)))) : h("div", { class: "empty" }, "Nothing recorded."));
    const thesis = T ? sec("thesis", "My thesis",
      h("div", { class: "auth" }, T.status === "owner" ? (T.authorship || "") : ((T.adopted && T.adopted.line) || T.authorship || ""),
        Array.isArray(T.chats) && T.chats.length ? h("span", {}, ": ", ...T.chats.flatMap((c, i) => [i ? "; " : "", "“", c.name, "” (", c.note, ")"])) : null),
      h("h5", {}, "Why I own it"), pts(T.why_own),
      h("h5", {}, "When I liked it"), h("p", {}, T.liked_since || "Not given yet"),
      h("h5", {}, "Still holds"), pts(T.holds),
      h("h5", {}, "Shaky"), pts(T.shaky),
      T.last_change ? h("div", { class: "cite" }, `Updated ${day(T.last_change.at)}: ${T.last_change.note || ""}`) : null,
      h("h5", {}, "Expected return"),
      er && er.target ? h("div", {},
        h("div", { class: "er" }, er.upside_pct != null ? pct(er.upside_pct, 1) : "–", ` to ${er.analysts ? "the average analyst target" : "my target"} of ${num(er.target, er.currency || m.currency)}`),
        h("div", { class: "cite" }, `${er.analysts ? er.analysts + " analysts" : ""}${er.rating ? " · " + er.rating : ""} · vs ${num(er.price, m.currency)}`, cite(er)))
        : h("p", {}, "Unavailable"))
      : sec("thesis", "Thesis", h("div", { class: "empty" }, "No thesis yet."));

    // Research
    const R = arr(s.research);
    const p0 = priceOf(s);
    const research = sec("research", "Research", R.length ? h("div", {}, ...R.map((x) => h("div", { class: "rs" },
      h("div", { class: "top" }, h("b", {}, x.broker), x.rating ? h("span", {}, x.rating) : null,
        x.target != null ? h("span", {}, "Target ", num(x.target, x.currency || m.currency), p0 ? h("span", { class: "cite" }, " (", hidden(x.target, p0) ? pct(hidden(x.target) ? x.target : p0, 1) : pct((x.target / p0 - 1) * 100, 1), ")") : null) : null,
        h("span", { class: "cite" }, day(x.date))),
      x.view ? h("div", { class: "v" }, x.view) : null,
      h("div", { class: "cite" }, x.url ? h("a", { href: x.url, target: "_blank", rel: "noopener" }, x.source || "source") : (x.source || "")))))
      : h("div", { class: "empty" }, "Unavailable"));

    // News
    const N = arr(s.news);
    const news = sec("news", "News", ...(N.length ? N.map((x) => h("a", { class: "item", href: x.url || null, target: "_blank", rel: "noopener" },
      h("div", { class: "t" }, x.title),
      h("div", { class: "m" }, x.material ? h("span", { class: x.impact === "negative" ? "hot" : "ok" }, `Moves the stock · ${x.impact || ""}`) : null,
        h("span", {}, x.source || ""), h("span", {}, x.at ? `${day(x.at)} ${hm(x.at)}` : "")),
      x.why ? h("div", { class: "m" }, x.why) : null)) : [h("div", { class: "empty" }, "No news in the last few days.")]));

    drawer(h("div", { class: "co" }, `${m.name} · ${s.sector || ""} · ${s.symbol}`), h("h3", {}, s.name),
      h("div", { class: "px" }, h("span", { class: "big" }, num(priceOf(s), m.currency)), pct(moveOf(s)), frTag(n.freshness),
        h("span", { class: "cite" }, n.at ? `${day(n.at)} ${hm(n.at)} IST` : "")),
      s.position ? h("dl", { class: "facts" }, h("dt", {}, "My cost"), h("dd", {}, num(s.position.avg_cost, m.currency, 0), " (", s.position.cost_note || "approx.", ")"),
        h("dt", {}, "Return"), h("dd", {}, pct(s.position.return_pct, 1)), h("dt", {}, "My target"), h("dd", {}, num(s.position.target, m.currency, 0), " ", h("span", { class: "cite" }, s.position.to_target_pct != null ? [s.position.to_target_pct, hidden(s.position.to_target_pct) ? " to go" : "% to go"] : "")),
        h("dt", {}, "Bought"), h("dd", {}, s.position.buy_date || s.position.buy_date_note || "date not given")) : null,
      nav, now, price, thesis, research, news,
      h("div", { class: "src" }, "Prices from Yahoo Finance · news from Google News · targets and notes from the sources named · decision support, not advice"));
    const d = document.querySelector("aside.drawer");
    if (d) d.classList.add("eqd");
  }

  function posLine(s, m) {
    const p = s.position;
    if (!p) return null;
    return h("div", { class: "pos" },
      h("span", {}, "Cost ", num(p.avg_cost, m.currency, 0), " ", h("i", {}, "approx.")), pct(p.return_pct, 1),
      h("span", {}, "Target ", num(p.target, m.currency, 0)), p.to_target_pct != null ? h("span", { class: "cite" }, sign(p.to_target_pct, 1).replace("+", ""), " to go") : null);
  }

  // ---- company filter: several can be on; none on = show all. Remembered in this browser only.
  let sel = new Set();
  try { sel = new Set(JSON.parse(localStorage.getItem("eq.sel") || "[]")); } catch (_) {}
  const saveSel = () => { try { localStorage.setItem("eq.sel", JSON.stringify([...sel])); } catch (_) {} };
  const shown = (s) => !sel.size || sel.has(s.symbol);
  const points = (t) => (hidden(t) ? [t] : String(t || "").split(/(?<=[.!?])\s+(?=[A-Z₹$"'(])/).filter((x) => x.trim()));

  function filterBar(M) {
    const all = ["india", "us"].flatMap((k) => (M[k] ? M[k].stocks.map((s) => ({ s, k })) : []));
    const setTo = (syms) => { sel = new Set(syms); saveSel(); render(); };
    const btn = (label, on, fn, extra = {}) => h("button", { "aria-pressed": on ? "true" : "false", onclick: fn, ...extra }, label);
    const mkOn = (k) => sel.size && all.filter((x) => x.k === k).every((x) => sel.has(x.s.symbol)) && all.every((x) => x.k === k || !sel.has(x.s.symbol));
    const n = all.filter((x) => shown(x.s)).length;
    $("#filter").replaceChildren(
      h("span", { class: "fl" }, "Show"),
      btn("All", !sel.size, () => setTo([])),
      ...["india", "us"].filter((k) => M[k]).map((k) => btn(M[k].name, mkOn(k), () => setTo(all.filter((x) => x.k === k).map((x) => x.s.symbol)))),
      h("span", { class: "gap" }),
      ...all.map(({ s }) => btn(s.symbol, sel.has(s.symbol), () => {
        sel.has(s.symbol) ? sel.delete(s.symbol) : sel.add(s.symbol);
        if (sel.size === all.length) sel.clear();
        saveSel(); render();
      }, { title: s.name, style: "--fc:#7fd6a0" })),
      h("span", { class: "cnt" }, sel.size ? `${n} of ${all.length} stocks` : `All ${all.length} stocks`));
  }

  function market(m) {
    const br = m.brief || {}, micro = Object.fromEntries((br.micro || []).map((x) => [x.symbol, x.text]));
    const vis = (m.stocks || []).filter(shown);
    if (!vis.length) return [];
    const cards = vis.map((s) => {
      const er = s.thesis && s.thesis.expected_return, hl = arr(s.now && s.now.highlights);
      const idl = h("div", { class: "id" }, h("span", { class: "sym" }, s.symbol), h("span", { class: "nm" }, s.name), h("span", { class: "sec" }, s.sector || ""),
        s.muted === true || s.news_muted === true ? h("span", { class: "sui-statetag" }, "News muted") : null);
      const card = h("div", { class: "stk", role: "button", tabindex: "0", onclick: (e) => { if (!e.target.closest("a")) openStock(s, m); },
        onkeydown: (e) => { if (e.key === "Enter") openStock(s, m); } },
        h("div", { class: "l" },
          idl,
          h("div", { class: "pr" }, h("span", { class: "big" }, num(priceOf(s), m.currency)), pct(moveOf(s)), frTag(s.now && s.now.freshness)),
          h("div", { class: "mx" },
            h("span", {}, h("i", {}, "7D "), pct(s.chg_7d_pct)), h("span", {}, h("i", {}, "1M "), pct(s.chg_1m_pct)),
            spark(s.history_1m || s.history), h("span", { class: "w52" }, h("i", {}, "52W "), rangeBar(s))),
          posLine(s, m) || h("div", { class: "pos" }, h("span", {}, "To average target "), er && er.upside_pct != null ? pct(er.upside_pct, 1) : h("span", { class: "fr" }, "unavailable"))),
        h("div", { class: "r" },
          h("div", { class: "lb" }, "Now", s.now && s.now.highlights_at ? h("span", {}, ` ${hm(s.now.highlights_at)}`) : null),
          hl.length ? h("ul", {}, ...hl.slice(0, 3).map((x) => h("li", {}, x))) : h("div", { class: "empty" }, "Next update while the market is open."),
          micro[s.symbol] ? h("div", { class: "lb" }, "Brief", h("span", {}, br.at ? ` ${day(br.at)}` : "")) : null,
          micro[s.symbol] ? h("ul", {}, ...points(micro[s.symbol]).map((x) => h("li", {}, x))) : null));
      // the owner's "⋯" menu: Mute news for this stock, Review my position, Note...
      if (SUI.actions) SUI.actions(card, { agent: "equity", ref: SUI.acts.ref.stock(s), set: "stock", item: s,
        title: `${s.name || s.symbol} (${s.symbol})`, at: idl, noteAt: card.firstChild });
      return card;
    });
    const macro = arr(br.macro).slice(0, 3);
    return [
      h("h2", {}, m.name, h("span", { class: "n" }, m.open ? "Market open" : "Market closed"), h("span", { class: "right" }, `Brief ${m.report_time || ""}`)),
      h("div", { class: "sui-panel mnews" },
        h("div", { class: "lb" }, "Market news", h("span", {}, br.at ? ` ${day(br.at)} ${hm(br.at)}` : "")),
        macro.length ? h("ul", {}, ...macro.map((x) => h("li", {}, x))) : h("div", { class: "empty" }, "The first brief arrives after the next close.")),
      h("div", { class: "sui-panel stks" }, ...cards),
    ];
  }

  function tape(M) {
    const build = (hidden) => {
      const out = [];
      for (const k of ["india", "us"]) {
        const m = M[k]; if (!m) continue;
        const b = m.benchmark || {}, bn = b.now || {};
        out.push(h("span", { class: "tk bm", "aria-hidden": hidden ? "true" : null }, h("b", {}, b.name || b.symbol), h("span", { class: "px" }, num(bn.price != null ? bn.price : b.last, "")), pct(bn.chg_pct != null ? bn.chg_pct : b.chg_pct)));
        for (const s of m.stocks || []) out.push(h("span", { class: "tk", "aria-hidden": hidden ? "true" : null, onclick: () => openStock(s, m) }, h("b", {}, s.symbol), h("span", { class: "px" }, num(priceOf(s), m.currency)), pct(moveOf(s))));
      }
      return out;
    };
    $("#tape").replaceChildren(h("div", { class: "run" }, ...build(false), ...build(true)));
  }

  function render() {
    const M = S.markets || {}, a = S.agent || {};
    $("#checked").textContent = a.last_check ? `Checked ${hm(a.last_check)}` : "";
    tape(M);
    const today = (S.generated_at || "").slice(0, 10);
    const pingsToday = (S.pings || []).filter((p) => (p.at || "").slice(0, 10) === today).length;
    const st = [];
    for (const k of ["india", "us"]) {
      const m = M[k]; if (!m) continue;
      const b = m.benchmark || {}, bn = b.now || {};
      st.push(h("div", {}, h("b", {}, pct(bn.chg_pct != null ? bn.chg_pct : b.chg_pct)), h("span", {}, `${b.name || b.symbol} today · ${m.open ? "open" : "closed"}`)));
    }
    st.push(h("div", {}, h("b", {}, pingsToday), h("span", {}, "Pings today")));
    const next = ["india", "us"].map((k) => M[k] && M[k].next_brief_at).filter(Boolean).sort()[0];
    if (next) st.push(h("div", {}, h("b", {}, hm(next)), h("span", {}, `Next brief · ${day(next)}`)));
    $("#stats").replaceChildren(...st);
    filterBar(M);
    $("#m-india").replaceChildren(...(M.india ? market(M.india) : []));
    $("#m-us").replaceChildren(...(M.us ? market(M.us) : []));
  }

  const dp = dayPanel($("#day"), { agent: "equity" });
  live({ onEvents: () => dp.refresh(), onState: (x) => { if (!x || x === "equity") load(); } });
  load();
  poll(load, CLOUD ? 60000 : 20000);
})();
