// op "calendar" (1.4.0): read-only Outlook calendar week view. Run from the portal-bridge folder:
//   node --test tests/*.test.mjs
// Checks the job rules, the label parser against labels in Outlook's formats (tests/fixtures), calendarLabels on a
// fake week view (its only click is "Go to next week"), and core's result shape (events only, no page text).
import { test, describe, afterEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  validateJob, parseEventLabel, parseCalendar, calendarLabels, CAL_URLS, CAL_READY_SELECTOR, OUTLOOK_OPS, MAIL_OPS,
  isAllowedUrl, stateHost, CONTRACT_FIELDS,
} from "../lib.js";
import { runJob } from "../core.js";

const FIX = JSON.parse(readFileSync(new URL("./fixtures/outlook_calendar_labels.json", import.meta.url), "utf8")).labels;
const cjob = (o = {}) => ({ id: "c1", op: "calendar", url: "https://outlook.cloud.microsoft/calendar/view/week", ...o });
function refusedWith(o, re) {
  const v = validateJob(o);
  assert.equal(v.ok, false, `expected refusal for ${JSON.stringify(o).slice(0, 160)}`);
  if (re) assert.match(v.reason, re);
}

describe("calendar job rules", () => {
  test("only the week view on the two Outlook hosts, GET, weeks 1-3 (default 2)", () => {
    assert.deepEqual([...CAL_URLS], ["https://outlook.cloud.microsoft/calendar/view/week", "https://outlook.office.com/calendar/view/week"]);
    assert.deepEqual([...OUTLOOK_OPS], ["mail", "mailpin", "calendar"]);
    assert.deepEqual([...MAIL_OPS], ["mail", "mailpin"]);
    for (const url of CAL_URLS) {
      const v = validateJob(cjob({ url }));
      assert.equal(v.ok, true, v.reason);
      assert.equal(v.job.method, "GET");
      assert.deepEqual(v.job.args, { weeks: 2 });
    }
    assert.deepEqual(validateJob(cjob({ args: { weeks: 1 } })).job.args, { weeks: 1 });
    assert.deepEqual(validateJob(cjob({ args: { weeks: 3 } })).job.args, { weeks: 3 });
    assert.equal(stateHost(cjob()), "outlook.cloud.microsoft");
    assert.equal(isAllowedUrl("https://outlook.cloud.microsoft/calendar/view/workweek"), true);
    assert.equal(isAllowedUrl("https://login.microsoftonline.com/x"), false);
  });

  test("refused: other Outlook pages, the mail page, other sites, POST, bad args", () => {
    for (const url of ["https://outlook.cloud.microsoft/calendar/", "https://outlook.cloud.microsoft/calendar/view/week?x=1",
      "https://outlook.cloud.microsoft/calendar/deeplink/compose", "https://outlook.cloud.microsoft/calendar/item/AAMk",
      "https://outlook.cloud.microsoft/mail/", "https://outlook.office365.com/calendar/view/week", "http://outlook.cloud.microsoft/calendar/view/week"]) {
      refusedWith(cjob({ url }));
    }
    refusedWith(cjob({ url: "https://outlook.cloud.microsoft/mail/" }), /calendar only opens/);
    refusedWith(cjob({ url: "https://example.com/" }), /host not allowed/);
    refusedWith(cjob({ method: "POST", body: "[]" }), /calendar is GET only/);
    refusedWith(cjob({ args: { weeks: 9 } }), /weeks must be/);
    refusedWith(cjob({ args: { weeks: "2" } }), /weeks must be/);
    refusedWith(cjob({ args: { weeks: 2, accept: true } }), /arg not allowed: accept/);
    refusedWith(cjob({ args: [2] }), /args must be/);
    // the calendar page is never readable with the other ops, nor the calendar URL with mail ops
    for (const op of ["fetch", "render", "signin"]) refusedWith(cjob({ op }), /op not allowed/);
    refusedWith(cjob({ op: "mail" }), /mail only opens/);
  });
});

describe("parseEventLabel / parseCalendar (labels in Outlook's formats)", () => {
  test("timetable classes: title, times at +05:30, location, organizer, show-as", () => {
    assert.deepEqual(parseEventLabel(FIX[2]), { title: "MKTG-A", start: "2026-11-24T10:15:00+05:30", end: "2026-11-24T12:15:00+05:30",
      all_day: false, location: "Room 6", organizer: "timetable@school.example", show_as: "tentative" });
    assert.deepEqual(parseEventLabel(FIX[0]), { title: "FINC-A", start: "2026-11-23T08:00:00+05:30", end: "2026-11-23T10:00:00+05:30",
      all_day: false, location: "", organizer: "timetable@school.example", show_as: "tentative" });
    assert.equal(parseEventLabel(FIX[5]).location, "Room 3B");
    assert.equal(parseEventLabel(FIX[9]).start, "2026-12-01T08:00:00+05:30");
  });

  test("commas inside a title, icons, multi-day, 12-hour, day-first, all-day, past midnight", () => {
    const iv = parseEventLabel(FIX[10]);
    assert.equal(iv.title, "Interview :- Example Co (Design, Research)");
    assert.equal(iv.organizer, "A Recruiter");
    const fl = parseEventLabel(FIX[11]);
    assert.deepEqual([fl.title, fl.start, fl.end, fl.show_as, fl.location],
      ["Example Air flight 123 to Springfield (ABC123)", "2026-08-30T23:00:00+05:30", "2026-08-31T00:35:00+05:30", "busy", ""]);
    const ts = parseEventLabel(FIX[15]);
    assert.deepEqual([ts.start, ts.end, ts.location], ["2026-11-23T09:00:00+05:30", "2026-11-23T12:30:00+05:30", "Room 4"]);
    const ad = parseEventLabel(FIX[16]);
    assert.deepEqual([ad.title, ad.all_day, ad.start, ad.end, ad.show_as], ["Diwali", true, "2026-11-23T00:00:00+05:30", "2026-11-24T00:00:00+05:30", "free"]);
    assert.equal(parseEventLabel(FIX[17]).show_as, "cancelled");
    assert.equal(parseEventLabel(FIX[18]).end, "2026-11-28T00:15:00+05:30");
  });

  test("non-events give null", () => {
    for (const l of [FIX[13], FIX[14], "", "Calendar", "Go to next week 30 November – 06 December, 2026", null, 42, "x".repeat(1200)]) {
      assert.equal(parseEventLabel(l), null, String(l).slice(0, 60));
    }
  });

  test("parseCalendar: events only, no duplicates, no cancelled, sorted", () => {
    const ev = parseCalendar(FIX);
    assert.equal(ev.length, 15);                     // 19 labels - 1 duplicate - 1 empty slot - 1 date picker - 1 cancelled
    assert.equal(ev.filter((e) => e.title === "MKTG-A" && e.start === "2026-11-24T10:15:00+05:30").length, 1);
    assert.ok(!ev.some((e) => e.show_as === "cancelled"));
    assert.deepEqual(ev.map((e) => e.start), [...ev.map((e) => e.start)].sort());
    assert.equal(ev[0].title, "Example Air flight 123 to Springfield (ABC123)");
    assert.deepEqual(parseCalendar("nope"), []);
  });
});

describe("calendarLabels on a fake Outlook week view", () => {
  afterEach(() => { delete globalThis.document; delete globalThis.location; });

  function fakeWeekView(weeks) {
    const log = { clicks: [] };
    let w = 0;
    const btn = (label) => ({ getAttribute: (a) => (a === "aria-label" ? label : null), click() { log.clicks.push(label); throw new Error("clicked " + label); } });
    globalThis.location = { href: "https://outlook.cloud.microsoft/calendar/view/week?sui-bridge=1" };
    globalThis.document = {
      querySelectorAll(sel) {
        if (sel === '[role="button"][aria-label]') {
          return [btn("Skip to main content"), btn("21:00 to 21:30, Monday, November 23, 2026, Outside of working hours"),
            ...(weeks[w] || []).map((l) => ({ getAttribute: (a) => (a === "aria-label" ? l : null), click() { log.clicks.push("EVENT " + l); throw new Error("must never click an event"); } }))];
        }
        if (sel === "button[aria-label]") {
          const next = { getAttribute: (a) => (a === "aria-label" ? `Go to next week ${w}` : null), click() { log.clicks.push("next"); w++; } };
          return [btn("Go to previous week"), btn("New event"), next];
        }
        return [];
      },
    };
    return log;
  }

  test("reads this week and the next; the only click is Go to next week", async () => {
    const log = fakeWeekView([FIX.slice(0, 4), FIX.slice(8, 10)]);
    const out = await calendarLabels({ weeks: 2, step_ms: 1, switch_ms: 1 });
    assert.equal(out.weeks, 2);
    assert.deepEqual(log.clicks, ["next"]);
    assert.deepEqual(out.labels, [...FIX.slice(0, 4), ...FIX.slice(8, 10)]);   // the empty slot and buttons are skipped
    assert.match(out.url, /calendar\/view\/week/);
  });

  test("one week: no click at all", async () => {
    const log = fakeWeekView([FIX.slice(0, 2)]);
    const out = await calendarLabels({ weeks: 1, step_ms: 1, switch_ms: 1 });
    assert.deepEqual(log.clicks, []);
    assert.equal(out.labels.length, 2);
  });

  test("self-contained (safe to inject)", () => {
    const rebuilt = new Function(`return (${calendarLabels.toString()})`)();
    assert.equal(typeof rebuilt, "function");
    assert.doesNotMatch(calendarLabels.toString(), /\b(validateJob|parseEventLabel|CAL_URLS|CAL_READY_SELECTOR|import)\b/);
    assert.match(CAL_READY_SELECTOR, /calendar view/);
  });
});

describe("core: calendar result", () => {
  const NOW = new Date("2026-11-23T02:00:00Z");
  const job = { id: "c_1", op: "calendar", url: "https://outlook.cloud.microsoft/calendar/view/week", method: "GET", headers: {},
    body: null, as: "text", wait_for: null, timeout_s: 150, args: { weeks: 2 } };
  const deps = (r) => ({ now: () => NOW, calendar: async (j) => { deps.last = j; return r; } });

  test("events only (parsed from the labels), never page text", async () => {
    const r = await runJob(job, deps({ cal: { labels: FIX, weeks: 2, url: "https://outlook.cloud.microsoft/calendar/view/week?sui-bridge=1" },
      url: "https://outlook.cloud.microsoft/calendar/view/week", text: "PAGE TEXT", html: "<main/>" }));
    assert.deepEqual(Object.keys(r), [...CONTRACT_FIELDS]);
    assert.equal(r.ok, true, r.error);
    assert.equal(r.signed_in, true);
    const body = JSON.parse(r.body);
    assert.deepEqual(Object.keys(body), ["events", "weeks", "url"]);
    assert.equal(body.events.length, 15);
    assert.equal(body.weeks, 2);
    assert.equal(body.url, "https://outlook.cloud.microsoft/");
    assert.doesNotMatch(r.body, /PAGE TEXT|<main/);
    assert.deepEqual(Object.keys(body.events[0]), ["title", "start", "end", "all_day", "location", "organizer", "show_as"]);
  });

  test("signed out, timeout, errors, old bridge", async () => {
    let r = await runJob(job, deps({ left_portal: true }));
    assert.deepEqual([r.ok, r.signed_in, r.error], [false, false, "needs sign-in"]);
    r = await runJob(job, deps({ timed_out: true, final_url: "https://outlook.cloud.microsoft/calendar/view/week" }));
    assert.deepEqual([r.ok, r.signed_in, r.error], [false, true, "timeout: the calendar did not appear"]);
    r = await runJob(job, { now: () => NOW });
    assert.match(r.error, /can't read the calendar/);
  });
});
