/* background.js: the Portal Bridge service worker (Manifest V3, ES module), Outlook edition.

   Every minute (and on install, on browser start and when the popup asks) it polls the local
   agents for jobs, runs them with the user's own Outlook session and posts the results back.
   The rules for what a job may do live in lib.js; the poll and job logic in core.js.

   Tabs: the bridge only ever scripts tabs it opened itself (inactive, muted, always closed
   afterwards). It never touches the user's own tabs, and it has no "tabs" permission, so it
   can't even see their addresses.

   op "mail": opens https://outlook.cloud.microsoft/mail/ in its own tab, waits for the message list
   and runs lib.mailRows, which reads the list only (never opens or selects a message, so nothing is
   marked read; it clicks only the Focused/Other view tabs and switches back).

   op "mailpin": same tab and marker as "mail", then lib.mailPin clicks ONLY the pin toggle of the one
   row with that conversation id (the one mailbox change allowed, on the user's request).

   op "calendar": same hidden tab and marker on https://outlook.cloud.microsoft/calendar/view/week,
   then lib.calendarLabels copies each event's label for this week and the next (its only clicks: "Go to next week").
   Read only: it never opens, creates, accepts, declines, edits, moves or deletes an event. */

import {
  DEFAULT_PORTS, MAIL_LIST_SELECTOR, CAL_READY_SELECTOR, isAllowedUrl, nextPortalState,
  parsePorts, stateHost, pageProbe, mailRows, mailPin, calendarLabels, mailOpenUrl,
} from "./lib.js";
import { pollOnce } from "./core.js";

const ALARM = "portal-bridge-poll";
const LOGIN_GIVE_UP_MS = 4000;              // a sign-in form that stays this long = signed out
const MAIL_OPTS = Object.freeze({ max_rows: 60, scrolls: 6, step_ms: 2500, switch_ms: 4000 });   // rows and scrolls per view; hidden tabs run slow timers
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const msg = (e) => String((e && e.message) || e);

/* ------------------------------------------------------------------------------ state */

// Jobs finish concurrently, so writes to the shared "state" object go through one chain.
let stateChain = Promise.resolve();
function updateState(fn) {
  stateChain = stateChain
    .then(async () => {
      const { state = {} } = await chrome.storage.local.get("state");
      const next = fn(structuredClone(state)) || state;
      await chrome.storage.local.set({ state: next });
    })
    .catch(() => {});
  return stateChain;
}

async function getPorts() {
  const { ports } = await chrome.storage.local.get("ports");
  const p = parsePorts(ports ?? DEFAULT_PORTS);
  return p.ok && p.ports.length ? p.ports : [...DEFAULT_PORTS];
}

async function detectBrowser() {
  try {
    if (navigator.brave && typeof navigator.brave.isBrave === "function" && (await navigator.brave.isBrave())) return "Brave";
  } catch { /* not Brave */ }
  const brands = (navigator.userAgentData && navigator.userAgentData.brands) || [];
  if (brands.some((b) => /brave/i.test(b.brand))) return "Brave";
  const { browser_hint } = await chrome.storage.local.get("browser_hint");    // set by the popup
  return browser_hint === "Brave" ? "Brave" : "Chrome";
}

/* ------------------------------------------------------------------- the bridge's tabs */

const ownTabs = new Set();

async function saveOwnTabs() {
  try { await chrome.storage.session.set({ own_tabs: [...ownTabs] }); } catch { /* best effort */ }
}

/** Open an inactive, muted tab the bridge owns. Falls back to a minimised window if no window is open. */
async function openOwnTab(url) {
  let tab;
  try {
    tab = await chrome.tabs.create({ url, active: false });
  } catch {
    const win = await chrome.windows.create({ url, focused: false, state: "minimized" });
    tab = win && win.tabs && win.tabs[0];
  }
  if (!tab || tab.id == null) throw new Error("could not open a background tab");
  ownTabs.add(tab.id);
  await saveOwnTabs();
  chrome.tabs.update(tab.id, { muted: true }).catch(() => {});
  return tab.id;
}

async function closeOwnTab(tabId) {
  if (!ownTabs.has(tabId)) return;            // never close a tab the bridge didn't open
  ownTabs.delete(tabId);
  await saveOwnTabs();
  try { await chrome.tabs.remove(tabId); } catch { /* already closed */ }
}

async function getTab(tabId) {
  try { return await chrome.tabs.get(tabId); } catch { return null; }
}

/* Without the "tabs" permission the address is only visible while the tab is on an Outlook
   host; on login.microsoftonline.com it reads as "" (which is how we know it left). */
const tabUrl = (t) => (t && (t.url || t.pendingUrl)) || "";

/** Run a self-contained lib.js function in one of the bridge's own tabs. */
async function inject(tabId, func, args = []) {
  if (!ownTabs.has(tabId)) throw new Error("refused: not a tab the bridge opened");
  const [first] = await chrome.scripting.executeScript({ target: { tabId }, func, args, world: "ISOLATED" });
  return first ? first.result : undefined;
}

/** Tabs left open by an earlier worker that was stopped mid-job. */
async function closeOrphanTabs() {
  try {
    const { own_tabs = [] } = await chrome.storage.session.get("own_tabs");
    for (const id of own_tabs) {
      if (ownTabs.has(id)) continue;
      try { await chrome.tabs.remove(id); } catch { /* gone */ }
    }
    await saveOwnTabs();
  } catch { /* storage.session unavailable */ }
}

/* ------------------------------------------------------------------- Outlook in a tab */

/** mail / mailpin / calendar: open job.url in the bridge's own tab, wait, read, close the tab.
    A tab that ends up off Outlook (Microsoft sign-in) keeps waiting until the deadline, because the
    user's Microsoft session may finish the sign-in and bounce it back. */
async function renderInTab(job) {
  const deadline = Date.now() + job.timeout_s * 1000;
  const waitFor = job.wait_for || (job.op === "calendar" ? CAL_READY_SELECTOR : MAIL_LIST_SELECTOR);
  let tabId;
  // a normal hidden tab; the marker lets hidden_draw.js make Outlook draw there (no window)
  try { tabId = await openOwnTab(mailOpenUrl(job.url)); } catch (e) { return { error: `failed: ${msg(e)}` }; }
  try {
    let loginSince = 0;
    let done = false;
    let url = job.url;
    let onOutlook = true;
    const opened = Date.now();
    const diag = { status: "", probes: 0, probe_err: "", len: 0, vis: "", found: false };   // why a job timed out
    while (Date.now() < deadline) {
      await sleep(400);
      const t = await getTab(tabId);
      if (!t) return { error: "failed: the bridge tab was closed" };
      url = tabUrl(t);
      diag.status = t.status || "";
      onOutlook = isAllowedUrl(url);                         // the tab must stay on Outlook
      if (!onOutlook) continue;                              // away at the sign-in page
      // Outlook keeps requests open, so its tab may never report "complete": probe it anyway after 10 s.
      if (t.status !== "complete" && Date.now() - opened <= 10000) continue;
      let p;
      try { p = await inject(tabId, pageProbe, [waitFor]); } catch (e) { diag.probe_err = msg(e).slice(0, 120); continue; }
      if (!p) continue;
      diag.probes++; diag.len = p.len; diag.vis = p.vis || ""; diag.found = !!p.found;
      if (p.bad_selector) return { error: "refused: wait_for is not a valid CSS selector" };

      // A sign-in form that stays put: stop waiting (the sign-in may also bounce back by itself).
      const atLogin = p.has_password || /#!?\/?login\b/i.test(p.url || "");
      if (atLogin) { loginSince = loginSince || Date.now(); if (Date.now() - loginSince >= LOGIN_GIVE_UP_MS) break; }
      else loginSince = 0;

      if (p.found) { done = true; break; }
    }
    if (!onOutlook) return { left_portal: true, final_url: url };
    if (loginSince) return { left_portal: true, final_url: url };       // a sign-in form on Outlook itself
    if (!done) return { timed_out: true, final_url: url, diag };
    if (job.op === "calendar") {                                        // read only: labels, "Go to next week" only
      let cal = null;
      const weeks = (job.args && job.args.weeks) || 2;
      try { cal = await inject(tabId, calendarLabels, [{ weeks, step_ms: MAIL_OPTS.step_ms, switch_ms: MAIL_OPTS.switch_ms }]); }
      catch (e) { return { error: `failed: ${msg(e)}`, final_url: url }; }
      if (!cal || !Array.isArray(cal.labels)) return { error: "failed: could not read the calendar", final_url: url };
      return { cal, url: cal.url || url, final_url: url };
    }
    if (job.op === "mailpin") {                                         // the one row's pin toggle, nothing else
      let pin = null;
      const a = job.args || {};
      try { pin = await inject(tabId, mailPin, [{ conv: a.conv, pin: a.pin === true, scrolls: 8, step_ms: MAIL_OPTS.step_ms, switch_ms: MAIL_OPTS.switch_ms }]); }
      catch (e) { return { error: `failed: ${msg(e)}`, final_url: url }; }
      if (!pin || typeof pin !== "object") return { error: "failed: could not pin", final_url: url };
      return { pin, url, final_url: url };
    }
    let mail = null;
    try { mail = await inject(tabId, mailRows, [MAIL_OPTS]); } catch (e) { return { error: `failed: ${msg(e)}`, final_url: url }; }
    if (!mail || !Array.isArray(mail.rows)) return { error: "failed: could not read the message list", final_url: url };
    return { mail, url: mail.url || url, final_url: url };
  } finally {
    await closeOwnTab(tabId);
  }
}

/* ------------------------------------------------------------------------------ poll */

const deps = {
  mail: (job) => renderInTab(job),
  mailpin: (job) => renderInTab(job),
  calendar: (job) => renderInTab(job),
  browser: detectBrowser,
  now: () => new Date(),
  onAgent: (port, info) =>
    updateState((s) => {
      s.agents = s.agents || {};
      s.agents[port] = { ...(s.agents[port] || {}), ...info, port };
      return s;
    }),
  onResult: (port, job, res) => {
    const host = stateHost(job);                     // "outlook.cloud.microsoft" for every op
    if (!host || String(res.error).startsWith("refused:")) return undefined;
    return updateState((s) => {
      s.portals = s.portals || {};
      s.portals[host] = nextPortalState(s.portals[host], res);
      return s;
    });
  },
  portals: async () => {
    await stateChain;
    const { state = {} } = await chrome.storage.local.get("state");
    return state.portals || {};
  },
};

// Start-up housekeeping must finish before the first poll opens any tab.
const ready = (async () => {
  try {
    const a = await chrome.alarms.get(ALARM);        // alarms can vanish after a browser restart
    if (!a) await chrome.alarms.create(ALARM, { periodInMinutes: 1, delayInMinutes: 1 });
  } catch { /* alarms API unavailable */ }
  await closeOrphanTabs();
  await updateState((s) => { s.polling = false; return s; });   // a stopped worker may have left this on
})();

let current = null;

/** One poll at a time; a second caller just waits for the running one. */
function pollAll(reason) {
  if (current) return current;
  current = (async () => {
    await ready;
    // Calling an extension API every 20 s keeps the worker alive during long jobs.
    const keepAlive = setInterval(() => { chrome.runtime.getPlatformInfo().catch(() => {}); }, 20000);
    await updateState((s) => { s.polling = true; s.poll_reason = reason; return s; });
    try {
      const summary = await pollOnce(await getPorts(), deps);
      await updateState((s) => { s.last_poll = summary.at; s.last_summary = summary; return s; });
      return summary;
    } finally {
      clearInterval(keepAlive);
      await updateState((s) => { s.polling = false; return s; });
    }
  })().finally(() => { current = null; });
  return current;
}

chrome.runtime.onInstalled.addListener(async () => {
  const { ports } = await chrome.storage.local.get("ports");
  if (!Array.isArray(ports)) await chrome.storage.local.set({ ports: [...DEFAULT_PORTS] });
  await chrome.alarms.create(ALARM, { periodInMinutes: 1, delayInMinutes: 1 });
  pollAll("install");
});

chrome.runtime.onStartup.addListener(() => { pollAll("startup"); });

chrome.alarms.onAlarm.addListener((a) => { if (a.name === ALARM) pollAll("alarm"); });

// Only the bridge's own popup and options page can ask for a check (no externally_connectable).
chrome.runtime.onMessage.addListener((m, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id || !m || m.type !== "poll") return false;
  pollAll("popup").then(
    (summary) => sendResponse({ ok: true, summary }),
    (e) => sendResponse({ ok: false, error: msg(e) }),
  );
  return true;   // answer asynchronously
});
