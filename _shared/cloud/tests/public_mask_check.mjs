// A design rule hotfix (2026-12-02, audit M3): what a signed-out visitor can read. The REAL Worker (src/index.js) runs in node
// with an in-memory Durable Object; a fixture full of made-up private values is pushed the way the PC publisher pushes it
// (public copies that still carry raw refs, ids and host-name keys, rows with no public copy, an agent the Worker does not
// know), and then EVERY key and EVERY string of every signed-out answer (/api/state for each agent, /api/ledger, the live
// socket) is searched for each private value, in any case, URL-encoded and inside longer strings. The owner's answers must be
// exactly what was pushed. No network.
//   node _shared/cloud/tests/public_mask_check.mjs        (run by test_public_mask.py)
import { createHash } from "node:crypto";
import { loadWorker, makeSite } from "./worker_harness.mjs";

const PUSH = "test-push-token-0123456789", PASSWORD = "owner-password-for-tests";
// a visitor gets the current day's list only: "now" is the evening of the fixture's day
const RealDate = Date, FIXED = RealDate.parse("2026-11-25T23:59:00+05:30");
globalThis.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [FIXED])); } static now() { return FIXED; } };
const LOCK = "⁣", END = "⁤";
const m = (s) => LOCK + s.replace(/[^\s]/g, "x") + END;          // a masked value, as redact.py writes it
let failed = 0;
const check = (ok, what) => { if (!ok) { failed++; console.log("FAIL:", what); } };

// ---- made-up private values (letters lorem filler never uses: z, k, w, y, j, so a mask can never contain them by chance)
const COURSE_A = "ZQKW7", COURSE_B = "JYWK2";
const TITLE_A = "Zephyrine Ledger Kwazy Sprint", TITLE_B = "Join a Wyvern Projekt Group";
const slug = (t) => t.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const HOST_A = "portal.zorkwood-school.test", HOST_B = "lms.zorkwood-school.test", HOST_C = "jobs.zorkwood-school.test";
const UUID_A = "7e1f0c2a-9b3d-4c5e-8f60-a1b2c3d4e5f6", UUID_B = "0a9b8c7d-6e5f-4a3b-2c1d-f0e9d8c7b6a5";
const TASK_ID = "k7w9z1y3j5", SIGNIN = "signin-2026-11-25", DOWN = "system:down:zorkportal";
const NEW_SECRET = "Wyzkjo Zenkwyth Hedge Plan";
const PRIVATE = [COURSE_A, COURSE_B, slug(TITLE_A), slug(TITLE_B), ...slug(TITLE_A).split("-"), "wyvern", "projekt",
  HOST_A, HOST_B, HOST_C, "zorkwood", "zorkwood-school", UUID_A, UUID_B, TASK_ID, SIGNIN, "zorkportal", NEW_SECRET, "wyzkjo"]
  .filter((x) => x.length >= 4);

const refA = `assess:${COURSE_A}:${slug(TITLE_A)}`, refB = `assess:${COURSE_B}:${slug(TITLE_B)}`;
const bridge = { online: true, last_seen: "2026-11-25T10:00:00+05:30", browser: "Brave", version: "1.4.0",
  portals: { [HOST_A]: { signed_in: true, checked_at: "2026-11-25T09:00:00+05:30" },
    [HOST_B]: { signed_in: false, checked_at: "2026-11-25T09:01:00+05:30" } } };
const academicFull = {
  agent: { status: "Watching 2 courses", status_level: "ok", bridge },
  subjects: [{ ref: `course:${COURSE_A}`, code: COURSE_A, name: "Kwazy Zephyr Studies",
    assessments: [{ ref: refA, title: TITLE_A, status: "todo", changed: { id: "zk01wy" } }] },
  { ref: `course:${COURSE_B}`, code: COURSE_B, assessments: [{ ref: refB, title: TITLE_B, status: "done" }] }],
  due_next: [{ kind: "class", ref: `course:${COURSE_A}`, at: "2026-11-26T09:00:00+05:30" }],
  notes: { [refA]: "my own note about the Kwazy sprint" },
};
const academicPub = {      // what the old publisher (redact.py) sends: text masked, refs, ids, keys and the bridge raw
  agent: { status: "Watching 2 courses", status_level: "ok", bridge },
  subjects: [{ ref: `course:${COURSE_A}`, code: m(COURSE_A), name: m("Kwazy Zephyr Studies"),
    assessments: [{ ref: refA, title: m(TITLE_A), status: "todo", changed: { id: "zk01wy" } }] },
  { ref: `course:${COURSE_B}`, code: m(COURSE_B), assessments: [{ ref: refB, title: m(TITLE_B), status: "done" }] }],
  due_next: [{ kind: "class", ref: `course:${COURSE_A}`, at: "2026-11-26T09:00:00+05:30" }],
  notes: { [refA]: m("my own note about the Kwazy sprint") },
};
const placementFull = { agent: { status: "Watching 2 roles", bridge: { ...bridge, portals: { ...bridge.portals, [HOST_C]: { signed_in: true } } } },
  roles: [{ id: UUID_A, ref: `role:${UUID_A}`, company: "Wyzk Corp", status: "open" }, { id: UUID_B, ref: `role:${UUID_B}`, status: "closed" }],
  events: [{ ref: `role-deadline:${UUID_A}`, at: "2026-11-27T10:00:00+05:30" }] };
const placementPub = { ...placementFull, roles: placementFull.roles.map((r) => ({ ...r, company: r.company ? m(r.company) : undefined })) };
const guardianFull = { agent: { status: "ok", status_level: "ok" }, tasks: [{ id: TASK_ID, ref: `task:${TASK_ID}`, title: "Wyvern errand" }],
  next_notification: { task_id: TASK_ID, agent: "guardian" }, connections: [{ id: "outlook", name: "Outlook mail" }] };
const counterFull = { agent: { status: NEW_SECRET, status_level: "ok", bridge }, plans: [{ ref: `plan:${COURSE_A}`, title: NEW_SECRET }],
  holdings: [1, 2, 3] };
const orchestratorFull = { agents: [{ id: "guardian", name: "Guardian", page: "/guardian/" }, { id: "extra-agent", name: "Counter" }],
  health: { incidents: [{ key: DOWN, title: "Placement is down" }] }, home: { tasks: { next: [{ ref: `task:${TASK_ID}` }] } } };

const events = [
  { id: "e1zkwy", ts: "2026-11-25T10:00:00+05:30", agent: "academic", kind: "ping", ref: refA, title: TITLE_A },
  { id: "e2zkwy", ts: "2026-11-25T10:01:00+05:30", agent: "placement", kind: "alert", ref: `agent:placement:${SIGNIN}`, title: "Sign in again" },
  { id: "e3zkwy", ts: "2026-11-25T10:02:00+05:30", agent: "placement", kind: "ping", ref: `role-deadline:${UUID_A}`, title: "Wyzk Corp closes" },
  { id: "e4zkwy", ts: "2026-11-25T10:03:00+05:30", agent: "orchestrator", kind: "health", ref: DOWN, title: "down" },
  { id: "e5zkwy", ts: "2026-11-25T10:04:00+05:30", agent: "extra-agent", kind: "ping", ref: `plan:${COURSE_B}`, title: NEW_SECRET },
];
// the old publisher's public copy of an event: title masked, ref and id raw; the last one has no public copy (fallback mask)
const withPub = events.map((e, i) => (i === events.length - 1 ? e : { ...e, pub: { ...e, title: m(e.title), group: "Updates" } }));

// ---- the site, with fake sockets so the live broadcast can be read
// strict: the module is evaluated with random, crypto.subtle, fetch and timers all throwing, as Cloudflare demands
let mod;
try { mod = await loadWorker({ strict: true }); }
catch (e) { console.log("FAIL: the Worker module does something Cloudflare rejects at upload:", String(e.message || e).slice(0, 200)); process.exit(1); }
check(typeof crypto.getRandomValues(new Uint8Array(1))[0] === "number" && typeof setTimeout(() => {}, 0) === "object", "globals work again after the load");
const sockets = { viewer: [], owner: [] };
const S = makeSite(mod, { PUSH_TOKEN: PUSH, SITE_PASSWORD: PASSWORD });
const call = (path, init = {}) => S.fetch(new Request("https://site.example.test" + path,
  { ...init, headers: { "cf-connecting-ip": "203.0.113.9", ...(init.headers || {}) } }));
const push = (body) => call("/api/push", { method: "POST", headers: { authorization: "Bearer " + PUSH, "content-type": "application/json" },
  body: JSON.stringify(body) });

// the harness's Hub has no sockets: give each broadcast one viewer and one owner socket that record what they get
const HubProto = mod.Hub.prototype;
const origBroadcast = HubProto.broadcast;
HubProto.broadcast = function (msg, ownerMsg = null) {
  this.ctx.getWebSockets = (tag) => (tag === "viewer" || tag === "owner" ? [{ send: (x) => sockets[tag].push(x) }] : []);
  return origBroadcast.call(this, msg, ownerMsg);
};

const agentsRegistry = { guardian: { num: 1, name: "Outlook & Tasks Guardian" }, placement: { num: 2, name: "Placement" },
  academic: { num: 3, name: "Academic" }, "extra-agent": { num: 5, name: "Example Extra Agent" } };
check((await push({ agents: agentsRegistry, events: withPub })).status === 200, "push events");
const states = { academic: [academicFull, academicPub], placement: [placementFull, placementPub], guardian: [guardianFull, null],
  "extra-agent": [counterFull, counterFull], orchestrator: [orchestratorFull, orchestratorFull] };
for (const [agent, [full, pub]] of Object.entries(states))
  check((await push({ agent, state: full, ...(pub && { public: pub }) })).status === 200, "push state " + agent);

// ---- every key and every string of a JSON value
function* strings(o) {
  if (Array.isArray(o)) for (const x of o) yield* strings(x);
  else if (o && typeof o === "object") for (const [k, v] of Object.entries(o)) { yield k; yield* strings(v); }
  else if (typeof o === "string") yield o;
}
const dec = (s) => { try { return decodeURIComponent(s); } catch (_) { return s; } };
function leaks(label, text) {
  const body = JSON.parse(text);
  const found = new Set();
  const hay = [text, dec(text), ...strings(body)].flatMap((s) => [s, dec(s)]).map((s) => s.toLowerCase());
  for (const p of PRIVATE) {
    const forms = [p.toLowerCase(), encodeURIComponent(p).toLowerCase()];
    if (hay.some((s) => forms.some((f) => s.includes(f)))) found.add(p);
  }
  check(found.size === 0, `${label}: private values readable signed out: ${[...found].map((x) => x.slice(0, 2) + "***").join(", ")}`);
  return body;
}

// ---- signed out: nothing private, in any answer
const pubState = {};
for (const agent of Object.keys(states)) {
  const r = await call("/api/state?agent=" + encodeURIComponent(agent));
  check(r.status === 200, "state " + agent);
  pubState[agent] = leaks("state " + agent, await r.text());
  check(pubState[agent].redacted === true, agent + " marked redacted");
}
const ledText = await (await call("/api/ledger?day=2026-11-25")).text();
const led = leaks("ledger", ledText);
check(led.events.length === events.length, "every event still listed");
const live = sockets.viewer.join("\n");
check(sockets.viewer.length > 0, "the live socket got the events");
for (const msg of sockets.viewer) leaks("live socket", msg);
check(!/zork|zqkw|jywk/i.test(live), "live socket clean");

// ---- the pages can still group and match: refs keep their first part, the same ref gives the same tag everywhere
const tagged = (r, head) => typeof r === "string" && new RegExp(`^${head}:[0-9a-f]{12}$`).test(r);
const A = pubState.academic;
check(tagged(A.subjects[0].ref, "course") && tagged(A.subjects[0].assessments[0].ref, "assess"), "academic refs: prefix + 12 hex");
check(A.due_next.length === 0 && A.how_many.classes_7d >= 0, "the class rows sorted by time are a count (Hide the times, 2026-12-22)");
check(A.subjects[0].ref !== A.subjects[1].ref && A.subjects[0].assessments[0].ref !== A.subjects[1].assessments[0].ref, "different refs stay different");
check(led.events[0].ref === A.subjects[0].assessments[0].ref, "a ledger ping matches its item on the agent page");
check(Object.keys(A.notes)[0] === A.subjects[0].assessments[0].ref, "notes keyed by ref follow the same tag");
check(tagged(led.events[1].ref, "agent") && tagged(led.events[2].ref, "role-deadline") && tagged(led.events[3].ref, "system"), "ledger refs tagged");
check(new Set(led.events.map((e) => e.id)).size === events.length && led.events.every((e) => /^[0-9a-f]{12}$/.test(e.id)), "event ids tagged, still unique");
const again = JSON.parse(await (await call("/api/ledger?day=2026-11-25")).text());
check(JSON.stringify(again.events) === JSON.stringify(led.events), "the same answer on every request (stable for grouping)");
const liveEvents = sockets.viewer.map((x) => JSON.parse(x)).filter((x) => x.type === "events").flatMap((x) => x.events);
check(liveEvents.length === events.length && liveEvents.every((e, i) => e.ref === led.events[i].ref && e.id === led.events[i].id),
  "the live socket uses the same tags as /api/ledger");
check(JSON.stringify(Object.keys(A.agent.bridge.portals)) === JSON.stringify(["portal-1", "portal-2"]), "portal keys renamed");
check(Object.values(A.agent.bridge.portals).some((p) => p.signed_in === true) && A.agent.bridge.browser === "Brave", "portal health still shown");
check(Object.keys(pubState.placement.agent.bridge.portals).sort().join() === "portal-1,portal-2,portal-3", "placement portals renamed");
const P = pubState.placement;
check(P.roles[0].ref === "role:" + P.roles[0].ref.split(":")[1] && P.roles[0].id !== UUID_A && /^[0-9a-f]{12}$/.test(P.roles[0].id), "role id and ref tagged");
check(P.events[0].ref === led.events[2].ref && !P.events[0].at, "a role deadline matches between state and ledger, without its time");
const G = pubState.guardian;
check(G.next_notification === null && /^[0-9a-f]{12}$/.test(G.tasks[0].id), "the task id is tagged; the next reminder is not sent (Hide the times, 2026-12-22)");
check(G.connections[0].id === "outlook", "code-name ids stay (connection health)");
check(pubState.orchestrator.agents[0].id === "guardian" && pubState.orchestrator.agents[1].id === "extra-agent", "agent ids stay (homepage links)");
check(pubState.orchestrator.home.tasks.next.length === 0 && pubState.orchestrator.how_many.tasks_next === 1, "homepage tasks are counts (2026-12-22)");
check(led.agents.guardian.name === "Outlook & Tasks Guardian", "the agents list is unchanged");

// ---- keyed, not a plain hash: a guesser who knows the slug cannot recompute it
const plain = createHash("sha256").update(refA).digest("hex");
check(!plain.includes(A.subjects[0].assessments[0].ref.split(":")[1]), "not a plain SHA-256 of the ref");
const S2 = makeSite(mod, { PUSH_TOKEN: "another-site-secret", SITE_PASSWORD: PASSWORD });
await S2.fetch(new Request("https://b.example.test/api/push", { method: "POST", headers: { authorization: "Bearer another-site-secret",
  "content-type": "application/json" }, body: JSON.stringify({ agent: "academic", state: academicFull, public: academicPub }) }));
const A2 = await (await S2.fetch(new Request("https://b.example.test/api/state?agent=academic"))).json();
check(A2.subjects[0].assessments[0].ref !== A.subjects[0].assessments[0].ref, "another secret gives other tags");

// ---- deny by default: an agent the Worker has no rules for shows an outline only
const C = pubState["extra-agent"];
check(JSON.stringify(Object.keys(C).sort()) === JSON.stringify(["agent", "counts", "name", "number", "outline_only", "published_at", "readonly", "redacted"]),
  "unknown agent: outline keys only");
check(C.name === "Example Extra Agent" && C.number === 5 && C.counts.plans === 1 && C.counts.holdings === 3 && C.agent.status_level === "ok",
  "unknown agent: name, number, status level, counts");

// ---- the owner's answers are exactly what was pushed (byte for byte)
const login = await call("/api/login", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ password: PASSWORD }) });
const cookie = (login.headers.get("set-cookie") || "").split(";")[0];
check(login.status === 200 && cookie.startsWith("sui_owner="), "owner sign-in");
for (const [agent, [full]] of Object.entries(states)) {
  const text = await (await call("/api/state?agent=" + encodeURIComponent(agent), { headers: { cookie } })).text();
  const at = JSON.parse(text).published_at;
  check(text === JSON.stringify({ ...full, published_at: at, readonly: true, redacted: false }), "owner state unchanged: " + agent);
}
const own = await (await call("/api/ledger?day=2026-11-25", { headers: { cookie } })).json();
check(JSON.stringify(own.events) === JSON.stringify(events) && own.redacted === false, "owner ledger unchanged");
check(JSON.stringify(own.agents) === JSON.stringify(agentsRegistry), "owner agents list unchanged");
const ownerLive = sockets.owner.map((x) => JSON.parse(x)).filter((x) => x.type === "events").flatMap((x) => x.events);
check(JSON.stringify(ownerLive) === JSON.stringify(events), "owner socket gets the full events");

// ---- once per change: a push replaces the cached copy; a visitor never sees the old copy or a raw one
const before = await (await call("/api/state?agent=academic")).text();
check(before === await (await call("/api/state?agent=academic")).text(), "a repeated read is the cached copy");
const TITLE_C = "Kwyzjo Second Draft Review", refC = `assess:${COURSE_B}:${slug(TITLE_C)}`;
PRIVATE.push(slug(TITLE_C), "kwyzjo");
const academic2 = { ...academicPub, notes: {}, subjects: [{ ref: `course:${COURSE_B}`, code: m(COURSE_B), assessments: [{ ref: refC, title: m(TITLE_C) }] }] };
await push({ agent: "academic", state: { ...academicFull, extra: TITLE_C }, public: academic2 });
const afterText = await (await call("/api/state?agent=academic")).text();
const after = leaks("state academic after a push", afterText);
const oldRef = A.subjects[0].assessments[0].ref;
check(after.subjects.length === 1 && tagged(after.subjects[0].assessments[0].ref, "assess") && after.subjects[0].assessments[0].ref !== oldRef
  && !afterText.includes(oldRef), "after a push the visitor gets the new copy, never the old one");
const ownAfter = await (await call("/api/state?agent=academic", { headers: { cookie } })).json();
check(ownAfter.extra === TITLE_C && ownAfter.subjects[0].ref === `course:${COURSE_A}`, "an owner read after visitor reads gets the full state, not the masked copy");
const ownLed = await (await call("/api/ledger?day=2026-11-25", { headers: { cookie } })).json();
check(ownLed.events[0].ref === refA && ownLed.redacted === false, "an owner ledger read after visitor reads gets the full events");
await push({ agents: { ...agentsRegistry, academic: { num: 3, name: "Academic Renamed" } } });
check((await (await call("/api/ledger?day=2026-11-25")).json()).agents.academic.name === "Academic Renamed", "an agents push replaces the cached agents list");

// ---- hard safety: if masking throws, a visitor gets the outline, never the raw state and never a 500
const realMasker = mod.Hub.prototype.masker;
mod.Hub.prototype.masker = () => { throw new Error("mask broke"); };
await push({ agent: "placement", state: placementFull, public: { ...placementPub, note: "new" } });
const PRIV2 = `role-deadline:${UUID_B}`;
await push({ events: [{ id: "e6zkwy", ts: "2026-11-25T11:00:00+05:30", agent: "placement", kind: "ping", ref: PRIV2, title: "Wyzk again",
  pub: { id: "e6zkwy", ts: "2026-11-25T11:00:00+05:30", agent: "placement", kind: "ping", ref: PRIV2, title: m("Wyzk again") } }] });
const broken = await call("/api/state?agent=placement");
const bt = await broken.text();
check(broken.status === 200, "a broken mask is not a 500");
const bs = leaks("state placement with a broken mask", bt);
check(bs.outline_only === true && bs.name === "Placement" && bs.number === 2 && bs.counts.roles === 2 && bs.redacted === true, "a broken mask gives the outline");
const bl = await call("/api/ledger?day=2026-11-25");
check(bl.status === 200, "a broken mask: the ledger is not a 500");
const blj = leaks("ledger with a broken mask", await bl.text());
const e6 = blj.events.find((e) => e.outline_only === true);
check(blj.events.filter((e) => e.outline_only).length === 1 && e6.ts === "" && e6.untimed === true && e6.id === null && e6.agent === "placement" && !("ref" in e6), "a new event with a broken mask is an outline");
for (const msg of sockets.viewer) leaks("live socket with a broken mask", msg);
mod.Hub.prototype.masker = realMasker;
await push({ agent: "placement", state: placementFull, public: placementPub });
check(!(await (await call("/api/state?agent=placement")).json()).outline_only, "the mask comes back after the next push");

console.log(failed ? `${failed} failed` : "public mask: all checks passed");
process.exit(failed ? 1 : 0);
