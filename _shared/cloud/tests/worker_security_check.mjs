// Sign-in limits, the phone-tap budget, odd bodies and the signed-out fallback masks, run against the real
// Worker (src/index.js) in plain node (worker_harness.mjs). No network. Made-up values only.
// Run: node tests/worker_security_check.mjs   (prints "ALL PASSED", exits 1 on the first failure)
import { createHmac } from "node:crypto";
import { loadWorker, makeSite } from "./worker_harness.mjs";

const SITE = "https://site.example.test", PUSH = "made-up-push-token", PASS = "made-up-password";
const mod = await loadWorker();
const mk = () => makeSite(mod, { PUSH_TOKEN: PUSH, SITE_PASSWORD: PASS, SITE_URL: SITE });
const R = (p, o = {}) => new Request(SITE + p, o);
const login = (s, ip, password) => s.fetch(R("/api/login", { method: "POST",
  headers: { "content-type": "application/json", "cf-connecting-ip": ip }, body: JSON.stringify({ password }) }));
let failed = 0;
const check = (ok, what) => { if (!ok) { failed++; console.log("FAIL:", what); } else console.log("ok:", what); };
const count = (xs) => xs.reduce((m, x) => (m[x] = (m[x] || 0) + 1, m), {});

// 1. Parallel wrong guesses from one address: the limit (8 an hour) holds, and a right password hidden among
// them is refused once the limit is used up. Brute-force maths: one address gets at most 8 guesses an hour.
{
  const s = mk();
  const tries = Array.from({ length: 300 }, (_, i) => login(s, "203.0.113.9", i === 150 ? PASS : "wrong" + i));
  const codes = (await Promise.all(tries)).map((r) => r.status);
  const c = count(codes);
  check((c[401] || 0) <= 8, `300 parallel guesses from one address: at most 8 reach the password check (${JSON.stringify(c)})`);
  check(codes[150] === 429, "a right password after the limit is refused like any other try");
}

// 2. Strangers cannot lock the owner out: 60 wrong tries from 8 addresses, then his right password from a
// clean address signs in. Brute-force maths: past 60 failures in an hour each address gets one try, so N
// addresses give at most 60 + N guesses an hour instead of 8 N.
{
  const s = mk();
  for (let i = 0; i < 60; i++) await login(s, "198.51.100." + (i % 8), "wrong" + i);
  const r = await login(s, "192.0.2.50", PASS);
  check(r.status === 200, `the owner's right password from a clean address after 60 stranger failures -> ${r.status}`);
  const again = await login(s, "198.51.100.1", "wrong-again");
  check(again.status === 429, "an address that already failed this hour waits once 60 failures are reached");
  const fresh = [];
  for (let i = 0; i < 5; i++) fresh.push((await login(s, "233.252.0." + i, "x" + i)).status);
  const second = await login(s, "233.252.0.1", "y");
  check(fresh.every((x) => x === 401) && second.status === 429, "past 60 failures a fresh address gets exactly one try");
  const ok2 = await login(s, "192.0.2.51", PASS);
  check(ok2.status === 200, "a right password is not counted as a failure");
}

// 2b. One home line has a whole IPv6 /64 (2^64 addresses): moving through it is still one visitor, else the "one try
// for a clean address" above is a try without end.
{
  const s = mk();
  const codes = [];
  for (let i = 1; i <= 100; i++) codes.push((await login(s, "2001:db8:1:2::" + i.toString(16), "wrong" + i)).status);
  check(codes.filter((x) => x === 401).length === 8, `100 guesses from one IPv6 /64: 8 reach the password check (${JSON.stringify(count(codes))})`);
  const other = await login(s, "2001:db8:1:3::1", PASS);
  check(other.status === 200, "the /64 next door is another visitor");
  const long = await login(s, "2001:0db8:0001:0002:aaaa:bbbb:cccc:dddd", "wrong");
  check(long.status === 429, "the same /64 written out in full is the same visitor");
}

// 3. Junk taps cannot use up the tap budget: after 300 bad tokens, a genuine signed tap is queued.
{
  const s = mk();
  for (let i = 0; i < 300; i++)
    await s.fetch(R("/api/act?t=junk" + i, { method: "POST", headers: { "cf-connecting-ip": "198.51.100." + (i % 30) } }));
  const body = Buffer.from(JSON.stringify({ agent: "guardian", ref: "task:1", action: "done", nonce: "n1",
    exp: Math.floor(Date.now() / 1000) + 3600 })).toString("base64url");
  const tok = body + "." + createHmac("sha256", PUSH).update(body).digest("base64url");
  const r = await s.fetch(R("/api/act?t=" + tok, { method: "POST", headers: { "cf-connecting-ip": "192.0.2.1" } }));
  check(r.status === 200, `a genuine tap after 300 junk taps -> ${r.status}`);
  const again = await s.fetch(R("/api/act?t=" + tok, { method: "POST", headers: { "cf-connecting-ip": "192.0.2.1" } }));
  check(again.status === 409, "the same genuine tap cannot be used twice");
  const junk = [];
  for (let i = 0; i < 25; i++) junk.push((await s.fetch(R("/api/act?t=bad", { method: "POST", headers: { "cf-connecting-ip": "203.0.113.77" } }))).status);
  check(junk.includes(429), "one address sending junk still gets 429");
}

// 4. Odd bodies get an answer, not an exception.
{
  const s = mk();
  const H = { authorization: "Bearer " + PUSH, "content-type": "application/json" };
  for (const b of ["null", "[]", "123", "{bad", "\"str\""]) {
    let st;
    try { st = (await s.fetch(R("/api/push", { method: "POST", headers: H, body: b }))).status; } catch (e) { st = "threw " + e; }
    check(st === 400, `push body ${b} -> ${st}`);
  }
  const mixed = { events: [{ id: "a", ts: "2026-12-02T10:00:00+05:30", agent: "guardian", title: "ok" },
    { id: "b", ts: 12345, agent: "guardian" }, { id: "c", ts: "2026-12-02T11:00:00+05:30", agent: "guardian" }] };
  let st;
  try { st = (await s.fetch(R("/api/push", { method: "POST", headers: H, body: JSON.stringify(mixed) }))).status; } catch (e) { st = "threw"; }
  check(st === 200, "a push with one bad event time stores the rest");
  for (const b of ['{"ids":"abc"}', '{"ids":5}', "null"]) {
    try { st = (await s.fetch(R("/api/act/ack", { method: "POST", headers: H, body: b }))).status; } catch (e) { st = "threw"; }
    check(st === 200, `act/ack ${b} -> ${st}`);
  }
  const sb = Buffer.from(JSON.stringify({ typ: "owner", exp: Math.floor(Date.now() / 1000) + 3600, v: 1 })).toString("base64url");
  const ck = `sui_owner=${sb}.${createHmac("sha256", PUSH).update(sb).digest("base64url")}`;
  for (const agent of ["constructor", "__proto__", "toString"]) {
    try { st = (await s.fetch(R("/api/owner/act", { method: "POST", headers: { "content-type": "application/json", cookie: ck },
      body: JSON.stringify({ agent, ref: "x", action: "done" }) }))).status; } catch (e) { st = "threw"; }
    check(st === 400, `owner act for agent ${agent} -> ${st}`);
  }
}

// 5. Signed-out fallback masks (rows pushed with no public copy): refs that carry words, data used as key
// names, and an agent the Worker has no rules for are all unreadable. Signed in, the owner sees it all.
{
  const s = mk();
  const H = { authorization: "Bearer " + PUSH, "content-type": "application/json" };
  const SECRETS = ["QZX9", "zebra-ledger-quiz", "made-up-school", "Plumvale", "123457", "secret_cost_basis", "tk-plumvale-77"];
  const academic = { agent: { status: "ok", bridge: { portals: { "portal.made-up-school.example": { ok: true } } } },
    subjects: [{ ref: "course:QZX9", assessments: [{ ref: "assess:QZX9:zebra-ledger-quiz", due: "2026-12-04" }] }] };
  const other = { agent: { name: "News watch", status: "ok" }, positions: [{ secret_cost_basis: 123457, bank: "Plumvale",
    ref: "task:tk-plumvale-77" }] };
  await s.fetch(R("/api/push", { method: "POST", headers: H, body: JSON.stringify({ agent: "academic", state: academic }) }));
  await s.fetch(R("/api/push", { method: "POST", headers: H, body: JSON.stringify({ agent: "news-watch", state: other }) }));
  const today = new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10);      // a visitor's list is always today's
  await s.fetch(R("/api/push", { method: "POST", headers: H, body: JSON.stringify({ events: [
    { id: "e1", ts: today + "T00:00:00+05:30", agent: "academic", ref: "assess:QZX9:zebra-ledger-quiz", title: "quiz" },
    { id: "e2", ts: today + "T00:00:00+05:30", agent: "news-watch", ref: "task:tk-plumvale-77", title: "Plumvale" }] }) }));
  const texts = [];
  for (const p of ["/api/state?agent=academic", "/api/state?agent=news-watch", "/api/ledger"])
    texts.push(await (await s.fetch(R(p))).text());
  check(JSON.parse(texts[2]).events.length === 2, "signed out: both events are listed");
  for (const sec of SECRETS)
    check(!texts.some((t) => t.toLowerCase().includes(sec.toLowerCase())), `signed out: ${sec} appears nowhere`);
  const pub = JSON.parse(texts[0]);
  // the fallback drops the rest ("assess:hidden"), then the read-time mask tags it: only the kind is readable
  check(/^assess:[0-9a-f]{12}$/.test(pub.subjects[0].assessments[0].ref), "an assessment ref keeps only its kind");
  check(pub.subjects[0].assessments[0].due === "" && !texts[0].includes("2026-12-04"), "no due date (Hide the times, design note)");
  const sb = Buffer.from(JSON.stringify({ typ: "owner", exp: Math.floor(Date.now() / 1000) + 3600, v: 1 })).toString("base64url");
  const ck = `sui_owner=${sb}.${createHmac("sha256", PUSH).update(sb).digest("base64url")}`;
  const own = await (await s.fetch(R("/api/state?agent=academic", { headers: { cookie: ck } }))).json();
  check(own.subjects[0].assessments[0].ref === "assess:QZX9:zebra-ledger-quiz", "signed in, the owner sees the full ref");
}

// 6. /api/health signed out: what the publisher and the supervisor read, not whether he is signed in now.
{
  const s = mk();
  const out = await (await s.fetch(R("/api/health"))).json();
  check("last_push" in out && "viewers" in out && out.login_set === true, "signed out: last_push, viewers, login_set stay");
  for (const k of ["owners", "pc_connected", "acts_waiting", "last_poll"])
    check(!(k in out), `signed out: no ${k}`);
  const sb = Buffer.from(JSON.stringify({ typ: "owner", exp: Math.floor(Date.now() / 1000) + 3600, v: 1 })).toString("base64url");
  const ck = `sui_owner=${sb}.${createHmac("sha256", PUSH).update(sb).digest("base64url")}`;
  check(!("events" in out), "signed out: no count of events, which would give away each ping's minute");
  const own = await (await s.fetch(R("/api/health", { headers: { cookie: ck } }))).json();
  check("events" in own, "signed in: the count of events");
  check("owners" in own && "pc_connected" in own && "acts_waiting" in own, "signed in: the full health answer");
}

// 7. The push bearer (a scheduled runner's guard): full health and state; a wrong bearer gets the
// signed-out answer. The counter agent's numbers (money, holdings) are masked for visitors.
{
  const s = mk();
  const st = { agent: { status_level: "ok" }, run: { last_done: "2026-12-01" }, portfolio: { value: 1234567.5, cash: 98765,
    positions: [{ sym: "ZWQK", symbol: "ZWQK", kind: "stock", name: "Zwqk Ltd" }], by_stock: { "K&W": 1 } } };
  const pushed = await s.fetch(R("/api/push", { method: "POST", headers: { authorization: "Bearer " + PUSH, "content-type": "application/json" },
    body: JSON.stringify({ agent: "counter", state: st }) }));
  check(pushed.status === 200, "a push for counter is taken");
  const h = await (await s.fetch(R("/api/health", { headers: { authorization: "Bearer " + PUSH } }))).json();
  check("pc_connected" in h && h.pc_connected === false, "push bearer: health has pc_connected");
  const bad = await (await s.fetch(R("/api/health", { headers: { authorization: "Bearer wrong-token" } }))).json();
  check(!("pc_connected" in bad), "a wrong bearer: no pc_connected");
  const full = await (await s.fetch(R("/api/state?agent=counter", { headers: { authorization: "Bearer " + PUSH } }))).json();
  check(full.redacted === false && full.portfolio.value === 1234567.5, "push bearer: the full counter copy");
  const pub = await (await s.fetch(R("/api/state?agent=counter"))).json();
  check(pub.redacted === true && pub.portfolio.value !== 1234567.5 && pub.portfolio.cash !== 98765, "signed out: counter money masked");
  check(pub.run.last_done === "2026-12-01", "signed out: counter's last checked day stays readable");
  const pubText = JSON.stringify(pub);
  check(!pubText.includes("ZWQK") && !pubText.includes("K&W"), "signed out: no counter stock name");
  check(pub.portfolio.positions.length === 1 && pub.portfolio.positions[0].kind === "stock" &&
    Object.keys(pub.portfolio.by_stock).length === 1, "signed out: counter shape and counts stay");
}

console.log(failed ? `${failed} FAILED` : "ALL PASSED");
process.exit(failed ? 1 : 0);
