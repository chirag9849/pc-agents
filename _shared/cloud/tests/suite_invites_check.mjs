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
