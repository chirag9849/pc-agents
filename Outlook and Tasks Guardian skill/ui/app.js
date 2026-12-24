/* Guardian workspace page (owner-approved 2026-11-22, a design rule; was v2.html; the old page is /classic.html).
   ONE list with every section (Now, Mail, Coming up, Someday, Stale, Set aside, Hidden) and a jump bar across the
   top (it jumps, never hides: design note), a quiet list on the left and the selected item in full on the
   right (Linear inbox), one click or one key for the common actions with a 5 s undo (Superhuman), colour only for
   meaning: warn = late, blue = what the agent planned (Things 3 / Sui). Actions go to POST /api/owner/act (same
   path on the PC and on the site). "Today's dial" in the header opens the day dial in place (collapsed by default).
   Public site (REDESIGN.md §9, a design rule): a visitor's state says redacted: true -> read-only: masked text drawn
   blurred (SUI.text), no circles / buttons / hover actions / notes / "Open in" links; counts still shown. The
   signed-in owner (redacted: false) and the PC get everything. Item text is untrusted: it only reaches the page
   through tx() (SUI.text -> text nodes) or esc().
   Task controls (design note, _shared/OWNER_ACTIONS.md section 11), owner and PC only: "+ Add task" (addtask),
   Edit (edittask, and movetask for another list), Not done (donetask) in the Done section, Add subtask, Move up /
   down (the older "move"). A change shows at once as "Waiting for the PC" until the state confirms it; a refusal comes
   back in the state's `results`. Nothing here deletes a task. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const LOCAL = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) && !new URLSearchParams(location.search).has("live");
  const STATE = LOCAL ? "/api/state" : "/api/state?agent=guardian";
  const AGENT = "guardian";
  const PG = (window.SUI && SUI.page) || null;
  let S = null, sel = null, items = [], pending = null, OWNER = LOCAL;
  const gone = new Map();                                   // ref -> when acted on (hidden until the state catches up)
  const ov = new Map(), adds = [];                          // task controls: ref -> {patch, match, reqs, t}; [{req, title, due, t}]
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

  /* ---------------- the state: visitors' mail has no ref / subject / sender (redact.py keeps important,
     label, priority, sender_org; when it arrived is the owner's, 22 Dec 2026), so give each a page-only ref; his get a time ---------------- */
  function prep(s) {
    const day = (iso) => new Date(iso).toLocaleDateString("en-GB", { weekday: "short", timeZone: "Asia/Kolkata" });
    const hmm = (iso) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
    // Outlook's pinned list often gives a day only (received ends in T00:00): the date then, never "00:00"
    const date = (iso) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
    const fix = (m, i, pre) => {
      m._mail = true;
      if (!m.ref) { m.ref = pre + i; m._noref = true; }
      if (!m.when && m.received && !locked(m.received) && !isNaN(Date.parse(m.received))) m.when = /T00:00(:00)?([+Z]|$)/.test(m.received) ? date(m.received) : `${day(m.received)} ${hmm(m.received)}`;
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
  // "Hide the times": a visitor's state says times_hidden, with counts instead of due dates and slots.
  // The PC's own state and the signed-in owner's never carry the mark, so everything below stays theirs as it was.
  const hid = (s) => s.times_hidden === true;
  function sections(s) {
    const notes = OWNER ? (s.notes || {}) : {};
    const all = overlaid(s.tasks || []);
    const tasks = all.filter((t) => t.status !== "done" && !gone.has(t.ref)).concat(OWNER ? adds.map(addRow) : []);
    // the Done section (owner only): finished in the last 14 days, newest first, so "Not done" has a place to be tapped
    const since = Date.now() - 14 * 864e5;
    const doneRows = OWNER ? all.filter((t) => t.status === "done" && !locked(t.done_at) && Date.parse(t.done_at || "") > since)
      .sort((a, b) => (b.done_at > a.done_at ? 1 : -1)).slice(0, 40) : [];
    const late = (t) => t.status === "overdue";
    const stale = (t) => t.risk === "stale";
    const soon = (t) => t.due && mins(t.due) < 24 * 60;
    const now = tasks.filter((t) => !stale(t) && (late(t) || soon(t) || t.priority === "P1"));
    const nowIds = new Set(now.map((t) => t.id));
    const isPinned = (m) => (pinOver.has(m.ref) ? pinOver.get(m.ref) : !!m.pinned);
    const allMail = (s.mail || []).filter((m) => !gone.has(m.ref));
    // the Pinned section: state.pinned plus mail flagged pinned, once each (visitors' mail has no ref and no time: the
    // site has already taken a mail that is in both lists out of `pinned`)
    const seen = new Set(), pinned = [];
    const keys = (m) => [m._noref ? null : m.ref, m.received && !locked(m.received) ? "t:" + m.received : null, m].filter(Boolean);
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
    const list = hid(s) ? [
      ["open", "Open tasks", false, [["Open tasks", tasks.slice().sort((a, b) => pr(a) - pr(b))]]],
      ["pinned", "Pinned", false, [["Pinned · in Outlook", pinned]]],
      ["mail", "Mail", true, [["Mail that needs you", imp.sort((a, b) => (reply(b) - reply(a)) || pr(a) - pr(b))]]],
      ["aside", "Set aside", false, [["Set aside mail · newsletters and notices", mail.filter((m) => !m.important), true]]],
    ] : [
      ["now", "Now", true, [["Now · late, next 24 hours and urgent", sorted(now, order)]]],
      ["pinned", "Pinned", false, [["Pinned · in Outlook", pinned]]],
      ["mail", "Mail", true, [["Mail that needs you", imp.sort((a, b) => (reply(b) - reply(a)) || pr(a) - pr(b))]]],
      ["coming", "Coming up", false, [["Coming up · has a date", coming]]],
      ["someday", "Someday", false, [["Someday · no date", someday]]],
      ["stale", "Stale", false, [["Stale · over a week late: do it or drop it", sorted(tasks.filter(stale), (a, b) => pr(a) - pr(b))]]],
      ["aside", "Set aside", false, [["Set aside mail · newsletters and notices", mail.filter((m) => !m.important), true]]],
      ["hidden", "Hidden", false, [["Hidden by you", hidden, true]]],
      ["done", "Done", false, [["Done · last 14 days", doneRows, true]]],
    ];
    secOf = new Map();
    for (const [key, , , groups] of list) if (SORTABLE.has(key)) groups[0][1].forEach((t) => secOf.set(t.ref, [key, groups[0][1]]));
    return { notes, needN, pinN: pinned.length, list };
  }
  const count = (sec) => sec[3].reduce((n, g) => n + g[1].length, 0);

  /* ---------------- header + jump bar (jumps, never hides) ---------------- */
  function header(s, secs) {
    const k = s.kpis || {}, nx = s.next_notification;
    if (hid(s)) $("#sum").innerHTML = countLine(s.how_many || {}, secs.needN);
    else sumLine(k, nx, secs);
    jumpBar(secs);
  }
  // visitors: how many, never when
  function countLine(c, mails) {
    const n = (v, one, many = one) => (+v > 0 ? `${+v} ${+v === 1 ? one : many}` : "");
    return [`${+c.open || 0} open`, c.late > 0 ? `<span class="warn">${n(c.late, "late")}</span>` : "", n(c.stale, "stale"), n(c.due_today, "due today"),
      n(c.booked, "booked time", "booked times"), n(c.meetings_today, "meeting today", "meetings today"), n(mails, "email needs you", "emails need you"),
      "Sign in to see the times"].filter(Boolean).join(" · ");
  }
  function sumLine(k, nx, secs) {
    const get = (key) => secs.list.find((x) => x[0] === key);
    const lateN = (get("now")[3][0][1]).filter((t) => t.status === "overdue").length, staleN = count(get("stale"));
    const bits = [];
    const at = nx && String(nx.tag || "").split("·").pop().trim();
    if (nx && nx.title) bits.push(`Next <b>${tx(nx.title)}</b>${at ? ` at ${tx(at)}` : ""}`);
    if (lateN) bits.push(`<span class="warn">${lateN} late</span>`);
    const mc = secs.needN;
    if (mc) bits.push(`${mc} email${mc > 1 ? "s need" : " needs"} you`);
    if (staleN) bits.push(`${staleN} stale`);
    const bk = Number.isFinite(+k.blocks) ? +k.blocks : 0;
    bits.push(`${bk} booked today`);
    $("#sum").innerHTML = bits.join(" · ");
  }
  function jumpBar(secs) {
    const nav = $("#splits"); nav.replaceChildren();
    secs.list.forEach((sec) => {
      const [key, label, hot] = sec, n = count(sec);
      if (!n) return;
      const b = h(`<button type="button" data-k="${key}" title="Key ${nav.children.length + 1}">${label}<span class="c ${hot ? "hot" : ""}">${n}</span></button>`);
      b.onclick = () => jump(key);
      nav.append(b);
    });
    const jk = $("#jumpk"); if (jk) { jk.hidden = !nav.children.length; $("#jumpn").textContent = Math.min(9, nav.children.length); }   // only the sections shown have a key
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
    const late = t.status === "overdue", urgent = late || t.priority === "P1", done = t.status === "done";
    const slot = t.slot && t.slot.label ? String(t.slot.label).replace(/^Today /, "") : "";
    const ctl = OWNER && !t._add && !t.hidden;                 // the row's own buttons (a waiting new task has none)
    const sub = OWNER && t.parent_ref && !locked(t.parent_ref), lst = OWNER && t.list && !locked(t.list) && lists().length > 1;
    const r = h(`<div class="row${OWNER ? "" : " nock"}${sub ? " subrow" : ""}${done ? " isdone" : ""}" tabindex="-1">
      ${OWNER && secOf.has(t.ref) && !t._add ? `<span class="grip" draggable="true" title="Drag to reorder (Alt+Up / Alt+Down)"></span>` : ""}
      ${OWNER && !t._add ? `<button type="button" class="ck ${done ? "on" : urgent ? "urgent" : ""}" aria-label="${done ? "Not done" : "Done"}" title="${done ? "Mark not done" : "Mark done"}"></button>` : OWNER ? `<span></span>` : ""}
      <div><div class="t">${tx(t.title) || "Task"}</div>
        <div class="m">${t.due_label ? `<span class="due ${late ? "late" : ""}">Due ${tx(t.due_label)}</span>` : ""}
          ${slot ? `<span class="plan">Planned ${tx(slot)}</span>` : ""}
          ${t.priority === "P1" ? `<span class="pri p1">P1</span>` : ""}
          ${sub ? `<span class="lst">Subtask</span>` : ""}${lst ? `<span class="lst">${tx(t.list)}</span>` : ""}
          ${t._pend ? `<span class="pend">${t._add ? "Adding" : "Waiting for the PC"}</span>` : ""}
          ${notes[t.ref] ? `<span class="nt">Note: ${tx(String(notes[t.ref]).slice(0, 40))}</span>` : ""}</div></div>
      <div><span class="when">${Number.isFinite(+t.est_min) && +t.est_min > 0 ? `${+t.est_min} min` : ""}</span>
        ${OWNER && !t._add ? `<span class="hov">${done ? `<button type="button" class="ib" data-a="reopen" title="Mark not done (E)">Not done</button>` : `${ctl ? `<button type="button" class="ib wide" data-a="edit" title="Edit">Edit</button>${secOf.has(t.ref) ? `<button type="button" class="ib wide" data-a="up" title="Move up (Alt+Up)">&uarr;</button><button type="button" class="ib wide" data-a="down" title="Move down (Alt+Down)">&darr;</button>` : ""}` : ""}<button type="button" class="ib" data-a="snooze" title="Snooze (H)">Snooze</button><button type="button" class="ib" data-a="book" title="Book time (B)">${t.slot ? "Unbook" : "Book"}</button>`}</span>` : ""}</div></div>`);
    if (OWNER && !t._add) {
      r.querySelector(".ck").onclick = (e) => { e.stopPropagation(); if (done) reopen(t); else act(t, "done"); };
      r.querySelectorAll(".ib").forEach((b) => b.onclick = (e) => {
        e.stopPropagation();
        const a = b.dataset.a;
        if (a === "reopen") return reopen(t);
        if (a === "edit") { select(t); return openForm("edit", t); }
        if (a === "up" || a === "down") return moveBy(t, a === "up" ? -1 : 1);
        select(t); if (a === "snooze") openSnooze(); else book(t);
      });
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
  // visitors: pinned and set-aside mail has nothing left to read, so one line instead of a row reading "Email" for each
  function visitorLine(key, n) {
    if (key !== "pinned" && key !== "aside") return "";
    return `${n} email${n === 1 ? "" : "s"}. Only the owner sees ${n === 1 ? "it" : "them"}.`;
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
        const one = OWNER ? "" : visitorLine(key, arr.length);
        if (one) { box.append(h(`<div class="empty one">${esc(one)}</div>`)); continue; }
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
    if (!boxes.t.children.length) boxes.t.append(h(`<div class="empty">No open tasks.</div>`));
    if (!boxes.m.children.length) {
      const ol = (S.connections || []).find((c) => c.id === "outlook");
      const why = ol && ol.status !== "ok" ? (ol.detail || "Outlook isn't connected.") : "";
      boxes.m.append(h(`<div class="empty">No email needs you.${why ? `<small>${tx(why)}</small>` : ""}</div>`));
    }
    $("#n-tasks").textContent = n.t ? `${n.t} open` : ""; $("#n-mail").textContent = [secs.needN ? `${secs.needN} need${secs.needN === 1 ? "s" : ""} you` : "", secs.pinN ? `${secs.pinN} pinned` : ""].filter(Boolean).join(" · ");
    boxes.t.scrollTop = keep.t; boxes.m.scrollTop = keep.m;
    boxes.t.onscroll = spy; spy();
    if (OWNER) wireDrag(boxes.t);
  }
  function bind(x, notes) {
    const r = isMail(x) ? mailRow(x, notes) : taskRow(x, notes);
    r.dataset.ref = x.ref; items.push(x);
    r.onclick = () => {                                      // on a phone a second tap closes the row again
      const d = narrow() && sel && sel.ref === x.ref && r.querySelector(".inline-detail");
      if (d) { closeForm(); d.remove(); r.classList.remove("sel"); sel = null; } else select(x);
    };
    if (sel && sel.ref === x.ref) r.classList.add("sel");
    return r;
  }

  /* ---------------- detail pane ---------------- */
  function select(x) {
    closeForm();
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
  const SRC = { gtasks: "From Google Tasks", outlook: "From an email", flagged: "Flagged in Outlook", agent: "Asked by another agent" };
  // a task made from mail links to the mail, not to Google Tasks
  const openIn = (u) => (/^https:\/\/tasks\.google\.com\//.test(u) ? "Open in Google Tasks" : /^https:\/\/[^/]*(outlook|office)[^/]*\//.test(u) ? "Open in Outlook" : "Open the link");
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
      const late = x.status === "overdue", done = x.status === "done", ctl = !ro && !x.hidden && !x._add;
      const bookLabel = x.booking === "never" ? "Allow booking" : (x.slot ? "Never book" : "Book time");
      const booking = { auto: x.slot ? "Booked automatically" : "Not booked", tap: "Not booked", tapped: "Booked on your request", never: "Never booked", agent: "Booked for another agent" }[x.booking] || "";
      const par = OWNER && x.parent_ref && !locked(x.parent_ref) ? ((S.tasks || []).find((t) => t.ref === x.parent_ref) || {}).title : "";
      const when = x.due_label ? x.due_label + (hhmm(x.due) && !/\d:\d/.test(x.due_label) && !locked(x.due) ? ` · ${hhmm(x.due)}` : "") : "";
      wrap.innerHTML = `<h2 class="d-h">${tx(x.title) || "Task"}</h2>
        <p class="d-sub">${x.hidden ? "Hidden by you · " : ""}${done ? "Done · " : ""}${SRC[x.source] || "Added here"}${x._pend ? ` · <span class="pend">${x._add ? "Adding" : "Waiting for the PC"}</span>` : ""}</p>
        <dl class="facts">${fact("Due", when, late ? "late" : "")}${fact("Planned", x.slot && x.slot.label, "agent")}
          ${OWNER && lists().length > 1 ? fact("List", x.list) : ""}${par ? fact("Subtask of", par) : ""}
          ${fact("Priority", x.priority)}${fact("Takes", Number.isFinite(+x.est_min) && +x.est_min > 0 ? `${+x.est_min} min` : "")}
          ${fact("Booking", booking)}</dl>
        ${OWNER && x.details && !locked(x.details) ? `<div class="body">${tx(x.details)}</div>` : ""}
        ${x.why ? `<p class="why"><b>Why</b>${tx(x.why)}</p>` : ""}
        ${ro ? "" : done && ctl ? `<div class="acts">
          <button type="button" class="btn primary" data-a="reopen">Not done <kbd>E</kbd></button>
          <button type="button" class="btn" data-a="edit">Edit</button>
        </div>
        ${x.link && /^https:\/\//.test(x.link) ? `<a class="link" href="${esc(x.link)}" target="_blank" rel="noopener">${openIn(x.link)} ›</a>` : ""}` : `<div class="acts">
          <button type="button" class="btn primary" data-a="done">Done <kbd>E</kbd></button>
          ${ctl ? `<button type="button" class="btn" data-a="edit">Edit</button>` : ""}
          <button type="button" class="btn" data-a="snooze">Snooze <kbd>H</kbd></button>
          <button type="button" class="btn" data-a="book">${bookLabel} <kbd>B</kbd></button>
          <button type="button" class="btn" data-a="${x.hidden ? "unhide" : "hide"}">${x.hidden ? "Show again" : "Hide"}</button>
          ${ctl && x.google && !x.parent ? `<button type="button" class="btn" data-a="sub">Add subtask</button>` : ""}
          ${ctl && secOf.has(x.ref) ? `<button type="button" class="btn" data-a="up">Move up <kbd>Alt+&uarr;</kbd></button><button type="button" class="btn" data-a="down">Move down <kbd>Alt+&darr;</kbd></button>` : ""}
        </div>
        <div class="chips" hidden></div>
        ${x.link && /^https:\/\//.test(x.link) ? `<a class="link" href="${esc(x.link)}" target="_blank" rel="noopener">${openIn(x.link)} ›</a>` : ""}`}`;
    }
    if (ro) return wrap;                                  // visitors: read-only, no note box
    const nt = h(`<div class="note"><label for="note-in">Note</label>
      <textarea id="note-in" rows="1" placeholder="Add a note"></textarea>
      <div class="hint">The agents read this.</div></div>`);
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
      if (a === "edit") return openForm("edit", x);
      if (a === "sub") return openForm("add", { parent: x });
      if (a === "reopen") return reopen(x);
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

  /* ---------------- task controls (owner / PC only; OWNER_ACTIONS.md section 11) ----------------
     addtask on ref task:new; edittask, donetask {done}, movetask {list} on task:<id>. The form opens in the right panel
     (phones: a box above the lists). Each change shows at once as "Waiting for the PC" (`ov` for a task, `adds` for a new
     one) until the next state agrees; a refusal comes back in the state's `results` (matched by a one-off `req`). */
  let form = null, waitT = [];
  const rnd = () => Array.from(crypto.getRandomValues(new Uint8Array(10)), (b) => "abcdefghijklmnopqrstuvwxyz"[b % 26]).join("");
  const hhmm = (due) => (typeof due === "string" && due.length > 10 && !locked(due) ? due.slice(11, 16) : "");
  const mkDue = (d, t) => (d ? (t ? `${d}T${t}:00+05:30` : d) : "");
  const lists = () => ((S && S.lists) || []).filter((l) => l && l.id && !locked(l.title));
  function dueLabel(due) {                                  // the page's twin of guardian/state.py _due_label
    if (!due) return "";
    const d = Date.UTC(+due.slice(0, 4), +due.slice(5, 7) - 1, +due.slice(8, 10)), n = ist();
    const delta = Math.round((d - Date.UTC(n.getUTCFullYear(), n.getUTCMonth(), n.getUTCDate())) / 864e5);
    if (delta === 0) return "today" + (due.length > 10 ? " " + due.slice(11, 16) : "");
    if (delta === 1) return "tomorrow";
    if (delta === -1) return "yesterday";
    return new Date(d).toLocaleDateString("en-GB", delta > 1 && delta < 7 ? { weekday: "short", timeZone: "UTC" } : { day: "2-digit", month: "short", timeZone: "UTC" });
  }
  const stateAgrees = (t, m) => Object.entries(m).every(([k, v]) => (k === "status" ? (v === "done") === (t.status === "done") : (t[k] || "") === (v || "")));
  function overlaid(tasks) {                                // the waiting changes drawn over the state
    return tasks.map((t) => { const o = ov.get(t.ref); return o ? Object.assign({}, t, o.patch, { _pend: true }) : t; });
  }
  function addRow(a) {                                      // a new task the PC hasn't confirmed yet
    return { id: "pend:" + a.req, ref: "pend:" + a.req, title: a.title, status: "open", priority: "P2", due: a.due || null,
      due_label: dueLabel(a.due), est_min: 0, source: "", _pend: true, _add: true };
  }
  function settleTasks(s) {                                 // the state agrees, the PC refused it, or 3 min passed
    const res = new Map((s.results || []).map((r) => [r.req, r])), now = Date.now(), byRef = new Map((s.tasks || []).map((t) => [t.ref, t]));
    const refused = (reqs) => reqs.map((q) => res.get(q)).find((r) => r && r.ok === false);
    for (const [ref, o] of ov) {
      const bad = refused(o.reqs), t = byRef.get(ref);
      if (bad) toast(`Not saved: ${bad.detail || "the PC refused it"}`, false);
      if (bad || !t || stateAgrees(t, o.match) || now - o.t > 180000) ov.delete(ref);
    }
    for (let i = adds.length - 1; i >= 0; i--) {
      const a = adds[i], r = res.get(a.req);
      if (r && r.ok === false) toast(`Not added: ${r.detail || "the PC refused it"}`, false);
      if ((r && r.ok === false) || (r && r.ref && byRef.has(r.ref)) || now - a.t > 180000) adds.splice(i, 1);
    }
  }
  function later() {                                        // the PC applies it at once; the site's state follows in seconds
    waitT.forEach(clearTimeout);
    if (LOCAL) { load(); return; }
    waitT = [8000, 20000, 45000].map((ms) => setTimeout(() => { if (!pending) load(); }, ms));   // three reads at most
  }
  async function reopen(x) {                                // "Not done": the reversible way back (no delete exists)
    if (!OWNER || x._noref) return;
    flush();
    const req = rnd(); gone.delete(x.ref);
    ov.set(x.ref, { patch: { status: "open", done_at: null }, match: { status: "open" }, reqs: [req], t: Date.now() });
    render();
    try { await post({ agent: AGENT, ref: x.ref, action: "donetask", args: { done: false, req, title: titleOf(x) } }); toast("Marked not done", false); later(); }
    catch (e) { ov.delete(x.ref); render(); toast(e.message, false); }
  }
  const fld = (label, el) => { const l = h(`<label class="f"><span class="fl"></span></label>`); l.firstChild.textContent = label; l.append(el); return l; };
  const opt = (value, text, on) => { const o = document.createElement("option"); o.value = value; o.textContent = text; if (on) o.selected = true; return o; };
  function taskForm(mode, x) {
    const edit = mode === "edit", L = lists(), pre = !edit && x && x.parent ? x.parent : null;      // "Add subtask" presets the parent
    const f = h(`<form class="tkform" novalidate autocomplete="off"><h2 class="d-h"></h2><p class="d-sub"></p></form>`);
    f.querySelector("h2").textContent = edit ? "Edit task" : pre ? "Add a subtask" : "Add a task";
    f.querySelector(".d-sub").textContent = edit ? titleOf(x) : pre ? `Under “${titleOf(pre)}”` : "Only the task is needed.";
    const inp = (html, set) => { const e = h(html); if (set) set(e); return e; };
    f.append(fld("Task", inp(`<input name="task" type="text" maxlength="160" required placeholder="What needs doing" spellcheck="true">`, (e) => { if (edit) e.value = x.title || ""; })));
    const date = inp(`<input name="date" type="date" min="2000-01-01" max="2100-12-31">`, (e) => { if (edit && x.due && !locked(x.due)) e.value = x.due.slice(0, 10); });
    const time = inp(`<input name="time" type="time" step="60">`, (e) => { if (edit) e.value = hhmm(x.due); });
    time.disabled = !date.value;
    date.onchange = () => { time.disabled = !date.value; if (!date.value) time.value = ""; };
    const g = h(`<div class="fgrid"></div>`); g.append(fld("Due date", date), fld("Time (optional)", time)); f.append(g);
    f.append(fld("Notes", inp(`<textarea name="notes" rows="3" maxlength="1000" placeholder="Details for this task"></textarea>`, (e) => { if (edit && x.details && !locked(x.details)) e.value = x.details; })));
    if (L.length) {                                          // the lists Guardian watches (Google Tasks)
      const sl = document.createElement("select"); sl.name = "list";
      if (!edit) sl.append(opt("", "My default list", true));
      L.forEach((l) => sl.append(opt(l.id, l.title, edit && x.list_id === l.id)));
      const fixed = edit && (x.source !== "gtasks" || !!x.parent);          // only a task in Google Tasks changes list; a subtask stays
      if (fixed) sl.disabled = true;
      f.append(fld(edit ? "List" : "Which list", sl));
      if (fixed) f.lastChild.append(h(`<span class="fh">${x.parent ? "A subtask stays in its parent's list." : "Only tasks from Google Tasks can change list."}</span>`));
    }
    if (!edit) {                                             // an optional parent: the new task becomes its subtask
      const ps = document.createElement("select"); ps.name = "parent"; ps.append(opt("", "None: a normal task", !pre));
      const open = (S.tasks || []).filter((t) => t.google && !t.parent && t.status !== "done" && !gone.has(t.ref) && !locked(t.title)).slice(0, 300);
      open.forEach((t) => ps.append(opt(t.id, `${t.title}${t.list && lists().length > 1 ? " · " + t.list : ""}`, pre && pre.id === t.id)));
      if (open.length) {
        f.append(fld("Subtask of (optional)", ps));
        const sl = f.elements.list, sync = () => { const p = open.find((t) => t.id === ps.value); if (sl) { if (p) sl.value = p.list_id; sl.disabled = !!p; } };
        ps.onchange = sync; sync();
      }
    }
    f.append(h(`<div class="acts"><button type="submit" class="btn primary" id="tkgo">${edit ? "Save" : "Add"}<kbd>Enter</kbd></button><button type="button" class="btn" id="tkx">Close<kbd>Esc</kbd></button></div>`));
    f.append(h(`<p class="addmsg" id="tkmsg" role="status" aria-live="polite"></p>`));
    f.onsubmit = (e) => { e.preventDefault(); submitForm(f, mode, x); };
    f.querySelector("#tkx").onclick = () => { closeForm(); render(); };
    f.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); closeForm(); render(); } };
    return f;
  }
  function openForm(mode, x) {
    if (!OWNER) return;
    flush(); closeForm();
    form = taskForm(mode, x);
    $("#addbtn").setAttribute("aria-expanded", String(mode === "add"));
    if (narrow()) { document.querySelectorAll(".inline-detail").forEach((e) => e.remove()); const b = $("#addbox"); b.hidden = false; b.replaceChildren(form); b.scrollIntoView({ behavior: "smooth", block: "nearest" }); }
    else { if (mode === "add") { sel = null; document.querySelectorAll(".row.sel").forEach((r) => r.classList.remove("sel")); } $("#detail").replaceChildren(form); $("#detail").scrollTop = 0; }
    setTimeout(() => form && form.elements.task.focus({ preventScroll: true }), 30);
  }
  function closeForm() {
    if (!form) return;
    form = null; $("#addbox").hidden = true; $("#addbox").replaceChildren();
    $("#addbtn").setAttribute("aria-expanded", "false");
    if (!narrow()) $("#detail").replaceChildren();
  }
  const fmsg = (f, text, kind) => { const m = f.querySelector("#tkmsg"); if (m) { m.className = "addmsg" + (kind ? " " + kind : ""); m.textContent = text; } };
  function busy(f, on) { f.querySelector("#tkgo").disabled = on; f.classList.toggle("busy", on); }
  async function submitForm(f, mode, x) {
    if (f.classList.contains("busy")) return;
    const v = (n) => ((f.elements[n] && f.elements[n].value) || "").trim();
    const task = v("task").replace(/\s+/g, " "), date = v("date"), time = date ? v("time") : "", notes = v("notes");
    if (!task) return fmsg(f, "Type the task.", "err");
    if (time && !date) return fmsg(f, "A time needs a date.", "err");
    busy(f, true); fmsg(f, mode === "add" ? "Adding…" : "Saving…", "wait");
    try {
      if (mode === "add") {
        const a = { task, req: rnd(), title: task.slice(0, 160) };
        if (date) a.date = date; if (time) a.time = time; if (notes) a.notes = notes;
        const par = f.elements.parent && f.elements.parent.value;
        if (par) a.parent = par;
        else if (f.elements.list && f.elements.list.value) a.list = f.elements.list.value;
        await post({ agent: AGENT, ref: "task:new", action: "addtask", args: a });
        adds.push({ req: a.req, title: task, due: mkDue(date, time), t: Date.now() });
        ["task", "date", "time", "notes"].forEach((n) => { f.elements[n].value = ""; }); f.elements.time.disabled = true;
        f.elements.task.focus();
        fmsg(f, LOCAL ? "Added." : "Sent. The PC adds it in a few seconds; it shows in the list as “Adding” until then.", "ok");
        render(); later();
      } else {
        const cur = { task: x.title || "", date: x.due && !locked(x.due) ? x.due.slice(0, 10) : "", time: hhmm(x.due), notes: x.details && !locked(x.details) ? x.details : "" };
        const nw = { task, date, time, notes }, a = {};
        for (const k of Object.keys(cur)) if (nw[k] !== cur[k]) a[k] = nw[k];
        const to = f.elements.list && !f.elements.list.disabled ? f.elements.list.value : "", mv = to && to !== x.list_id;
        if (!Object.keys(a).length && !mv) { busy(f, false); return fmsg(f, "Nothing changed.", "wait"); }
        const reqs = [], patch = {}, match = {};
        if (Object.keys(a).length) {
          const req = rnd(); reqs.push(req);
          if ("task" in a) { patch.title = task; match.title = task; }
          if ("notes" in a) { patch.details = notes.slice(0, 600); match.details = notes.slice(0, 600); }
          if ("date" in a || "time" in a) { const d = mkDue(date, time); patch.due = d || null; patch.due_label = dueLabel(d); match.due = d; }
          ov.set(x.ref, { patch, match, reqs, t: Date.now() }); render();
          await post({ agent: AGENT, ref: x.ref, action: "edittask", args: Object.assign({ req, title: titleOf(x) }, a) });
        }
        if (mv) {
          const req = rnd(), o = ov.get(x.ref) || { patch, match, reqs, t: Date.now() }, nm = (lists().find((l) => l.id === to) || {}).title || "";
          o.reqs.push(req); Object.assign(o.patch, { list_id: to, list: nm }); o.match.list_id = to; ov.set(x.ref, o); render();
          await post({ agent: AGENT, ref: x.ref, action: "movetask", args: { list: to, req, title: titleOf(x) } });
        }
        closeForm(); toast(LOCAL ? "Saved" : "Saved; the PC applies it in a few seconds", false); render(); later();
      }
    } catch (e) {
      if (mode === "edit") { ov.delete(x.ref); render(); }
      fmsg(f, e.message, "err");
    }
    busy(f, false);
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
    const j = await r.json().catch(() => ({}));
    const why = r.status === 401 ? "Sign in again" : r.status === 429 ? "Too many changes, wait a bit"
      : r.status < 500 && j && typeof j.error === "string" && j.error ? j.error.slice(0, 200) : "Couldn't save";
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
    else if (e.key === "e") { if (sel.status === "done") reopen(sel); else act(sel, "done"); }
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
    if (form) return;                                        // an open form keeps the right panel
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
      settleMoves(S); settlePins(S); settleTasks(S);
      $("#addbtn").hidden = !OWNER;
      render();
    } catch (_) {
      if (!S) { $("#list").replaceChildren(h(`<div class="empty">Can't reach Guardian right now.</div>`)); $("#sum").textContent = ""; }
    }
  }
  const addBtn = $("#addbtn");
  if (addBtn) addBtn.onclick = () => { if (form && addBtn.getAttribute("aria-expanded") === "true") { closeForm(); render(); } else openForm("add"); };
  load();
  // crossing the phone width: move the open item between the right panel and the inline spot under its row
  matchMedia("(max-width: 860px)").addEventListener("change", () => {
    closeForm();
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
