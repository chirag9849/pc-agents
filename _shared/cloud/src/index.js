// Sui agents — public, always-on mirror of the local sub-agent dashboards.
// The owner's PC (publisher.py) POSTs to /api/push with a bearer token; everyone else can
// only read: GET /api/state, GET /api/ledger, and the live WebSocket /api/live.
//
// One narrow write path: the buttons on
// his own phone pushes. Each carries a signed, single-use token that expires in 24 h:
//   token = b64url(JSON {agent, ref, action, task_id?, exp, nonce, ti?, u?}) + "." +
//           b64url(HMAC-SHA256(PUSH_TOKEN, <that first part>))
//   POST /api/act?t=<token>         a tap (ntfy "http" action): verified, queued in the DO
//   GET  /api/act?t=<token>         only for action "open": queued, then 302 to the signed link
//   GET  /api/act/queue   (bearer)  the PC publisher pulls what's waiting
//   POST /api/act/ack     (bearer)  {ids:[...]} applied on the PC: drop them from the queue
// The PC applies them (Guardian Done / Snooze, ledger ack lines). Nothing else is writable.
// Cron (every 10 min): if the PC hasn't pushed or polled for 20 min, ONE ntfy alert (topic in
// the NTFY_TOPIC secret), held over 23:30-07:30 IST, not repeated until pushes resume.
//
// Owner login (a design rule, 2026-11-21; contract: LOGIN_CONTRACT.md). Visitors see the outline; the owner
// sees everything after signing in with his password (Worker secret SITE_PASSWORD, set by him).
//   POST /api/login {password}  -> Set-Cookie sui_owner=<b64url(JSON {typ:"owner", exp, v})>.<b64url(HMAC)>
//                                  (HMAC-SHA256 with PUSH_TOKEN; v = kv "session_version")
//   POST /api/logout            -> clears the cookie (?all=1 with a valid cookie: bump v, everyone out)
//   GET  /api/session           -> {owner: true|false}
// The publisher pushes each state twice ({agent, state, public}) and each event with a `pub` copy (masked
// by _shared/cloud/redact.py). /api/state, /api/ledger and /api/live serve the full copies only to a valid
// cookie; everyone else gets the public copies (+ "redacted": true).
//
// Owner actions and notes from the website (a design rule, 2026-11-22; contract: _shared/OWNER_ACTIONS.md):
//   POST /api/owner/act {agent, ref, action, args}  owner cookie only (401), JSON only (415), allow-listed
//        agent/action (400), 120 per hour (429) -> {ok:true, id, queued:true}. Queued in `acts` with
//        src "site" (the same queue the phone taps use), the PC socket is woken; the publisher applies it.
//
// Relay invites admin (design note, page /relay/invites/): GET /api/relay/overview and POST /api/relay/
// profiles | invites | invites/cancel | invites/rename | profiles/delete | learning | messages. Owner cookie only (401). POSTs:
// JSON content type (415), same-origin Origin (403), small body rebuilt from that route's allowed fields only (one, or
// invite_id and name for a rename), 60 an hour (429). Each goes to one fixed
// path of the invite service (another account) with the Worker secret RELAY_MANAGE_KEY (503 without it). Nothing
// about invites or friends is stored, logged or published here.
//
// Suite invites admin (2026-12-02; page /suite/invites/ since 2026-12-04, the dashboard /suite/ reads the overview too): the same, for the "suite-invite" service, under /api/suite/*
// (overview | profiles | invites | invites/cancel | invites/rename | profiles/delete). Its own secret
// SUITE_MANAGE_KEY and its own change counter. An invite is for the whole suite: there is no platform field (the
// friend picks Windows or Mac at the download), and a body field not on the route's list is dropped.
//
// Suite use counts (2026-12-13, page /suite/): GET /api/suite/usage is the owner's view, one fixed upstream path
// (/admin/usage?days=14: per friend, by the invite's label, per app, per day; counts only). GET /api/suite/usage/public
// is for everyone: per app, only a bucket of the 14-day total and a bucket of how many friends used it ("20+", the steps
// of redact.py APP_BUCKETS). No label, name, id, date or per-friend number reaches it. It is worked out here from the
// owner's view and kept in the kv table for an hour, so visitors never reach the invite service more than once an hour.
//
// Site settings (2026-12-02: nothing about one owner's accounts is in this file). Plain variables, set in
// wrangler.toml [vars]; a site without them simply has fewer features:
//   SITE_URL     public address of the site, e.g. https://agents.example.com. With it: the *.workers.dev address
//                redirects there, and the stale alert's tap opens it. Without it: neither.
//   RELAY_BASE   https address of the Relay invite service. Without it the /api/relay/* routes answer 404.
//   SUITE_BASE   the same for the suite-invite service (/api/suite/*).
// Secrets: PUSH_TOKEN, SITE_PASSWORD, NTFY_TOPIC, RELAY_MANAGE_KEY, SUITE_MANAGE_KEY.
import { DurableObject } from "cloudflare:workers";
import { setup as jobsSetup, isJobsApi, jobsRoute, jobsIntake } from "./jobs.js";
import { visitorOf } from "./visitor.js";
import { hideTimes, hideEventTimes, untimedLast } from "./times.js";   // design note: "Hide the times"
import { setup as rdSetup, isRdApi, isRdPage, rdRoute, rdPage } from "./roledecoder.js";

// no-store + private: several answers depend on the owner cookie, none may sit in a shared cache
const JSON_HDR = { "content-type": "application/json; charset=utf-8", "cache-control": "no-store, private", "vary": "Cookie" };
const json = (obj, status = 200, extra = null) =>
  new Response(JSON.stringify(obj), { status, headers: extra ? { ...JSON_HDR, ...extra } : JSON_HDR });
const ACTIONS = new Set(["done", "snooze", "book", "read", "open", "dismiss", "decode", "skip"]);
const ACT_LIMIT = 20;              // taps per IP per 10 min (a person taps a few; a script gets 429)
const ACT_LIMIT_ALL = 200;         // taps per hour from everyone together
const STALE_MIN = 20;              // the PC is "stopped" after this many minutes without contact
const LOGIN_LIMIT = 8;             // failed sign-ins per IP per hour
const LOGIN_LIMIT_ALL = 60;        // failed sign-ins per hour from everyone together (a spread-out guesser)
const COOKIE = "sui_owner";
// Chat search map (2026-12-04, /chat-search/): the owner's word map from his chat index, pushed by the PC as
// {chatmap: {...}}. Served by GET /api/chatmap to the signed-in owner only. Signed out gets 401 and nothing else: no
// masked copy, no counts (the page draws made-up words for visitors). Never broadcast on /api/live.
// 2026-12-05 (owner: "there should be no cap on the fixed words"): the whole map, every word the PC's export keeps.
// A Durable Object keeps at most 2 MB in one value, so the map's text is stored in parts of CHATMAP_PART characters
// (rows "chatmap:0", "chatmap:1", ...; 500,000 UTF-16 characters are at most 1.5 MB of UTF-8) under one meta row
// "chatmap" = {at, parts, size}, written in one transaction. GET joins the parts without parsing the map again.
// Before saving, the map's shape is checked (chatmapShape) and the parts are joined again and compared with the text.
// The limit is 25 MiB of characters, the most a Workers KV value takes (the ceiling asked for); a full export
// (20,000 terms) is at most 4.5 MB. The request itself may be up to 100 MB on Cloudflare, so one push carries it.
const CHATMAP_MAX = 26214400;      // characters of JSON (25 MiB): the most the PC sends (chatmap_sync.MAX_BYTES stays under it)
const CHATMAP_PART = 500000;       // characters a stored part
// The map's shape, checked before it is saved: "" when it is fine, else what is wrong (never a word of the map).
// A place "p" is three plain numbers; "space" an object; "cuts" (what the PC left out to fit) counts only.
function chatmapShape(m) {
  if (!Array.isArray(m.words) || !Array.isArray(m.links) || !Array.isArray(m.groups) || !m.groups.length)
    return "words, links and groups must be lists";
  const n = m.words.length;
  for (const w of m.words) {
    if (!w || typeof w !== "object" || Array.isArray(w) || typeof w.w !== "string") return "a term is not an object with a text";
    if (w.p !== undefined && !(Array.isArray(w.p) && w.p.length === 3 && w.p.every((v) => typeof v === "number" && Number.isFinite(v))))
      return "a place is not three numbers";
  }
  for (const l of m.links)
    if (!Array.isArray(l) || l.length !== 3 || !l.every(Number.isInteger) || l[0] < 0 || l[1] < 0 || l[0] >= n || l[1] >= n)
      return "a link is not [term, term, count]";
  if (m.space !== undefined && (!m.space || typeof m.space !== "object" || Array.isArray(m.space))) return "space is not an object";
  if (m.cuts !== undefined && (!m.cuts || typeof m.cuts !== "object" || Array.isArray(m.cuts)
    || !Object.values(m.cuts).every((v) => Number.isInteger(v) && v >= 0))) return "cuts holds something other than counts";
  return "";
}
const SESSION_S = 30 * 24 * 3600;  // 30 days

// ---- owner actions from the signed-in website (a design rule, contract: _shared/OWNER_ACTIONS.md §2 and §4)
// POST /api/owner/act {agent, ref, action, args} with the owner cookie -> queued in `acts` (src "site").
// Buttons only mark things in this system: the PC applies them, nothing is ever sent to anyone.
const UNIVERSAL = ["done", "snooze", "mute", "unmute", "note"];
const OWNER_ACTIONS = {
  orchestrator: new Set(UNIVERSAL),
  guardian: new Set([...UNIVERSAL, "due", "book", "nobook", "hide", "unhide", "notimportant", "maketask", "ignoresender",
    "move", "pin", "unpin",   // a design rule: his task order, Outlook pins
    "addtask", "edittask", "donetask", "movetask"]),   // his task controls on the Guardian page (2026-12-13, OWNER_ACTIONS.md section 11)
  placement: new Set([...UNIVERSAL, "notinterested", "interested", "applied", "decode", "skip", "remind"]),
  academic: new Set([...UNIVERSAL, "mutecourse", "unmutecourse"]),
  equity: new Set([...UNIVERSAL, "mutestock", "unmutestock", "review", "addstock",   // addstock: his "+ Add stock" form
    "removestock", "restorestock", "position"]),   // his stock controls (2026-12-13, OWNER_ACTIONS.md section 12)
};
const OWNER_ACT_LIMIT = 120;       // owner actions per hour (a design rule: a person taps a few)
const OWNER_ACT_KEEP_S = 7 * 24 * 3600;   // a site action waits this long for the PC (it may be off for days)
const MAX_REF = 160, MAX_ARGS = 2048, MAX_NOTE = 1000;
const MAX_ADD_ARGS = 6144;         // addstock carries his thesis (<= 1500 chars) and sell condition (<= 500); addtask / edittask his notes (<= 1000)
// addstock (Equity "+ Add stock", OWNER_ACTIONS.md §4): ref stock:new or stock:<TICKER>; only these args, all checked.
const ADD_KEYS = new Set(["stock", "market", "buy_price", "qty", "buy_date", "target", "thesis", "sell_if", "note", "req", "title"]);
const ADD_TEXT = { thesis: 1500, sell_if: 500, note: 200 };
function checkAddStock(ref, a) {
  if (!/^stock:(new|[A-Z0-9][A-Z0-9&-]{0,19})$/.test(ref)) return "addstock needs ref stock:new or stock:<TICKER>";
  for (const k of Object.keys(a)) if (!ADD_KEYS.has(k)) return `addstock does not take ${k}`;
  const ctl = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/;            // newlines are fine in the thesis
  if (typeof a.stock !== "string" || !a.stock.trim() || a.stock.length > 80 || /[\u0000-\u001f\u007f]/.test(a.stock))
    return "stock must be a company name or ticker of 1-80 characters";
  if (a.market != null && !["", "india", "us"].includes(a.market)) return "market must be india or us";
  for (const k of ["buy_price", "qty", "target"])
    if (a[k] != null && !(typeof a[k] === "number" && Number.isFinite(a[k]) && a[k] > 0 && a[k] < 1e9)) return `${k} must be a positive number`;
  if (a.buy_date != null) {
    const d = a.buy_date, t = typeof d === "string" && /^\d{4}-\d{2}-\d{2}$/.test(d) ? Date.parse(d + "T00:00:00Z") : NaN;
    if (!Number.isFinite(t) || new Date(t).toISOString().slice(0, 10) !== d || d < "1950-01-01" || t > Date.now() + 2 * 864e5)
      return "buy_date must be a real date (YYYY-MM-DD), not in the future";
  }
  for (const [k, n] of Object.entries(ADD_TEXT))
    if (a[k] != null && (typeof a[k] !== "string" || a[k].length > n || ctl.test(a[k]))) return `${k} must be text of at most ${n} characters`;
  if (a.req != null && !(typeof a.req === "string" && /^[a-z]{6,16}$/.test(a.req))) return "req must be 6-16 lowercase letters";
  return null;
}

// Guardian task controls (OWNER_ACTIONS.md section 11, design note): addtask on ref task:new; edittask, donetask and
// movetask on ref task:<id>. Only these args, each checked; the Guardian checks them again. There is no delete.
const SAFE_ID = /^[A-Za-z0-9_-]{1,120}$/;
const TASK_KEYS = {
  addtask: ["task", "date", "time", "notes", "list", "parent", "req", "title"],
  edittask: ["task", "date", "time", "notes", "req", "title"],
  donetask: ["done", "req", "title"],
  movetask: ["list", "req", "title"],
};
const TASK_TITLE_MAX = 160, TASK_NOTES_MAX = 1000;
function checkTaskDate(d) {
  if (d === "") return true;                                                   // "" = no date (clears it on edittask)
  if (typeof d !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(d)) return false;
  const t = Date.parse(d + "T00:00:00Z");
  return Number.isFinite(t) && new Date(t).toISOString().slice(0, 10) === d && d >= "2000-01-01" && d <= "2100-12-31";
}
function checkTaskAct(action, ref, a) {
  const okRef = action === "addtask" ? ref === "task:new" : /^task:[A-Za-z0-9_-]{1,64}$/.test(ref) && ref !== "task:new";
  if (!okRef) return action === "addtask" ? "addtask needs ref task:new" : `${action} needs ref task:<id>`;
  for (const k of Object.keys(a)) if (!TASK_KEYS[action].includes(k)) return `${action} does not take ${k}`;
  const text = (v, max, multi) => typeof v === "string" && v.length <= max && !(multi ? /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/ : /[\u0000-\u001f\u007f]/).test(v);
  if (action === "addtask" || (action === "edittask" && a.task != null)) {
    if (!text(a.task, TASK_TITLE_MAX, false) || !a.task.trim()) return `task must be text of 1-${TASK_TITLE_MAX} characters`;
  }
  if (action === "edittask" && a.task == null && a.date == null && a.time == null && a.notes == null)
    return "edittask needs at least one of task, date, time, notes";
  if (a.date != null && !checkTaskDate(a.date)) return "date must be a real date (YYYY-MM-DD)";
  if (a.time != null && !(a.time === "" || (typeof a.time === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(a.time)))) return "time must be HH:MM (24 hours)";
  if (action === "addtask" && a.time && !a.date) return "a time needs a date";
  if (a.notes != null && !text(a.notes, TASK_NOTES_MAX, true)) return `notes must be text of at most ${TASK_NOTES_MAX} characters`;
  for (const k of ["list", "parent"]) if (a[k] != null && !(typeof a[k] === "string" && SAFE_ID.test(a[k]))) return `${k} must be an id`;
  if (action === "movetask" && a.list == null) return "movetask needs list";
  if (action === "donetask" && typeof a.done !== "boolean") return "donetask needs done: true or false";
  if (a.req != null && !(typeof a.req === "string" && /^[a-z]{6,16}$/.test(a.req))) return "req must be 6-16 lowercase letters";
  return null;
}

// Equity stock controls (OWNER_ACTIONS.md section 12, design note): removestock (off his list, kept in an archive),
// restorestock (back from it) and position (buy more / sell some) on ref stock:<TICKER>. Only these args, each checked;
// the Equity agent checks them again. Nothing here moves money: it edits his tracking records only.
const STOCK_KEYS = {
  removestock: ["sell_price", "sell_date", "req", "title"],
  restorestock: ["req", "title"],
  position: ["op", "qty", "price", "date", "remove", "req", "title"],
};
function checkStockDate(d) {
  if (typeof d !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(d)) return false;
  const t = Date.parse(d + "T00:00:00Z");
  return Number.isFinite(t) && new Date(t).toISOString().slice(0, 10) === d && d >= "1950-01-01" && t <= Date.now() + 2 * 864e5;
}
function checkStockAct(action, ref, a) {
  if (!/^stock:[A-Z0-9][A-Z0-9&-]{0,19}$/.test(ref)) return `${action} needs ref stock:<TICKER>`;
  for (const k of Object.keys(a)) if (!STOCK_KEYS[action].includes(k)) return `${action} does not take ${k}`;
  const pos = (v) => typeof v === "number" && Number.isFinite(v) && v > 0 && v < 1e9;
  if (action === "position") {
    if (!["buy", "sell"].includes(a.op)) return "op must be buy or sell";
    if (!pos(a.qty)) return "qty must be a positive number";
    if (!pos(a.price)) return "price must be a positive number";
    if (!checkStockDate(a.date)) return "date must be a real date (YYYY-MM-DD), not in the future";
    if (a.remove != null && (typeof a.remove !== "boolean" || a.op !== "sell")) return "remove is true or false, and only for a sell";
  }
  if (action === "removestock") {
    if (a.sell_price != null && !pos(a.sell_price)) return "sell_price must be a positive number";
    if (a.sell_date != null && !checkStockDate(a.sell_date)) return "sell_date must be a real date (YYYY-MM-DD), not in the future";
  }
  if (a.req != null && !(typeof a.req === "string" && /^[a-z]{6,16}$/.test(a.req))) return "req must be 6-16 lowercase letters";
  return null;
}

// Agents taken off the site: [vars] RETIRED_AGENTS = "id,id" (the owner took Placement off on 2026-12-13). A retired
// agent's state, events, registry entry and buttons are refused on push and left out of every answer, owner's too.
function retiredAgents(env) {
  return new Set(String((env && env.RETIRED_AGENTS) || "").split(",").map((s) => s.trim()).filter(Boolean));
}
function withoutRetired(registry, retired) {
  if (!retired.size || !registry || typeof registry !== "object" || Array.isArray(registry)) return registry;
  return Object.fromEntries(Object.entries(registry).filter(([k]) => !retired.has(k)));
}

// -> {agent, ref, action, args} or a string saying why it was refused (400)
function checkOwnerAct(b) {
  if (!b || typeof b !== "object" || Array.isArray(b)) return "body must be a JSON object";
  const agent = b.agent, ref = b.ref, action = b.action;
  if (typeof agent !== "string" || !Object.hasOwn(OWNER_ACTIONS, agent)) return "unknown agent";
  if (typeof action !== "string" || !OWNER_ACTIONS[agent].has(action)) return `action not allowed for ${agent}`;
  if (typeof ref !== "string" || !ref.trim() || ref.length > MAX_REF || /[\u0000-\u001f]/.test(ref)) return `ref must be 1-${MAX_REF} characters`;
  const args = b.args == null ? {} : b.args;
  if (typeof args !== "object" || Array.isArray(args)) return "args must be an object";
  const maxArgs = action === "addstock" || action === "addtask" || action === "edittask" ? MAX_ADD_ARGS : MAX_ARGS;
  if (new TextEncoder().encode(JSON.stringify(args)).length > maxArgs) return `args over ${maxArgs} bytes`;
  const num = (v, lo, hi) => typeof v === "number" && Number.isFinite(v) && v >= lo && v <= hi;
  const str = (v, max) => typeof v === "string" && v.length <= max;
  if (action === "note" && !str(args.text, MAX_NOTE)) return `note text must be a string of at most ${MAX_NOTE} characters`;
  if (action === "snooze") {
    if (args.minutes == null && args.until == null) return "snooze needs minutes or until";
    if (args.minutes != null && !num(args.minutes, 1, 44640)) return "minutes must be 1-44640";
    if (args.until != null && !str(args.until, 40)) return "until must be a date/time string";
  }
  if ((action === "mute" || action === "unmute") && args.scope != null && !["this", "similar"].includes(args.scope)) return "scope must be this or similar";
  if (action === "remind" && args.hours != null && !num(args.hours, 1, 720)) return "hours must be 1-720";
  if (action === "due" && args.date != null && !str(args.date, 40)) return "date must be a string";
  if (action === "move" && args.after != null && !str(args.after, 160)) return "after must be a ref of at most 160 characters";
  if (args.title != null && !str(args.title, 160)) return "title must be at most 160 characters";
  if (action === "addstock") { const why = checkAddStock(ref, args); if (why) return why; }
  if (TASK_KEYS[action]) { const why = checkTaskAct(action, ref, args); if (why) return why; }
  if (STOCK_KEYS[action]) { const why = checkStockAct(action, ref, args); if (why) return why; }
  return { agent, ref, action, args };
}

function istNow() {
  // ISO with +05:30, the format every agent uses (string comparison works on it)
  const d = new Date(Date.now() + 5.5 * 3600e3);
  return d.toISOString().slice(0, 19) + "+05:30";
}

function sameToken(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

const bearer = (req) => (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");

function b64uDecode(s) {
  s = s.replace(/-/g, "+").replace(/_/g, "/");
  while (s.length % 4) s += "=";
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

// -> payload object, or a string saying why it was refused
async function verifyAct(token, secret) {
  if (!token || !secret || token.length > 1500) return "bad token";
  const dot = token.indexOf(".");
  if (dot < 1) return "bad token";
  const body = token.slice(0, dot), sig = token.slice(dot + 1);
  let ok = false;
  try {
    const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret),
      { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
    ok = await crypto.subtle.verify("HMAC", key, b64uDecode(sig), new TextEncoder().encode(body));
  } catch (_) { ok = false; }
  if (!ok) return "bad signature";
  let p;
  try { p = JSON.parse(new TextDecoder().decode(b64uDecode(body))); } catch (_) { return "bad token"; }
  if (!p || typeof p !== "object") return "bad token";
  if (!ACTIONS.has(p.action) || !p.agent || !p.ref || !p.nonce) return "bad token";
  if (!(Number(p.exp) > Date.now() / 1000)) return "expired";
  if (Number(p.exp) > Date.now() / 1000 + 25 * 3600) return "bad token";     // 24 h at most
  return p;
}

// ---- owner session
const b64uEncode = (bytes) => {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};
const hmacKey = (secret, use) => crypto.subtle.importKey("raw", new TextEncoder().encode(secret),
  { name: "HMAC", hash: "SHA-256" }, false, [use]);

async function signSession(secret, v) {
  const body = b64uEncode(new TextEncoder().encode(JSON.stringify(
    { typ: "owner", exp: Math.floor(Date.now() / 1000) + SESSION_S, v })));
  const sig = await crypto.subtle.sign("HMAC", await hmacKey(secret, "sign"), new TextEncoder().encode(body));
  return body + "." + b64uEncode(new Uint8Array(sig));
}

function readCookie(req, name) {
  for (const part of (req.headers.get("cookie") || "").split(";")) {
    const i = part.indexOf("=");
    if (i > 0 && part.slice(0, i).trim() === name) return part.slice(i + 1).trim();
  }
  return "";
}

// true when the request carries a valid, unexpired owner cookie of the current session version
async function verifySession(req, secret, version) {
  const token = readCookie(req, COOKIE);
  if (!token || !secret || token.length > 600) return false;
  const dot = token.indexOf(".");
  if (dot < 1) return false;
  const body = token.slice(0, dot), sig = token.slice(dot + 1);
  try {
    if (!await crypto.subtle.verify("HMAC", await hmacKey(secret, "verify"), b64uDecode(sig), new TextEncoder().encode(body))) return false;
    const p = JSON.parse(new TextDecoder().decode(b64uDecode(body)));
    // typ keeps a phone-button token (same key) from ever passing as a session
    return !!p && p.typ === "owner" && Number(p.exp) > Date.now() / 1000 && p.v === version;
  } catch (_) { return false; }
}

// constant time, whatever the lengths: compare SHA-256 digests
async function samePassword(given, real) {
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([crypto.subtle.digest("SHA-256", enc.encode("sui:" + given)),
    crypto.subtle.digest("SHA-256", enc.encode("sui:" + real))]);
  const x = new Uint8Array(a), y = new Uint8Array(b);
  let r = 0;
  for (let i = 0; i < x.length; i++) r |= x[i] ^ y[i];
  return r === 0;
}

const cookieHeader = (req, value, maxAge) => {
  // Secure everywhere except plain-http local testing (wrangler dev on 127.0.0.1)
  const secure = new URL(req.url).protocol === "https:" ? "; Secure" : "";
  return `${COOKIE}=${value}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${maxAge}${secure}`;
};

// ---- fallback masks, same format as redact.py, for rows pushed before the login existed (no `pub`)
const LOCK = "\u2063", END = "\u2064";
const LOREM = "loremipsumdolorsitametconsecteturadipiscingelitseddoeiusmodtemporincididuntutlaboreetdolore" +
  "magnaaliquautenimadminimveniamquisnostrudexercitationullamcolaborisnisiutaliquipexeacommodo";
const TIMEISH = /^\d{4}-\d{2}-\d{2}([T ]\d{2}(:\d{2}){0,2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})?)?$|^\d{1,2}:\d{2}(:\d{2})?$/;
const KEEP_KEYS = new Set(["id", "task_id", "ref", "kind", "type", "status", "status_level", "level", "priority",
  "mode", "agent", "symbol", "short", "color", "page", "currency", "at", "ts", "start", "end", "due", "date",
  "day", "d", "t", "channels", "outcome"]);
const URL_KEYS = new Set(["link", "url", "url_local", "application_url", "jd_url", "portal_url", "portal", "file_url"]);
const EVENT_KEEP = new Set(["id", "ts", "day", "agent", "kind", "channels", "outcome", "ref", "needs_decision", "span", "priority"]);

function maskValue(v) {
  if (v === null || v === undefined || typeof v === "boolean") return v;
  if (typeof v === "number") return LOCK + (Number.isInteger(v) ? "0000" : "0000.00") + END;
  if (typeof v === "string") {
    if (v === "" || v.startsWith(LOCK)) return v;
    let out = "", i = 0;
    for (const ch of v.split(/\s+/).filter(Boolean).join(" ")) {
      if (out.length >= 120) break;
      if (ch === " ") { out += " "; continue; }
      const c = LOREM[i++ % LOREM.length];
      out += ch !== ch.toLowerCase() ? c.toUpperCase() : c;
    }
    return LOCK + (out.trimEnd() || "x") + END;
  }
  if (Array.isArray(v)) return v.map(maskValue);
  if (typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, maskValue(x)]));
  return LOCK + "x" + END;
}

// same rules as groupOf() in _shared/sui/agentpage.js and group_of() in redact.py: the ping type, worked
// out from the full title before it is masked
const GROUPS = ["Urgent", "Deadlines", "Reminders", "New", "News", "Summaries ready", "Booked time", "Emails", "Tasks", "Done", "Updates", "Routine news"];
function groupOf(e) {
  const t = e.title || "", d = e.detail || "";
  if (e.group && GROUPS.includes(e.group)) return e.group;
  if (e.priority === "low") return "Routine news";
  if (e.kind === "alert" || e.priority === "high") return "Urgent";
  if (e.kind === "digest" || /^(summary ready|lecture summary|full analysis ready|revision pack|first draft|flashcards|tonight's brief)/i.test(t)) return "Summaries ready";
  if (/^(reminder|cold-call|tomorrow's prep|up next)/i.test(t) || /^up next/i.test(d)) return "Reminders";
  if (/^(deadline|due |submitted|new assignment)|closes within/i.test(t) || /^deadline/i.test(d)) return "Deadlines";
  if (e.kind === "block" || e.kind === "replan") return "Booked time";
  if (e.kind === "mail") return "Emails";
  if (/^(positive|negative|neutral)\b/i.test(d)) return "News";
  if (/^new\b/i.test(t) || /^new /i.test(d)) return "New";
  if (e.kind === "done") return "Done";
  if (e.kind === "task" || e.kind === "merge") return "Tasks";
  return "Updates";
}

// Refs and key names, as in redact.py: a ref kind whose rest is an opaque id stays; any other kind
// ("assess:<course>:<title slug>", "course:<code>") loses its rest. An unknown agent keeps no ref rest at all.
// Data used as a key name (a portal host name) is replaced. This push-time fallback drops rather than hashes, so
// even the stored public copy holds no private rest; every signed-out read then goes through publicView (below).
const OPEN_REFS = new Set(["task", "mail", "role", "role-deadline", "stock", "stock-news", "system", "agent"]);
// The agents this file has masking rules for. One list for both masks: the push-time fallback below (plus the
// ledger's own "system" lines) and the read-time walk further down (deny by default: any other agent id gets an outline).
const PUBLIC_AGENTS = new Set(["orchestrator", "guardian", "placement", "academic", "equity", "relay", "counter"]);
const KNOWN_AGENTS = new Set([...PUBLIC_AGENTS, "system"]);
// Agents whose numbers are money, holdings or trade sizes: every number masked for visitors.
const MONEY_AGENTS = new Set(["equity", "counter"]);
// Push-time fallback: an agent in NAME_HIDDEN keeps no "symbol" value and no stock name used as a key. Equity keeps its tickers.
const NAME_HIDDEN = new Set(["counter"]);
const REF_KEYS = new Set(["ref", "source_ref", "parent_ref"]);
const PLAIN_KEY = /^[a-z_][a-z0-9_-]*$/;
function publicRef(r, known) {
  if (typeof r !== "string" || r === "" || r.startsWith(LOCK)) return r;
  const i = r.indexOf(":");
  if (i < 0) return "hidden";
  const kind = r.slice(0, i);
  return known && OPEN_REFS.has(kind) ? r : kind + ":hidden";
}

function maskEvent(e) {
  const out = {};
  const known = KNOWN_AGENTS.has((e || {}).agent);
  for (const [k, v] of Object.entries(e || {})) {
    if (k === "origin" || k === "pub" || k === "group") continue;
    out[k] = REF_KEYS.has(k) ? publicRef(v, known) : EVENT_KEEP.has(k) ? v : maskValue(v);
  }
  out.group = groupOf(e || {});
  return out;
}

// stricter than redact.py (it doesn't know each agent's shape): text masked, numbers kept except Equity's.
// An agent it does not know is denied by default: every number masked, field names outside KEEP_KEYS replaced.
function maskState(o, agent, key = "", top = true) {
  const known = KNOWN_AGENTS.has(agent);
  if (Array.isArray(o)) return o.map((x) => maskState(x, agent, key, false));
  if (o && typeof o === "object") {
    let n = 0;
    return Object.fromEntries(Object.entries(o).map(([k, x]) => {
      const name = !known ? (KEEP_KEYS.has(k) || (top && k === "agent") || /(_at|_date|_ts|_time)$/.test(k) ? k : "field" + ++n)
        : (!MONEY_AGENTS.has(agent) || NAME_HIDDEN.has(agent)) && !PLAIN_KEY.test(k) ? "field" + ++n : k;
      return [name, REF_KEYS.has(k) ? publicRef(x, known) : maskState(x, agent, k, false)];
    }));
  }
  if (o === null || typeof o === "boolean") return o;
  if (typeof o === "number") return MONEY_AGENTS.has(agent) || !known ? maskValue(o) : o;
  if (typeof o !== "string" || o === "" || o.startsWith(LOCK)) return o;
  if (URL_KEYS.has(key)) return "";
  if (!known && !TIMEISH.test(o)) return maskValue(o);
  if (NAME_HIDDEN.has(agent) && (key === "symbol" || key === "sym")) return maskValue(o);
  if (TIMEISH.test(o) || KEEP_KEYS.has(key) || /(_at|_date|_ts|_time)$/.test(key)) return o;
  return maskValue(o);
}

// ---- the visitors' copy, cleaned again at READ time (a design rule hotfix, 2026-12-02, audit finding M3)
// Publishers before the 2 Dec redact.py fix kept three things readable in their public copies: refs ("assess:<course>:<slug of the
// assignment's title>", "course:<code>", "agent:placement:signin-<date>", "role-deadline:<uuid>"), ids, and object
// KEYS (the school portals' host names under agent.bridge.portals: masking only ever walked values). The PC may run
// an older publisher for a while, and rows already stored keep their old public copy, so every signed-out answer is
// cleaned here, whatever was pushed:
//   refs  -> "<first segment>:<12 hex>" (keyed hash of the whole ref): pages still group, match and de-duplicate
//            (the same ref gives the same answer in /api/state, /api/ledger and the live socket), nothing readable
//   ids   -> 12 hex, the same keyed hash; single-word code names (agent ids, "outlook", "calendar") stay
//   keys  -> keys under `portals` and keys that look like host names become portal-1, portal-2... (order by keyed
//            hash, so the real names leave no trace); ref-like keys get the ref hash; other odd keys "k-<12 hex>"
//   times -> gone ("Hide the times", design note): how many meetings, tasks and deadlines, never when; nor when a
//            mail arrived, a ping was sent (its day too) or Guardian last looked (times.js)
//   agents this file does not know (a new agent) -> only an outline: name, number, status level, list counts
// The key is HMAC-SHA256(PUSH_TOKEN, "sui public mask v1"): an existing secret, never published. A plain hash of a
// guessable slug could be reversed by guessing; a keyed one cannot. The owner's answers are never touched.
// SHA-256 is written out here (synchronous): Web Crypto is async per call, and a free-plan Worker has 10 ms of CPU.
const REF_KEY = /^(ref|refs|after|parent_ref)$|_refs?$/;
const ID_KEY = /(^|_)ids?$/;
const REFISH = /^[a-z][a-z0-9-]{0,23}:(?!\/\/)\S+$/;            // "assess:...", "role-deadline:...", "down:academic"
const WORD_ID = /^[a-z]{2,20}$/;                                  // code names: "guardian", "outlook", "calendar"
const SAFE_KEY = /^[A-Za-z0-9_$@&]{1,48}$|^[A-Z0-9&][A-Z0-9&.-]{0,23}$/;   // field names; tickers (M&M, BAJAJ-AUTO, TCS.BO)

const SHA_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01,
  0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
  0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
  0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08,
  0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
const SHA_IV = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
const SHA_W = new Uint32Array(64);

function shaBlock(h, b, off) {
  const w = SHA_W;
  for (let i = 0; i < 16; i++) w[i] = (b[off + 4 * i] << 24) | (b[off + 4 * i + 1] << 16) | (b[off + 4 * i + 2] << 8) | b[off + 4 * i + 3];
  for (let i = 16; i < 64; i++) {
    const x = w[i - 15], y = w[i - 2];
    w[i] = w[i - 16] + ((x >>> 7 | x << 25) ^ (x >>> 18 | x << 14) ^ (x >>> 3)) + w[i - 7] + ((y >>> 17 | y << 15) ^ (y >>> 19 | y << 13) ^ (y >>> 10));
  }
  let a = h[0], c1 = h[1], c2 = h[2], d = h[3], e = h[4], f = h[5], g = h[6], k = h[7];
  for (let i = 0; i < 64; i++) {
    const t1 = (k + ((e >>> 6 | e << 26) ^ (e >>> 11 | e << 21) ^ (e >>> 25 | e << 7)) + ((e & f) ^ (~e & g)) + SHA_K[i] + w[i]) | 0;
    const t2 = (((a >>> 2 | a << 30) ^ (a >>> 13 | a << 19) ^ (a >>> 22 | a << 10)) + ((a & c1) ^ (a & c2) ^ (c1 & c2))) | 0;
    k = g; g = f; f = e; e = (d + t1) | 0; d = c2; c2 = c1; c1 = a; a = (t1 + t2) | 0;
  }
  h[0] = (h[0] + a) | 0; h[1] = (h[1] + c1) | 0; h[2] = (h[2] + c2) | 0; h[3] = (h[3] + d) | 0;
  h[4] = (h[4] + e) | 0; h[5] = (h[5] + f) | 0; h[6] = (h[6] + g) | 0; h[7] = (h[7] + k) | 0;
}

// SHA-256 of (bytes already folded into `state`, `done` of them, a multiple of 64) + msg
function shaFrom(state, done, msg) {
  const h = Int32Array.from(state);
  const full = msg.length - (msg.length % 64);
  for (let off = 0; off < full; off += 64) shaBlock(h, msg, off);
  const rest = msg.length - full, tail = new Uint8Array(rest + 9 > 64 ? 128 : 64);
  tail.set(msg.subarray(full));
  tail[rest] = 0x80;
  const bits = (done + msg.length) * 8;
  const dv = new DataView(tail.buffer);
  dv.setUint32(tail.length - 8, Math.floor(bits / 2 ** 32));
  dv.setUint32(tail.length - 4, bits >>> 0);
  for (let off = 0; off < tail.length; off += 64) shaBlock(h, tail, off);
  const out = new Uint8Array(32), ov = new DataView(out.buffer);
  for (let i = 0; i < 8; i++) ov.setInt32(4 * i, h[i]);
  return out;
}

// -> msg => HMAC-SHA256(key, msg) bytes; the two padded key blocks are folded in once
function hmacSha256(key) {
  let k = typeof key === "string" ? new TextEncoder().encode(key) : key;
  if (k.length > 64) k = shaFrom(SHA_IV, 0, k);
  const pad = (x) => { const b = new Uint8Array(64); b.set(k); for (let i = 0; i < 64; i++) b[i] ^= x; return b; };
  const inner = Int32Array.from(SHA_IV), outer = Int32Array.from(SHA_IV);
  shaBlock(inner, pad(0x36), 0);
  shaBlock(outer, pad(0x5c), 0);
  return (msg) => shaFrom(outer, 64, shaFrom(inner, 64, typeof msg === "string" ? new TextEncoder().encode(msg) : msg));
}

const hex12 = (b) => Array.from(b.subarray(0, 6), (x) => x.toString(16).padStart(2, "0")).join("");
// No PUSH_TOKEN (a site not set up): a random key, never readable. Made on first use, inside a request: Cloudflare
// refuses a script that makes random values at module scope (deploy error 10021, 2026-12-02).
let FALLBACK_KEY = null;
const fallbackKey = () => (FALLBACK_KEY ??= crypto.getRandomValues(new Uint8Array(32)));
const MASKERS = new Map();

// -> the masker for this site's secret: {tag(s), ref(s), id(s, agentIds), key(k)}
function publicMasker(secret) {
  const s = String(secret || "");
  let m = MASKERS.get(s);
  if (m) return m;
  const mac = hmacSha256(hmacSha256(s ? s : fallbackKey())("sui public mask v1"));
  const memo = new Map(), keys = new Map();
  const tag = (x) => {
    let v = memo.get(x);
    if (v === undefined) {
      if (memo.size > 50000) memo.clear();
      v = hex12(mac(x));
      memo.set(x, v);
    }
    return v;
  };
  m = {
    tag, keys,
    ref(r) {
      const i = r.indexOf(":"), head = i > 0 ? r.slice(0, i) : "";
      return (/^[a-z][a-z0-9-]{0,23}$/.test(head) ? head : "ref") + ":" + tag("ref\u0000" + r);
    },
    id: (v, agentIds) => (agentIds.has(v) || WORD_ID.test(v) ? v : tag("ref\u0000" + v)),
  };
  MASKERS.set(s, m);
  return m;
}

function hostLike(k) {
  const m = /^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.([a-z][a-z0-9-]*)$/i.exec(k);
  return !!m && !TIMEISH.test(k) && (m[1].length >= 3 || (m[1].length >= 2 && k !== k.toUpperCase()));
}

// What becomes of one object key (memoised per masker: most keys are the same few field names): HOST for a key that
// looks like a host name, else its visitors' name.
const HOST = Symbol("host");
function keyName(m, k) {
  let v = m.keys.get(k);
  if (v === undefined) {
    if (hostLike(k)) v = HOST;
    else if (k.startsWith(LOCK) || SAFE_KEY.test(k) || TIMEISH.test(k)) v = k;
    else if (REFISH.test(k)) v = m.ref(k);
    else v = "k-" + m.tag("key\u0000" + k);
    if (m.keys.size > 50000) m.keys.clear();
    m.keys.set(k, v);
  }
  return v;
}

// The visitors' copy of any value: refs, ids and keys as above; everything else as the publisher made it.
function publicView(o, m, agentIds, key = "") {
  if (Array.isArray(o)) return o.map((x) => publicView(x, m, agentIds, key));
  if (o && typeof o === "object") {
    const out = {};
    let hosts = null;
    for (const k in o) {
      if (!Object.hasOwn(o, k)) continue;
      const nk = key === "portals" ? HOST : keyName(m, k);
      if (nk === HOST) { (hosts ||= []).push(k); continue; }
      out[Object.hasOwn(out, nk) ? "k-" + m.tag("key\u0000" + k) : nk] = publicView(o[k], m, agentIds, k);
    }
    if (hosts) {   // portal-1, portal-2... in the order of a keyed hash: the real names leave no trace, not even their order
      hosts.sort((a, b) => (m.tag("key\u0000" + a) < m.tag("key\u0000" + b) ? -1 : 1));
      hosts.forEach((k, i) => { out[Object.hasOwn(out, "portal-" + (i + 1)) ? "k-" + m.tag("key\u0000" + k) : "portal-" + (i + 1)] = publicView(o[k], m, agentIds, k); });
    }
    return out;
  }
  if (typeof o !== "string" || o === "" || o.charCodeAt(0) === 0x2063) return o;
  if (key === "ref" || REF_KEY.test(key)) return m.ref(o);
  if (ID_KEY.test(key)) return m.id(o, agentIds);
  if (o.indexOf(":") > 0 && REFISH.test(o) && !URL_KEYS.has(key)) return m.ref(o);
  return o;
}

// Deny by default: an agent this file has no rules for gets an outline only, never its pushed copy.
function outlineState(agent, st, registry) {
  const meta = registry && typeof registry === "object" && registry[agent] && typeof registry[agent] === "object" ? registry[agent] : {};
  const level = st && st.agent && typeof st.agent === "object" ? st.agent.status_level : null;
  const counts = {};
  for (const [k, v] of Object.entries(st && typeof st === "object" ? st : {}))
    if (Array.isArray(v) && /^[a-z_][a-z0-9_]{0,40}$/.test(k)) counts[k] = v.length;
  return {
    agent: { status_level: typeof level === "string" && /^[a-z]{1,12}$/.test(level) ? level : null },
    name: typeof meta.name === "string" ? meta.name.slice(0, 80) : null,
    number: Number.isInteger(meta.num) ? meta.num : null,
    counts, outline_only: true,
  };
}

// Guardian's state is pushed when it has read his mail, so for a visitor its publish time is a "last checked" time
const publicStamp = (agent, at) => (agent === "guardian" ? null : at);

// The hard safety: what a visitor gets when the walk fails. Built only from the agents list and list lengths.
function safeOutline(agent, raw, reg) {
  const base = { agent: { status_level: null }, name: null, number: null, counts: {}, outline_only: true };
  try {
    let st = null, at = null;
    try { const s = JSON.parse(raw); st = s.state; at = typeof s.at === "string" ? s.at.slice(0, 40) : null; } catch (_) {}
    let registry = {};
    try { registry = JSON.parse(reg); } catch (_) {}
    return JSON.stringify({ ...outlineState(agent, st, registry), published_at: publicStamp(agent, at), readonly: true, redacted: true });
  } catch (_) {
    return JSON.stringify({ ...base, readonly: true, redacted: true });
  }
}
function safeEvent(r, ids) {
  let e = {};
  try { e = JSON.parse(r.body ?? r.pub) || {}; } catch (_) {}
  const word = (v) => typeof v === "string" && WORD_ID.test(v) ? v : null;
  return { id: null, ts: "", untimed: true,
    agent: typeof e.agent === "string" && ids && ids.has(e.agent) ? e.agent : null, kind: word(e.kind), outline_only: true };
}

// ---- Invite admin (Relay 2026-11-28, Suite 2026-12-02): the owner's admin for the download invites
// One table per invite service: where it lives (a variable), which secret holds its key, and which upstream paths
// the site routes reach. Each site route reaches ONE fixed upstream path and passes on only its listed fields.
const INVITE_ROUTES = {   // site path -> the only upstream path it reaches, and the only body fields passed on
  "/api/relay/overview": { svc: "relay", method: "GET", path: "/admin/overview" },
  "/api/relay/profiles": { svc: "relay", method: "POST", path: "/admin/profiles", field: "name", max: 60 },
  "/api/relay/invites": { svc: "relay", method: "POST", path: "/admin/invites", field: "profile_id", max: 128 },
  "/api/relay/invites/cancel": { svc: "relay", method: "POST", path: "/admin/invites/cancel", field: "invite_id", max: 128 },
  "/api/relay/profiles/delete": { svc: "relay", method: "POST", path: "/admin/profiles/delete", field: "profile_id", max: 128 },
  "/api/relay/invites/rename": { svc: "relay", method: "POST", path: "/admin/invites/rename", field: "invite_id", max: 128,
    also: { field: "name", max: 40, empty: true } },                         // an empty name clears it
  "/api/relay/learning": { svc: "relay", method: "POST", path: "/admin/learning", field: "state", only: ["on", "off"] },
  "/api/relay/messages": { svc: "relay", method: "POST", path: "/admin/messages", field: "state", only: ["on", "off"] },   // friends' messages
  "/api/suite/overview": { svc: "suite", method: "GET", path: "/admin/overview" },
  "/api/suite/profiles": { svc: "suite", method: "POST", path: "/admin/profiles", field: "name", max: 60 },
  "/api/suite/invites": { svc: "suite", method: "POST", path: "/admin/invites", field: "profile_id", max: 128 },
  "/api/suite/invites/cancel": { svc: "suite", method: "POST", path: "/admin/invites/cancel", field: "invite_id", max: 128 },
  "/api/suite/profiles/delete": { svc: "suite", method: "POST", path: "/admin/profiles/delete", field: "profile_id", max: 128 },
  "/api/suite/invites/rename": { svc: "suite", method: "POST", path: "/admin/invites/rename", field: "invite_id", max: 128,
    also: { field: "name", max: 40, empty: true } },
  "/api/suite/usage": { svc: "suite", method: "GET", path: "/admin/usage?days=14" },       // owner only, like the rest
};
const INVITE_SERVICES = {   // service -> the variable with its address, the secret with its key, its words
  relay: { base: "RELAY_BASE", key: "RELAY_MANAGE_KEY", name: "Relay", table: "relay_writes" },
  suite: { base: "SUITE_BASE", key: "SUITE_MANAGE_KEY", name: "Suite", table: "suite_writes" },
};
const INVITE_WRITE_LIMIT = 60;      // changes per hour, per service
const INVITE_MAX_BODY = 1024;
const INVITE_TIMEOUT_MS = 10000;

// Suite use counts for everyone: the apps counted and the one number a visitor sees for each (as a bucket only)
const SUITE_USAGE_PARTS = [
  { id: "jarvis", name: "Jarvis", main: "commands" },
  { id: "second-brain", name: "Second Brain", main: "cards" },
  { id: "agents", name: "Agents", main: "events" },
];
const SUITE_USAGE_DAYS = 14;
const SUITE_USAGE_PATH = "/admin/usage?days=14";
const SUITE_USAGE_KEEP_MS = 3600e3;     // a public answer is reused for an hour
const SUITE_USAGE_RETRY_MS = 300e3;     // after a failed read, the service is not asked again for 5 minutes
const USAGE_BUCKETS = [100, 50, 20, 10, 5, 1];    // the same steps as redact.py APP_BUCKETS
const usageBucket = (n) => (Number.isInteger(n) && n >= 1 ? USAGE_BUCKETS.find((b) => n >= b) + "+" : null);

// the owner's usage answer -> what a visitor may see. Built from a fixed list, so no other field can pass.
function publicUsage(data) {
  if (!data || typeof data !== "object" || !Array.isArray(data.friends)) return null;
  const n = (v) => (Number.isInteger(v) && v > 0 ? v : 0);
  const used = (f, { id, main }) => !!f && typeof f === "object" && n(f.parts?.[id]?.totals?.[main]) > 0;
  const parts = SUITE_USAGE_PARTS.map((p) => ({ id: p.id, name: p.name, word: p.main,
    total: usageBucket(n(data.totals?.[p.id]?.[p.main])), friends: usageBucket(data.friends.filter((f) => used(f, p)).length) }));
  const friends = data.friends.filter((f) => SUITE_USAGE_PARTS.some((p) => used(f, p))).length;
  return { days: SUITE_USAGE_DAYS, friends: usageBucket(friends), parts };
}

// The service's address from its variable: https, no path, no credentials. Anything else counts as "not set up".
function inviteBase(env, svc) {
  const raw = String(env[INVITE_SERVICES[svc].base] || "").trim();
  if (!raw) return "";
  let u;
  try { u = new URL(raw); } catch (_) { return ""; }
  if (u.protocol !== "https:" || u.username || u.password || u.search || u.hash || (u.pathname !== "/" && u.pathname !== "")) return "";
  return u.origin;
}

// One call to the invite service. Nothing here is logged: the request carries the key, the answers can carry PINs.
async function inviteUpstream(base, route, key, body) {
  const secret = INVITE_SERVICES[route.svc].key;
  let r = null, data = null;
  try {
    r = await fetch(base + route.path, { method: route.method, body,
      headers: { authorization: "Bearer " + key, ...(body && { "content-type": "application/json" }) },
      redirect: "manual", signal: AbortSignal.timeout(INVITE_TIMEOUT_MS) });    // manual: the key follows no redirect
    data = await r.json();
  } catch (e) {
    if (e && e.name === "TimeoutError")
      return json({ error: "the invite service took too long to answer. Refresh to see whether the change went through." }, 504);
    if (!r) return json({ error: "could not reach the invite service" }, 502);
  }
  if (r.status === 401 || r.status === 403)      // never a 401 to the page: that means "you are signed out"
    return json({ error: `the invite service refused the site's key. Check the ${secret} secret.` }, 502);
  if (JSON.stringify(data).includes(JSON.stringify(key).slice(1, -1))) data = null;   // the key never reaches the browser
  if (r.ok && data && typeof data === "object" && !Array.isArray(data)) return json(data);
  const said = data && typeof data.error === "string" ? data.error.slice(0, 300) : "";
  return json({ error: said || `the invite service gave an unexpected answer (status ${r.status})` },
    r.status >= 400 && r.status < 600 ? r.status : 502);
}

export class Hub extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec(`CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, ts TEXT, day TEXT, agent TEXT, body TEXT)`);
    this.sql.exec(`CREATE INDEX IF NOT EXISTS events_day ON events(day)`);
    this.sql.exec(`CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT)`);
    // phone taps: nonce = single use; state queued -> applied (kept until it expires, so a replay fails)
    this.sql.exec(`CREATE TABLE IF NOT EXISTS acts(nonce TEXT PRIMARY KEY, exp INTEGER, at TEXT, state TEXT, body TEXT)`);
    this.sql.exec(`CREATE TABLE IF NOT EXISTS hits(ip TEXT, t INTEGER)`);
    // a design rule: failed sign-ins (rate limit), and each event's public copy next to the full one
    this.sql.exec(`CREATE TABLE IF NOT EXISTS logins(ip TEXT, t INTEGER)`);
    // a design rule: owner actions from the website (rate limit only; the items themselves go in `acts`)
    this.sql.exec(`CREATE TABLE IF NOT EXISTS owner_acts(t INTEGER)`);
    this.sql.exec(`CREATE TABLE IF NOT EXISTS relay_writes(t INTEGER)`);   // Relay invites: rate limit only (times)
    this.sql.exec(`CREATE TABLE IF NOT EXISTS suite_writes(t INTEGER)`);   // Suite invites: the same, counted apart
    const cols = this.sql.exec(`PRAGMA table_info(events)`).toArray().map((r) => r.name);
    if (!cols.includes("pub")) this.sql.exec(`ALTER TABLE events ADD COLUMN pub TEXT`);
    jobsSetup(this.sql);   // the owner's Jobs portal (jobs.js; an empty stub in the public copy)
    rdSetup(this.sql);     // Role Decoder: counts, PIN hashes, spend (roledecoder.js; an empty stub in the public copy)
    this.lastPollSaved = 0;
    // Visitors' copies, made once per change (a design rule hotfix): the walk runs here, in the Durable Object, never per read.
    this.pubCache = new Map();   // agent -> {raw, reg, out}: out is the /api/state answer for that exact stored state + agents list
    this.evCache = new Map();    // stored event (its pub or body text) -> its visitors' copy
    this.regCache = null;        // {raw, out}: the agents list as visitors see it
    // keep-alive pings are answered without waking the object (no request, no duration)
    this.ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  kvGet(k, dflt = null) {
    const r = this.sql.exec(`SELECT v FROM kv WHERE k = ?`, k).toArray();
    return r.length ? JSON.parse(r[0].v) : dflt;
  }
  kvPut(k, v) { this.sql.exec(`INSERT OR REPLACE INTO kv VALUES(?, ?)`, k, JSON.stringify(v)); }

  // The chat map in parts (see CHATMAP_PART). A part never ends inside a surrogate pair. Old parts go first, all in one
  // transaction, so a reader sees the old map or the new one, never a mix.
  chatmapPut(raw) {
    const parts = [];
    for (let i = 0; i < raw.length;) {
      let j = Math.min(raw.length, i + CHATMAP_PART);
      if (j < raw.length) { const c = raw.charCodeAt(j - 1); if (c >= 0xd800 && c <= 0xdbff) j--; }
      parts.push(raw.slice(i, j)); i = j;
    }
    if (parts.join("") !== raw) throw new Error("chat map parts do not join back to the map");   // checked before saving
    this.chatmapTx(() => {
      this.chatmapClear();
      parts.forEach((part, n) => this.sql.exec(`INSERT INTO kv VALUES(?, ?)`, "chatmap:" + n, part));
      this.kvPut("chatmap", { at: istNow(), parts: parts.length, size: raw.length });
    });
  }
  chatmapClear() { this.sql.exec(`DELETE FROM kv WHERE k = ? OR (k >= 'chatmap:' AND k < 'chatmap;')`, "chatmap"); }
  chatmapTx(fn) { const st = this.ctx && this.ctx.storage; return st && st.transactionSync ? st.transactionSync(fn) : fn(); }
  // -> the stored map's JSON text with published_at and redacted added, or null (none stored, or a part missing)
  chatmapText() {
    const meta = this.kvGet("chatmap");
    if (!meta) return null;
    const tail = `,"published_at":${JSON.stringify(meta.at)},"redacted":false}`;
    if (meta.map) return JSON.stringify(meta.map).slice(0, -1) + tail;       // stored as one value (before 2026-12-05)
    const rows = this.sql.exec(`SELECT k, v FROM kv WHERE k >= 'chatmap:' AND k < 'chatmap;'`).toArray();
    const by = new Map(rows.map((r) => [r.k, r.v]));
    let raw = "";
    for (let n = 0; n < meta.parts; n++) { const part = by.get("chatmap:" + n); if (typeof part !== "string") return null; raw += part; }
    if (raw.length !== meta.size || raw[0] !== "{" || raw[raw.length - 1] !== "}") return null;
    return raw.slice(0, -1) + tail;   // JSON.parse keeps the last of two equal keys, so these two always win
  }

  // msg goes to everyone; ownerMsg (if given) replaces it on the owner's sockets (full event detail)
  broadcast(msg, ownerMsg = null) {
    const s = JSON.stringify(msg), o = ownerMsg ? JSON.stringify(ownerMsg) : s;
    for (const ws of this.ctx.getWebSockets("viewer")) { try { ws.send(s); } catch (_) {} }
    for (const ws of this.ctx.getWebSockets("owner")) { try { ws.send(o); } catch (_) {} }
  }

  // ---- owner sign-in
  sessionVersion() { return this.kvGet("session_version", 1); }
  isOwner(req) { return verifySession(req, this.env.PUSH_TOKEN || "", this.sessionVersion()); }
  // The owner's own machines: his session cookie, or the push bearer (the PC publisher, or a scheduled runner). Only
  // /api/health and /api/state read it: the runner's guard needs pc_connected and its own last day (2026-12-02).
  async ownerOrPush(req) { return sameToken(bearer(req), this.env.PUSH_TOKEN || "") || await this.isOwner(req); }

  // ---- the visitors' copy (a design rule hotfix 2026-12-02): every signed-out answer goes through publicView
  masker() { return publicMasker(this.env.PUSH_TOKEN); }
  agentIds(registry = this.kvGet("agents", {})) {
    return new Set([...PUBLIC_AGENTS, ...Object.keys(registry && typeof registry === "object" ? registry : {})]);
  }
  kvRaw(k) {
    const r = this.sql.exec(`SELECT v FROM kv WHERE k = ?`, k).toArray();
    return r.length ? r[0].v : null;
  }
  safeMasker() { try { return this.masker(); } catch (_) { return null; } }   // null: every copy falls back to the outline

  // Signed-out /api/state. A lookup while the stored state and agents list are unchanged; the first read after a push
  // walks once. Any failure gives the outline (name, number, status level, counts), never the raw state, never a 500.
  publicState(agent) {
    const raw = this.kvRaw("state:" + agent);
    if (raw === null) return null;
    const reg = this.kvRaw("agents") || "{}";
    const hit = this.pubCache.get(agent);
    if (hit && hit.raw === raw && hit.reg === reg) return hit.out;
    let out;
    try {
      const s = JSON.parse(raw), registry = JSON.parse(reg);
      const m = this.masker(), ids = this.agentIds(registry), view = (x) => publicView(x, m, ids);
      const pub = !PUBLIC_AGENTS.has(agent) ? view(outlineState(agent, s.state, registry))   // deny by default: a new agent
        : hideTimes(agent, s.public || maskState(s.state, agent), view, !!s.public);    // no public copy (pushed before the login existed): mask here
      out = JSON.stringify({ ...pub, published_at: publicStamp(agent, s.at), readonly: true, redacted: true });
    } catch (_) {
      out = safeOutline(agent, raw, reg);
    }
    this.pubCache.set(agent, { raw, reg, out });
    return out;
  }

  // One stored event row ({pub, body} as text) -> its visitors' copy, walked once per stored text.
  publicEvent(r, m, ids) {
    const key = r.pub != null ? "p" + r.pub : "b" + r.body;
    let e = this.evCache.get(key);
    if (e) return e;
    try {
      e = publicView(hideEventTimes(r.pub != null ? JSON.parse(r.pub) : maskEvent(JSON.parse(r.body))), m, ids);
    } catch (_) {
      e = safeEvent(r, ids);
    }
    if (this.evCache.size >= 20000) this.evCache.clear();
    this.evCache.set(key, e);
    return e;
  }
  publicEvents(rows, ids = this.agentIds()) {
    const m = this.safeMasker();
    return untimedLast(rows.map((r) => this.publicEvent(r, m, ids)));
  }
  publicAgents() {
    const raw = this.kvRaw("agents") || "{}";
    if (this.regCache && this.regCache.raw === raw) return this.regCache.out;
    let out;
    try { const registry = JSON.parse(raw); out = publicView(registry, this.masker(), this.agentIds(registry)); }
    catch (_) { out = {}; }
    this.regCache = { raw, out };
    return out;
  }

  async login(req) {
    const real = this.env.SITE_PASSWORD || "";
    if (!real || !this.env.PUSH_TOKEN) return json({ error: "login not set up" }, 503);
    const ip = visitorOf(req);          // an IPv6 /64 is one visitor
    const now = Math.floor(Date.now() / 1000);
    this.sql.exec(`DELETE FROM logins WHERE t < ?`, now - 3600);
    const mine = this.sql.exec(`SELECT COUNT(*) AS n FROM logins WHERE ip = ?`, ip).toArray()[0].n;
    const all = this.sql.exec(`SELECT COUNT(*) AS n FROM logins`).toArray()[0].n;
    // Per address: LOGIN_LIMIT tries an hour. Once everyone together has failed LOGIN_LIMIT_ALL times, an
    // address that has failed this hour waits, but a clean address still gets its own try: strangers can
    // no longer lock the owner out. The try is counted HERE, before the first await, so parallel requests
    // see each other's rows (the Durable Object runs this block without interleaving).
    if (mine >= LOGIN_LIMIT || (all >= LOGIN_LIMIT_ALL && mine > 0)) return json({ error: "too many tries, wait an hour" }, 429);
    this.sql.exec(`INSERT INTO logins VALUES(?, ?)`, ip, now);
    let password = "";
    try {
      const ct = req.headers.get("content-type") || "";
      if (ct.includes("application/json")) password = String((await req.json()).password || "");
      else password = String((await req.formData()).get("password") || "");
    } catch (_) { password = ""; }
    if (!password || password.length > 200 || !(await samePassword(password, real))) {
      return json({ error: "wrong password" }, 401);
    }
    // a right password is not a failed try: take back the row counted above
    this.sql.exec(`DELETE FROM logins WHERE rowid = (SELECT rowid FROM logins WHERE ip = ? AND t = ? LIMIT 1)`, ip, now);
    const token = await signSession(this.env.PUSH_TOKEN, this.sessionVersion());
    return json({ ok: true, owner: true }, 200, { "set-cookie": cookieHeader(req, token, SESSION_S) });
  }

  async logout(req, url) {
    if (url.searchParams.get("all") === "1" && await this.isOwner(req)) {
      this.kvPut("session_version", this.sessionVersion() + 1);           // every signed-in browser is out
      for (const ws of this.ctx.getWebSockets("owner")) { try { ws.close(4001, "signed out"); } catch (_) {} }
    }
    return json({ ok: true, owner: false }, 200, { "set-cookie": cookieHeader(req, "", 0) });
  }

  // ---- phone taps
  rateLimited(ip) {
    const now = Math.floor(Date.now() / 1000);
    this.sql.exec(`DELETE FROM hits WHERE t < ?`, now - 3600);
    const mine = this.sql.exec(`SELECT COUNT(*) AS n FROM hits WHERE ip = ? AND t > ?`, ip, now - 600).toArray()[0].n;
    const all = this.sql.exec(`SELECT COUNT(*) AS n FROM hits`).toArray()[0].n;
    if (mine >= ACT_LIMIT || all >= ACT_LIMIT_ALL) return true;
    this.sql.exec(`INSERT INTO hits VALUES(?, ?)`, ip, now);
    return false;
  }

  async act(req, url) {
    const ip = visitorOf(req);          // an IPv6 /64 is one visitor
    // Only bad tokens use up the tap budget: junk from many addresses can no longer block a genuine tap.
    // A genuine token is signed and single use (its nonce), so it cannot be replayed to flood the queue.
    const p = await verifyAct(url.searchParams.get("t") || "", this.env.PUSH_TOKEN || "");
    if (typeof p === "string") {
      if (this.rateLimited(ip)) return json({ error: "too many taps, try again in a few minutes" }, 429);
      return json({ error: p }, p === "expired" ? 410 : 403);
    }
    const isOpen = p.action === "open";
    if (req.method === "GET" && !isOpen) return json({ error: "tap the button (POST)" }, 405);
    const go = isOpen && typeof p.u === "string" && /^https:\/\//i.test(p.u) ? p.u : null;
    const now = Math.floor(Date.now() / 1000);
    this.sql.exec(`DELETE FROM acts WHERE exp < ?`, now - 3600);
    const seen = this.sql.exec(`SELECT 1 FROM acts WHERE nonce = ?`, String(p.nonce)).toArray().length;
    if (seen) {
      if (go) return Response.redirect(go, 302);         // opening twice is fine, it's queued once
      return json({ error: "already used" }, 409);
    }
    const item = { agent: String(p.agent).slice(0, 40), ref: String(p.ref).slice(0, 120), action: p.action,
      task_id: p.task_id == null ? null : String(p.task_id).slice(0, 40), title: String(p.ti || "").slice(0, 120) };
    this.sql.exec(`INSERT INTO acts VALUES(?, ?, ?, 'queued', ?)`, String(p.nonce), Number(p.exp), istNow(), JSON.stringify(item));
    for (const ws of this.ctx.getWebSockets("pc")) { try { ws.send('{"type":"act"}'); } catch (_) {} }   // wake the PC now
    if (go) return Response.redirect(go, 302);
    return json({ ok: true, queued: p.action });
  }

  // ---- owner actions from the website: signed in only, queued like a phone tap
  async ownerAct(req) {
    if (!(await this.isOwner(req))) return json({ error: "sign in first" }, 401);
    if (!(req.headers.get("content-type") || "").toLowerCase().includes("application/json"))
      return json({ error: "send JSON (content-type: application/json)" }, 415);
    const raw = await req.text();
    if (raw.length > 8192) return json({ error: "body too large" }, 413);
    let b;
    try { b = JSON.parse(raw); } catch (_) { return json({ error: "bad JSON" }, 400); }
    const it = checkOwnerAct(b);
    if (typeof it === "string") return json({ error: it }, 400);
    if (retiredAgents(this.env).has(it.agent)) return json({ error: "unknown agent" }, 400);
    const now = Math.floor(Date.now() / 1000);
    this.sql.exec(`DELETE FROM owner_acts WHERE t < ?`, now - 3600);
    if (this.sql.exec(`SELECT COUNT(*) AS n FROM owner_acts`).toArray()[0].n >= OWNER_ACT_LIMIT)
      return json({ error: "too many actions this hour, try again later" }, 429);
    this.sql.exec(`INSERT INTO owner_acts VALUES(?)`, now);
    this.sql.exec(`DELETE FROM acts WHERE exp < ?`, now - 3600);
    const id = "s_" + crypto.randomUUID().replace(/-/g, "");
    this.sql.exec(`INSERT INTO acts VALUES(?, ?, ?, 'queued', ?)`, id, now + OWNER_ACT_KEEP_S, istNow(),
      JSON.stringify({ src: "site", ...it }));
    for (const ws of this.ctx.getWebSockets("pc")) { try { ws.send('{"type":"act"}'); } catch (_) {} }   // wake the PC
    return json({ ok: true, id, queued: true });
  }

  // ---- Invite admin: signed in only; passed on to the invite service, nothing kept but the time of each change
  // trusted: only for the site's own read of the use counts (suiteUsagePublic), never for a request route
  async invites(req, route, trusted = false) {
    if (!trusted && !(await this.isOwner(req))) return json({ error: "sign in first" }, 401);
    const svc = INVITE_SERVICES[route.svc];
    const base = inviteBase(this.env, route.svc);
    if (!base) return json({ error: `${svc.name} invites are not set up on this site.` }, 404);
    let body;
    if (route.method === "POST") {
      if ((req.headers.get("content-type") || "").split(";")[0].trim().toLowerCase() !== "application/json")
        return json({ error: "send JSON (content-type: application/json)" }, 415);
      if (req.headers.get("origin") !== new URL(req.url).origin) return json({ error: "wrong origin" }, 403);
      const raw = await req.text();
      if (raw.length > INVITE_MAX_BODY) return json({ error: "body too large" }, 413);
      let b;
      try { b = JSON.parse(raw); } catch (_) { return json({ error: "bad JSON" }, 400); }
      const out = {};
      for (const f of route.also ? [route, route.also] : [route]) {
        const given = !!b && typeof b[f.field] === "string";
        let v = given ? b[f.field] : "";
        if (f.only) {
          if (!f.only.includes(v)) return json({ error: `${f.field} must be ${f.only.join(" or ")}` }, 400);
        } else {
          if (f.field === "name") v = v.trim();
          // a field that may be empty must still be sent as text: a missing one never clears anything
          if (!given || (!v && !f.empty) || v.length > f.max || /[\u0000-\u001f\u007f]/.test(v))
            return json({ error: `${f.field} must be ${f.empty ? 0 : 1}-${f.max} characters` }, 400);
        }
        out[f.field] = v;
      }
      body = JSON.stringify(out);
    }
    const key = String(this.env[svc.key] || "").trim();
    if (!key) return json({ error: `${svc.name} invites are not set up yet: the ${svc.key} secret is missing.` }, 503);
    if (body) {
      const now = Math.floor(Date.now() / 1000);
      this.sql.exec(`DELETE FROM ${svc.table} WHERE t < ?`, now - 3600);
      if (this.sql.exec(`SELECT COUNT(*) AS n FROM ${svc.table}`).toArray()[0].n >= INVITE_WRITE_LIMIT)
        return json({ error: "too many changes this hour, try again later" }, 429);
      this.sql.exec(`INSERT INTO ${svc.table} VALUES(?)`, now);
    }
    return inviteUpstream(base, route, key, body);
  }

  // ---- Suite use counts for everyone (no sign-in): buckets only, read from the invite service at most once an hour
  async suiteUsagePublic() {
    if (!inviteBase(this.env, "suite")) return json({ error: "Suite invites are not set up on this site." }, 404);
    const now = Date.now();
    const kept = this.kvGet("suite_usage_public");
    if (kept && kept.data && now - kept.t < SUITE_USAGE_KEEP_MS) return json({ ...kept.data, redacted: true });
    const failed = this.kvGet("suite_usage_failed", 0);
    let data = null;
    if (now - failed >= SUITE_USAGE_RETRY_MS) {
      const r = await this.invites(null, { svc: "suite", method: "GET", path: SUITE_USAGE_PATH }, true);
      if (r.ok) data = publicUsage(await r.json().catch(() => null));
      if (data) this.kvPut("suite_usage_public", { t: now, data });
      else this.kvPut("suite_usage_failed", now);
    }
    if (data) return json({ ...data, redacted: true });
    if (kept && kept.data) return json({ ...kept.data, stale: true, redacted: true });
    return json({ error: "the use counts can't be read right now" }, 502);
  }

  queue() {
    const rows = this.sql.exec(`SELECT nonce, at, body FROM acts WHERE state = 'queued' ORDER BY at LIMIT 50`).toArray();
    const t = Date.now();
    if (t - this.lastPollSaved > 60e3) { this.kvPut("last_poll", istNow()); this.lastPollSaved = t; }
    return json({ items: rows.map((r) => ({ id: r.nonce, at: r.at, ...JSON.parse(r.body) })) });
  }

  // ---- cron: is the PC still publishing?
  // SITE_URL without a trailing slash, or "" when it is not set (or not an https address)
  siteUrl() { return siteOrigin(this.env); }

  async watch() {
    const last = [this.kvGet("last_push"), this.kvGet("last_poll")].filter(Boolean).sort().pop();
    if (!last) return { stale: false };
    const ageMin = (Date.now() - Date.parse(last)) / 60e3;
    if (ageMin < STALE_MIN) return { stale: false, ageMin };
    if (this.kvGet("stale_alerted") === last) return { stale: true, alerted: "before" };
    const hm = istNow().slice(11, 16);
    if (hm >= "23:30" || hm < "07:30") return { stale: true, held: "quiet hours" };   // sent after 07:30
    const topic = this.env.NTFY_TOPIC;
    if (!topic) return { stale: true, error: "no NTFY_TOPIC" };
    const r = await fetch("https://ntfy.sh/", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ topic, title: "Agents site not updating: PC publisher stopped?",
        message: `No update from the PC since ${last.slice(11, 16)} IST.\nCheck the PC: the Cloud Publisher task may have stopped.`,
        tags: ["warning"], priority: 4, ...(this.siteUrl() && { click: this.siteUrl() + "/" }) }) });
    if (r.ok) this.kvPut("stale_alerted", last);
    return { stale: true, alerted: r.ok };
  }

  async fetch(req) {
    const url = new URL(req.url);
    const p = url.pathname;

    if (p === "/cron/watch") return json(await this.watch());     // only reachable from scheduled()

    if (p === "/api/act") return this.act(req, url);
    if (p === "/api/owner/act") return this.ownerAct(req);
    if (Object.hasOwn(INVITE_ROUTES, p)) return this.invites(req, INVITE_ROUTES[p]);
    if (p === "/api/suite/usage/public") return this.suiteUsagePublic();
    if (p === "/api/act/queue") return this.queue();
    if (isJobsApi(p)) return jobsRoute(this, req, url);
    if (isRdApi(p)) return rdRoute(this, req, url);
    if (p === "/api/act/ack" && req.method === "POST") {
      const body = await req.json().catch(() => ({}));
      let n = 0;
      for (const id of (Array.isArray(body && body.ids) ? body.ids : []).slice(0, 100)) {
        this.sql.exec(`UPDATE acts SET state = 'applied' WHERE nonce = ?`, String(id));
        n++;
      }
      return json({ ok: true, acked: n });
    }

    if (p === "/api/live") {
      if (req.headers.get("Upgrade") !== "websocket") return json({ error: "websocket only" }, 426);
      const pair = new WebSocketPair();
      // The PC publisher connects with its bearer as role=pc: it is told "act" the moment a tap is
      // queued, instead of polling the queue every few seconds (2026-11-21, daily request limit).
      const pc = url.searchParams.get("role") === "pc" && sameToken(bearer(req), this.env.PUSH_TOKEN || "");
      // the owner's browser (valid cookie on the upgrade) gets full event detail, everyone else public copies
      const tag = pc ? "pc" : (await this.isOwner(req)) ? "owner" : "viewer";
      this.ctx.acceptWebSocket(pair[1], [tag]);
      pair[1].serializeAttachment({ since: Date.now() });
      return new Response(null, { status: 101, webSocket: pair[0] });
    }

    if (p === "/api/push" && req.method === "POST") {
      const body = await req.json().catch(() => null);
      if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "body must be a JSON object" }, 400);
      const out = { ok: true, events: 0, state: null };
      const retired = retiredAgents(this.env);
      if (retired.size) {
        for (const a of retired) this.sql.exec(`DELETE FROM kv WHERE k = ?`, "state:" + a);
        if (body.agents) body.agents = withoutRetired(body.agents, retired);
        if (Array.isArray(body.events)) body.events = body.events.filter((e) => !(e && retired.has(e.agent)));
        if (body.agent && retired.has(String(body.agent))) { body.state = null; out.retired = String(body.agent); }
      }
      if (body.job_reports !== undefined) out.job_reports = jobsIntake(this, body.job_reports);
      if (body.agents) { this.kvPut("agents", body.agents); this.pubCache.clear(); this.evCache.clear(); this.regCache = null; }
      if (Array.isArray(body.events)) {
        if (body.replace) this.sql.exec(`DELETE FROM events`);
        const fresh = [], freshRows = [];
        for (const raw of body.events.slice(0, 2000)) {
          if (!raw || !raw.id || typeof raw.ts !== "string" || !raw.ts) continue;
          const { pub, ...e } = raw;                        // full copy + the publisher's public copy
          const p = pub && typeof pub === "object" ? pub : maskEvent(e);
          const had = this.sql.exec(`SELECT 1 FROM events WHERE id = ?`, e.id).toArray().length;
          this.sql.exec(`INSERT OR REPLACE INTO events(id, ts, day, agent, body, pub) VALUES(?, ?, ?, ?, ?, ?)`,
            e.id, e.ts, e.ts.slice(0, 10), e.agent || "", JSON.stringify(e), JSON.stringify(p));
          if (!had) { fresh.push(e); freshRows.push({ pub: JSON.stringify(p), body: null }); }   // = the stored pub text
          out.events++;
        }
        if (body.replace) this.broadcast({ type: "resync" });
        else if (fresh.length) this.broadcast({ type: "events", events: this.publicEvents(freshRows) }, { type: "events", events: fresh });
      }
      if (body.chatmap !== undefined) {
        const m = body.chatmap, raw = JSON.stringify(m);
        if (!m || typeof m !== "object" || Array.isArray(m) || raw.length > CHATMAP_MAX)
          return json({ error: `chatmap must be a JSON object of at most ${CHATMAP_MAX} characters (25 MiB)` }, 400);
        const bad = Object.keys(m).length ? chatmapShape(m) : "";
        if (bad) return json({ error: "chatmap refused: " + bad }, 400);
        if (!Object.keys(m).length) {               // an empty map empties the store (rollback)
          this.chatmapTx(() => this.chatmapClear());
          out.chatmap = "cleared";
        } else {
          this.chatmapPut(raw);
          out.chatmap = true;
        }
      }
      if (body.state && body.agent) {
        const pub = body.public && typeof body.public === "object" ? body.public : null;
        this.kvPut("state:" + body.agent, { at: istNow(), state: body.state, public: pub });
        this.pubCache.delete(String(body.agent));
        this.broadcast({ type: "state", agent: body.agent });
        out.state = body.agent;
      }
      this.kvPut("last_push", istNow());
      return json(out);
    }

    if (p === "/api/login") return this.login(req);
    if (p === "/api/logout") return this.logout(req, url);
    if (p === "/api/session") return json({ owner: await this.isOwner(req) });

    if (p === "/api/chatmap") {                   // the owner's own words: cookie or nothing
      if (!(await this.isOwner(req))) return json({ error: "sign in first" }, 401);
      const text = this.chatmapText();
      if (!text) return json({ error: "no chat map yet" }, 404);
      return new Response(text, { status: 200, headers: JSON_HDR });
    }

    if (p === "/api/state") {
      const agent = url.searchParams.get("agent") || "guardian";
      if (retiredAgents(this.env).has(agent)) return json({ error: "no state yet for " + agent }, 404);
      const owner = await this.ownerOrPush(req);
      if (owner) {
        const s = this.kvGet("state:" + agent);
        if (!s) return json({ error: "no state yet for " + agent }, 404);
        return json({ ...s.state, published_at: s.at, readonly: true, redacted: false });
      }
      const out = this.publicState(agent);
      if (out === null) return json({ error: "no state yet for " + agent }, 404);
      return new Response(out, { headers: JSON_HDR });
    }

    if (p === "/api/ledger") {
      const now = istNow(), owner = await this.isOwner(req);
      // a visitor gets the current list only and no day's name: which day a ping went out is private
      const day = ((owner && url.searchParams.get("day")) || now.slice(0, 10)).slice(0, 10);
      const agent = url.searchParams.get("agent");
      const retired = retiredAgents(this.env);
      const rows = (agent
        ? this.sql.exec(`SELECT body, pub, agent FROM events WHERE day = ? AND agent = ? AND ts <= ? ORDER BY ts`, day, agent, now).toArray()
        : this.sql.exec(`SELECT body, pub, agent FROM events WHERE day = ? AND ts <= ? ORDER BY ts`, day, now).toArray())
        .filter((r) => !retired.has(r.agent));
      const days = owner ? this.sql.exec(`SELECT DISTINCT day FROM events WHERE ts <= ? ORDER BY day`, now).toArray().map((r) => r.day) : [];
      if (!days.includes(now.slice(0, 10))) days.push(now.slice(0, 10));
      if (owner) return json({ day, days, agents: withoutRetired(this.kvGet("agents", {}), retired), now, events: rows.map((r) => JSON.parse(r.body)), redacted: false });
      let registry = {};
      try { registry = JSON.parse(this.kvRaw("agents") || "{}"); } catch (_) {}
      return json({ day: "", days: [], agents: withoutRetired(this.publicAgents(), retired), now, events: this.publicEvents(rows, this.agentIds(registry)),
        times_hidden: true, redacted: true });
    }

    if (p === "/api/health") {
      // Signed out: only what the publisher (login_set) and the PC's supervisor (last_push, viewers) read.
      // Whether the owner is signed in right now, and the PC's live link and tap queue, are his alone.
      const h = { ok: true, last_push: this.kvGet("last_push"), viewers: this.ctx.getWebSockets("viewer").length,
        login_set: !!this.env.SITE_PASSWORD };
      if (!(await this.ownerOrPush(req))) return json(h);           // no count of events: it would give away each ping's minute
      return json({ ...h, events: this.sql.exec(`SELECT COUNT(*) AS n FROM events`).toArray()[0].n, last_poll: this.kvGet("last_poll"), owners: this.ctx.getWebSockets("owner").length,
        pc_connected: this.ctx.getWebSockets("pc").length > 0,
        acts_waiting: this.sql.exec(`SELECT COUNT(*) AS n FROM acts WHERE state = 'queued'`).toArray()[0].n });
    }
    return json({ error: "route" }, 404);
  }

  webSocketMessage(ws, msg) { if (msg === "ping") ws.send("pong"); }
  webSocketClose(ws, code, reason) { try { ws.close(code, reason); } catch (_) {} }
  webSocketError(ws) { try { ws.close(1011, "error"); } catch (_) {} }
}

function siteOrigin(env) {
  try { const u = new URL(String(env.SITE_URL || "").trim()); return u.protocol === "https:" ? u.origin : ""; } catch (_) { return ""; }
}

// Is this request from the signed-in owner? Asked of the Hub, which holds the session version.
async function signedIn(req, env) {
  try {
    const hub = env.HUB.get(env.HUB.idFromName("main"));
    const r = await hub.fetch(new Request(new URL("/api/session", req.url), { headers: { cookie: req.headers.get("cookie") || "" } }));
    return !!(r.ok && (await r.json()).owner === true);
  } catch (_) { return false; }
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const p = url.pathname;
    // Old address → new: pages on *.workers.dev move permanently to the site's own address
    // (SITE_URL, the Pages front door), same path and query. /api/* keeps answering here so older links and buttons
    // still work. (Requests from the Pages front door arrive with that host, so they are never redirected.)
    // A site with no SITE_URL has one address and never redirects.
    const home = siteOrigin(env);
    if (home && url.hostname.endsWith(".workers.dev") && !p.startsWith("/api/")) {
      return Response.redirect(home + p + url.search, 301);
    }
    // Role Decoder (roledecoder.js): /role-decoder/ for everyone, its owner/ files for him only; /jobs/ and /placement/ lead there.
    if (isRdPage(p)) return rdPage(req, env, () => signedIn(req, env));
    if (!p.startsWith("/api/")) return env.ASSETS.fetch(req);
    const owner = sameToken(bearer(req), env.PUSH_TOKEN || "");
    if (p === "/api/push" || p === "/api/act/ack") {
      if (req.method !== "POST" || !owner) return json({ error: "forbidden" }, 403);
    } else if (p === "/api/act/queue") {
      if (req.method !== "GET" || !owner) return json({ error: "forbidden" }, 403);
    } else if (p === "/api/act") {
      if (req.method !== "POST" && req.method !== "GET") return json({ error: "method" }, 405);
    } else if (p === "/api/owner/act") {
      if (req.method !== "POST") return json({ error: "POST only" }, 405);   // a design rule: owner cookie checked in the Hub
    } else if (p === "/api/login" || p === "/api/logout") {
      if (req.method !== "POST") return json({ error: "POST only" }, 405);     // a design rule: the owner's sign-in
    } else if (isJobsApi(p) || isRdApi(p)) {                    // Jobs portal, Role Decoder: checked in the Hub
      if (req.method !== "GET" && req.method !== "POST") return json({ error: "GET or POST only" }, 405);
    } else if (Object.hasOwn(INVITE_ROUTES, p)) {                             // Relay / Suite invites: owner cookie checked in the Hub
      if (req.method !== INVITE_ROUTES[p].method) return json({ error: `${INVITE_ROUTES[p].method} only` }, 405);
    } else if (req.method !== "GET") {
      return json({ error: "read only" }, 405);     // everything else stays read-only
    }
    const hub = env.HUB.get(env.HUB.idFromName("main"));
    return hub.fetch(req);
  },

  async scheduled(event, env, ctx) {
    const hub = env.HUB.get(env.HUB.idFromName("main"));
    ctx.waitUntil(hub.fetch("https://hub.internal/cron/watch"));
  },
};
