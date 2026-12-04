/* Guardian workspace page (owner-approved 2026-11-22, a design rule; was v2.html; the old page is /classic.html).
   ONE list with every section (Now, Mail, Coming up, Someday, Stale, Set aside, Hidden) and a jump bar across the
   top (it jumps, never hides: design note), a quiet list on the left and the selected item in full on the
   right (Linear inbox), one click or one key for the common actions with a 5 s undo (Superhuman), colour only for
   meaning: warn = late, blue = what the agent planned (Things 3 / Sui). Actions go to POST /api/owner/act (same
   path on the PC and on the site). "Today's dial" in the header opens the day dial in place (collapsed by default).
   Public site (REDESIGN.md §9, a design rule): a visitor's state says redacted: true -> read-only: masked text drawn
   blurred (SUI.text), no circles / buttons / hover actions / notes / "Open in" links; counts still shown. The
   signed-in owner (redacted: false) and the PC get everything. Item text is untrusted: it only reaches the page
   through tx() (SUI.text -> text nodes) or esc(). */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const LOCAL = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) && !new URLSearchParams(location.search).has("live");
  const STATE = LOCAL ? "/api/state" : "/api/state?agent=guardian";
  const AGENT = "guardian";
  const PG = (window.SUI && SUI.page) || null;
  let S = null, sel = null, items = [], pending = null, OWNER = LOCAL;
  const gone = new Map();                                   // ref -> when acted on (hidden until the state catches up)
  const pinOver = new Map(), pinAt = new Map();             // ref -> pinned? (optimistic, until the state agrees)

  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  // a value as HTML: masked parts (public site) become the blurred span from SUI.text, the rest escaped text
  const tx = (v) => {
    if (v == null) return "";
    if (!(window.SUI && SUI.text && SUI.hasLock(String(v)))) return esc(v);
    const d = document.createElement("div"); d.append(SUI.text(String(v))); return d.innerHTML;
  };
  const plain = (v) => esc(window.SUI && SUI.plain ? SUI.plain(String(v ?? "")) : v);   // attributes: never filler
  const locked = (v) => !!(window.SUI && SUI.hasLock && SUI.hasLock(String(v ?? "")));
  const h = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
  const ist = () => new Date(Date.now() + 5.5 * 3600e3);
  const isoIST = (d) => d.toISOString().slice(0, 19) + "+05:30";
  const mins = (iso) => (Date.parse(iso) - Date.now()) / 60000;
  const titleOf = (x) => { const t = x.title || x.subject || ""; return locked(t) ? "" : String(t).slice(0, 160); };
  const narrow = () => matchMedia("(max-width: 860px)").matches;

  if (LOCAL) { const b = $("#back"); if (b) b.remove(); }

  /* ---------------- the state: visitors' mail has no ref / subject / sender (redact.py keeps received,
     important, label, priority, sender_org), so give each a page-only ref and a time ---------------- */
  function prep(s) {
    const day = (iso) => new Date(iso).toLocaleDateString("en-GB", { weekday: "short", timeZone: "Asia/Kolkata" });
    const hmm = (iso) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
    const fix = (m, i, pre) => {
      m._mail = true;
      if (!m.ref) { m.ref = pre + i; m._noref = true; }
      if (!m.when && m.received && !locked(m.received) && !isNaN(Date.parse(m.received))) m.when = `${day(m.received)} ${hmm(m.received)}`;
    };
    (s.mail || []).forEach((m, i) => fix(m, i, "mailx:"));
    // Outlook pins: top-level `pinned` (mail items with pinned: true) plus `pinned` on mail items
    if (Array.isArray(s.pinned)) s.pinned.forEach((m, i) => { fix(m, i, "pinx:"); m.pinned = true; });
    (s.hidden_tasks || []).forEach((t) => { t.hidden = true; });
    return s;
  }

  /* ---------------- his own task order: `position` = his Google Tasks manual order. Every
     task section sorts by it; a move (drag, Alt+Up/Down, Move up/down) posts action "move" {after: ref above or ""}
     and shows at once; `moved` replays it on each new state until the state's own order agrees (or 3 min). ---- */
  const moved = [];                                          // [{ref, after, t}] in the order they were made
  const pos = (t) => (t.position != null && t.position !== "" && !locked(t.position) ? String(t.position) : null);
  function byPosition(arr, fallback) {
    if (!arr.some((t) => pos(t) != null)) return arr.sort(fallback);   // no positions yet (or a visitor): old sort
    return arr.sort((a, b) => {
      const pa = pos(a), pb = pos(b);
      if (pa == null || pb == null) return (pa == null) - (pb == null) || fallback(a, b);
      return pa < pb ? -1 : pa > pb ? 1 : 0;
    });
  }
  function replayMoves(arr) {
    for (const m of moved) {
      const i = arr.findIndex((t) => t.ref === m.ref);
      if (i < 0) continue;
      const [t] = arr.splice(i, 1);
      const j = m.after ? arr.findIndex((x) => x.ref === m.after) : -1;
      if (m.after && j < 0) { arr.splice(i, 0, t); continue; }      // its neighbour left this section: leave it
      arr.splice(j + 1, 0, t);
    }
    return arr;
  }
  function settleMoves(s) {                                  // the state re-positioned the task (applied), or too old
    const now = new Map((s.tasks || []).map((t) => [t.ref, pos(t)]));
    for (let k = moved.length - 1; k >= 0; k--) {
      const m = moved[k];
      if (!now.has(m.ref) || now.get(m.ref) !== m.was || Date.now() - m.t > 180000) moved.splice(k, 1);
    }
  }
  const SORTABLE = new Set(["now", "coming", "someday", "stale"]);
  let secOf = new Map();                                     // task ref -> [section key, its ordered items]

  /* ---------------- grouping: what he needs to do, all in ONE list (design note: "I can only see three...
     the someday ones should also be here... I'll miss things I haven't put a time to but are important") ---- */
  function sections(s) {
    const notes = OWNER ? (s.notes || {}) : {};
    const tasks = (s.tasks || []).filter((t) => t.status !== "done" && !gone.has(t.ref));
    const late = (t) => t.status === "overdue";
    const stale = (t) => t.risk === "stale";
    const soon = (t) => t.due && mins(t.due) < 24 * 60;
    const now = tasks.filter((t) => !stale(t) && (late(t) || soon(t) || t.priority === "P1"));
    const nowIds = new Set(now.map((t) => t.id));
    const isPinned = (m) => (pinOver.has(m.ref) ? pinOver.get(m.ref) : !!m.pinned);
    const allMail = (s.mail || []).filter((m) => !gone.has(m.ref));
    // the Pinned section: state.pinned plus mail flagged pinned, once each (visitors' mail has no ref: match on time)
    const seen = new Set(), pinned = [];
    const keys = (m) => [m._noref ? null : m.ref, m.received && !locked(m.received) ? "t:" + m.received : null].filter(Boolean);
    const known = (m) => keys(m).some((k) => seen.has(k));
    for (const m of [...(Array.isArray(s.pinned) ? s.pinned : []), ...allMail]) {
      if (known(m) || gone.has(m.ref)) continue;
      if (isPinned(m)) { keys(m).forEach((k) => seen.add(k)); pinned.push(m); }
    }
    const mail = allMail.filter((m) => !known(m) && !m.feedback);
    const imp = mail.filter((m) => m.important);
    // "needs you" counts important, unhandled mail; a pinned one only when it is also important and unhandled
    const needN = imp.length + pinned.filter((m) => m.important && !m.feedback).length;
    const reply = (m) => /reply|meeting/i.test(m.label || "");
    const pr = (x) => ({ P1: 0, P2: 1, P3: 2 }[x.priority] ?? 3);
    const order = (a, b) => (late(b) - late(a)) || ((a.due || "9") > (b.due || "9") ? 1 : -1);
    const sorted = (arr, fb) => replayMoves(byPosition(arr, fb));
    const coming = sorted(tasks.filter((t) => !nowIds.has(t.id) && t.due && !stale(t)), (a, b) => a.due.localeCompare(b.due));
    const someday = sorted(tasks.filter((t) => !nowIds.has(t.id) && !t.due && !stale(t)), (a, b) => pr(a) - pr(b));
    // the Hidden list is the owner's own (signed in or on the PC), like the classic page's sui-owneronly box
    const hidden = OWNER ? (s.hidden_tasks || []).filter((t) => !gone.has(t.ref)) : [];
    // [key, jump label, hot count?, groups: [label, items, folded?]]
    const list = [
      ["now", "Now", true, [["Now · late, today and urgent", sorted(now, order)]]],
      ["pinned", "Pinned", false, [["Pinned · in Outlook", pinned]]],
      ["mail", "Mail", true, [["Mail that needs you", imp.sort((a, b) => (reply(b) - reply(a)) || pr(a) - pr(b))]]],
      ["coming", "Coming up", false, [["Coming up · has a date", coming]]],
      ["someday", "Someday", false, [["Someday · no date", someday]]],
      ["stale", "Stale", false, [["Stale · over a week late: do it or drop it", sorted(tasks.filter(stale), (a, b) => pr(a) - pr(b))]]],
      ["aside", "Set aside", false, [["Set aside mail · newsletters and notices", mail.filter((m) => !m.important), true]]],
      ["hidden", "Hidden", false, [["Hidden by you", hidden, true]]],
    ];
    secOf = new Map();
    for (const [key, , , groups] of list) if (SORTABLE.has(key)) groups[0][1].forEach((t) => secOf.set(t.ref, [key, groups[0][1]]));
    return { notes, needN, pinN: pinned.length, list };
  }
  const count = (sec) => sec[3].reduce((n, g) => n + g[1].length, 0);

  /* ---------------- header + jump bar (jumps, never hides) ---------------- */
  function header(s, secs) {
    const k = s.kpis || {}, nx = s.next_notification;
    const get = (key) => secs.list.find((x) => x[0] === key);
    const lateN = (get("now")[3][0][1]).filter((t) => t.status === "overdue").length, staleN = count(get("stale"));
    const bits = [];
    const at = nx && String(nx.tag || "").split("·").pop().trim();
    if (nx && nx.title) bits.push(`Next <b>${tx(nx.title)}</b>${at ? ` at ${tx(at)}` : ""}`);
    if (lateN) bits.push(`<span class="warn">${lateN} late</span>`);
    const mc = secs.needN;
    if (mc) bits.push(`${mc} email${mc > 1 ? "s" : ""} need you`);
    if (staleN) bits.push(`${staleN} stale`);
    const bk = Number.isFinite(+k.blocks) ? +k.blocks : 0;
    bits.push(`${bk} booked today`);
    $("#sum").innerHTML = bits.join(" · ");
    const nav = $("#splits"); nav.replaceChildren();
    secs.list.forEach((sec, i) => {
      const [key, label, hot] = sec, n = count(sec);
      if (!n) return;
      const b = h(`<button type="button" data-k="${key}" title="${i + 1}">${label}<span class="c ${hot ? "hot" : ""}">${n}</span></button>`);
      b.onclick = () => jump(key);
      nav.append(b);
    });
  }
  function jump(key) {
    const g = document.getElementById("g-" + key);
    if (!g) return;
    const box = g.parentElement.closest(".list") || g.parentElement;
    box.scrollTo({ top: g.offsetTop - box.offsetTop, behavior: "smooth" });
    if (box.id === "mlist") box.closest(".box").scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (narrow()) g.scrollIntoView({ behavior: "smooth" });
    const first = g.nextElementSibling && g.nextElementSibling.dataset && g.nextElementSibling.dataset.ref;
    const it = items.find((x) => x.ref === first); if (it && !narrow()) select(it);
  }
  function spy() {                                          // highlight the section in view
    const box = $("#list"), top = box.scrollTop + 8;            // the Tasks box drives the highlight
    let cur = null;
    box.querySelectorAll(".grp[id]").forEach((g) => { if (g.offsetTop - box.offsetTop <= top) cur = g.id.slice(2); });
    cur = cur || (box.querySelector(".grp[id]") || { id: "g-" }).id.slice(2);
    document.querySelectorAll("#splits button").forEach((b) => b.setAttribute("aria-selected", b.dataset.k === cur));
  }

  /* ---------------- list ---------------- */
  function taskRow(t, notes) {
    const late = t.status === "overdue", urgent = late || t.priority === "P1";
    const slot = t.slot && t.slot.label ? String(t.slot.label).replace(/^Today /, "") : "";
    const r = h(`<div class="row${OWNER ? "" : " nock"}" tabindex="-1">
      ${OWNER && secOf.has(t.ref) ? `<span class="grip" draggable="true" title="Drag to reorder (Alt+Up / Alt+Down)"></span>` : ""}
      ${OWNER ? `<button type="button" class="ck ${urgent ? "urgent" : ""}" aria-label="Done"></button>` : ""}
      <div><div class="t">${tx(t.title) || "Task"}</div>
        <div class="m">${t.due_label ? `<span class="due ${late ? "late" : ""}">Due ${tx(t.due_label)}</span>` : ""}
          ${slot ? `<span class="plan">Planned ${tx(slot)}</span>` : ""}
          ${t.priority === "P1" ? `<span class="pri p1">P1</span>` : ""}
          ${notes[t.ref] ? `<span class="nt">Note: ${tx(String(notes[t.ref]).slice(0, 40))}</span>` : ""}</div></div>
      <div><span class="when">${Number.isFinite(+t.est_min) && +t.est_min > 0 ? `${+t.est_min} min` : ""}</span>
        ${OWNER ? `<span class="hov"><button type="button" class="ib" data-a="snooze" title="Snooze (H)">Snooze</button><button type="button" class="ib" data-a="book" title="Book time (B)">${t.slot ? "Unbook" : "Book"}</button></span>` : ""}</div></div>`);
    if (OWNER) {
      r.querySelector(".ck").onclick = (e) => { e.stopPropagation(); act(t, "done"); };
      r.querySelectorAll(".ib").forEach((b) => b.onclick = (e) => { e.stopPropagation(); select(t); if (b.dataset.a === "snooze") openSnooze(); else book(t); });
    }
    return r;
  }
  function mailHead(m) {                                    // visitors: no subject or sender, only the org (blurred)
    const from = m.from || m.sender_org || "";
    const subj = m.subject || (m.important ? "Important email" : "Email");
    return { from, subj };
  }
  function mailRow(m, notes) {
    const { from, subj } = mailHead(m);
    const ro = !OWNER || m._noref;
    const r = h(`<div class="row mailrow${ro ? " nock" : ""}" tabindex="-1">
      ${ro ? "" : `<button type="button" class="ck mail ${m.priority === "P1" ? "urgent" : ""}" aria-label="Done"></button>`}
      <div>${from ? `<div class="from">${tx(from)}</div>` : ""}<div class="t">${tx(subj)}</div>
        ${m.preview ? `<div class="pv">${tx(m.preview)}</div>` : ""}
        ${!m.subject && (m.label || m.priority === "P1") ? `<div class="m">${m.label ? `<span>${tx(m.label)}</span>` : ""}${m.priority === "P1" ? `<span class="pri p1">P1</span>` : ""}</div>` : ""}
        ${notes[m.ref] ? `<div class="m"><span class="nt">Note: ${tx(String(notes[m.ref]).slice(0, 40))}</span></div>` : ""}</div>
      <div><span class="when">${tx(m.when || "")}</span>${ro ? "" : `<span class="hov"><button type="button" class="ib" data-a="pin" title="Pin in Outlook (P)">${pinnedNow(m) ? "Unpin" : "Pin"}</button><button type="button" class="ib" data-a="notimportant" title="Not important">Ignore</button></span>`}</div></div>`);
    if (!ro) {
      r.querySelector(".ck").onclick = (e) => { e.stopPropagation(); act(m, "done"); };
      r.querySelectorAll(".ib").forEach((b) => b.onclick = (e) => { e.stopPropagation(); if (b.dataset.a === "pin") togglePin(m); else act(m, "notimportant"); });
    }
    return r;
  }
  const isMail = (x) => !!(x && (x._mail || String(x.ref || "").startsWith("mail:")));

  const MAIL_KEYS = new Set(["pinned", "mail", "aside"]);              // two boxes: Tasks on top, Mail right below
  function list(secs) {
    const boxes = { t: $("#list"), m: $("#mlist") }; const keep = { t: boxes.t.scrollTop, m: boxes.m.scrollTop };
    const open = new Set([...document.querySelectorAll(".grp[data-open]")].map((g) => g.id));   // keep "Show N" open
    boxes.t.replaceChildren(); boxes.m.replaceChildren(); items = [];
    const n = { t: 0, m: 0 };
    for (const [key, , , groups] of secs.list) {
      const k = MAIL_KEYS.has(key) ? "m" : "t", box = boxes[k];
      for (const [label, arr, folded] of groups) {
        if (!arr.length) continue;
        if (!folded) n[k] += arr.length;
        const g = h(`<div class="grp" id="g-${key}"><span>${esc(label)}</span><span>${arr.length}</span></div>`);
        box.append(g);
        if (folded) {
          const b = h(`<button type="button">Show ${arr.length}</button>`); g.lastChild.replaceWith(b);
          const body = h(`<div hidden></div>`); box.append(body);
          const set = (on) => { body.hidden = !on; b.textContent = on ? "Hide" : `Show ${arr.length}`; if (on) g.dataset.open = "1"; else delete g.dataset.open; };
          b.onclick = () => set(body.hidden);
          arr.forEach((x) => body.append(bind(x, secs.notes)));
          set(open.has(g.id));
          continue;
        }
        arr.forEach((x) => box.append(bind(x, secs.notes)));
      }
    }
    if (!boxes.t.children.length) boxes.t.append(h(`<div class="empty">No open tasks.<small>New ones from Google Tasks and email land here.</small></div>`));
    if (!boxes.m.children.length) {
      const ol = (S.connections || []).find((c) => c.id === "outlook");
      const why = ol && ol.status !== "ok" ? (ol.detail || "Outlook isn't connected.") : "Important mail lands here within 30 minutes.";
      boxes.m.append(h(`<div class="empty">No email needs you.<small>${tx(why)}</small></div>`));
    }
    $("#n-tasks").textContent = n.t ? `${n.t} open` : ""; $("#n-mail").textContent = [secs.needN ? `${secs.needN} need you` : "", secs.pinN ? `${secs.pinN} pinned` : ""].filter(Boolean).join(" · ");
    boxes.t.scrollTop = keep.t; boxes.m.scrollTop = keep.m;
    boxes.t.onscroll = spy; spy();
    if (OWNER) wireDrag(boxes.t);
  }
  function bind(x, notes) {
    const r = isMail(x) ? mailRow(x, notes) : taskRow(x, notes);
    r.dataset.ref = x.ref; items.push(x);
    r.onclick = () => select(x);
    if (sel && sel.ref === x.ref) r.classList.add("sel");
    return r;
  }

  /* ---------------- detail pane ---------------- */
  function select(x) {
    sel = x;
    document.querySelectorAll(".row").forEach((r) => r.classList.toggle("sel", r.dataset.ref === x.ref));
    const d = detail(x);
    if (narrow()) {
      document.querySelectorAll(".inline-detail").forEach((e) => e.remove());
      const row = document.querySelector(`.row[data-ref="${CSS.escape(x.ref)}"]`);
      d.classList.add("inline-detail"); d.onclick = (e) => e.stopPropagation(); row && row.append(d);
    } else {
      $("#detail").replaceChildren(d);
    }
  }
  function fact(k, v, cls = "") { return v ? `<dt>${k}</dt><dd class="${cls}">${tx(v)}</dd>` : ""; }
  const SRC = { gtasks: "From Google Tasks", outlook: "From an email", agent: "Asked by another agent" };
  function detail(x) {
    const notes = OWNER ? ((S && S.notes) || {}) : {};
    const ro = !OWNER || x._noref;
    const wrap = document.createElement("div");
    if (isMail(x)) {
      const { from, subj } = mailHead(x);
      const sub = [from, x.addr, x.when, x.label].filter((v) => v);
      wrap.innerHTML = `<h2 class="d-h">${tx(subj)}</h2>
        ${sub.length ? `<p class="d-sub">${sub.map(tx).join(" · ")}</p>` : ""}
        ${x.preview ? `<div class="body">${tx(x.preview)}</div>` : ""}
        ${x.reason ? `<p class="why"><b>Why it matters</b>${tx(x.reason)}</p>` : ""}
        <dl class="facts">${fact("Deadline", x.deadline, "late")}${fact("Priority", x.priority)}${x.task_id ? fact("Task", "Made a task from it", "agent") : ""}${pinnedNow(x) ? fact("Pinned", "In Outlook") : ""}</dl>
        ${ro ? "" : `<div class="acts">
          <button type="button" class="btn primary" data-a="done">Done <kbd>E</kbd></button>
          <button type="button" class="btn" data-a="snooze">Remind me <kbd>H</kbd></button>
          <button type="button" class="btn" data-a="pin">${pinnedNow(x) ? "Unpin" : "Pin"} <kbd>P</kbd></button>
          <button type="button" class="btn" data-a="maketask">Make a task</button>
          <button type="button" class="btn" data-a="notimportant">Not important</button>
          <button type="button" class="btn" data-a="ignoresender">Ignore sender</button>
        </div>
        <div class="chips" hidden></div>
        <a class="link" href="https://outlook.cloud.microsoft/mail/" target="_blank" rel="noopener">Open in Outlook ›</a>`}`;
    } else {
      const late = x.status === "overdue";
      const bookLabel = x.booking === "never" ? "Allow booking" : (x.slot ? "Never book" : "Book time");
      const booking = { auto: x.slot ? "Booked automatically" : "Not booked", tap: "Not booked", tapped: "Booked on your request", never: "Never booked", agent: "Booked for another agent" }[x.booking] || "";
      wrap.innerHTML = `<h2 class="d-h">${tx(x.title) || "Task"}</h2>
        <p class="d-sub">${x.hidden ? "Hidden by you · " : ""}${SRC[x.source] || "Added here"}</p>
        <dl class="facts">${fact("Due", x.due_label, late ? "late" : "")}${fact("Planned", x.slot && x.slot.label, "agent")}
          ${fact("Priority", x.priority)}${fact("Takes", Number.isFinite(+x.est_min) && +x.est_min > 0 ? `${+x.est_min} min` : "")}
          ${fact("Booking", booking)}</dl>
        ${x.why ? `<p class="why"><b>Why</b>${tx(x.why)}</p>` : ""}
        ${ro ? "" : `<div class="acts">
          <button type="button" class="btn primary" data-a="done">Done <kbd>E</kbd></button>
          <button type="button" class="btn" data-a="snooze">Snooze <kbd>H</kbd></button>
          <button type="button" class="btn" data-a="book">${bookLabel} <kbd>B</kbd></button>
          <button type="button" class="btn" data-a="${x.hidden ? "unhide" : "hide"}">${x.hidden ? "Show again" : "Hide"}</button>
          ${narrow() && secOf.has(x.ref) ? `<button type="button" class="btn" data-a="up">Move up</button><button type="button" class="btn" data-a="down">Move down</button>` : ""}
        </div>
        <div class="chips" hidden></div>
        ${x.link && /^https:\/\//.test(x.link) ? `<a class="link" href="${esc(x.link)}" target="_blank" rel="noopener">Open in Google Tasks ›</a>` : ""}`}`;
    }
    if (ro) return wrap;                                  // visitors: read-only, no note box
    const nt = h(`<div class="note"><label for="note-in">Note</label>
      <textarea id="note-in" rows="1" placeholder="Add a note. Enter saves, Shift+Enter for a new line"></textarea>
      <div class="hint">The agents read this. "Done", "ignore" or a date like "28 Nov" act on it.</div></div>`);
    const ta = nt.querySelector("textarea"); ta.value = notes[x.ref] || "";
    ta.onkeydown = (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); saveNote(x, ta.value); ta.blur(); }
      if (e.key === "Escape") { ta.value = notes[x.ref] || ""; ta.blur(); }
    };
    wrap.append(nt);
    wrap.querySelectorAll(".btn").forEach((b) => b.onclick = () => {
      const a = b.dataset.a;
      if (a === "snooze") return openSnooze();
      if (a === "book") return book(x);
      if (a === "pin") return togglePin(x);
      if (a === "up" || a === "down") return moveBy(x, a === "up" ? -1 : 1);
      act(x, a);
    });
    return wrap;
  }
  function openSnooze() {
    const c = document.querySelector(".inline-detail .chips") || $("#detail .chips");
    if (!c || !sel || !OWNER) return;
    if (!c.hidden) { c.hidden = true; return; }
    const n = ist(), at = (dayAdd, hh) => { const d = new Date(Date.UTC(n.getUTCFullYear(), n.getUTCMonth(), n.getUTCDate() + dayAdd, hh - 5, -30)); return isoIST(new Date(d.getTime() + 5.5 * 3600e3)); };
    const tonight = n.getUTCHours() < 19 ? at(0, 20) : null;
    const opts = [["1 hour", { minutes: 60 }], ["3 hours", { minutes: 180 }], tonight && ["Tonight", { until: tonight }], ["Tomorrow", { until: at(1, 9) }], ["Next week", { until: at(7 - ((n.getUTCDay() + 6) % 7), 9) }]].filter(Boolean);
    c.replaceChildren(...opts.map(([l, args]) => { const b = h(`<button type="button">${l}</button>`); b.onclick = () => act(sel, "snooze", args, `Snoozed: ${l.toLowerCase()}`); return b; }));
    const pick = h(`<input type="datetime-local" aria-label="Pick a time">`);
    pick.onchange = () => pick.value && act(sel, "snooze", { until: pick.value + ":00+05:30" }, "Snoozed");
    c.append(pick); c.hidden = false; c.querySelector("button").focus();
  }
  function book(t) {
    if (isMail(t) || !OWNER) return;
    if (t.booking === "never") return act(t, "book", {}, "Will book time", false);
    act(t, t.slot ? "nobook" : "book", {}, t.slot ? "Won't book this again" : "Booking time", false);
  }

  /* ---------------- reorder (owner / PC only): action "move" {after: ref of the task above, "" = top} ---------------- */
  function moveBy(t, d) {
    const e = OWNER && secOf.get(t.ref);
    if (!e) return;
    const arr = e[1].slice(), i = arr.findIndex((x) => x.ref === t.ref), j = i + d;
    if (i < 0 || j < 0 || j >= arr.length) return;
    arr.splice(i, 1); arr.splice(j, 0, t);
    moveTo(t, j ? arr[j - 1].ref : "");
  }
  function moveTo(t, after) {
    const e = OWNER && secOf.get(t.ref);
    if (!e || after === t.ref) return;
    const i = e[1].findIndex((x) => x.ref === t.ref);
    if ((i > 0 ? e[1][i - 1].ref : "") === after) return;          // already there
    const m = { ref: t.ref, after, t: Date.now(), was: pos(t) };
    moved.push(m); render();
    const row = document.querySelector(`.row[data-ref="${CSS.escape(t.ref)}"]`);
    if (row) row.scrollIntoView({ block: "nearest" });
    post({ agent: AGENT, ref: t.ref, action: "move", args: { after, title: titleOf(t) } })
      .then(() => setTimeout(load, LOCAL ? 4000 : 8000))
      .catch((err) => { const k = moved.indexOf(m); if (k >= 0) moved.splice(k, 1); render(); toast(err.message, false); });
  }
  function wireDrag(box) {                                   // drag a row by its grip, within its own section
    let drag = null;
    const clear = () => box.querySelectorAll(".drop-before, .drop-after").forEach((r) => r.classList.remove("drop-before", "drop-after"));
    const target = (e) => {
      const row = drag && e.target.closest && e.target.closest(".row[data-ref]");
      const a = row && secOf.get(drag.ref), b = row && secOf.get(row.dataset.ref);
      return a && b && a[0] === b[0] && row.dataset.ref !== drag.ref ? row : null;
    };
    box.ondragstart = (e) => {
      const g = e.target.closest && e.target.closest(".grip"), row = g && g.closest(".row");
      drag = row ? items.find((x) => x.ref === row.dataset.ref) : null;
      if (!drag) return;
      e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", drag.ref);
      try { e.dataTransfer.setDragImage(row, 14, 14); } catch (_) { /* older browsers */ }
      row.classList.add("dragging");
    };
    box.ondragover = (e) => {
      const row = target(e); clear();
      if (!row) return;
      e.preventDefault(); e.dataTransfer.dropEffect = "move";
      const r = row.getBoundingClientRect();
      row.classList.add(e.clientY < r.top + r.height / 2 ? "drop-before" : "drop-after");
    };
    box.ondragleave = (e) => { if (!box.contains(e.relatedTarget)) clear(); };
    box.ondrop = (e) => {
      const row = target(e), before = row && row.classList.contains("drop-before"), t = drag;
      clear();
      if (!row || !t) return;
      e.preventDefault();
      const arr = secOf.get(t.ref)[1].filter((x) => x.ref !== t.ref);
      let k = arr.findIndex((x) => x.ref === row.dataset.ref);
      if (k < 0) return;
      if (!before) k++;
      moveTo(t, k ? arr[k - 1].ref : "");
    };
    box.ondragend = () => { clear(); drag = null; box.querySelectorAll(".dragging").forEach((r) => r.classList.remove("dragging")); };
  }

  /* ---------------- Outlook pins (owner / PC only): action "pin" / "unpin" on the mail ref ---------------- */
  const pinnedNow = (m) => (pinOver.has(m.ref) ? pinOver.get(m.ref) : !!m.pinned);
  function togglePin(m) {
    if (!OWNER || !m || !isMail(m) || m._noref) return;
    const on = !pinnedNow(m);
    pinOver.set(m.ref, on); pinAt.set(m.ref, Date.now()); render();
    post({ agent: AGENT, ref: m.ref, action: on ? "pin" : "unpin", args: { title: titleOf(m) } })
      .then(() => { toast(on ? "Pinned" : "Unpinned", false); setTimeout(load, LOCAL ? 4000 : 8000); })
      .catch((err) => { pinOver.delete(m.ref); pinAt.delete(m.ref); render(); toast(err.message, false); });
  }
  function settlePins(s) {                                   // the state shows the pin (or 3 min passed)
    const all = [...(s.mail || []), ...(Array.isArray(s.pinned) ? s.pinned : [])];
    for (const [ref, on] of pinOver) {
      const m = all.filter((x) => x.ref === ref), now = m.some((x) => x.pinned);
      if (now === on || Date.now() - (pinAt.get(ref) || 0) > 180000) { pinOver.delete(ref); pinAt.delete(ref); }
    }
  }

  /* ---------------- actions: optimistic, 5 s undo, then sent ---------------- */
  const LEAVES = new Set(["done", "snooze", "hide", "unhide", "notimportant", "ignoresender"]);
  const WORD = { done: "Done", hide: "Hidden", unhide: "Back in your list", notimportant: "Marked not important", ignoresender: "Sender ignored", maketask: "Task made" };
  function act(x, action, args = {}, msg, leaves = LEAVES.has(action)) {
    if (!OWNER || x._noref) return;
    flush();
    const body = { agent: AGENT, ref: x.ref, action, args: { ...args, title: titleOf(x) } };
    if (leaves) {
      const row = document.querySelector(`.row[data-ref="${CSS.escape(x.ref)}"]`);
      const idx = items.findIndex((i) => i.ref === x.ref);
      if (row) row.classList.add("leaving");
      setTimeout(() => {
        gone.set(x.ref, Date.now()); render();
        const nx = items[Math.min(idx, items.length - 1)];
        if (nx && !narrow()) select(nx); else if (!nx) $("#detail").replaceChildren();
      }, 160);
    }
    pending = { body, timer: setTimeout(flush, 5000), ref: x.ref, leaves };
    toast(msg || WORD[action] || "Saved", true);
  }
  function flush() {
    if (!pending) return;
    const p = pending; pending = null; clearTimeout(p.timer);
    // the PC applies at once; the site queues it for the PC, whose next state push confirms it
    post(p.body).then(() => setTimeout(load, LOCAL ? 4000 : 8000)).catch((e) => { gone.delete(p.ref); render(); toast(e.message, false); });
  }
  function undo() {
    if (!pending) return;
    clearTimeout(pending.timer); gone.delete(pending.ref); pending = null; render(); toast("Undone", false);
  }
  function saveNote(x, text) {
    if (!OWNER) return;
    S.notes = S.notes || {}; if (text.trim()) S.notes[x.ref] = text.trim(); else delete S.notes[x.ref];
    post({ agent: AGENT, ref: x.ref, action: "note", args: { text: text.trim(), title: titleOf(x) } })
      .then(() => { toast(text.trim() ? "Note saved" : "Note removed", false); render(); }).catch((e) => toast(e.message, false));
  }
  async function post(body) {
    const r = await fetch("/api/owner/act", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), credentials: "same-origin" });
    if (r.ok) return r.json().catch(() => ({}));
    if (r.status === 401 && window.SUI && SUI.signIn) setTimeout(SUI.signIn, 300);
    const why = r.status === 401 ? "Sign in again" : r.status === 429 ? "Too many changes, wait a bit" : "Couldn't save";
    throw new Error(why);
  }
  let tt = null;
  function toast(text, canUndo) {
    const t = $("#toast"); t.replaceChildren(document.createTextNode(text));
    if (canUndo) { const b = h(`<button type="button">Undo</button>`); b.onclick = undo; t.append(b); }
    t.classList.add("on"); clearTimeout(tt); tt = setTimeout(() => t.classList.remove("on"), canUndo ? 5000 : 2200);
  }

  /* ---------------- keyboard ---------------- */
  document.addEventListener("keydown", (e) => {
    if ((e.target.closest && e.target.closest("textarea, input, select, dialog")) || e.ctrlKey || e.metaKey) return;
    if (e.altKey) {                                         // Alt+Up / Alt+Down: move the selected task in his order
      if (sel && (e.key === "ArrowUp" || e.key === "ArrowDown") && secOf.has(sel.ref)) { e.preventDefault(); moveBy(sel, e.key === "ArrowUp" ? -1 : 1); }
      return;
    }
    if (/^[1-9]$/.test(e.key)) { const b = document.querySelectorAll("#splits button")[+e.key - 1]; if (b) jump(b.dataset.k); return; }
    const i = sel ? items.findIndex((x) => x.ref === sel.ref) : -1;
    if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); items[i + 1] && select(items[i + 1]); }
    else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); items[i - 1] && select(items[i - 1]); }
    else if (!sel || !OWNER) return;
    else if (e.key === "e") act(sel, "done");
    else if (e.key === "h") openSnooze();
    else if (e.key === "b") book(sel);
    else if (e.key === "p") togglePin(sel);
    else if (e.key === "n") { e.preventDefault(); const ta = document.querySelector("#note-in"); ta && ta.focus(); }
    else if (e.key === "z" && pending) undo();
  });

  /* ---------------- Today's dial: the shared day panel (dial + pings), opened in place, collapsed by default.
     Built on the first open only, so a closed dial costs no ledger requests. ---------------- */
  let day = null;
  const dialBtn = $("#dialbtn"), dayEl = $("#day");
  if (dialBtn && PG && PG.dayPanel) {
    dialBtn.onclick = () => {
      const on = dayEl.hidden;
      dayEl.hidden = !on; dialBtn.setAttribute("aria-expanded", String(on));
      if (on && !day) day = PG.dayPanel(dayEl, { agent: AGENT });
      else if (on && day) day.refresh();
    };
  } else if (dialBtn) dialBtn.remove();

  /* ---------------- load + render ---------------- */
  function render() {
    if (!S) return;
    const secs = sections(S);
    header(S, secs); list(secs);
    const still = sel && items.find((x) => x.ref === sel.ref);
    if (still) select(still);
    else if (items[0] && !narrow()) select(items[0]);
    else { sel = null; $("#detail").replaceChildren(); }
  }
  // `python -m guardian demo` serves a made-up day: say so where the LIVE badge would be
  function demoBadge(st) {
    const b = document.getElementById("live");
    if (!b || !st || st.mode !== "demo") return;
    b.className = "sui-live off";
    b.lastChild.textContent = "Made-up day";
    b.title = "python -m guardian demo: invented mail, tasks and pings. Nothing here is real or sent.";
  }
  let lastLoad = 0;
  async function load() {
    lastLoad = Date.now();
    try {
      const r = await fetch(STATE, { cache: "no-store", credentials: "same-origin" });
      if (!r.ok) throw new Error(r.status);
      S = prep(await r.json());
      demoBadge(S);
      OWNER = LOCAL || S.redacted === false;                 // a visitor's copy says redacted: true
      if (window.SUI && SUI.acts) { SUI.acts.seen(S); if (OWNER) SUI.acts.notes(AGENT, S.notes || {}); }
      $("#page").classList.toggle("ro", !OWNER);
      // what was acted on stays out of the list until the state catches up: at once on the PC, the site waits
      // for the PC's next push (at most 3 min)
      for (const [ref, t] of gone) if (LOCAL || Date.now() - t > 180000) gone.delete(ref);
      settleMoves(S); settlePins(S);
      render();
    } catch (_) {
      if (!S) { $("#list").replaceChildren(h(`<div class="empty">Can't reach Guardian right now.<small>It tries again in a minute.</small></div>`)); $("#sum").textContent = ""; }
    }
  }
  load();
  // crossing the phone width: move the open item between the right panel and the inline spot under its row
  matchMedia("(max-width: 860px)").addEventListener("change", () => {
    document.querySelectorAll(".inline-detail").forEach((e) => e.remove());
    if (!narrow()) $("#detail").replaceChildren();
    render();
  });
  // a design rule: no polling under a minute; on the site SUI.page.poll skips hidden tabs and stretches to 5 min while
  // the live socket is up (pushes bring the news); a shown tab reloads when its copy is over a minute old
  const tick = () => { if (!document.hidden && !pending) load(); };
  if (PG) {
    PG.poll(tick, 60000);
    PG.live({ onState: (a) => { if ((!a || a === AGENT) && !pending) load(); }, onEvents: () => { if (day && !dayEl.hidden) day.refresh(); } });
  } else setInterval(tick, 60000);
  if (LOCAL || !PG) document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() - lastLoad > 60000 && !pending) load(); });
})();
