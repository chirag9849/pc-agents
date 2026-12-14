// The owner-only Suite invites routes (/api/suite/*) of src/index.js, against a fake invite service. No network.
// They sit next to the Relay ones: own address (SUITE_BASE), own secret (SUITE_MANAGE_KEY), own hourly limit.
// Run by test_suite_invites.py, or: node _shared/cloud/tests/suite_invites_check.mjs
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { loadWorker, makeSite, fakeInvites, UPSTREAM } from "./worker_harness.mjs";

const SITE = "https://friend-agents.example.test";
const SUITE_KEY = "fake-suite-key-CANARY-9921";
const RELAY_KEY = "fake-relay-key-CANARY-5530";
const PASSWORD = "fake-site-password";
const PUSH = "fake-push-token";
const mod = await loadWorker();

let fake, site, cookie, seenKeys;
globalThis.fetch = (url, init) => {
  seenKeys.push(String(init?.headers?.authorization || ""));
  return fake.fetch(url, init);
};
const vars = (extra = {}) => ({ PUSH_TOKEN: PUSH, SITE_PASSWORD: PASSWORD, SUITE_BASE: UPSTREAM, SUITE_MANAGE_KEY: SUITE_KEY,
  RELAY_MANAGE_KEY: RELAY_KEY, ...extra });

async function open(extra) {
  const s = makeSite(mod, vars(extra));
  const r = await s.fetch(new Request(SITE + "/api/login", { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ password: PASSWORD }) }));
  assert.equal(r.status, 200);
  return [s, r.headers.get("set-cookie").split(";")[0]];
}
beforeEach(async () => {
  fake = fakeInvites(SUITE_KEY);
  seenKeys = [];
  [site, cookie] = await open();
});

async function call(path, { method = "GET", body, auth = true, on = site } = {}) {
  const h = {};
  if (auth) h.cookie = cookie;
  if (method === "POST") Object.assign(h, { origin: SITE, "content-type": "application/json" });
  const r = await on.fetch(new Request(SITE + path, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) }));
  const text = await r.text();
  assert.ok(!text.includes(SUITE_KEY) && !text.includes(RELAY_KEY), "a key appeared in a response");
  let parsed = null;
  try { parsed = JSON.parse(text); } catch (_) {}
  return { status: r.status, body: parsed };
}
const post = (path, body, o = {}) => call(path, { method: "POST", body, ...o });

const POSTS = {
  "/api/suite/profiles": { name: "Test Friend" },
  "/api/suite/invites": { profile_id: "p_1" },
  "/api/suite/invites/cancel": { invite_id: "i_2" },
  "/api/suite/profiles/delete": { profile_id: "p_1" },
  "/api/suite/invites/rename": { invite_id: "i_2", name: "Test Name" },
};

test("signed out: every suite route answers 401 and nothing goes upstream", async () => {
  assert.equal((await call("/api/suite/overview", { auth: false })).status, 401);
  for (const [p, b] of Object.entries(POSTS)) assert.equal((await post(p, b, { auth: false })).status, 401, p);
  assert.equal(fake.calls.length, 0);
});

test("the owner sees the overview, and the upstream is asked with the SUITE key only", async () => {
  const r = await call("/api/suite/overview");
  assert.equal(r.status, 200);
  assert.ok(r.body.totals);
  assert.deepEqual(seenKeys, ["Bearer " + SUITE_KEY]);
});

test("a missing SUITE_MANAGE_KEY gives 503 and nothing goes out (the Relay key is never used instead)", async () => {
  [site, cookie] = await open({ SUITE_MANAGE_KEY: "" });
  assert.equal((await call("/api/suite/overview")).status, 503);
  assert.equal(fake.calls.length, 0);
  assert.equal(seenKeys.length, 0);
});

test("no SUITE_BASE: the routes say it is not set up and nothing goes out", async () => {
  [site, cookie] = await open({ SUITE_BASE: "" });
  const r = await call("/api/suite/overview");
  assert.equal(r.status, 404);
  assert.match(r.body.error, /not set up/);
  assert.equal((await post("/api/suite/profiles", { name: "x" })).status, 404);
  assert.equal(fake.calls.length, 0);
});

test("a base with a path, a username or plain http counts as not set up", async () => {
  for (const bad of ["http://x.example.test", "https://x.example.test/admin", "https://u:p@x.example.test", "not a url"]) {
    [site, cookie] = await open({ SUITE_BASE: bad });
    assert.equal((await call("/api/suite/overview")).status, 404, bad);
  }
  assert.equal(fake.calls.length, 0);
});

test("profile, invite, rename, cancel, delete work and carry no platform field", async () => {
  const p = await post("/api/suite/profiles", { name: "Test Friend" });
  assert.equal(p.status, 200);
  const inv = await post("/api/suite/invites", { profile_id: p.body.id, platform: "mac" });
  assert.equal(inv.status, 200);
  assert.match(inv.body.pin, /^\d{6}$/);
  const sent = JSON.parse(fake.calls.at(-1).init.body);
  assert.deepEqual(Object.keys(sent), ["profile_id"]);            // one PIN for Windows and Mac: nothing else goes on
  assert.equal((await post("/api/suite/invites/rename", { invite_id: inv.body.invite_id, name: "Test Friend's laptop" })).status, 200);
  assert.equal((await post("/api/suite/invites/cancel", { invite_id: inv.body.invite_id })).status, 200);
  assert.equal((await post("/api/suite/profiles/delete", { profile_id: p.body.id })).status, 200);
});

test("bad bodies are refused before anything goes upstream", async () => {
  const before = fake.calls.length;
  assert.equal((await post("/api/suite/profiles", { name: "" })).status, 400);
  assert.equal((await post("/api/suite/profiles", { name: "x".repeat(61) })).status, 400);
  assert.equal((await post("/api/suite/invites", {})).status, 400);
  assert.equal((await post("/api/suite/profiles", { name: "a\nb" })).status, 400);
  assert.equal(fake.calls.length, before);
});

test("a wrong origin is refused", async () => {
  const r = await site.fetch(new Request(SITE + "/api/suite/profiles", { method: "POST",
    headers: { cookie, origin: "https://evil.example.test", "content-type": "application/json" }, body: JSON.stringify({ name: "x" }) }));
  assert.equal(r.status, 403);
});

test("only the listed routes exist; the wrong method is refused", async () => {
  assert.equal((await call("/api/suite/learning")).status, 404);
  assert.equal((await post("/api/suite/overview", {})).status === 200, false);
  assert.equal((await call("/api/suite/profiles")).status === 200, false);
});

test("the suite has its own hourly limit, and the Relay one is not used up by it", async () => {
  for (let i = 0; i < 60; i++) assert.equal((await post("/api/suite/profiles", { name: "n" + i })).status, 200);
  assert.equal((await post("/api/suite/profiles", { name: "one more" })).status, 429);
  fake.calls.length = 0;
  const relayFake = fakeInvites(RELAY_KEY);
  fake = relayFake;
  assert.equal((await post("/api/relay/profiles", { name: "Rel" })).status, 200);
});

test("with the Relay variable unset the Relay routes say so and the suite still works", async () => {
  [site, cookie] = await open({ RELAY_BASE: "" });
  assert.equal((await call("/api/relay/overview")).status, 404);
  assert.equal((await call("/api/suite/overview")).status, 200);
});

// ---- Suite use counts (2026-12-13): the owner's view passes through; everyone else gets buckets only
const DAYS = Array.from({ length: 14 }, (_, i) => `2026-12-${String(i + 1).padStart(2, "0")}`);
const USAGE = {
  days: DAYS,
  parts: { jarvis: ["commands", "done", "failed", "ignored"], "second-brain": ["looks", "cards", "saved", "used"], agents: ["events", "pings", "acks"] },
  friends: [
    { id: "i_secretid1", name: "friend-a", profile: "Friend A", status: "activated", platform: "windows", updated: "2026-12-14T08:00:00.000Z",
      parts: { jarvis: { totals: { commands: 57, done: 50, failed: 4, ignored: 3 }, days: { "2026-12-03": { commands: 57, done: 50, failed: 4, ignored: 3 } } },
        agents: { totals: { events: 7, pings: 2, acks: 1 }, days: { "2026-12-04": { events: 7, pings: 2, acks: 1 } } } } },
    { id: "i_secretid2", name: "", profile: "Friend B", status: "cancelled", platform: "windows", updated: "2026-12-12T08:00:00.000Z",
      parts: { jarvis: { totals: { commands: 6, done: 6, failed: 0, ignored: 0 }, days: { "2026-12-05": { commands: 6, done: 6, failed: 0, ignored: 0 } } } } },
  ],
  totals: { jarvis: { commands: 63, done: 56, failed: 4, ignored: 3 }, "second-brain": { looks: 0, cards: 0, saved: 0, used: 0 },
    agents: { events: 7, pings: 2, acks: 1 } },
};

test("usage: the owner gets the full view through one fixed path, with the SUITE key", async () => {
  fake.usage.data = USAGE;
  const r = await call("/api/suite/usage");
  assert.equal(r.status, 200);
  assert.deepEqual(r.body, USAGE);
  assert.equal(fake.calls.at(-1).url, UPSTREAM + "/admin/usage?days=14");
  assert.deepEqual(seenKeys, ["Bearer " + SUITE_KEY]);
});

test("usage: signed out, the owner's view is 401 and nothing goes upstream; it is read only", async () => {
  assert.equal((await call("/api/suite/usage", { auth: false })).status, 401);
  assert.equal(fake.calls.length, 0);
  assert.equal((await post("/api/suite/usage", {})).status, 405);
  assert.equal((await post("/api/suite/usage/public", {})).status, 405);
});

test("usage: a visitor gets buckets only, never a label, a name, an id, a date or an exact number", async () => {
  fake.usage.data = USAGE;
  const r = await call("/api/suite/usage/public", { auth: false });
  assert.equal(r.status, 200);
  assert.deepEqual(r.body, { days: 14, friends: "1+", redacted: true, parts: [
    { id: "jarvis", name: "Jarvis", word: "commands", total: "50+", friends: "1+" },
    { id: "second-brain", name: "Second Brain", word: "cards", total: null, friends: null },
    { id: "agents", name: "Agents", word: "events", total: "5+", friends: "1+" },
  ] });
  const text = JSON.stringify(r.body);
  for (const bad of ["friend-a", "Friend A", "Friend B", "i_secret", "2026-", "57", "63", "cancelled", "windows"])
    assert.ok(!text.includes(bad), bad);
  // the owner asking the public route gets the same buckets (the page never mixes the two)
  assert.deepEqual((await call("/api/suite/usage/public")).body, r.body);
});

test("usage: the public answer is kept an hour, so visitors reach the service once an hour at most", async () => {
  fake.usage.data = USAGE;
  const real = Date.now;
  let t = real();
  Date.now = () => t;
  try {
    for (let i = 0; i < 5; i++) assert.equal((await call("/api/suite/usage/public", { auth: false })).status, 200);
    assert.equal(fake.calls.length, 1);
    t += 3599e3;
    await call("/api/suite/usage/public", { auth: false });
    assert.equal(fake.calls.length, 1);
    t += 2e3;
    fake.usage.data = { ...USAGE, friends: [] , totals: {} };
    const r = await call("/api/suite/usage/public", { auth: false });
    assert.equal(fake.calls.length, 2);
    assert.equal(r.body.friends, null);
    assert.equal(r.body.parts[0].total, null);
  } finally { Date.now = real; }
});

test("usage: a failing service gives 502 (or the last answer, marked stale) and is not asked again for 5 minutes", async () => {
  const real = Date.now;
  let t = real();
  Date.now = () => t;
  try {
    fake.usage.fail = 500;
    assert.equal((await call("/api/suite/usage/public", { auth: false })).status, 502);
    assert.equal((await call("/api/suite/usage/public", { auth: false })).status, 502);
    assert.equal(fake.calls.length, 1);
    t += 301e3;
    fake.usage.fail = 0;
    fake.usage.data = USAGE;
    assert.equal((await call("/api/suite/usage/public", { auth: false })).body.friends, "1+");
    t += 3601e3;
    fake.usage.fail = 503;
    const r = await call("/api/suite/usage/public", { auth: false });
    assert.equal(r.status, 200);
    assert.equal(r.body.stale, true);
    assert.equal(r.body.parts[0].total, "50+");
  } finally { Date.now = real; }
});

test("usage: an odd answer from the service gives nothing, never a passed-through field", async () => {
  fake.usage.data = { friends: "lots", label: "friend-a" };
  const r = await call("/api/suite/usage/public", { auth: false });
  assert.equal(r.status, 502);
  assert.ok(!JSON.stringify(r.body).includes("friend-a"));
});

test("usage: no SUITE_BASE gives 404, a missing key gives 502; nothing goes out and no key is used", async () => {
  [site, cookie] = await open({ SUITE_BASE: "" });
  assert.equal((await call("/api/suite/usage/public", { auth: false })).status, 404);
  [site, cookie] = await open({ SUITE_MANAGE_KEY: "" });
  assert.equal((await call("/api/suite/usage/public", { auth: false })).status, 502);
  assert.equal((await call("/api/suite/usage")).status, 503);
  assert.equal(fake.calls.length, 0);
  assert.equal(seenKeys.length, 0);
});
