/* CLASSIC view (/classic.html; the workspace page at / replaced it on 2026-11-22, a design rule).
   Outlook & Tasks Guardian: tasks grouped into Today / Overdue / This week / Later (+ Stale and
   Done today), the mail it sorted, and its day on the dial. Reads /api/state (local) or
   /api/state?agent=guardian (public site, read-only). On the PC each task has Done / Snooze /
   Move. Task and mail text is untrusted: textContent only (SUI.page.h). */
(() => {
  const { h, hm, CLOUD, getJSON, live, poll, dayPanel } = SUI.page;
  const $ = (s) => document.querySelector(s);
  if (!CLOUD) $("#back").remove();
  const STATE = CLOUD ? "/api/state?agent=guardian" : "/api/state";
  let S = null;

  async function load() {
    try { S = await getJSON(STATE); if (S && S.mode === "demo") { const b = document.getElementById("live"); if (b) { b.className = "sui-live off"; b.lastChild.textContent = "Made-up day"; } } if (SUI.acts) SUI.acts.notes("guardian", S.notes); render(); }
    catch (_) { $("#checked").textContent = "Can't reach the Guardian"; }
  }

  const ymd = (iso) => (iso ? String(iso).slice(0, 10) : "");
  function addDays(d, n) { const x = new Date(d + "T12:00:00"); x.setDate(x.getDate() + n); return x.toISOString().slice(0, 10); }

  function buckets() {
    const today = S.day.date, week = addDays(today, 7);
    const open = S.tasks.filter((t) => t.status !== "done");
    const b = { today: [], overdue: [], week: [], later: [], stale: [] };
    for (const t of open) {
      const slotToday = t.slot && ymd(t.slot.start) === today;
      if (t.risk === "stale") b.stale.push(t);
      else if (slotToday || ymd(t.due) === today) b.today.push(t);
      else if (t.status === "overdue") b.overdue.push(t);
      else if ((t.due && ymd(t.due) <= week) || (t.slot && ymd(t.slot.start) <= week)) b.week.push(t);
      else b.later.push(t);
    }
    const bySlot = (a, c) => ((a.slot && a.slot.start) || a.due || "9").localeCompare((c.slot && c.slot.start) || c.due || "9");
    b.today.sort(bySlot); b.week.sort(bySlot); b.later.sort(bySlot);
    b.overdue.sort((a, c) => (c.due || "").localeCompare(a.due || ""));
    return b;
  }

  function item(t) {
    const meta = [];
    if (t.slot) meta.push(h("span", { class: "ok" }, "Booked " + t.slot.label.replace(/^Today /, "")));
    if (t.due) meta.push(h("span", { class: t.status === "overdue" ? "hot" : "" }, "Due " + t.due_label));
    if (t.est_min) meta.push(h("span", {}, `${t.est_min} min`));
    if (t.priority === "P1") meta.push(h("span", { class: "hot" }, "Important"));
    // calendar mode "Urgent + when I tap": only P1 tasks due within 48 h book themselves
    if (!t.slot && t.booking === "tap") meta.push(h("span", {}, "Not booked"));
    else if (t.booking === "never" || t.nobook === true) meta.push(h("span", {}, "Never booked"));
    else if (t.booking === "tapped") meta.push(h("span", { class: "ok" }, "Booked on your request"));
    const acts = !CLOUD && t.status !== "done" ? h("div", { class: "acts" },
      ...[["done", "Done"], ["snooze", "Snooze"], ["move", "Move"]].map(([a, l]) => h("button", { class: "sui-btn",
        onclick: async (ev) => { ev.preventDefault(); ev.target.disabled = true; await fetch(`/api/task/${encodeURIComponent(t.id)}/${a}`, { method: "POST" }); load(); } }, l))) : null;
    const row = h(t.link ? "a" : "div", { class: "item", href: t.link || null, target: t.link ? "_blank" : null, rel: "noopener" },
      h("div", { class: "t" }, t.title), h("div", { class: "m" }, ...meta), acts);
    // the owner's "⋯" menu: Done, Snooze, Change due date, Book time, Never book this, Hide, Note...
    return SUI.actions ? SUI.actions(row, { agent: "guardian", ref: SUI.acts.ref.task(t), set: "task", item: t, title: t.title }) : row;
  }
  function mailRow(m) {
    const mwhen = (x) => x.when || (x.received && !/T00:00(:00)?([+Z]|$)/.test(x.received) ? hm(x.received) : "");   // a day only: no "00:00"
    const row = h("div", { class: "item" },
      h("div", { class: "t" }, m.subject || ((m.important ? "Important email" : "Email") + (m.sender_org ? " from " + m.sender_org : ""))),
      h("div", { class: "m" }, m.from ? h("span", {}, m.from) : null, mwhen(m) ? h("span", {}, mwhen(m)) : null,
        m.important ? h("span", { class: "hot" }, m.label || "Needs me") : h("span", {}, m.label || "FYI"),
        m.priority && m.important ? h("span", {}, m.priority) : null,
        m.task_id ? h("span", { class: "ok" }, "Task created") : null));
    // Not important, Make a task, Ignore this sender, Stop pinging me about this, Note
    return SUI.actions ? SUI.actions(row, { agent: "guardian", ref: SUI.acts.ref.mail(m), set: "mail", item: m, title: m.subject || m.sender_org || "Email" }) : row;
  }
  function bucket(name, color, list, note, tag = "div") {
    const head = h(tag === "details" ? "summary" : "div", { class: "bh" }, h("span", { class: "dot" }), h("b", {}, name), h("span", {}, `${list.length}${note ? " · " + note : ""}`));
    return h(tag, { class: "sui-panel bucket", style: `--bc:${color}` }, head,
      h("div", { class: "list" }, ...(list.length ? list.map(item) : [h("div", { class: "empty" }, "Nothing here.")])));
  }

  function render() {
    $("#checked").textContent = S.agent.last_sync ? `Checked ${hm(S.agent.last_sync)}` : "";
    if (S.times_hidden === true) return renderCounts();
    $("#board").style.setProperty("--cols", 4);              // after signing in on this page
    const k = S.kpis, b = buckets();
    const focus = k.focus_min ? `${Math.floor(k.focus_min / 60)}h ${k.focus_min % 60}m` : "0";
    $("#stats").replaceChildren(
      h("div", {}, h("b", {}, k.open), h("span", {}, "Open tasks")),
      // late and stale apart, as the new view and the lists below: it said "12 Overdue" over a list of one (22 Dec 2026)
      h("div", { class: b.overdue.length ? "warn" : "" }, h("b", {}, b.overdue.length), h("span", {}, "Late")),
      h("div", {}, h("b", {}, b.stale.length), h("span", {}, "Stale")),
      h("div", {}, h("b", {}, b.today.length), h("span", {}, "For today")),
      h("div", {}, h("b", {}, focus), h("span", {}, `Booked in ${k.blocks} block${k.blocks === 1 ? "" : "s"}`)),
      ...(k.next_nudge_at ? [h("div", {}, h("b", {}, hm(k.next_nudge_at)), h("span", {}, `Next reminder · ${k.next_nudge_what || ""}`))] : []));
    $("#open-n").textContent = `${k.open} open`;
    $("#board").replaceChildren(
      bucket("Today", "#ff5a5a", b.today, "booked or due today"),
      bucket("Late", "#ffb02e", b.overdue, "past due"),
      bucket("This week", "#1e6cff", b.week, "next 7 days"),
      bucket("Later", "var(--sui-mute)", b.later, "no date or further out"));
    // tasks he hid: signed in only, each with "Show again" in its menu
    const hid = (Array.isArray(S.hidden_tasks) ? S.hidden_tasks : []).map((x) => Object.assign({}, x, { hidden: true }));
    const hidBox = hid.length ? bucket("Hidden", "var(--sui-mute)", hid, "not in my lists, no pings", "details") : null;
    if (hidBox) hidBox.classList.add("sui-owneronly");
    $("#board2").replaceChildren(...[bucket("Stale", "var(--sui-mute-2)", b.stale, "over a week late: do it or drop it", "details"), hidBox].filter(Boolean));  // replaceChildren(null) writes the word "null"
    renderMail();
  }
  // "Hide the times": a visitor's state carries counts and no due dates or slots, so one list, not four by date
  function renderCounts() {
    const c = S.how_many || {}, n = (v) => +v || 0, open = S.tasks.filter((t) => t.status !== "done");
    const stat = (v, one, many = one, cls = "") => h("div", { class: cls }, h("b", {}, n(v)), h("span", {}, n(v) === 1 ? one : many));
    $("#stats").replaceChildren(stat(c.open, "Open task", "Open tasks"), stat(c.late, "Late", "Late", n(c.late) ? "warn" : ""), stat(c.stale, "Stale"),
      stat(c.due_today, "Due today"), stat(c.booked, "Booked time", "Booked times"), stat(c.meetings_today, "Meeting today", "Meetings today"));
    $("#open-n").textContent = `${n(c.open)} open`;
    $("#board").style.setProperty("--cols", 1);
    $("#board").replaceChildren(bucket("Open tasks", "#1e6cff", open, "sign in to see the times"));
    $("#board2").replaceChildren();
    renderMail();
  }
  function renderMail() {
    const outlook = (S.connections || []).find((c) => c.id === "outlook");
    // On the public site mail items carry no subject or sender: headline only.
    $("#mail").replaceChildren(...(S.mail.length ? S.mail.slice(0, 12).map(mailRow)
      : [h("div", { class: "empty" }, outlook && outlook.status !== "ok" ? (outlook.detail || "Outlook isn't connected.") : "No new mail that needs me.")]));
    $("#foot").replaceChildren(...(S.connections || []).map((c) => h("span", {}, `${c.name}: `, h("span", { class: c.status === "ok" ? "on" : "off" }, c.status === "ok" ? "connected" : "not connected"))));
  }

  const day = dayPanel($("#day"), { agent: "guardian" });
  live({ onEvents: () => day.refresh(), onState: (a) => { if (!a || a === "guardian") load(); } });
  load();
  poll(load, CLOUD ? 60000 : 15000);
})();
