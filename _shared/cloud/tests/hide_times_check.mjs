// "Hide the times" (2026-12-22), Worker side: run by test_hide_times.py with a fixture file (made-up data only). The REAL
// Worker (src/index.js) runs in node; the states and events are pushed as a new publisher, as an OLDER publisher (its public
// copy still has the times) and with no public copy. Every signed-out answer and every socket message is searched for every
// private time; two fixtures that differ only in their times must give the same bytes. The owner gets exactly what was pushed.
import { readFileSync, writeFileSync } from "node:fs";
import { loadWorker, makeSite } from "./worker_harness.mjs";

const F = JSON.parse(readFileSync(process.argv[2], "utf8"));
const PUSH = "test-push-token-0123456789", PASSWORD = "owner-password-for-tests", DAY = "2026-12-22";
let failed = 0;
const check = (ok, what) => { if (!ok) { failed++; console.log("FAIL:", what); } };
// the ledger route shows nothing later than now, and "now" must be the fixture's evening
const RealDate = Date, FIXED = RealDate.parse("2026-12-22T23:59:00+05:30");
globalThis.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [FIXED])); } static now() { return FIXED; } };
const mod = await loadWorker({ strict: true });
const HubProto = mod.Hub.prototype, origBroadcast = HubProto.broadcast;
let sockets;
HubProto.broadcast = function (msg, ownerMsg = null) {
  this.ctx.getWebSockets = (tag) => (tag === "viewer" || tag === "owner" ? [{ send: (x) => sockets[tag].push(x) }] : []);
  return origBroadcast.call(this, msg, ownerMsg);
};
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const noStamp = (t) => t.replace(/"(published_at|now)":"[^"]*"/g, '"$1":""').replace(/"ref":"agent:[0-9a-f]{12}"/g, '"ref":""');   // a market brief's ref is a keyed hash of its day

async function site(b, how) {
  sockets = { viewer: [], owner: [] };
  const S = makeSite(mod, { PUSH_TOKEN: PUSH, SITE_PASSWORD: PASSWORD });
  const call = (path, init = {}) => S.fetch(new Request("https://site.example.test" + path, { ...init, headers: { "cf-connecting-ip": "203.0.113.9", ...(init.headers || {}) } }));
  const push = async (body) => check((await call("/api/push", { method: "POST", headers: { authorization: "Bearer " + PUSH, "content-type": "application/json" }, body: JSON.stringify(body) })).status === 200, how + ": push");
  const pubs = how === "none" ? null : b[how], evPubs = how === "none" ? null : b[how + "_events"];
  await push({ agents: b.registry, events: b.events.map((e, i) => (evPubs ? { ...e, pub: evPubs[i] } : e)) });
  for (const [agent, state] of Object.entries(b.states)) await push({ agent, state, ...(pubs && { public: pubs[agent] }) });
  const out = {};
  for (const a of F.agents) out["state " + a] = await (await call("/api/state?agent=" + a)).text();
  out["state (default)"] = await (await call("/api/state")).text();
  out.ledger = await (await call("/api/ledger?day=" + DAY)).text();
  for (const a of F.agents) out["ledger " + a] = await (await call(`/api/ledger?day=${DAY}&agent=${a}`)).text();
  // a visitor cannot ask for another day: which day a ping went out is private too
  for (const q of ["", "?day=2026-12-21", "?day=2026-12-19", "?day=x"]) out["ledger " + (q || "(no day)")] = await (await call("/api/ledger" + q)).text();
  out.health = await (await call("/api/health")).text();
  out.socket = sockets.viewer.join("\n");
  // the owner: byte for byte what was pushed
  const login = await call("/api/login", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ password: PASSWORD }) });
  const cookie = (login.headers.get("set-cookie") || "").split(";")[0];
  for (const [agent, state] of Object.entries(b.states)) {
    const t = await (await call("/api/state?agent=" + agent, { headers: { cookie } })).text();
    check(t === JSON.stringify({ ...state, published_at: JSON.parse(t).published_at, readonly: true, redacted: false }), `${how}: the owner's ${agent} is unchanged`);
  }
  const own = await (await call("/api/ledger?day=" + DAY, { headers: { cookie } })).json();
  check(JSON.stringify(own.events) === JSON.stringify(b.events), how + ": the owner's ledger is unchanged");
  const live = sockets.owner.map((x) => JSON.parse(x)).filter((x) => x.type === "events").flatMap((x) => x.events);
  check(JSON.stringify(live) === JSON.stringify(b.events), how + ": the owner's socket is unchanged");
  // the masking broken: the outline must not carry a time either
  const real = HubProto.masker;
  HubProto.masker = () => { throw new Error("mask broke"); };
  await push({ events: b.events.map((e, i) => ({ ...e, id: e.id + "x", ...(evPubs && { pub: { ...evPubs[i], id: e.id + "x" } }) })) });
  await push({ agent: "guardian", state: b.states.guardian, ...(pubs && { public: { ...pubs.guardian, x: 1 } }) });
  out["ledger, mask broken"] = await (await call("/api/ledger?day=" + DAY)).text();
  out["state, mask broken"] = await (await call("/api/state?agent=guardian")).text();
  out["socket, mask broken"] = sockets.viewer.join("\n");
  HubProto.masker = real;
  return out;
}

// two copies of one state in different (hashed) orders: the same items
const canon = (o) => (Array.isArray(o) ? o.map(canon).sort((a, b) => (JSON.stringify(a) < JSON.stringify(b) ? -1 : 1))
  : o && typeof o === "object" ? Object.fromEntries(Object.keys(o).sort().map((k) => [k, canon(o[k])])) : o);
// anything time-like inside a mail or a ping, whatever the field is called (the twin of sweep() in test_hide_times.py)
const ZONE = /(^|_)(e?mails?|inbox|pinned|pings?|pinged|reminders?|nudges?|notifications?|alerts?|digests?|briefs?|reviews?)(_|$)/;
const CLOCK = /\d{4}-\d{2}-\d{2}|(?<!\d)\d{1,2}:\d{2}(?!\d)|\b\d+\s*(?:min|h|hours?|days?|d)\s+ago\b|just now|yesterday/i;
function* sweep(o, path = "", inside = false) {
  if (Array.isArray(o)) for (const x of o) yield* sweep(x, path, inside);
  else if (o && typeof o === "object") for (const [k, v] of Object.entries(o)) {
    if (inside && CLOCK.test(k)) yield path + "." + k;
    yield* sweep(v, path + "." + k, inside || ZONE.test(k));
  } else if (inside && !/\.pings\.at$|\.sources\.date$/.test(path) && ((typeof o === "string" && CLOCK.test(o)) || (typeof o === "number" && Math.abs(o) >= 1e9))) yield path + "=" + o;
}
const same = (a, b) => JSON.stringify(canon(JSON.parse(noStamp(a)))) === JSON.stringify(canon(JSON.parse(noStamp(b))));
const seen = {};
for (const how of ["new", "marked", "old", "none"]) {
  const a = await site(F.a, how), b = await site(F.b, how);
  for (const [out, fx] of [[a, F.a], [b, F.b]])
    for (const [where, text] of Object.entries(out)) {
      const parts = (where.startsWith("socket") ? text.split("\n") : [text]).filter(Boolean).map((x) => JSON.parse(x));
      const found = parts.flatMap((x) => [...sweep(x), ...sweep({ pings: x.events || [] }), ...sweep(where.includes("guardian") && x.agent ? { mail: { ...x, day: { ...x.day, date: "" } } } : {})]);
      check(!found.length, `${how} publisher, ${where}: a time in a mail or a ping: ${found.slice(0, 6).join(" | ")}`);
      const hit = fx.needles.filter((n) => new RegExp(`(?<!\\d)${esc(n)}(?!\\d)`, "i").test(text));
      check(!hit.length, `${how} publisher, ${where}: times a visitor can read: ${hit.slice(0, 8).join(", ")}${hit.length > 8 ? ` and ${hit.length - 8} more` : ""}`);
    }
  for (const where of Object.keys(a)) if (!/broken/.test(where)) check(noStamp(a[where]) === noStamp(b[where]), `${how} publisher, ${where}: the answer changes when only the times change`);
  seen[how] = a;
}
// an older publisher's copy comes out as today's does, counts included
for (const how of ["old", "marked"]) {
  for (const a of F.agents) check(same(seen.new["state " + a], seen[how]["state " + a]), `state ${a}: an ${how} copy and a new one give the same answer`);
  check(noStamp(seen.new.ledger) === noStamp(seen[how].ledger), `ledger: an ${how} copy and a new one give the same answer`);
}
for (const q of ["(no day)", "?day=2026-12-21", "?day=2026-12-19", "?day=x"]) check(seen.new["ledger " + q] === seen.new.ledger, `ledger ${q}: the same answer as without a day`);
const G = JSON.parse(seen.old["state guardian"]), L = JSON.parse(seen.old.ledger);
check(G.times_hidden === true && G.how_many && G.how_many.meetings_today === 2 && G.how_many.booked === 2, "the counts are there");
check(G.tasks.length === F.a.states.guardian.tasks.length && G.redacted === true, "every task is still listed");
check(L.events.length === F.a.events.length && L.events.every((e) => e.untimed === true && e.ts === "")
  && L.events.slice(-3).every((e) => ["done", "ack", "replan"].includes(e.kind)), "no event has a time; finished items and moved blocks are last");
check(L.times_hidden === true && L.day === "" && L.days.length === 0, "the ledger names no day");
const E = (id) => L.events.filter((e) => e.kind === "ping" && e.agent === id)[0];
check(E("guardian").handled === true && !("handled" in E("academic")), "a ping he dealt with later still says so, without the times");
const heldBy = (how) => Object.values((JSON.parse(seen[how]["state equity"]).markets) || {}).flatMap((m) => (m.stocks || []).filter((s) => "position" in s).map((s) => s.symbol));
for (const how of Object.keys(seen)) check(!heldBy(how).length, how + ": visitors can tell which stocks he owns: " + heldBy(how));
check(G.published_at === null && JSON.parse(seen.old["state equity"]).published_at, "Guardian's copy does not say when it last looked");
check(JSON.parse(seen.new["state, mask broken"]).published_at === null, "nor does its outline");
const kept = Object.values(seen.old).join("\n");
for (const t of F.kept) check(kept.includes(t), `kept: ${t} (a sync or a public headline) is still shown`);
if (process.argv[3]) writeFileSync(process.argv[3], JSON.stringify(seen.new));      // the answers a visitor gets, for test_hide_times_pages.py
console.log(failed ? `${failed} failed` : "hide times: all checks passed");
process.exit(failed ? 1 : 0);
