// Unit tests for lib.js (Outlook edition). Run from the portal-bridge folder:  node --test tests/*.test.mjs
import { test, describe, afterEach } from "node:test";
import assert from "node:assert/strict";
import {
  validateJob, checkUrl, filterHeaders, isoKolkata, makeResult, refusedResult, publicUrl, nextPortalState,
  buildHello, parsePorts, agentLabel, pageProbe, CONTRACT_FIELDS, MAIL_HOSTS, MAIL_URLS, CAL_URLS, DEFAULT_PORTS,
  VERSION, OUTLOOK_OPS, isMailUrl, isAllowedUrl, stateHost, mailRows, mailPin, calendarLabels, MAIL_OPS,
} from "../lib.js";

const mjob = (o = {}) => ({ id: "m1", op: "mail", url: "https://outlook.cloud.microsoft/mail/", ...o });

function refusedWith(o, re) {
  const v = validateJob(o);
  assert.equal(v.ok, false, `expected refusal for ${JSON.stringify(o).slice(0, 160)}`);
  if (re) assert.match(v.reason, re);
}

describe("urls and hosts", () => {
  test("accepts https on the two Outlook hosts only", () => {
    for (const h of MAIL_HOSTS) assert.equal(checkUrl(`https://${h}/mail/`).ok, true, h);
    assert.deepEqual(checkUrl("https://outlook.office.com/mail/").host, "outlook.office.com");
  });
  test("refuses other schemes, hosts, look-alikes, ports and credentials", () => {
    for (const u of ["http://outlook.cloud.microsoft/mail/", "ftp://outlook.cloud.microsoft/", "javascript:alert(1)",
      "https://outlook.cloud.microsoft.evil.com/mail/", "https://evil.com/outlook.cloud.microsoft/", "https://outlook.office365.com/mail/",
      "https://login.microsoftonline.com/", "https://me:pw@outlook.cloud.microsoft/mail/", "https://outlook.cloud.microsoft:8443/mail/",
      "https://example.com/", "", null, 42, "not a url", "https://outlook.cloud.microsoft/" + "a".repeat(5000)]) {
      assert.equal(checkUrl(u).ok, false, String(u).slice(0, 60));
    }
  });
});

describe("job shape", () => {
  test("normalises and keeps only known fields", () => {
    const v = validateJob(mjob({ extra: "x", cookies: "y", method: "get" }));
    assert.equal(v.ok, true, v.reason);
    assert.deepEqual(Object.keys(v.job), ["id", "op", "url", "host", "method", "headers", "body", "as", "wait_for", "timeout_s"]);
    assert.equal(v.job.method, "GET");
    assert.equal(v.job.host, "outlook.cloud.microsoft");
  });
  test("defaults and clamps", () => {
    assert.equal(validateJob(mjob()).job.timeout_s, 30);
    assert.equal(validateJob(mjob({ timeout_s: 1 })).job.timeout_s, 5);
    assert.equal(validateJob(mjob({ timeout_s: 9999 })).job.timeout_s, 180);
    assert.equal(validateJob(mjob()).job.as, "text");
  });
  test("refuses bad ids, ops, as and wait_for", () => {
    refusedWith(mjob({ id: "" }), /bad job id/);
    refusedWith(mjob({ id: "a b" }), /bad job id/);
    refusedWith(null, /not an object/);
    refusedWith([], /not an object/);
    assert.deepEqual([...OUTLOOK_OPS], ["mail", "mailpin", "calendar"]);
    for (const op of ["fetch", "render", "signin", "post", "delete", "send", undefined, ""]) refusedWith(mjob({ op }), /op not allowed/);
    refusedWith(mjob({ as: "base64" }), /as not allowed/);
    refusedWith(mjob({ wait_for: "x".repeat(301) }), /wait_for/);
    refusedWith(mjob({ wait_for: 5 }), /wait_for/);
  });
  test("other sites are refused for every op", () => {
    for (const op of OUTLOOK_OPS) {
      for (const url of ["https://example.com/", "https://example.org/mail/", "https://login.microsoftonline.com/common/oauth2/authorize"]) {
        refusedWith({ id: "x1", op, url, args: op === "mailpin" ? { conv: "c1", pin: true } : undefined }, /host not allowed/);
      }
    }
  });
});


describe("headers", () => {
  test("allowlist, case-insensitive, canonical names", () => {
    const r = filterHeaders({ "content-type": "application/json", ACCEPT: "application/json", "X-Requested-With": "XMLHttpRequest" });
    assert.deepEqual(r, { ok: true, headers: { "Content-Type": "application/json", Accept: "application/json", "X-Requested-With": "XMLHttpRequest" } });
    assert.deepEqual(filterHeaders(null), { ok: true, headers: {} });
  });
  test("refuses auth, cookies and anything else", () => {
    for (const h of ["Authorization", "Cookie", "cookie", "X-CSRF-Token", "Origin", "Referer", "Set-Cookie", "Proxy-Authorization"]) {
      assert.equal(filterHeaders({ [h]: "x" }).ok, false, h);
      refusedWith(mjob({ headers: { [h]: "x" } }), /header not allowed/);
    }
    assert.equal(filterHeaders({ Accept: "a\r\nCookie: x" }).ok, false);
    assert.equal(filterHeaders({ Accept: 5 }).ok, false);
    assert.equal(filterHeaders(["Accept"]).ok, false);
  });
});

describe("results", () => {
  test("isoKolkata is +05:30 wall time", () => {
    assert.equal(isoKolkata(new Date("2026-11-19T09:50:00Z")), "2026-11-19T15:20:00+05:30");
    assert.equal(isoKolkata(new Date("2026-12-31T20:00:00Z")), "2027-01-01T01:30:00+05:30");
  });
  test("makeResult has exactly the contract fields and types", () => {
    const r = makeResult({ id: "j_1", ok: true, status: 200, body: "x", cookies: "nope", headers: { a: 1 }, signed_in: "yes" });
    assert.deepEqual(Object.keys(r), [...CONTRACT_FIELDS]);
    assert.equal(r.signed_in, null);
    assert.equal(r.encoding, "text");
    assert.match(r.fetched_at, /\+05:30$/);
    const bad = refusedResult("j_2", "host not allowed: x");
    assert.equal(bad.ok, false);
    assert.equal(bad.error, "refused: host not allowed: x");
    assert.equal(bad.body, "");
    assert.equal(bad.final_url, "");
  });
  test("publicUrl cuts every URL to its origin", () => {
    assert.equal(publicUrl("https://outlook.cloud.microsoft/mail/inbox/id/AAQk?x=1"), "https://outlook.cloud.microsoft/");
    assert.equal(publicUrl("https://login.microsoftonline.com/common/oauth2?login_hint=me%40example.com"), "https://login.microsoftonline.com/");
    assert.equal(publicUrl(""), "");
    assert.equal(publicUrl("nope"), "");
  });
  test("portal state keeps the last definite sign-in answer", () => {
    let s = nextPortalState(undefined, { ok: true, signed_in: true, fetched_at: "t1", error: null });
    assert.deepEqual(s, { signed_in: true, checked_at: "t1", last_read: "t1", last_error: null });
    s = nextPortalState(s, { ok: false, signed_in: null, fetched_at: "t2", error: "http 500" });
    assert.equal(s.signed_in, true);
    assert.equal(s.checked_at, "t1");
    assert.equal(s.last_error, "http 500");
    s = nextPortalState(s, { ok: false, signed_in: false, fetched_at: "t3", error: "needs sign-in" });
    assert.equal(s.signed_in, false);
    assert.equal(s.checked_at, "t3");
    assert.equal(s.last_read, "t1");
  });
  test("hello matches the contract", () => {
    const h = buildHello({ "outlook.cloud.microsoft": { signed_in: true, checked_at: "t", last_read: "t" }, "example.com": { signed_in: true } }, "Brave");
    assert.equal(VERSION, "1.4.0");
    assert.deepEqual(h, { client: "portal-bridge", version: "1.4.0", browser: "Brave", portals: {
      "outlook.cloud.microsoft": { signed_in: true, checked_at: "t" } } });
    assert.deepEqual(buildHello().portals, { "outlook.cloud.microsoft": { signed_in: null, checked_at: null } });
  });
});

describe("options helpers", () => {
  test("parsePorts", () => {
    assert.deepEqual(parsePorts([8782, "8783", 8782]), { ok: true, ports: [8782, 8783] });
    assert.deepEqual(parsePorts("8782, 8783 8784"), { ok: true, ports: [8782, 8783, 8784] });
    assert.equal(parsePorts([80]).ok, false);
    assert.equal(parsePorts(["87.5"]).ok, false);
    assert.equal(parsePorts([70000]).ok, false);
    assert.equal(parsePorts([1, 2].map((_, i) => 9000 + i).concat([9002, 9003, 9004, 9005, 9006, 9007, 9008])).ok, false);
  });
  test("agentLabel", () => {
    assert.equal(agentLabel("guardian", 9000), "Guardian");
    assert.equal(agentLabel("", 8781), "Guardian");
    assert.equal(agentLabel("other", 9000), "other");
    assert.equal(agentLabel("", 9999), "Agent on 9999");
  });
});

/* ---------------------------------------------------------------- runFetch with a fake fetch */

describe("injected functions", () => {
  test("pageProbe, mailRows, mailPin and calendarLabels are self-contained (safe to inject)", () => {
    for (const f of [pageProbe, mailRows, mailPin, calendarLabels]) {
      // Rebuild from source text alone, as chrome.scripting does; it must not need module scope.
      const rebuilt = new Function(`return (${f.toString()})`)();
      assert.equal(typeof rebuilt, "function");
      assert.doesNotMatch(f.toString(), /\b(validateJob|checkUrl|MAIL_HOSTS|MAIL_URLS|MAIL_LIST_SELECTOR|CONTRACT_FIELDS|import)\b/);
    }
  });
});

/* ------------------------------------------------------- pageProbe on a tiny fake DOM */

describe("pageProbe", () => {
  afterEach(() => { delete globalThis.document; delete globalThis.location; });
  function fakeDom({ text, password = false }) {
    const body = { innerText: text };
    globalThis.location = { href: "https://outlook.cloud.microsoft/mail/" };
    globalThis.document = {
      body, visibilityState: "visible",
      querySelector(sel) {
        if (sel.startsWith("input[type=")) return password ? {} : null;
        if (sel === ".ready") return {};
        if (sel === "((") throw new SyntaxError("bad selector");
        return null;
      },
    };
  }
  test("pageProbe: hash changes with text, finds wait_for, flags bad selectors", () => {
    fakeDom({ text: "one" });
    const a = pageProbe(".ready");
    assert.equal(a.found, true);
    fakeDom({ text: "two" });
    const b = pageProbe(null);
    assert.notEqual(a.hash, b.hash);
    assert.equal(b.found, false);
    assert.equal(pageProbe("((").bad_selector, true);
  });
  test("pageProbe flags a password field", () => {
    fakeDom({ text: "x", password: true });
    assert.equal(pageProbe(null).has_password, true);
  });
});


describe("mail op", () => {
  test("accepted only on the two exact Outlook inbox URLs, GET only", () => {
    assert.deepEqual([...MAIL_URLS], ["https://outlook.cloud.microsoft/mail/", "https://outlook.office.com/mail/"]);
    assert.deepEqual([...MAIL_HOSTS], ["outlook.cloud.microsoft", "outlook.office.com"]);
    for (const url of MAIL_URLS) {
      const v = validateJob(mjob({ url }));
      assert.equal(v.ok, true, v.reason);
      assert.equal(v.job.op, "mail");
      assert.equal(v.job.method, "GET");
      assert.equal(v.job.body, null);
    }
    assert.equal(validateJob(mjob({ url: "https://OUTLOOK.cloud.microsoft:443/mail/" })).ok, true);   // same URL, normalised
    assert.equal(validateJob(mjob({ wait_for: '[role="option"]', timeout_s: 150 })).job.timeout_s, 150);
  });

  test("refused on other Outlook paths, queries and fragments", () => {
    for (const url of ["https://outlook.cloud.microsoft/", "https://outlook.cloud.microsoft/mail",
      "https://outlook.cloud.microsoft/mail/inbox", "https://outlook.cloud.microsoft/mail/inbox/id/AAQk",
      "https://outlook.cloud.microsoft/mail/?path=/mail/action/compose", "https://outlook.cloud.microsoft/mail/#compose",
      "https://outlook.cloud.microsoft/mail/deeplink/compose", "https://outlook.office.com/mail/?x=1",
      "https://outlook.office.com/owa/", "https://outlook.cloud.microsoft/calendar/", "https://outlook.office365.com/mail/",
      "http://outlook.cloud.microsoft/mail/", "https://outlook.cloud.microsoft.evil.com/mail/",
      "https://me:pw@outlook.cloud.microsoft/mail/", "https://outlook.cloud.microsoft:8443/mail/"]) {
      refusedWith(mjob({ url }));
    }
    refusedWith(mjob({ url: "https://outlook.cloud.microsoft/mail/inbox" }), /mail only opens/);
  });

  test("other ops are refused on Outlook too", () => {
    for (const op of ["fetch", "render", "signin", undefined]) {
      for (const url of [...MAIL_URLS, "https://outlook.cloud.microsoft/owa/service.svc?action=GetItem"]) {
        refusedWith({ id: "x1", op, url }, /op not allowed/);
      }
    }
  });

  test("POST, bodies and other methods are refused", () => {
    refusedWith(mjob({ method: "POST", body: "[]" }), /mail is GET only/);
    refusedWith(mjob({ method: "POST" }), /mail is GET only/);
    refusedWith(mjob({ body: "x" }), /GET must not have a body/);
    for (const m of ["PUT", "DELETE", "PATCH"]) refusedWith(mjob({ method: m }), /method not allowed/);
    refusedWith(mjob({ headers: { Cookie: "x" } }), /header not allowed/);
    refusedWith(mjob({ headers: { Authorization: "Bearer x" } }), /header not allowed/);
  });

  test("allowed-page helpers: a bridge tab must stay on Outlook", () => {
    assert.equal(isMailUrl("https://outlook.cloud.microsoft/mail/inbox"), true);
    assert.equal(isMailUrl("https://outlook.office.com/mail/"), true);
    assert.equal(isMailUrl("https://login.microsoftonline.com/common/oauth2/authorize"), false);
    assert.equal(isMailUrl(""), false);
    assert.equal(isAllowedUrl("https://outlook.cloud.microsoft/mail/0/"), true);
    assert.equal(isAllowedUrl("https://outlook.cloud.microsoft/calendar/view/week"), true);
    assert.equal(isAllowedUrl("https://example.com/"), false);
    assert.equal(isAllowedUrl(""), false);
  });

  test("publicUrl gives only the Outlook origin; state key is one Outlook row", () => {
    assert.equal(publicUrl("https://outlook.cloud.microsoft/mail/inbox/id/AAQk"), "https://outlook.cloud.microsoft/");
    assert.equal(stateHost(mjob()), "outlook.cloud.microsoft");
    assert.equal(stateHost(mjob({ url: "https://outlook.office.com/mail/" })), "outlook.cloud.microsoft");
    assert.equal(stateHost({ op: "calendar", url: CAL_URLS[0] }), "outlook.cloud.microsoft");
    assert.equal(stateHost({ op: "fetch", url: "https://example.com/" }), null);
    assert.equal(stateHost({ op: "mail", url: "https://example.com/" }), null);
  });

  test("the default port is Guardian's 8781", () => {
    assert.deepEqual([...DEFAULT_PORTS], [8781]);
    assert.equal(agentLabel("", 8781), "Guardian");
  });
});

describe("mailRows on a fake Outlook list", () => {
  afterEach(() => { delete globalThis.document; delete globalThis.location; });

  function option(conv, text, aria, titles = []) {
    return {
      innerText: text,
      getAttribute: (a) => (a === "data-convid" ? conv : a === "aria-label" ? aria : null),
      querySelectorAll: () => titles.map((t) => ({ getAttribute: () => t })),
      click() { throw new Error("mailRows must never click a message"); },
    };
  }
  function fakeOutlook() {
    const boxes = {
      Focused: [option("c1", "JD\nJane Doe\nInterview slot confirmed\n10:42\nYour slot is Friday 11:00",
        "Unread Has attachments Jane Doe Interview slot confirmed", ["jane@example.com", "Mark as read"])],
      Other: [option("c2", "Newsletter Co\nWeekly digest\nMon 09:15\nThis week in brief", "Newsletter Co Weekly digest", ["news@example.org"])],
    };
    const clicks = [];
    let view = "Focused";
    const tab = (name) => ({
      innerText: name,
      getAttribute: (a) => (a === "aria-selected" ? String(view === name) : null),
      click() { clicks.push(name); view = name; },
    });
    const tabs = [tab("Focused"), tab("Other")];
    globalThis.location = { href: "https://outlook.cloud.microsoft/mail/" };
    globalThis.document = {
      querySelector: (s) => (s === '[role="option"][data-convid]' ? boxes[view][0] || null : null),
      querySelectorAll: (s) => (s === '[role="option"][data-convid]' ? boxes[view] : s === '[role="tab"]' ? tabs : []),
    };
    return { clicks, view: () => view };
  }

  test("reads Focused and Other, clicks only the view tabs and switches back", async () => {
    const dom = fakeOutlook();
    const r = await mailRows({ max_rows: 60, scrolls: 6 });
    assert.equal(r.boxes, 2);
    assert.equal(r.url, "https://outlook.cloud.microsoft/mail/");
    assert.deepEqual(dom.clicks, ["Other", "Focused"]);
    assert.equal(dom.view(), "Focused");
    assert.equal(r.rows.length, 2);
    const [a, b] = r.rows;
    assert.deepEqual(Object.keys(a), ["conv", "box", "sender", "subject", "when", "preview", "from", "unread", "flags", "aria"]);
    assert.equal(a.box, "Focused");
    assert.equal(a.sender, "Jane Doe");
    assert.equal(a.subject, "Interview slot confirmed");
    assert.equal(a.when, "10:42");
    assert.equal(a.preview, "Your slot is Friday 11:00");
    assert.equal(a.from, "jane@example.com");
    assert.equal(a.unread, true);
    assert.equal(a.flags, "Unread Has attachments");
    assert.equal(b.box, "Other");
    assert.equal(b.when, "Mon 09:15");
    assert.equal(b.unread, false);
  });
});

/* ---------------------------------------------------------------------- op "mailpin" (1.3.0) */

describe("mailpin op (pin from the Guardian page)", () => {
  const CONV = "AAQkADk2ZjM4NWE0LTkxYjQtNDBk+/AAAQAMHn0=";
  const pjob = (o = {}) => ({ id: "p1", op: "mailpin", url: "https://outlook.cloud.microsoft/mail/", args: { conv: CONV, pin: true }, ...o });

  test("accepted on the two exact Outlook inbox URLs with args {conv, pin} only", () => {
    assert.deepEqual([...MAIL_OPS], ["mail", "mailpin"]);
    for (const url of MAIL_URLS) {
      for (const pin of [true, false]) {
        const v = validateJob(pjob({ url, args: { conv: CONV, pin } }));
        assert.equal(v.ok, true, v.reason);
        assert.equal(v.job.op, "mailpin");
        assert.equal(v.job.method, "GET");
        assert.deepEqual(v.job.args, { conv: CONV, pin });
      }
    }
    assert.equal(stateHost(pjob()), "outlook.cloud.microsoft");
    assert.equal(isAllowedUrl("https://outlook.cloud.microsoft/mail/inbox"), true);
    assert.equal("args" in validateJob({ id: "m1", op: "mail", url: MAIL_URLS[0], args: { conv: CONV, pin: true } }).job, false);
  });

  test("refused: other URLs, other sites, POST, bad or extra args", () => {
    for (const url of ["https://outlook.cloud.microsoft/mail/inbox", "https://outlook.cloud.microsoft/mail/?x=1",
      "https://outlook.cloud.microsoft/mail/#compose", "https://outlook.office365.com/mail/", "http://outlook.cloud.microsoft/mail/"]) {
      refusedWith(pjob({ url }));
    }
    refusedWith(pjob({ url: "https://outlook.cloud.microsoft/mail/inbox" }), /mailpin only opens/);
    refusedWith(pjob({ url: "https://example.com/" }), /host not allowed/);
    refusedWith(pjob({ method: "POST", body: "[]" }), /mailpin is GET only/);
    refusedWith(pjob({ args: undefined }), /needs args/);
    refusedWith(pjob({ args: [CONV, true] }), /needs args/);
    refusedWith(pjob({ args: { conv: CONV } }), /pin must be true or false/);
    refusedWith(pjob({ args: { conv: CONV, pin: "yes" } }), /pin must be true or false/);
    refusedWith(pjob({ args: { conv: CONV, pin: true, click: "Delete" } }), /arg not allowed: click/);
    for (const conv of ["", "a".repeat(301), 'x"] , button', "AAQ k", "<img>", 42, null]) {
      refusedWith(pjob({ args: { conv, pin: true } }), /conv must be/);
    }
    refusedWith({ id: "x1", op: "render", url: MAIL_URLS[0], args: { conv: CONV, pin: true } }, /op not allowed/);
  });
});

describe("mailPin on a fake Outlook list", () => {
  afterEach(() => { delete globalThis.document; delete globalThis.location; delete globalThis.getComputedStyle; });

  /** A fake Outlook: rows per view, each row with the four hover buttons Outlook shows. */
  function fakeOutlook({ focused = [], other = [], start = "Focused", scrollAdds = {} } = {}) {
    const log = { clicks: [], tabClicks: [] };
    const pinned = new Set();
    let view = start;
    const boxes = { Focused: [...focused], Other: [...other] };
    function row(conv) {
      const btn = (title, act) => ({ getAttribute: (a) => (a === "title" ? title() : null), click: act });
      const buttons = [
        btn(() => "Mark as unread", () => { throw new Error("clicked Mark as unread"); }),
        btn(() => "Customise Actions", () => { throw new Error("clicked Customise Actions"); }),
        btn(() => "Flag this message", () => { throw new Error("clicked Flag"); }),
        btn(() => (pinned.has(conv) ? "Unpin" : "Keep this message at the top of your folder"),
          () => { log.clicks.push(conv); if (pinned.has(conv)) pinned.delete(conv); else pinned.add(conv); }),
      ];
      return {
        innerText: "Someone\nSubject\n10:00\nPreview",
        getAttribute: (a) => (a === "data-convid" ? conv : a === "aria-label" ? "Someone Subject" : null),
        querySelectorAll: (sel) => (/button/.test(sel) ? buttons : []),
        click() { throw new Error("mailPin must never click (open) a message"); },
      };
    }
    const rows = {};
    const get = (c) => (rows[c] = rows[c] || row(c));
    // the scrolling list: scrolling reveals more rows of the current view (scrollAdds[view])
    const scroller = { scrollHeight: 5000, clientHeight: 800, scrollTop: 0, parentElement: null };
    const first = () => { const r = get(boxes[view][0]); r.parentElement = scroller; return r; };
    globalThis.getComputedStyle = (el) => ({ overflowY: el === scroller ? "auto" : "visible" });
    const tab = (name) => ({
      innerText: name,
      getAttribute: (a) => (a === "aria-selected" ? String(view === name) : null),
      click() { log.tabClicks.push(name); view = name; scroller.scrollTop = 0; },
    });
    const tabs = [tab("Focused"), tab("Other")];
    const visible = () => {
      const extra = scroller.scrollTop > 0 ? scrollAdds[view] || [] : [];
      return [...boxes[view], ...extra].map(get);
    };
    globalThis.location = { href: "https://outlook.cloud.microsoft/mail/" };
    globalThis.document = {
      querySelector: (s) => (s === '[role="option"][data-convid]' && boxes[view].length ? first() : null),
      querySelectorAll: (s) => (s === '[role="option"][data-convid]' ? visible() : s === '[role="tab"]' ? tabs : []),
    };
    return { log, pinned, view: () => view, scroller };
  }
  const FAST = { step_ms: 1, switch_ms: 1, scrolls: 3 };

  test("pins the one row in Focused: clicks only its pin toggle, once", async () => {
    const dom = fakeOutlook({ focused: ["c1", "c2"], other: ["c3"] });
    const r = await mailPin({ conv: "c2", pin: true, ...FAST });
    assert.deepEqual(r, { done: true, found: true, state: "pinned" });
    assert.deepEqual(dom.log.clicks, ["c2"]);
    assert.deepEqual(dom.log.tabClicks, []);
    assert.equal(dom.view(), "Focused");
  });

  test("unpins a row found in Other after scrolling, and switches the view back", async () => {
    const dom = fakeOutlook({ focused: ["c1"], other: ["c3"], scrollAdds: { Other: ["c9"] } });
    dom.pinned.add("c9");
    const r = await mailPin({ conv: "c9", pin: false, ...FAST });
    assert.deepEqual(r, { done: true, found: true, state: "unpinned" });
    assert.deepEqual(dom.log.clicks, ["c9"]);
    assert.deepEqual(dom.log.tabClicks, ["Other", "Focused"]);
    assert.equal(dom.view(), "Focused");
  });

  test("already in the wanted state: nothing is clicked", async () => {
    const dom = fakeOutlook({ focused: ["c1"], other: ["c3"] });
    dom.pinned.add("c1");
    assert.deepEqual(await mailPin({ conv: "c1", pin: true, ...FAST }), { done: false, found: true, state: "pinned" });
    assert.deepEqual(await mailPin({ conv: "c1x", pin: true, ...FAST }).then((x) => x.found), false);
    assert.deepEqual(dom.log.clicks, []);
  });

  test("a conversation that isn't in the list: not found, no row clicked, view restored", async () => {
    const dom = fakeOutlook({ focused: ["c1"], other: ["c3"], start: "Other" });
    const r = await mailPin({ conv: "nope", pin: true, ...FAST });
    assert.deepEqual(r, { done: false, found: false, state: "unknown" });
    assert.deepEqual(dom.log.clicks, []);
    assert.deepEqual(dom.log.tabClicks, ["Focused", "Other"]);
    assert.equal(dom.view(), "Other");
    assert.equal(dom.scroller.scrollTop, 0);
  });

  test("an empty conv never matches a row", async () => {
    const dom = fakeOutlook({ focused: [""], other: ["c3"] });
    const r = await mailPin({ conv: "", pin: true, ...FAST });
    assert.equal(r.found, false);
    assert.deepEqual(dom.log.clicks, []);
  });
});
