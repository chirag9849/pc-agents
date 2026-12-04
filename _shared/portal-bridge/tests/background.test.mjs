// background.js wired to a fake `chrome` API: tabs, scripting, storage, alarms, messages (Outlook edition).
// Checks the tab handling that unit tests of lib.js/core.js can't reach: op "mail" reads the Outlook list in its
// own hidden tab, a tab sent off to Microsoft sign-in means "needs sign-in", op "mailpin" clicks only one row's pin
// toggle, op "calendar" reads two weeks and only clicks "Go to next week", every bridge tab is inactive and closed,
// the user's own tab is never scripted or closed, tabs left by a stopped worker are cleaned up on start, and jobs
// for other ops or other sites are refused without opening a tab.
import { test, before } from "node:test";
import assert from "node:assert/strict";

/* ------------------------------------------------------------------ a tiny fake browser */

const store = { browser_hint: "Brave", ports: [8781, 8790] };   // 8790: an agent that isn't running
const session = { own_tabs: [55] };              // an orphan from a "previous worker"
const alarms = {};
const listeners = { installed: [], startup: [], alarm: [], message: [] };
const tabs = new Map();                           // id -> {id, active, page, status, born}
const log = { created: [], removed: [], scripted: [], posted: [] };
let nextId = 100;

// The user's own tab and an orphaned bridge tab already exist.
tabs.set(1, { id: 1, active: true, page: "https://example.com/", status: "complete", born: 0 });
tabs.set(55, { id: 55, active: false, page: "https://outlook.cloud.microsoft/mail/?sui-bridge=1", status: "complete", born: 0 });

/** What a URL "shows" in a tab after `t` ms. offPortal = redirected to Microsoft sign-in. */
function site(url, t) {
  if (url.startsWith("https://outlook.")) {                  // the bridge opens Outlook with its marker
    assert.ok(url.endsWith("/mail/?sui-bridge=1") || url.endsWith("/calendar/view/week?sui-bridge=1"),
      "an Outlook tab must carry the sui-bridge marker: " + url);
    url = url.replace("?sui-bridge=1", "");
  }
  if (url === "https://outlook.office.com/mail/") return { offPortal: true };       // signed out: Microsoft sign-in
  if (url === "https://outlook.cloud.microsoft/mail/") {
    return t < 300 ? { text: "Outlook", html: "<main></main>" }
      : { text: "Inbox Jane Doe Interview slot", html: "<main>Inbox</main>", mail: [mailOption()] };
  }
  if (url === "https://outlook.cloud.microsoft/calendar/view/week") {      // op "calendar"
    return t < 300 ? { text: "Outlook", html: "<main></main>" } : { text: "Calendar FINC-A", html: "<main>Calendar</main>", cal: true };
  }
  return { text: "Some page", html: "<main>page</main>" };
}

const calState = { week: 0, clicks: [] };               // the week view (op "calendar")
const CAL_WEEKS = [
  ["FINC-A, 08:00 to 10:00, Monday, November 23, 2026, By timetable@school.example, Tentative",
    "MKTG-A, 10:15 to 12:15, Tuesday, November 24, 2026, Room 6, By timetable@school.example, Tentative"],
  ["ACCT-A, 08:00 to 10:00, Tuesday, December 01, 2026, Room 6, By timetable@school.example, Tentative"],
];

function calButtons(sel) {
  if (sel === "button[aria-label]") {
    return [{ getAttribute: (a) => (a === "aria-label" ? `Go to next week ${calState.week}` : null),
      click() { calState.clicks.push("next"); calState.week++; } }];
  }
  return [{ getAttribute: (a) => (a === "aria-label" ? "21:00 to 21:30, Monday, November 23, 2026, Outside of working hours" : null),
    click() { throw new Error("must never click a time slot"); } },
  ...(CAL_WEEKS[calState.week] || []).map((l) => ({ getAttribute: (a) => (a === "aria-label" ? l : null),
    click() { throw new Error("must never click an event"); } }))];
}

const pinState = { pinned: false, clicks: 0 };          // the row's pin toggle (op "mailpin")
function mailOption() {
  const toggle = {
    getAttribute: (a) => (a === "title" ? (pinState.pinned ? "Unpin" : "Keep this message at the top of your folder") : null),
    click() { pinState.clicks++; pinState.pinned = !pinState.pinned; },
  };
  const other = (t) => ({ getAttribute: (a) => (a === "title" ? t : null), click() { throw new Error("clicked " + t); } });
  return {
    innerText: "JD\nJane Doe\nInterview slot confirmed\n10:42\nYour slot is Friday 11:00",
    getAttribute: (a) => (a === "data-convid" ? "c1" : a === "aria-label" ? "Unread Jane Doe Interview slot confirmed" : null),
    querySelectorAll: (sel) => (/button/.test(sel) ? [other("Mark as unread"), other("Flag this message"), toggle]
      : [{ getAttribute: () => "jane@example.com" }]),
    click() { throw new Error("must never click a message"); },
  };
}

const pick = (obj, keys) => {
  if (keys == null) return structuredClone(obj);
  const out = {};
  for (const k of [].concat(keys)) if (k in obj) out[k] = structuredClone(obj[k]);
  return out;
};

function tabView(t) {
  const shown = site(t.page, Date.now() - t.born);
  // No "tabs" permission: the address is hidden once the tab is off the Outlook hosts.
  return { id: t.id, active: t.active, status: Date.now() - t.born > 80 ? "complete" : "loading",
    url: shown.offPortal ? undefined : t.page, pendingUrl: undefined };
}

globalThis.chrome = {
  runtime: {
    id: "bridge-ext",
    getPlatformInfo: async () => ({ os: "win" }),
    onInstalled: { addListener: (f) => listeners.installed.push(f) },
    onStartup: { addListener: (f) => listeners.startup.push(f) },
    onMessage: { addListener: (f) => listeners.message.push(f) },
  },
  alarms: {
    get: async (n) => alarms[n],
    create: async (n, o) => { alarms[n] = o; },
    onAlarm: { addListener: (f) => listeners.alarm.push(f) },
  },
  storage: {
    local: { get: async (k) => pick(store, k), set: async (o) => { Object.assign(store, structuredClone(o)); } },
    session: { get: async (k) => pick(session, k), set: async (o) => { Object.assign(session, structuredClone(o)); } },
  },
  tabs: {
    create: async ({ url, active }) => {
      const t = { id: nextId++, active: !!active, page: url, born: Date.now() };
      tabs.set(t.id, t);
      log.created.push({ id: t.id, url, active: !!active });
      return tabView(t);
    },
    get: async (id) => { const t = tabs.get(id); if (!t) throw new Error("No tab with id"); return tabView(t); },
    remove: async (id) => { if (!tabs.delete(id)) throw new Error("No tab with id"); log.removed.push(id); },
    update: async (id) => tabView(tabs.get(id)),
  },
  windows: { create: async () => { throw new Error("not expected"); } },   // mail reads use a hidden tab, never a window
  scripting: {
    executeScript: async ({ target: { tabId }, func, args = [], world }) => {
      log.scripted.push({ tabId, fn: func.name, world });
      const t = tabs.get(tabId);
      if (!t) throw new Error("No tab with id");
      const shown = site(t.page, Date.now() - t.born);
      if (shown.offPortal) throw new Error("Cannot access contents of the page");   // no host permission there
      const document = {
        body: { innerText: shown.text, outerHTML: `<body>${shown.html}</body>` }, title: "Outlook", documentElement: null,
        querySelector: (s) => (s === "main" ? { outerHTML: shown.html }
          : s === '[role="option"][data-convid]' ? (shown.mail ? shown.mail[0] : null)
          : s === '[role="main"][aria-label*="calendar view" i]' ? (shown.cal ? {} : null) : null),
        querySelectorAll: (s) => (s === '[role="option"][data-convid]' ? shown.mail || []
          : shown.cal && (s === '[role="button"][aria-label]' || s === "button[aria-label]") ? calButtons(s) : []),
      };
      // Rebuild the function from its source text with this tab's own globals (like the isolated world).
      const noFetch = async () => { throw new Error("an injected bridge function must not fetch"); };
      const fn = new Function("fetch", "document", "location", `return (${func.toString()})`)(noFetch, document, { href: t.page });
      return [{ result: await fn(...args) }];
    },
  },
};

/* ------------------------------------------------------------------ the agent on 8781 */

const J = (id, op, url, o = {}) => ({ id, op, url, method: "GET", headers: {}, body: null, as: "text", wait_for: null, timeout_s: 20, ...o });
const JOBS = [
  J("j_mail", "mail", "https://outlook.cloud.microsoft/mail/"),
  J("j_mailout", "mail", "https://outlook.office.com/mail/", { timeout_s: 5 }),
  J("j_pin", "mailpin", "https://outlook.cloud.microsoft/mail/", { args: { conv: "c1", pin: true } }),
  J("j_cal", "calendar", "https://outlook.cloud.microsoft/calendar/view/week", { timeout_s: 30, args: { weeks: 2 } }),
  J("j_fetch", "fetch", "https://outlook.cloud.microsoft/owa/service.svc"),
  J("j_foreign", "mail", "https://example.com/mail/"),
];
let handedOut = false;

globalThis.fetch = async (url, init = {}) => {
  const u = new URL(url);
  if (u.hostname === "127.0.0.1") {
    if (u.port !== "8781") throw new TypeError("Failed to fetch");                // 8790 is offline
    if (init.method === "GET") {
      const jobs = handedOut ? [] : JOBS;
      handedOut = true;
      return new Response(JSON.stringify({ agent: "guardian", jobs }), { status: 200 });
    }
    log.posted.push({ path: u.pathname, body: JSON.parse(init.body), credentials: init.credentials });
    return new Response('{"ok":true}', { status: 200 });
  }
  throw new TypeError("the service worker never fetches a site: " + url);
};

let summary;
before(async () => {
  await import("../background.js");
  summary = await new Promise((resolve) => listeners.message[0]({ type: "poll" }, { id: "bridge-ext" }, resolve));
});

const result = (id) => log.posted.find((p) => p.path === "/bridge/result" && p.body.id === id)?.body;

test("listeners and the 1-minute alarm are set up", () => {
  assert.equal(listeners.alarm.length, 1);
  assert.equal(listeners.message.length, 1);
  assert.equal(Object.values(alarms)[0].periodInMinutes, 1);
});

test("poll answered the popup", () => {
  assert.equal(summary.ok, true);
  assert.equal(summary.summary.jobs, 6);
  assert.equal(summary.summary.agents, 1);
});

test("mail: reads the Outlook list in its own tab, rows only", () => {
  const r = result("j_mail");
  assert.equal(r.ok, true, r.error);
  assert.equal(r.signed_in, true);
  assert.equal(r.final_url, "https://outlook.cloud.microsoft/");
  const body = JSON.parse(r.body);
  assert.deepEqual(Object.keys(body), ["rows", "boxes", "url"]);
  assert.equal(body.boxes, 1);
  assert.equal(body.rows.length, 1);
  assert.equal(body.rows[0].sender, "Jane Doe");
  assert.equal(body.rows[0].subject, "Interview slot confirmed");
  assert.equal(body.rows[0].unread, true);
  assert.doesNotMatch(r.body, /<main/);
  // a normal hidden tab (never a window), opened with the marker hidden_draw.js looks for
  const tab = log.created.find((c) => c.url === "https://outlook.cloud.microsoft/mail/?sui-bridge=1");
  assert.ok(tab && tab.active === false);
  assert.ok(log.scripted.some((s) => s.tabId === tab.id && s.fn === "mailRows"));
  assert.ok(store.state.portals["outlook.cloud.microsoft"].last_read);   // one Outlook row (j_mailout, later, sets signed_in false)
});

test("mail: a tab sent to Microsoft sign-in means needs sign-in", () => {
  const r = result("j_mailout");
  assert.equal(r.ok, false);
  assert.equal(r.signed_in, false);
  assert.equal(r.error, "needs sign-in");
  assert.equal(r.body, "");
});

test("mailpin: clicks only that row's pin toggle, once, in its own hidden tab", () => {
  const r = result("j_pin");
  assert.equal(r.ok, true, r.error);
  assert.equal(r.signed_in, true);
  assert.deepEqual(JSON.parse(r.body), { done: true, found: true, state: "pinned" });
  assert.equal(pinState.clicks, 1);
  assert.equal(pinState.pinned, true);
  const pinTabs = log.scripted.filter((s) => s.fn === "mailPin");
  assert.equal(pinTabs.length, 1);
  assert.ok(!log.scripted.some((s) => s.tabId === pinTabs[0].tabId && /mailRows/.test(s.fn)));
  const tab = log.created.find((c) => c.id === pinTabs[0].tabId);
  assert.equal(tab.url, "https://outlook.cloud.microsoft/mail/?sui-bridge=1");
});

test("calendar: reads two weeks in its own hidden tab, events only, the only click is next week", () => {
  const r = result("j_cal");
  assert.equal(r.ok, true, r.error);
  assert.equal(r.signed_in, true);
  const body = JSON.parse(r.body);
  assert.deepEqual(body.events.map((e) => [e.title, e.start, e.location]), [
    ["FINC-A", "2026-11-23T08:00:00+05:30", ""], ["MKTG-A", "2026-11-24T10:15:00+05:30", "Room 6"],
    ["ACCT-A", "2026-12-01T08:00:00+05:30", "Room 6"]]);
  assert.equal(body.weeks, 2);
  assert.deepEqual(calState.clicks, ["next"]);
  assert.doesNotMatch(r.body, /<main|Calendar Finance/);
  const tab = log.created.find((c) => c.url === "https://outlook.cloud.microsoft/calendar/view/week?sui-bridge=1");
  assert.ok(tab && tab.active === false);
  assert.ok(log.scripted.some((s) => s.tabId === tab.id && s.fn === "calendarLabels"));
  assert.ok(!log.scripted.some((s) => s.tabId === tab.id && /mailRows|mailPin/.test(s.fn)));
});

test("other ops and other sites are refused without opening a tab", () => {
  for (const id of ["j_fetch", "j_foreign"]) {
    const r = result(id);
    assert.equal(r.ok, false);
    assert.match(r.error, /^refused: (op|host) not allowed/);
    assert.equal(r.body, "");
  }
  assert.ok(log.created.every((c) => c.url.startsWith("https://outlook.") && c.url.endsWith("?sui-bridge=1")));
  assert.equal(log.created.length, 4);                // mail, mailout, pin, cal: one hidden tab each
});

test("the saved port list is kept as it is", () => {
  assert.deepEqual(store.ports, [8781, 8790]);
  assert.equal(store.state.agents[8790].reachable, false);
});

test("every bridge tab was inactive and is closed again; the user's tab is untouched", () => {
  assert.ok(log.created.every((c) => c.active === false));
  for (const c of log.created) assert.ok(log.removed.includes(c.id), `tab ${c.id} not closed`);
  assert.ok(!log.removed.includes(1));
  assert.ok(log.scripted.every((s) => s.tabId !== 1 && s.world === "ISOLATED"));
  assert.deepEqual([...tabs.keys()], [1]);
});

test("an orphan tab from a stopped worker was closed on start", () => {
  assert.ok(log.removed.includes(55));
  assert.deepEqual(session.own_tabs, []);
});

test("hello and saved state", () => {
  const hello = log.posted.find((p) => p.path === "/bridge/hello").body;
  assert.equal(hello.browser, "Brave");
  assert.deepEqual(Object.keys(hello.portals), ["outlook.cloud.microsoft"]);
  assert.ok(log.posted.every((p) => p.credentials === "omit"));
  assert.equal(store.state.polling, false);
  assert.equal(store.state.agents[8781].reachable, true);
  assert.equal(store.state.agents[8781].agent, "guardian");
  assert.equal(store.state.portals["outlook.cloud.microsoft"].last_read != null, true);
});
