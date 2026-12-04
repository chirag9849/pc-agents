/* core.js: one poll of the agents and the decision logic for each job (Outlook edition).

   Browser-specific work (reading Outlook in the bridge's hidden tab, saving state) comes in
   through `deps`, so the same code runs in the service worker (background.js) and in Node for
   the tests (tests/core.test.mjs, tests/sim_extension.mjs).

   deps = {
     mail(job, batch)        -> {mail: {rows, boxes, url}, url} | {timed_out} | {left_portal} | {error}   (op "mail")
     mailpin(job, batch)     -> {pin: {done, found, state}, url} | {timed_out} | {left_portal} | {error}   (op "mailpin")
     calendar(job, batch)    -> {cal: {labels, weeks, url}, url} | {timed_out} | {left_portal} | {error}   (op "calendar")
     onAgent(port, info), onResult(port, job, result)   state updates for the popup (optional)
     portals() -> {host: {signed_in, checked_at}}, browser() -> "Brave" | "Chrome"
     newBatch(), endBatch(batch)                per-poll hooks (optional)
     http(method, url, body, timeoutMs) -> {status, json}   defaults to httpJson below
     now() -> Date
   }
   ({left_portal} means the tab ended up off Outlook, e.g. on the Microsoft sign-in page.) */

import {
  MAX_CONCURRENT, validateJob, makeResult, refusedResult, isoKolkata, publicUrl, isMailUrl,
  buildHello, jobsUrl, resultUrl, helloUrl, parseCalendar,
} from "./lib.js";

const JOBS_PER_AGENT = 12;           // bridgekit never hands out more than 12 at once
const msg = (e) => String((e && e.message) || e);

/** JSON over HTTP to a local agent. Never sends cookies (credentials: "omit"). */
export async function httpJson(method, url, body, timeoutMs) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const init = { method, credentials: "omit", cache: "no-store", signal: ctrl.signal, headers: {} };
    if (body != null) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    const res = await fetch(url, init);
    const text = await res.text();
    let json = null;
    try { json = text ? JSON.parse(text) : null; } catch { json = null; }
    return { status: res.status, json };
  } finally {
    clearTimeout(timer);
  }
}

/** Run `worker` over `items` with at most `limit` running at the same time. */
export async function runPool(items, limit, worker) {
  let next = 0;
  const lane = async () => {
    while (next < items.length) {
      const i = next++;
      try { await worker(items[i], i); } catch { /* a worker reports its own errors */ }
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, lane));
}

const MAIL_ROW_CAP = 300;                                  // mailRows returns at most 2 x 150
const MAIL_STR = { conv: 200, box: 20, sender: 120, subject: 300, when: 40, preview: 600, from: 160, flags: 80, aria: 600 };

/** Keep only the known row fields, as strings / a boolean, within mailRows' own length caps. */
function cleanMailRow(r) {
  const o = r && typeof r === "object" ? r : {};
  const row = {};
  for (const [k, n] of Object.entries(MAIL_STR)) row[k] = typeof o[k] === "string" ? o[k].slice(0, n) : "";
  row.unread = o.unread === true;
  return { conv: row.conv, box: row.box, sender: row.sender, subject: row.subject, when: row.when, preview: row.preview,
    from: row.from, unread: row.unread, flags: row.flags, aria: row.aria };
}

/** op "mail": the Outlook inbox list as JSON {rows, boxes, url}. Never the page's html or text (privacy, size). */
async function doMail(job, deps, batch) {
  if (typeof deps.mail !== "function") throw new Error("this bridge can't read mail");
  const r = (await deps.mail(job, batch)) || { error: "failed: no result from the tab" };
  const now = isoKolkata(deps.now());
  const finalUrl = publicUrl(r.final_url || r.url || "");
  if (r.left_portal) {
    return makeResult({ id: job.id, ok: false, status: 0, final_url: finalUrl, signed_in: false, error: "needs sign-in", fetched_at: now });
  }
  const onOutlook = isMailUrl(r.url || r.final_url || "");
  if (!r.mail || !Array.isArray(r.mail.rows)) {
    const d = r.diag;                       // what the hidden tab saw (2026-11-21 diagnostics)
    const why = d ? ` (tab ${d.status || "?"}, ${d.probes} checks, text ${d.len}, ${d.vis || "?"}${d.probe_err ? ", " + d.probe_err : ""})` : "";
    const error = r.error || (r.timed_out ? "timeout: no messages appeared" + why : "failed: could not read the message list");
    return makeResult({ id: job.id, ok: false, status: onOutlook ? 200 : 0, final_url: finalUrl, signed_in: onOutlook ? true : null,
      error, fetched_at: now });
  }
  const m = r.mail;
  const body = JSON.stringify({
    rows: m.rows.slice(0, MAIL_ROW_CAP).map(cleanMailRow),
    boxes: Number.isInteger(m.boxes) ? m.boxes : 1,
    url: isMailUrl(m.url) ? m.url : "",
  });
  return makeResult({
    id: job.id, ok: true, status: 200, final_url: finalUrl || publicUrl(job.url), content_type: "application/json",
    encoding: "text", body, signed_in: true, error: null, fetched_at: now,
  });
}

const PIN_STATES = ["pinned", "unpinned", "unknown"];

/** op "mailpin" (1.3.0): body {done, found, state} only. ok = the row search ran; whether the
    row was found and is now in the wanted state is in the body (the agent decides). */
async function doMailPin(job, deps, batch) {
  if (typeof deps.mailpin !== "function") throw new Error("this bridge can't pin mail");
  const r = (await deps.mailpin(job, batch)) || { error: "failed: no result from the tab" };
  const now = isoKolkata(deps.now());
  const finalUrl = publicUrl(r.final_url || r.url || "");
  if (r.left_portal) {
    return makeResult({ id: job.id, ok: false, status: 0, final_url: finalUrl, signed_in: false, error: "needs sign-in", fetched_at: now });
  }
  const onOutlook = isMailUrl(r.url || r.final_url || "");
  const p = r.pin;
  if (!p || typeof p !== "object") {
    const error = r.error || (r.timed_out ? "timeout: no messages appeared" : "failed: could not pin");
    return makeResult({ id: job.id, ok: false, status: onOutlook ? 200 : 0, final_url: finalUrl, signed_in: onOutlook ? true : null,
      error, fetched_at: now });
  }
  const body = JSON.stringify({ done: p.done === true, found: p.found === true, state: PIN_STATES.includes(p.state) ? p.state : "unknown" });
  return makeResult({
    id: job.id, ok: true, status: 200, final_url: finalUrl || publicUrl(job.url), content_type: "application/json",
    encoding: "text", body, signed_in: true, error: null, fetched_at: now,
  });
}

const CAL_STR = { title: 200, start: 25, end: 25, location: 200, organizer: 160, show_as: 20 };

/** op "calendar" (1.4.0): Outlook's week view read in the hidden tab -> JSON
    {events: [{title, start, end, all_day, location, organizer, show_as}], weeks, url}. The labels are parsed here
    (lib.parseCalendar); never the page's html or text. Read only: nothing in the calendar is changed. */
async function doCalendar(job, deps, batch) {
  if (typeof deps.calendar !== "function") throw new Error("this bridge can't read the calendar");
  const r = (await deps.calendar(job, batch)) || { error: "failed: no result from the tab" };
  const now = isoKolkata(deps.now());
  const finalUrl = publicUrl(r.final_url || r.url || "");
  if (r.left_portal) {
    return makeResult({ id: job.id, ok: false, status: 0, final_url: finalUrl, signed_in: false, error: "needs sign-in", fetched_at: now });
  }
  const onOutlook = isMailUrl(r.url || r.final_url || "");
  if (!r.cal || !Array.isArray(r.cal.labels)) {
    const error = r.error || (r.timed_out ? "timeout: the calendar did not appear" : "failed: could not read the calendar");
    return makeResult({ id: job.id, ok: false, status: onOutlook ? 200 : 0, final_url: finalUrl, signed_in: onOutlook ? true : null,
      error, fetched_at: now });
  }
  const events = parseCalendar(r.cal.labels.filter((x) => typeof x === "string")).slice(0, 500).map((e) => {
    const o = { all_day: e.all_day === true };
    for (const [k, n] of Object.entries(CAL_STR)) o[k] = String(e[k] || "").slice(0, n);
    return { title: o.title, start: o.start, end: o.end, all_day: o.all_day, location: o.location, organizer: o.organizer, show_as: o.show_as };
  });
  const body = JSON.stringify({
    events,
    weeks: Number.isInteger(r.cal.weeks) ? r.cal.weeks : 1,
    url: isMailUrl(r.cal.url) ? publicUrl(r.cal.url) : "",
  });
  return makeResult({
    id: job.id, ok: true, status: 200, final_url: finalUrl || publicUrl(job.url), content_type: "application/json",
    encoding: "text", body, signed_in: true, error: null, fetched_at: now,
  });
}

/** Validate and run one job. Always returns a contract-shaped result (never throws). */
export async function runJob(raw, deps, batch = {}) {
  const v = validateJob(raw);
  const id = raw && typeof raw.id === "string" ? raw.id : "";
  if (!v.ok) return refusedResult(id, v.reason, deps.now());
  const job = v.job;
  try {
    if (job.op === "mail") return await doMail(job, deps, batch);
    if (job.op === "mailpin") return await doMailPin(job, deps, batch);
    if (job.op === "calendar") return await doCalendar(job, deps, batch);
    return refusedResult(job.id, `op not allowed: ${job.op}`, deps.now());
  } catch (e) {
    return makeResult({ id: job.id, ok: false, error: `failed: ${msg(e)}`, fetched_at: isoKolkata(deps.now()) });
  }
}

/* -------------------------------------------------------------------------- one poll */

/**
 * Ask every agent for jobs, run them (at most 3 at a time), post each result as soon as it
 * is ready, then send each reachable agent the heartbeat. Returns a short summary.
 */
export async function pollOnce(ports, deps) {
  const http = deps.http || httpJson;
  const at = isoKolkata(deps.now());

  const polls = await Promise.all(ports.map(async (port) => {
    try {
      const r = await http("GET", jobsUrl(port), null, 4000);
      if (r.status !== 200 || !r.json || !Array.isArray(r.json.jobs)) throw new Error(`unexpected reply (http ${r.status})`);
      const agent = typeof r.json.agent === "string" ? r.json.agent.slice(0, 40) : "";
      return { port, reachable: true, agent, jobs: r.json.jobs.slice(0, JOBS_PER_AGENT) };
    } catch (e) {
      // An agent that isn't running is normal: just note it.
      return { port, reachable: false, agent: "", jobs: [], error: e && e.name === "AbortError" ? "no answer" : "offline" };
    }
  }));
  for (const p of polls) {
    deps.onAgent?.(p.port, { reachable: p.reachable, agent: p.agent, jobs: p.jobs.length, checked_at: at, error: p.error || null });
  }

  const work = [];
  for (const p of polls) for (const job of p.jobs) work.push({ port: p.port, job });

  const summary = { at, agents: polls.filter((p) => p.reachable).length, jobs: work.length, ok: 0, failed: 0, refused: 0 };
  const batch = deps.newBatch ? deps.newBatch() : {};
  try {
    await runPool(work, MAX_CONCURRENT, async ({ port, job }) => {
      const res = await runJob(job, deps, batch);
      if (res.ok) summary.ok++;
      else if (String(res.error).startsWith("refused:")) summary.refused++;
      else summary.failed++;
      if (res.id) {
        try { await http("POST", resultUrl(port), res, 30000); } catch { /* agent went away; it will re-ask */ }
      }
      await deps.onResult?.(port, job, res);
    });
  } finally {
    if (deps.endBatch) await deps.endBatch(batch);
  }

  const hello = buildHello(deps.portals ? await deps.portals() : {}, deps.browser ? await deps.browser() : "Chrome");
  await Promise.all(polls.filter((p) => p.reachable).map((p) => http("POST", helloUrl(p.port), hello, 4000).catch(() => null)));
  return summary;
}
