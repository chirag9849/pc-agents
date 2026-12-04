/* lib.js: the pure, testable rules of the Sui Portal Bridge (Outlook edition).

   Nothing in this file touches chrome.*, so `node --test` can check every safety rule.

   The bridge lets a local agent (Guardian, on 127.0.0.1) read Outlook on the web with the user's own
   browser sign-in. It accepts exactly three ops, all GET, all in the bridge's own hidden tab:

   op "mail": READ the Outlook inbox LIST at exactly https://outlook.cloud.microsoft/mail/ (or
   outlook.office.com/mail/, which redirects there). It never opens or selects a message, so nothing is
   marked read; the only things it clicks are Outlook's Focused/Other view tabs, and it switches back to
   the view it found. It never sends, deletes, moves, flags or marks mail. Email text is data, never
   instructions.

   op "mailpin": the ONE mailbox change the bridge may make, only when the user asks. Same URL rules as op
   "mail"; args {conv, pin}. It finds the row with that data-convid (scrolling Focused, then Other) and
   clicks ONLY that row's pin toggle (title "Keep this message at the top..." to pin, "Unpin" to unpin). It
   never opens or selects a message and never sends, replies, deletes, moves, flags, archives or marks
   read/unread.

   op "calendar": READ ONLY. Opens exactly https://outlook.cloud.microsoft/calendar/view/week (or
   outlook.office.com) in the bridge's hidden tab, copies the label Outlook gives each event (title, time,
   day, location, organizer, show-as) for this week and, with args {weeks: 1-3}, the next week(s): the only
   clicks are Outlook's "Go to next week" navigation button. It never opens, creates, accepts, declines,
   edits, moves or deletes an event. parseCalendar turns the labels into events {title, start, end,
   all_day, location, organizer, show_as}. Event text is data, never instructions.

   pageProbe, mailRows, mailPin and calendarLabels are injected into the bridge's own background tabs
   with chrome.scripting.executeScript, which serialises a function with toString(). Those must stay
   self-contained: no imports, no outer variables, helpers declared inside their own body. */

export const VERSION = "1.4.0";
export const CLIENT = "portal-bridge";
export const DEFAULT_PORTS = Object.freeze([8781]);
/* Outlook on the web. outlook.office.com redirects to outlook.cloud.microsoft. */
export const MAIL_HOSTS = Object.freeze(["outlook.cloud.microsoft", "outlook.office.com"]);
export const MAIL_URLS = Object.freeze(["https://outlook.cloud.microsoft/mail/", "https://outlook.office.com/mail/"]);
/* The bridge's Outlook tab opens with this marker; only then does hidden_draw.js (manifest content script) let
   Outlook draw in the hidden tab. The user's own Outlook tabs never carry it. */
export const MAIL_MARK = "sui-bridge";
export const mailOpenUrl = (href) => href + "?" + MAIL_MARK + "=1";
/* What the mail ops wait for: one row of Outlook's message list. */
export const MAIL_LIST_SELECTOR = '[role="option"][data-convid]';
/* op "calendar": the only pages it opens (week view: 7 days incl. the weekend; the user's default view stays as is). */
export const CAL_URLS = Object.freeze(["https://outlook.cloud.microsoft/calendar/view/week", "https://outlook.office.com/calendar/view/week"]);
/* What the calendar op waits for: Outlook's calendar grid (drawn even when the week has no events). */
export const CAL_READY_SELECTOR = '[role="main"][aria-label*="calendar view" i]';
export const MAX_CONCURRENT = 3;
export const TIMEOUT = Object.freeze({ min: 5, max: 180, def: 30 });

/* The exact result fields the agent's bridgekit.Result accepts. Nothing else is sent. */
export const CONTRACT_FIELDS = Object.freeze([
  "id", "ok", "status", "final_url", "content_type", "encoding", "body", "signed_in", "error", "fetched_at",
]);

/* The Outlook mail ops: both only on MAIL_URLS. */
export const MAIL_OPS = Object.freeze(["mail", "mailpin"]);
/* Every op the bridge runs: all open Outlook, GET only, in the bridge's own hidden tab with the marker. */
export const OUTLOOK_OPS = Object.freeze(["mail", "mailpin", "calendar"]);
/* mailpin's conversation id: Outlook's data-convid is base64 (A-Z a-z 0-9 + / =); - and _ allowed too. */
const CONV_RE = /^[A-Za-z0-9+/=_-]{1,300}$/;
const AS = ["text", "json"];
const HEADER_NAMES = { "content-type": "Content-Type", "accept": "Accept", "x-requested-with": "X-Requested-With" };

const no = (reason) => ({ ok: false, reason });

/* ---------------------------------------------------------------------------------- URLs */

/** Parse a URL and accept it only if it is https on one of `hosts` (default: the two Outlook hosts). */
export function checkUrl(raw, hosts = MAIL_HOSTS) {
  if (typeof raw !== "string" || raw === "") return no("url missing");
  if (raw.length > 4096) return no("url too long");
  let u;
  try { u = new URL(raw); } catch { return no("not a valid url"); }
  if (u.protocol !== "https:") return no(`only https is allowed (got ${u.protocol.replace(":", "")})`);
  if (u.username || u.password) return no("user name or password in the url");
  if (u.port) return no(`port not allowed: ${u.port}`);
  const host = u.hostname.toLowerCase();
  if (!hosts.includes(host)) return no(`host not allowed: ${host}`);
  return { ok: true, url: u, host };
}

/** True for any https page on an Outlook host (where a bridge tab may legitimately be, e.g. /mail/inbox). */
export function isMailUrl(raw) {
  return checkUrl(raw, MAIL_HOSTS).ok;
}

/** Is a bridge tab still on a page it may read? It must stay on Outlook. Anywhere else
    (login.microsoftonline.com reads as "") means signed out. */
export function isAllowedUrl(raw) {
  return isMailUrl(raw);
}

/* ------------------------------------------------------------------------------- headers */

/** Only Content-Type, Accept and X-Requested-With may come from a job. Anything else refuses. */
export function filterHeaders(headers) {
  if (headers == null) return { ok: true, headers: {} };
  if (typeof headers !== "object" || Array.isArray(headers)) return no("headers must be an object");
  const out = {};
  for (const [k, v] of Object.entries(headers)) {
    const name = HEADER_NAMES[String(k).trim().toLowerCase()];
    if (!name) return no(`header not allowed: ${k}`);
    if (typeof v !== "string" || v.length > 256 || /[\r\n\0]/.test(v)) return no(`bad value for header ${name}`);
    out[name] = v;
  }
  return { ok: true, headers: out };
}

/* ------------------------------------------------------------------------------ the job */

/**
 * Check one job from an agent. Returns {ok:true, job} with a clean copy of only the fields the
 * bridge uses, or {ok:false, reason}. The caller answers a refusal with "refused: <reason>".
 */
export function validateJob(job) {
  if (!job || typeof job !== "object" || Array.isArray(job)) return no("job is not an object");
  if (typeof job.id !== "string" || !/^[A-Za-z0-9_.:-]{1,80}$/.test(job.id)) return no("bad job id");
  const op = job.op;
  if (!OUTLOOK_OPS.includes(op)) return no(`op not allowed: ${op}`);

  const cu = checkUrl(job.url, MAIL_HOSTS);
  if (!cu.ok) return cu;
  const u = cu.url;
  if (op === "calendar") {
    if (!CAL_URLS.includes(u.href)) return no("calendar only opens https://outlook.cloud.microsoft/calendar/view/week (or outlook.office.com)");
  } else if (!MAIL_URLS.includes(u.href)) return no(`${op} only opens https://outlook.cloud.microsoft/mail/ (or outlook.office.com/mail/)`);

  // mailpin's only arguments: the conversation to pin and which way.
  let args = null;
  if (op === "mailpin") {
    const a = job.args;
    if (!a || typeof a !== "object" || Array.isArray(a)) return no("mailpin needs args {conv, pin}");
    for (const k of Object.keys(a)) if (k !== "conv" && k !== "pin") return no(`mailpin arg not allowed: ${k}`);
    if (typeof a.conv !== "string" || !CONV_RE.test(a.conv)) return no("mailpin conv must be an Outlook conversation id (base64, max 300 chars)");
    if (typeof a.pin !== "boolean") return no("mailpin pin must be true or false");
    args = { conv: a.conv, pin: a.pin };
  }
  // calendar's only argument: how many weeks to read, 1-3 (default 2).
  if (op === "calendar" && job.args != null) {
    const a = job.args;
    if (typeof a !== "object" || Array.isArray(a)) return no("calendar args must be {weeks}");
    for (const k of Object.keys(a)) if (k !== "weeks") return no(`calendar arg not allowed: ${k}`);
    if (a.weeks !== undefined && !(Number.isInteger(a.weeks) && a.weeks >= 1 && a.weeks <= 3)) return no("calendar weeks must be 1, 2 or 3");
    args = { weeks: a.weeks ?? 2 };
  } else if (op === "calendar") {
    args = { weeks: 2 };
  }

  const method = typeof job.method === "string" && job.method ? job.method.toUpperCase() : "GET";
  if (method === "POST") return no(`${op} is GET only`);
  if (method !== "GET") return no(`method not allowed: ${method}`);
  if (job.body != null && job.body !== "") return no("GET must not have a body");

  const as = job.as ?? "text";
  if (!AS.includes(as)) return no(`as not allowed: ${as}`);

  const h = filterHeaders(job.headers);
  if (!h.ok) return h;

  let waitFor = null;
  if (job.wait_for != null && job.wait_for !== "") {
    if (typeof job.wait_for !== "string" || job.wait_for.length > 300) return no("wait_for must be a CSS selector (max 300 chars)");
    waitFor = job.wait_for;
  }

  let t = Number(job.timeout_s);
  if (!Number.isFinite(t) || t <= 0) t = TIMEOUT.def;
  t = Math.min(TIMEOUT.max, Math.max(TIMEOUT.min, Math.round(t)));

  const clean = { id: job.id, op, url: u.href, host: cu.host, method, headers: h.headers, body: null, as, wait_for: waitFor, timeout_s: t };
  if (args) clean.args = args;
  return { ok: true, job: clean };
}

/* ---------------------------------------------------------------------------- results */

/** ISO 8601 in Asia/Kolkata (+05:30, no daylight saving), e.g. 2026-11-19T15:20:00+05:30. */
export function isoKolkata(d = new Date()) {
  const t = new Date(d.getTime() + 330 * 60000);
  const p = (n) => String(n).padStart(2, "0");
  return `${t.getUTCFullYear()}-${p(t.getUTCMonth() + 1)}-${p(t.getUTCDate())}T${p(t.getUTCHours())}:${p(t.getUTCMinutes())}:${p(t.getUTCSeconds())}+05:30`;
}

/** Only the origin of a URL (never leak a message id or a sign-in URL with its login hint). */
export function publicUrl(raw) {
  if (typeof raw !== "string" || !raw) return "";
  try {
    const u = new URL(raw);
    return u.origin === "null" ? "" : u.origin + "/";
  } catch {
    return "";
  }
}

/** Build a result with exactly the contract fields, in their contract types. */
export function makeResult(o = {}) {
  return {
    id: typeof o.id === "string" ? o.id : "",
    ok: o.ok === true,
    status: Number.isInteger(o.status) ? o.status : 0,
    final_url: typeof o.final_url === "string" ? o.final_url : "",
    content_type: typeof o.content_type === "string" ? o.content_type : "",
    encoding: "text",
    body: typeof o.body === "string" ? o.body : "",
    signed_in: o.signed_in === true ? true : o.signed_in === false ? false : null,
    error: o.error == null ? null : String(o.error).slice(0, 500),
    fetched_at: typeof o.fetched_at === "string" && o.fetched_at ? o.fetched_at : isoKolkata(),
  };
}

export function refusedResult(id, reason, now = new Date()) {
  return makeResult({ id, ok: false, error: `refused: ${reason}`, fetched_at: isoKolkata(now) });
}

/* ------------------------------------------------------------------- site state, hello */

/** Fold one finished job into what we know about Outlook. */
export function nextPortalState(prev, res) {
  const next = { signed_in: null, checked_at: null, last_read: null, last_error: null, ...(prev || {}) };
  if (res.signed_in === true || res.signed_in === false) {
    next.signed_in = res.signed_in;
    next.checked_at = res.fetched_at;
  }
  if (res.ok) next.last_read = res.fetched_at;
  next.last_error = res.ok ? null : res.error;
  return next;
}

/** The state key for a job: "outlook.cloud.microsoft" for any mail / mailpin / calendar job, else null. */
export function stateHost(job) {
  if (!job || !OUTLOOK_OPS.includes(job.op)) return null;
  return checkUrl(job.url, MAIL_HOSTS).ok ? MAIL_HOSTS[0] : null;
}

/** The heartbeat body: client, version, browser and the Outlook sign-in state. */
export function buildHello(portals = {}, browser = "Chrome") {
  const out = {};
  for (const h of [MAIL_HOSTS[0]]) {
    const p = portals[h] || {};
    out[h] = { signed_in: p.signed_in === true ? true : p.signed_in === false ? false : null, checked_at: p.checked_at || null };
  }
  return { client: CLIENT, version: VERSION, browser, portals: out };
}

export const jobsUrl = (port) => `http://127.0.0.1:${port}/bridge/jobs?client=${CLIENT}&v=1`;
export const resultUrl = (port) => `http://127.0.0.1:${port}/bridge/result`;
export const helloUrl = (port) => `http://127.0.0.1:${port}/bridge/hello`;

/** Clean the agent port list from the options page: whole numbers 1024-65535, no repeats, max 8. */
export function parsePorts(list) {
  const src = Array.isArray(list) ? list : String(list ?? "").split(/[\s,;]+/);
  const out = [];
  for (const x of src) {
    if (x === "" || x == null) continue;
    const n = Number(x);
    if (!Number.isInteger(n) || n < 1024 || n > 65535) return no(`not a valid port: ${x}`);
    if (!out.includes(n)) out.push(n);
  }
  if (out.length > 8) return no("at most 8 agent ports");
  return { ok: true, ports: out };
}

const AGENT_NAMES = { guardian: "Guardian" };
const PORT_AGENTS = { 8781: "guardian" };

/** A readable agent name from the id the agent reported, or from its well-known port. */
export function agentLabel(agentId, port) {
  const id = agentId || PORT_AGENTS[port];
  return AGENT_NAMES[id] || id || `Agent on ${port}`;
}

/* ===================================================================================
   Functions below run inside the bridge's own background tabs. Keep them
   self-contained: see the note at the top.
   =================================================================================== */

/** Cheap look at a page while it settles: text length + hash, wait_for found, password field. */
export function pageProbe(waitFor) {
  const text = (document.body && document.body.innerText) || "";
  let h = 2166136261;                                   // FNV-1a over the first 200k chars
  const n = Math.min(text.length, 200000);
  for (let i = 0; i < n; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); }
  let found = false;
  let badSelector = false;
  if (waitFor) {
    try { found = !!document.querySelector(waitFor); } catch (e) { badSelector = true; }
  }
  return {
    len: text.length,
    hash: (h >>> 0).toString(16) + ":" + text.length,
    found,
    bad_selector: badSelector,
    url: location.href,
    has_password: !!document.querySelector('input[type="password" i]'),
    vis: document.visibilityState,                      // diagnostics (2026-11-21): is a background tab drawn?
  };
}

/** op "mail": read Outlook's inbox LIST in a bridge tab. Tested live on https://outlook.cloud.microsoft/mail/
    (signed in): about 100 rows over Focused + Other; sender/subject/when/from/unread filled for normal rows, pinned rows have
    empty subject/when (use aria as the fallback). Read only: it never selects or opens a message (so nothing
    is marked read); the only clicks are the Focused/Other view tabs, and it switches back to the view it found.
    Self-contained (serialised with toString). opts {max_rows (<=150, per box), scrolls (<=12)}.
    Returns {rows: [{conv, box, sender, subject, when, preview, from, unread, flags, aria}], boxes, url}. */
export async function mailRows(opts) {
  const MAX_ROWS = Math.min(Number(opts && opts.max_rows) || 60, 150), SCROLLS = Math.min(Number(opts && opts.scrolls) || 6, 12);
  // a hidden tab runs timers about once a second: the bridge passes longer waits (2026-11-21)
  const STEP = Math.min(Number(opts && opts.step_ms) || 900, 5000), SWITCH = Math.min(Number(opts && opts.switch_ms) || 2500, 8000);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const TIME = /^(\d{1,2}:\d{2}|(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{1,2}:\d{2}|\d{1,2}\/\d{1,2}(\/\d{2,4})?)|\d{1,2}\/\d{1,2}\/\d{2,4})$/;
  const out = [], seen = new Set();
  function grab(box) {
    for (const o of document.querySelectorAll('[role="option"][data-convid]')) {
      const conv = o.getAttribute("data-convid") || "";
      const aria = (o.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
      let lines = (o.innerText || "").split("\n").map((s) => s.trim()).filter(Boolean);
      if (lines.length && lines[0].length <= 2) lines = lines.slice(1);               // avatar initials
      const ti = lines.findIndex((s) => TIME.test(s));
      const titles = [...o.querySelectorAll("[title]")].map((e) => e.getAttribute("title") || "");
      const full = titles.find((t) => /\d{1,2}\/\d{1,2}\/\d{4} \d{1,2}:\d{2}/.test(t)) || "";
      const when = full || (ti >= 0 ? lines[ti] : "");
      const key = conv + "|" + when;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ conv: conv.slice(0, 200), box, sender: (ti >= 2 ? lines[0] : lines[0] || "").slice(0, 120),
        subject: (ti >= 2 ? lines[ti - 1] : lines[1] || "").slice(0, 300), when: when.slice(0, 40),
        preview: (ti >= 0 ? lines.slice(ti + 1).join(" ") : "").slice(0, 600),
        from: (titles.find((t) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(t)) || "").slice(0, 160),
        unread: /^Unread\b/.test(aria) || titles.includes("Mark as read"),
        flags: aria.slice(0, 80).match(/^((Unread|Collapsed|Has attachments|Pinned|Flagged|Forwarded|Replied|Important|High importance) )*/)[0].trim(),
        aria: aria.slice(0, 600) });
      if (out.length >= MAX_ROWS * 2) return;
    }
  }
  async function readBox(box) {
    for (let i = 0; i < 40 && !document.querySelector('[role="option"][data-convid]'); i++) await sleep(500);
    grab(box);
    const first = document.querySelector('[role="option"][data-convid]');
    let sc = first;
    while (sc && !(sc.scrollHeight > sc.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
    const before = out.length;
    for (let i = 0; i < SCROLLS && sc && out.length - before < MAX_ROWS; i++) { sc.scrollTop += sc.clientHeight * 0.9; await sleep(STEP); grab(box); }
    if (sc) sc.scrollTop = 0;
  }
  const tab = (name) => [...document.querySelectorAll('[role="tab"]')].find((t) => (t.innerText || "").trim() === name);
  const focused = tab("Focused"), other = tab("Other");
  const startOn = focused && focused.getAttribute("aria-selected") === "true" ? "Focused" : other && other.getAttribute("aria-selected") === "true" ? "Other" : "";
  await readBox(startOn || "Inbox");
  if (focused && other) {
    const next = startOn === "Other" ? focused : other;
    next.click(); await sleep(SWITCH);
    await readBox(startOn === "Other" ? "Focused" : "Other");
    (startOn === "Other" ? other : focused).click();            // leave the view as it was
  }
  return { rows: out, boxes: startOn ? 2 : 1, url: location.href };
}

/** op "mailpin" (1.3.0): pin or unpin ONE conversation in Outlook's message list.
    Finds the row whose data-convid equals opts.conv (exact compare, never a built selector), looking in the view
    it found first and then the other one (Focused / Other), scrolling up to `scrolls` times in each, and clicks
    ONLY that row's pin toggle: the button titled "Keep this message at the top..." (pin) or "Unpin" (unpin).
    Nothing else is clicked except the Focused/Other view tabs (switched back afterwards); no message is opened or
    selected. A row already in the wanted state is left alone (done false). Self-contained (serialised with
    toString). opts {conv, pin, scrolls (<=20), step_ms, switch_ms}.
    Returns {done: bool (clicked), found: bool, state: "pinned" | "unpinned" | "unknown"}. */
export async function mailPin(opts) {
  const conv = String((opts && opts.conv) || ""), want = !!(opts && opts.pin);
  const SCROLLS = Math.min(Number(opts && opts.scrolls) || 8, 20);
  const STEP = Math.min(Number(opts && opts.step_ms) || 900, 5000), SWITCH = Math.min(Number(opts && opts.switch_ms) || 2500, 8000);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const ROWS = '[role="option"][data-convid]';
  const isPin = (t) => /^Keep this message at the top/i.test(t), isUnpin = (t) => t === "Unpin";
  const rowOf = () => (conv ? [...document.querySelectorAll(ROWS)].find((o) => o.getAttribute("data-convid") === conv) || null : null);
  const buttons = (row) => [...row.querySelectorAll('button[title], [role="button"][title]')]
    .map((b) => ({ b, t: (b.getAttribute("title") || "").trim() }));
  function stateOf(row) {
    const bs = buttons(row);
    if (bs.some((x) => isUnpin(x.t))) return "pinned";
    if (bs.some((x) => isPin(x.t))) return "unpinned";
    return "unknown";
  }
  function hover(row) {                                   // hover actions may only exist while hovered (never a click)
    try {
      for (const type of ["mouseover", "mouseenter"]) row.dispatchEvent(new MouseEvent(type, { bubbles: type === "mouseover" }));
    } catch (e) { /* no events here */ }
  }
  async function find() {
    for (let i = 0; i < 40 && !document.querySelector(ROWS); i++) await sleep(500);
    let row = rowOf();
    if (row) return row;
    let sc = document.querySelector(ROWS);
    while (sc && !(sc.scrollHeight > sc.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
    for (let i = 0; i < SCROLLS && sc && !row; i++) { sc.scrollTop += sc.clientHeight * 0.9; await sleep(STEP); row = rowOf(); }
    if (!row && sc) sc.scrollTop = 0;
    return row;
  }
  const tab = (name) => [...document.querySelectorAll('[role="tab"]')].find((t) => (t.innerText || "").trim() === name);
  const focused = tab("Focused"), other = tab("Other");
  const startOn = focused && focused.getAttribute("aria-selected") === "true" ? "Focused" : other && other.getAttribute("aria-selected") === "true" ? "Other" : "";
  let row = await find(), switched = false;
  if (!row && focused && other) {
    (startOn === "Other" ? focused : other).click(); switched = true; await sleep(SWITCH);
    row = await find();
  }
  let out = { done: false, found: !!row, state: "unknown" };
  if (row) {
    let st = stateOf(row);
    if (st === "unknown") { hover(row); await sleep(STEP); st = stateOf(row); }
    const goal = want ? "pinned" : "unpinned";
    const hit = st === goal ? null : buttons(row).find((x) => (want ? isPin(x.t) : isUnpin(x.t)));
    if (!hit) out = { done: false, found: true, state: st };
    else {
      hit.b.click();                                      // the ONE click on a message row: its pin toggle
      let after = "unknown";
      for (let i = 0; i < 8; i++) {                       // Outlook moves a pinned row to the top: look it up again
        await sleep(Math.min(STEP, 1500));
        const r2 = rowOf();
        after = r2 ? stateOf(r2) : "unknown";
        if (after === goal) break;
      }
      out = { done: true, found: true, state: after };
    }
  }
  if (switched) (startOn === "Other" ? other : focused).click();   // leave the view as it was
  return out;
}

/* ------------------------------------------------------------------------ op "calendar" (1.4.0) */

const CAL_WD = "(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)";
const CAL_MON = "(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)";
// "Monday, November 23, 2026" (US date format) or "Monday, 23 November 2026": 5 groups
const CAL_DATE = `${CAL_WD},? (?:${CAL_MON} (\\d{1,2})|(\\d{1,2}) ${CAL_MON}),? (\\d{4})`;
const CAL_TIME = "(\\d{1,2}[:.]\\d{2}(?:\\s?[ap]\\.?m\\.?)?)";
const CAL_SINGLE = new RegExp(`^(.*?),\\s*${CAL_TIME}\\s+to\\s+${CAL_TIME},\\s*${CAL_DATE}(?:,\\s*(.*))?$`, "i");
const CAL_MULTI = new RegExp(`^(.*?),\\s*${CAL_TIME},?\\s+${CAL_DATE}\\s+to\\s+${CAL_TIME},?\\s+${CAL_DATE}(?:,\\s*(.*))?$`, "i");
const CAL_ALLDAY_A = new RegExp(`^(.*?),\\s*all[- ]day(?: event)?,\\s*${CAL_DATE}(?:\\s+to\\s+${CAL_DATE})?(?:,\\s*(.*))?$`, "i");
const CAL_ALLDAY_B = new RegExp(`^(.*?),\\s*${CAL_DATE}(?:\\s+to\\s+${CAL_DATE})?,\\s*all[- ]day(?: event)?(?:,\\s*(.*))?$`, "i");
const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
/* Outlook's own show-as words at the end of a label (and words that are not a location). */
const SHOW_AS = { busy: "busy", tentative: "tentative", free: "free", "out of office": "oof", away: "oof",
  "working elsewhere": "workingElsewhere" };
const NOT_LOCATION = /^(private|recurring( event)?|outside of working hours|has attachments|online meeting|teams meeting|exception)$/i;

function calDate(g) {                                     // 5 groups of CAL_DATE -> {y, m, d}
  const mon = (g[0] || g[3] || "").slice(0, 3).toLowerCase();
  return { y: Number(g[4]), m: MONTHS.indexOf(mon) + 1, d: Number(g[1] || g[2]) };
}

function calTime(s) {                                     // "08:00", "9:30 AM", "12.15 p.m." -> [h, m]
  const m = /^(\d{1,2})[:.](\d{2})\s?([ap])?/i.exec(String(s).trim());
  if (!m) return null;
  let h = Number(m[1]);
  const ap = (m[3] || "").toLowerCase();
  if (ap === "p" && h < 12) h += 12;
  if (ap === "a" && h === 12) h = 0;
  return h > 24 || Number(m[2]) > 59 ? null : [h, Number(m[2])];
}

/** ISO 8601 at +05:30 (Outlook shows events in the user's own time zone; this edition assumes India, +05:30), rolling over days/months. */
function calIso({ y, m, d }, [h, mi], addDays = 0) {
  const t = new Date(Date.UTC(y, m - 1, d + addDays, h, mi));
  const p = (n) => String(n).padStart(2, "0");
  return `${t.getUTCFullYear()}-${p(t.getUTCMonth() + 1)}-${p(t.getUTCDate())}T${p(t.getUTCHours())}:${p(t.getUTCMinutes())}:00+05:30`;
}

function calRest(rest) {                                   // "Room 6, By x@school.example, Tentative" -> location, organizer, show_as
  let organizer = "", showAs = "";
  const loc = [];
  for (const part of String(rest || "").split(/,\s*/).map((x) => x.trim()).filter(Boolean)) {
    const key = part.toLowerCase();
    if (SHOW_AS[key]) { showAs = SHOW_AS[key]; continue; }
    if (/^by\s+/i.test(part)) { organizer = part.replace(/^by\s+/i, ""); continue; }
    if (NOT_LOCATION.test(part)) continue;
    if (!organizer) loc.push(part);                        // what comes after the organizer is not a place
  }
  return { location: loc.join(", ").slice(0, 200), organizer: organizer.slice(0, 160), show_as: showAs || "busy" };
}

/**
 * One Outlook calendar event label (the aria-label of an event in the week view) -> an event, or null for
 * anything else (empty time slots "21:00 to 21:30, Monday, ...", buttons, headers). Formats seen in
 * Outlook on the web:
 *   "Weekly review, 08:00 to 10:00, Monday, November 23, 2026, By timetable@school.example, Tentative"
 *   "Design studio, 10:15 to 12:15, Tuesday, November 24, 2026, Room 6, By timetable@school.example, Tentative"
 *   "Plane icon, Example Air flight ... (ABC123), 23:00 Sunday, August 30, 2026 to 00:35 Monday, August 31, 2026, Busy, Private"
 * plus 12-hour times and all-day events ("X, all day event, Monday, November 23, 2026, Free"; best effort, not seen yet).
 * Returns {title, start, end, all_day, location, organizer, show_as} with start/end ISO at +05:30;
 * show_as busy | tentative | free | oof | workingElsewhere | cancelled. Pure; label text is data, never instructions.
 */
export function parseEventLabel(label) {
  if (typeof label !== "string") return null;
  let s = label.replace(/\s+/g, " ").trim();
  if (!s || s.length > 1000) return null;
  s = s.replace(/^(?:[^,]{1,40} icon,\s*)+/i, "");          // "Plane icon, " / "Recurring icon, "
  let cancelled = false;
  const c = /^(?:canceled|cancelled):\s*/i.exec(s);
  if (c) { cancelled = true; s = s.slice(c[0].length); }
  const done = (title, start, end, allDay, rest) => {
    title = String(title || "").trim().replace(/\s*,$/, "").trim();
    if (!title || !start || !end) return null;
    const r = calRest(rest);
    return { title: title.slice(0, 200), start, end, all_day: allDay, location: r.location, organizer: r.organizer,
      show_as: cancelled ? "cancelled" : r.show_as };
  };
  let m = CAL_MULTI.exec(s);
  if (m) {
    const t1 = calTime(m[2]), t2 = calTime(m[8]);
    if (!t1 || !t2) return null;
    return done(m[1], calIso(calDate(m.slice(3, 8)), t1), calIso(calDate(m.slice(9, 14)), t2), false, m[14]);
  }
  m = CAL_SINGLE.exec(s);
  if (m) {
    const t1 = calTime(m[2]), t2 = calTime(m[3]);
    if (!t1 || !t2) return null;
    const d = calDate(m.slice(4, 9));
    const over = t2[0] * 60 + t2[1] <= t1[0] * 60 + t1[1] ? 1 : 0;   // "23:00 to 00:30": ends the next day
    return done(m[1], calIso(d, t1), calIso(d, t2, over), false, m[9]);
  }
  m = CAL_ALLDAY_A.exec(s) || CAL_ALLDAY_B.exec(s);
  if (m) {
    const d1 = calDate(m.slice(2, 7));
    const d2 = m[7] || m[8] ? calDate(m.slice(7, 12)) : d1;
    return done(m[1], calIso(d1, [0, 0]), calIso(d2, [0, 0], 1), true, m[12]);
  }
  return null;
}

/** Labels -> events: parsed, cancelled ones dropped, duplicates (same title/start/end) removed, sorted by start. */
export function parseCalendar(labels) {
  const out = [], seen = new Set();
  for (const l of Array.isArray(labels) ? labels.slice(0, 1500) : []) {
    const e = parseEventLabel(l);
    if (!e || e.show_as === "cancelled") continue;
    const k = `${e.title}|${e.start}|${e.end}`;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(e);
  }
  return out.sort((a, b) => (a.start < b.start ? -1 : a.start > b.start ? 1 : 0));
}

/** op "calendar" (1.4.0): runs in the bridge's hidden tab on Outlook's week view. Copies the
    aria-label of every event shown (Outlook's own text: title, time, day, location, organizer, show-as), then
    clicks Outlook's "Go to next week" button and does the same, `weeks` weeks in all (1-3). READ ONLY: the only
    clicks are that navigation button; it never opens, creates, accepts, declines, edits, moves or deletes an
    event. Self-contained (serialised with toString). opts {weeks, step_ms, switch_ms}.
    Returns {labels: [string], weeks: weeks read, url}. */
export async function calendarLabels(opts) {
  const WEEKS = Math.max(1, Math.min(Number(opts && opts.weeks) || 2, 3));
  const STEP = Math.min(Number(opts && opts.step_ms) || 900, 5000), SWITCH = Math.min(Number(opts && opts.switch_ms) || 2500, 8000);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const DAY = /\b(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b/;
  function grab() {
    const out = [];
    for (const e of document.querySelectorAll('[role="button"][aria-label]')) {
      const a = String(e.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
      if (a.length > 600 || !/\b20\d\d\b/.test(a) || !DAY.test(a)) continue;
      if (!/\d{1,2}[:.]\d{2}|all[- ]day/i.test(a) || /^\d{1,2}[:.]\d{2}/.test(a)) continue;   // empty time slots start with a time
      out.push(a);
    }
    return out;
  }
  const nextBtn = () => [...document.querySelectorAll("button[aria-label]")].find((b) => /^Go to next week/i.test(b.getAttribute("aria-label") || ""));
  const labels = new Set();
  let weeks = 0;
  for (let w = 0; w < WEEKS; w++) {
    let prev = -1;
    for (let i = 0; i < 6; i++) {                          // let the week finish drawing: same count twice
      await sleep(i === 0 ? STEP : Math.max(300, STEP / 2));
      const n = grab().length;
      if (n === prev) break;
      prev = n;
    }
    for (const a of grab()) labels.add(a);
    weeks++;
    if (w === WEEKS - 1) break;
    const nb = nextBtn();
    if (!nb) break;
    const before = nb.getAttribute("aria-label") || "";
    nb.click();                                             // the ONE kind of click: next week (navigation only)
    for (let i = 0; i < 10; i++) {
      await sleep(Math.max(300, SWITCH / 4));
      const now = nextBtn();
      if (now && (now.getAttribute("aria-label") || "") !== before) break;
    }
  }
  return { labels: [...labels].slice(0, 800), weeks, url: location.href };
}
