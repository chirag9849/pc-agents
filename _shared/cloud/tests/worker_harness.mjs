// Runs the real Worker (src/index.js) in plain node: the Durable Object gets an in-memory SQLite, and every outgoing
// fetch goes to a fake stand-in for the invite service. Nothing reaches the network. Used by relay_invites_check.mjs,
// relay_invites_page_check.mjs and preview_relay_invites.mjs.
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { DatabaseSync } from "node:sqlite";

export const UPSTREAM = "https://invites.example.test";
const IMPORT = 'import { DurableObject } from "cloudflare:workers";';
const STUB = "class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }";

// files: {name: text} written over the copies of src/* (a test's own stand-in for a data file or a module)
export async function loadWorker({ strict = false, files = {} } = {}) {
  const src = readFileSync(new URL("../src/index.js", import.meta.url), "utf8");
  if (!src.includes(IMPORT)) throw new Error("src/index.js: the cloudflare:workers import moved");
  globalThis.WebSocketRequestResponsePair ??= class {};
  // A copy in a temporary folder (with the other src/*.js and *.json files next to it), so its own relative imports resolve.
  const root = mkdtempSync(join(tmpdir(), "worker-")), dir = join(root, "src");
  mkdirSync(dir);
  const srcDir = new URL("../src/", import.meta.url);
  for (const f of readdirSync(srcDir)) {
    if (/\.(js|json)$/.test(f) && f !== "index.js") writeFileSync(join(dir, f), readFileSync(new URL(f, srcDir)));
  }
  for (const [name, text] of Object.entries(files)) writeFileSync(join(dir, name), text);
  writeFileSync(join(dir, "index.js"), src.replace(IMPORT, STUB));
  const url = pathToFileURL(join(dir, "index.js")).href;
  if (!strict) return import(url);
  const restore = forbidAtModuleScope();
  try { return await import(url); } finally { restore(); }
}

// Cloudflare refuses to upload a script that, while its module is evaluated, makes random values, calls fetch, sets
// timers or does other I/O (error 10021, 2026-12-02: a random key at module scope). Node allows all of these, so a
// strict load makes each one throw until the module has been evaluated, then puts them back.
function forbidAtModuleScope() {
  const undo = [];
  const block = (obj, name) => {
    const had = Object.getOwnPropertyDescriptor(obj, name);
    Object.defineProperty(obj, name, { configurable: true, writable: true,
      value: () => { throw new Error(`${name}() called while the Worker module is evaluated: Cloudflare rejects this`); } });
    undo.push(() => (had ? Object.defineProperty(obj, name, had) : delete obj[name]));
  };
  const c = globalThis.crypto;
  for (const n of ["getRandomValues", "randomUUID"]) block(c, n);
  for (const n of ["importKey", "exportKey", "sign", "verify", "digest", "encrypt", "decrypt", "generateKey", "deriveKey",
    "deriveBits", "wrapKey", "unwrapKey"]) block(c.subtle, n);
  for (const n of ["fetch", "setTimeout", "setInterval", "setImmediate", "queueMicrotask"]) block(globalThis, n);
  block(Math, "random");
  return () => { while (undo.length) undo.pop()(); };
}

export const VALUE_MAX = 2000000;   // bytes: a Durable Object's largest string or blob
// -> {env, db, fetch(Request), alarm()}: one Worker with its own empty Durable Object (or, with db, the same storage after a
// restart). alarm() runs the Hub's alarm if one was set; nothing runs by itself.
export function makeSite(mod, vars, db = new DatabaseSync(":memory:")) {
  let due = null;
  const ctx = {
    storage: {
      setAlarm: async (t) => { due = t; },
      // as on Cloudflare: one string or blob holds at most 2 MB ("string or blob too big")
      sql: { exec(q, ...a) {
        for (const v of a) if (typeof v === "string" && Buffer.byteLength(v) > VALUE_MAX) throw new Error("string or blob too big: SQLITE_TOOBIG");
        const rows = db.prepare(q).all(...a); return { toArray: () => rows }; } },
      transactionSync(fn) {
        db.exec("BEGIN");
        try { const r = fn(); db.exec("COMMIT"); return r; } catch (e) { db.exec("ROLLBACK"); throw e; }
      },
    },
    getWebSockets: () => [],
    setWebSocketAutoResponse() {},
  };
  const env = { RELAY_BASE: UPSTREAM, ...vars };   // the owner's invite service address is a variable, not code
  const hub = new mod.Hub(ctx, env);
  env.HUB = { idFromName: () => "main", get: () => ({ fetch: (req) => hub.fetch(req) }) };
  return { env, db, fetch: (req) => mod.default.fetch(req, env), alarm: async () => { if (due === null) return false; due = null; await hub.alarm(); return true; } };
}

// The invite service's management API, in memory, as agreed in its contract.
export function fakeInvites(key) {
  const DOWNLOAD = "https://download.example.test/";
  const profiles = [], invites = [], calls = [];
  const learning = { state: "on", changed: null };
  const messages = { state: "off", changed: null, ends: null };
  const switches = { learning: true, messages: true };
  // GET /admin/usage: the owner's use counts (made-up labels only); tests replace it, or set usage.fail to a status
  const usage = { data: { days: [], parts: {}, friends: [], totals: {} }, fail: 0 };          // false: an invite service that does not know about learning yet
  let n = 0;
  const reply = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json" } });
  const now = () => new Date().toISOString();
  const publicInvite = ({ profile_id, ...i }) => i;

  function addProfile(name) {
    const p = { id: "p_" + ++n, name, created: now() };
    profiles.push(p);
    return p;
  }
  function addInvite(profile_id, status = "waiting") {
    const i = { id: "i_" + ++n, profile_id, status, name: "", created: now(), expires: new Date(Date.now() + 7 * 864e5).toISOString(),
      downloaded: status === "downloaded" || status === "activated" ? now() : null, activated: status === "activated" ? now() : null };
    invites.push(i);
    return i;
  }
  function overview() {
    const count = (s) => invites.filter((i) => i.status === s).length;
    return {
      download_url: DOWNLOAD,
      ...(switches.learning && { learning: { ...learning } }),
      ...(switches.messages && { messages: { ...messages } }),
      totals: { profiles: profiles.length, invites: invites.length, waiting: count("waiting"), downloaded: count("downloaded"),
        activated: count("activated") },
      profiles: profiles.map((p) => ({ ...p, invites: invites.filter((i) => i.profile_id === p.id).map(publicInvite) })),
      unassigned: invites.filter((i) => !profiles.some((p) => p.id === i.profile_id)).map(publicInvite),
    };
  }

  async function fetch(url, init = {}) {
    calls.push({ url: String(url), init });
    if (!String(url).startsWith(UPSTREAM + "/")) throw new Error("no network in tests");
    if (init.headers?.authorization !== "Bearer " + key) return reply({ error: "not allowed" }, 401);
    const route = `${init.method} ${String(url).slice(UPSTREAM.length)}`;
    const b = init.body ? JSON.parse(init.body) : {};
    if (route === "GET /admin/overview") return reply(overview());
    if (route === "GET /admin/usage?days=14") return usage.fail ? reply({ error: "down" }, usage.fail) : reply(usage.data);
    if (route === "POST /admin/profiles") { const p = addProfile(b.name); return reply({ id: p.id, name: p.name }); }
    if (route === "POST /admin/invites") {
      if (!profiles.some((p) => p.id === b.profile_id)) return reply({ error: "That profile does not exist." }, 404);
      const i = addInvite(b.profile_id);
      const pin = String(Math.floor(100000 + Math.random() * 900000));
      return reply({ pin, invite_id: i.id, expires: i.expires, download_url: DOWNLOAD });
    }
    // cancel is also the kill switch: any invite can be cancelled, activated ones too; its dates stay
    if (route === "POST /admin/invites/cancel") {
      const i = invites.find((x) => x.id === b.invite_id);
      if (!i) return reply({ error: "That invite does not exist." }, 404);
      i.status = "cancelled";
      return reply({ ok: true });
    }
    if (route === "POST /admin/learning") {
      if (!["on", "off"].includes(b.state)) return reply({ error: "state must be on or off" }, 400);
      Object.assign(learning, { state: b.state, changed: now() });
      return reply({ ok: true, ...learning });
    }
    if (route === "POST /admin/messages") {
      if (!["on", "off"].includes(b.state)) return reply({ error: "state must be on or off" }, 400);
      const at = Date.now();
      Object.assign(messages, { state: b.state, changed: new Date(at).toISOString(),
        ends: b.state === "on" ? new Date(at + 14 * 864e5).toISOString() : null });
      return reply({ ok: true, ...messages });
    }
    if (route === "POST /admin/invites/rename") {
      const i = invites.find((x) => x.id === b.invite_id);
      if (!i) return reply({ error: "That invite does not exist." }, 404);
      if (typeof b.name !== "string" || b.name.length > 40) return reply({ error: "name must be 0-40 characters" }, 400);
      i.name = b.name;
      return reply({ ok: true, name: i.name });
    }
    if (route === "POST /admin/profiles/delete") {          // cancels ALL its invites; they then count as unassigned
      const at = profiles.findIndex((p) => p.id === b.profile_id);
      if (at < 0) return reply({ error: "That profile does not exist." }, 404);
      profiles.splice(at, 1);
      for (const i of invites) if (i.profile_id === b.profile_id) i.status = "cancelled";
      return reply({ ok: true });
    }
    return reply({ error: "no such route" }, 404);
  }
  return { fetch, calls, addProfile, addInvite, overview, learning, messages, switches, usage };
}
