// Tests for core.js (job decisions, concurrency, one poll) with fake browser deps. Outlook edition.
import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { runJob, runPool, pollOnce } from "../core.js";
import { CONTRACT_FIELDS } from "../lib.js";

const NOW = new Date("2026-11-19T09:50:00Z");
const INBOX = "https://outlook.cloud.microsoft/mail/";
const job = (o = {}) => ({ id: "j_1", op: "mail", url: INBOX, method: "GET", headers: {},
  body: null, as: "text", wait_for: null, timeout_s: 30, ...o });
const LIST = { mail: { rows: [], boxes: 2, url: INBOX }, url: INBOX, final_url: INBOX };

function deps(over = {}) {
  const calls = { tabs: 0 };
  const d = {
    calls,
    now: () => NOW,
    ...over,
  };
  return d;
}

describe("runJob", () => {
  test("a refused job never reaches the browser", async () => {
    const d = deps({ mail: async () => { d.calls.tabs++; return LIST; } });
    for (const bad of [job({ url: "https://example.com/" }), job({ op: "fetch" }), job({ op: "render" }), job({ op: "signin" })]) {
      const r = await runJob(bad, d);
      assert.equal(r.ok, false);
      assert.match(r.error, /^refused: (host|op) not allowed/);
      assert.deepEqual(Object.keys(r), [...CONTRACT_FIELDS]);
      assert.equal(r.fetched_at, "2026-11-19T15:20:00+05:30");
    }
    assert.equal(d.calls.tabs, 0);
  });

  test("a throwing dependency becomes a failed result, not a crash", async () => {
    const d = deps({ mail: async () => { throw new Error("boom"); } });
    const r = await runJob(job(), d);
    assert.equal(r.ok, false);
    assert.equal(r.error, "failed: boom");
  });
});

describe("mail", () => {
  const mjob = (o = {}) => ({ id: "m_1", op: "mail", url: "https://outlook.cloud.microsoft/mail/", method: "GET", headers: {},
    body: null, as: "text", wait_for: null, timeout_s: 150, ...o });
  const ROW = { conv: "c1", box: "Focused", sender: "Jane Doe", subject: "Interview slot", when: "10:42", preview: "Friday 11:00",
    from: "jane@example.com", unread: true, flags: "Unread", aria: "Unread Jane Doe Interview slot" };
  const mailDeps = (mail) => {
    const d = deps({ mail: async (j) => { d.calls.mail = (d.calls.mail || 0) + 1; d.calls.mailJob = j; return mail; } });
    return d;
  };

  test("rows come back as JSON {rows, boxes, url}, with no page html or text", async () => {
    const d = mailDeps({ mail: { rows: [{ ...ROW, extra: "<html>", cookie: "x" }], boxes: 2, url: "https://outlook.cloud.microsoft/mail/" },
      url: "https://outlook.cloud.microsoft/mail/", final_url: "https://outlook.cloud.microsoft/mail/", text: "page text", html: "<main/>" });
    const r = await runJob(mjob(), d);
    assert.equal(r.ok, true, r.error);
    assert.equal(r.signed_in, true);
    assert.equal(r.status, 200);
    assert.equal(r.content_type, "application/json");
    assert.equal(r.final_url, "https://outlook.cloud.microsoft/");
    const body = JSON.parse(r.body);
    assert.deepEqual(Object.keys(body), ["rows", "boxes", "url"]);
    assert.deepEqual(body.rows, [ROW]);
    assert.equal(body.boxes, 2);
    assert.equal(body.url, "https://outlook.cloud.microsoft/mail/");
    assert.doesNotMatch(r.body, /page text|<main|<html|cookie/);
    assert.equal(d.calls.mailJob.op, "mail");
  });

  test("an empty list read is still a good read", async () => {
    const r = await runJob(mjob(), mailDeps({ mail: { rows: [], boxes: 1, url: "https://outlook.cloud.microsoft/mail/" }, url: "https://outlook.cloud.microsoft/mail/" }));
    assert.equal(r.ok, true);
    assert.deepEqual(JSON.parse(r.body).rows, []);
  });

  test("signed out (tab ended on Microsoft sign-in): needs sign-in", async () => {
    const r = await runJob(mjob(), mailDeps({ left_portal: true, final_url: "" }));
    assert.equal(r.ok, false);
    assert.equal(r.signed_in, false);
    assert.equal(r.error, "needs sign-in");
    assert.equal(r.body, "");
    assert.equal(r.final_url, "");
  });

  test("the list never appeared: timeout, but Outlook itself was open", async () => {
    const r = await runJob(mjob(), mailDeps({ timed_out: true, final_url: "https://outlook.cloud.microsoft/mail/" }));
    assert.equal(r.ok, false);
    assert.equal(r.error, "timeout: no messages appeared");
    assert.equal(r.signed_in, true);
    assert.equal(r.body, "");
  });

  test("errors pass through; a bridge without a mail reader fails cleanly", async () => {
    let r = await runJob(mjob(), mailDeps({ error: "failed: could not read the message list", final_url: "" }));
    assert.equal(r.ok, false);
    assert.equal(r.error, "failed: could not read the message list");
    assert.equal(r.signed_in, null);
    r = await runJob(mjob(), deps());
    assert.equal(r.ok, false);
    assert.match(r.error, /^failed: /);
  });

  test("refused jobs never reach the mail reader", async () => {
    for (const bad of [mjob({ url: "https://outlook.cloud.microsoft/mail/inbox" }), mjob({ url: "https://example.com/" }),
      mjob({ method: "POST", body: "[]" }), { ...mjob(), op: "render" }, { ...mjob(), op: "fetch" }]) {
      const d = mailDeps({ mail: { rows: [ROW], boxes: 1, url: "" } });
      const r = await runJob(bad, d);
      assert.match(r.error, /^refused: /);
      assert.equal(d.calls.mail, undefined);
    }
  });
});

test("runPool never runs more than the limit at once", async () => {
  let live = 0;
  let peak = 0;
  const done = [];
  await runPool([...Array(10).keys()], 3, async (i) => {
    live++; peak = Math.max(peak, live);
    await new Promise((r) => setTimeout(r, 5 + (i % 3) * 5));
    live--; done.push(i);
  });
  assert.equal(peak, 3);
  assert.equal(done.length, 10);
});

describe("pollOnce", () => {
  test("polls every port, runs jobs 3 at a time, posts results, then hello", async () => {
    const posted = [];
    let live = 0;
    let peak = 0;
    const jobsA = [...Array(5).keys()].map((i) => job({ id: `j_m${i}` }));
    const jobsB = [job({ id: "j_bad", url: "http://outlook.cloud.microsoft/mail/" }), job({ id: "j_p1", op: "mailpin", args: { conv: "AAQk1=", pin: true } })];
    const events = { agents: {}, results: [], batches: 0, ended: 0 };
    const slow = async (out) => { live++; peak = Math.max(peak, live); await new Promise((r) => setTimeout(r, 10)); live--; return out; };
    const d = deps({
      mail: () => slow(LIST),
      mailpin: () => slow({ pin: { done: true, found: true, state: "pinned" }, url: INBOX }),
      http: async (method, url, body) => {
        if (url.includes(":9999/")) throw new TypeError("Failed to fetch");
        if (method === "GET" && url.includes(":8781/")) return { status: 200, json: { agent: "guardian", jobs: jobsA } };
        if (method === "GET" && url.includes(":8790/")) return { status: 200, json: { agent: "other", jobs: jobsB } };
        posted.push({ method, url, body });
        return { status: 200, json: { ok: true } };
      },
      onAgent: (port, info) => { events.agents[port] = info; },
      onResult: (port, j, r) => { events.results.push([port, r.id, r.ok]); },
      portals: async () => ({ "outlook.cloud.microsoft": { signed_in: true, checked_at: "2026-11-19T15:20:00+05:30" } }),
      browser: async () => "Brave",
      newBatch: () => { events.batches++; return {}; },
      endBatch: async () => { events.ended++; },
    });
    const s = await pollOnce([8781, 8790, 9999], d);

    assert.deepEqual(s, { at: "2026-11-19T15:20:00+05:30", agents: 2, jobs: 7, ok: 6, failed: 0, refused: 1 });
    assert.ok(peak <= 3, `peak ${peak}`);
    assert.equal(events.agents[9999].reachable, false);
    assert.equal(events.agents[8781].agent, "guardian");
    assert.equal(events.agents[8790].jobs, 2);
    assert.deepEqual([events.batches, events.ended], [1, 1]);

    const results = posted.filter((p) => p.url.endsWith("/bridge/result"));
    assert.equal(results.length, 7);
    for (const p of results) assert.deepEqual(Object.keys(p.body), [...CONTRACT_FIELDS]);
    assert.ok(results.filter((p) => p.url.includes(":8781/")).every((p) => p.body.id.startsWith("j_m")));
    const bad = results.find((p) => p.body.id === "j_bad");
    assert.equal(bad.url, "http://127.0.0.1:8790/bridge/result");
    assert.match(bad.body.error, /^refused: only https/);

    const hellos = posted.filter((p) => p.url.endsWith("/bridge/hello"));
    assert.deepEqual(hellos.map((h) => h.url).sort(), ["http://127.0.0.1:8781/bridge/hello", "http://127.0.0.1:8790/bridge/hello"]);
    assert.deepEqual(hellos[0].body, { client: "portal-bridge", version: "1.4.0", browser: "Brave", portals: {
      "outlook.cloud.microsoft": { signed_in: true, checked_at: "2026-11-19T15:20:00+05:30" } } });
  });

  test("all agents offline is quiet and normal", async () => {
    const d = deps({ http: async () => { throw new TypeError("Failed to fetch"); } });
    const s = await pollOnce([8781], d);
    assert.deepEqual([s.agents, s.jobs], [0, 0]);
  });

  test("a job without a usable id is run through validation but not posted", async () => {
    const posted = [];
    const d = deps({
      http: async (method, url, body) => {
        if (method === "GET") return { status: 200, json: { agent: "guardian", jobs: [{ op: "mail", url: INBOX }] } };
        posted.push(url); return { status: 200, json: {} };
      },
    });
    const s = await pollOnce([8781], d);
    assert.equal(s.refused, 1);
    assert.deepEqual(posted, ["http://127.0.0.1:8781/bridge/hello"]);
  });
});

describe("mailpin (1.3.0)", () => {
  const pjob = (o = {}) => ({ id: "p_1", op: "mailpin", url: "https://outlook.cloud.microsoft/mail/", method: "GET", headers: {},
    body: null, as: "text", wait_for: null, timeout_s: 120, args: { conv: "AAQk1=", pin: true }, ...o });
  const pinDeps = (out) => {
    const d = deps({ mailpin: async (j) => { d.calls.pin = (d.calls.pin || 0) + 1; d.calls.pinJob = j; return out; } });
    return d;
  };

  test("the result body is exactly {done, found, state}", async () => {
    const d = pinDeps({ pin: { done: true, found: true, state: "pinned", extra: "<html>" }, url: "https://outlook.cloud.microsoft/mail/" });
    const r = await runJob(pjob(), d);
    assert.equal(r.ok, true, r.error);
    assert.equal(r.signed_in, true);
    assert.equal(r.content_type, "application/json");
    assert.deepEqual(JSON.parse(r.body), { done: true, found: true, state: "pinned" });
    assert.deepEqual(d.calls.pinJob.args, { conv: "AAQk1=", pin: true });
  });

  test("odd values are normalised; not found is still a run (the agent decides)", async () => {
    const r = await runJob(pjob(), pinDeps({ pin: { done: "yes", found: 1, state: "deleted" }, url: "https://outlook.cloud.microsoft/mail/" }));
    assert.deepEqual(JSON.parse(r.body), { done: false, found: false, state: "unknown" });
  });

  test("signed out, timeout, errors, and a bridge that can't pin", async () => {
    let r = await runJob(pjob(), pinDeps({ left_portal: true, final_url: "" }));
    assert.equal(r.error, "needs sign-in");
    assert.equal(r.signed_in, false);
    r = await runJob(pjob(), pinDeps({ timed_out: true, final_url: "https://outlook.cloud.microsoft/mail/" }));
    assert.equal(r.error, "timeout: no messages appeared");
    r = await runJob(pjob(), pinDeps({ error: "failed: boom", final_url: "" }));
    assert.equal(r.error, "failed: boom");
    r = await runJob(pjob(), deps());
    assert.match(r.error, /^failed: .*can't pin/);
  });

  test("refused jobs never reach the pinner", async () => {
    for (const bad of [pjob({ args: { conv: "x y", pin: true } }), pjob({ args: { conv: "AAQk1=", pin: 1 } }),
      pjob({ url: "https://outlook.cloud.microsoft/mail/inbox" }), pjob({ method: "POST", body: "[]" }), { ...pjob(), op: "render" }]) {
      const d = pinDeps({ pin: { done: true, found: true, state: "pinned" } });
      const r = await runJob(bad, d);
      assert.match(r.error, /^refused: /);
      assert.equal(d.calls.pin, undefined);
    }
  });
});
