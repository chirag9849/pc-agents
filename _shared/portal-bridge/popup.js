/* popup.js: shows what the bridge knows (from chrome.storage.local "state", written by
   background.js) and lets the user open Outlook to sign in or ask for a check now. */

import { MAIL_HOSTS, DEFAULT_PORTS, parsePorts, agentLabel } from "./lib.js";

const PORTAL_NAMES = { "outlook.cloud.microsoft": "Outlook (inbox list and calendar)" };
const SITES = [MAIL_HOSTS[0]];     // Outlook: read by Guardian's mail and calendar jobs
const $ = (s) => document.querySelector(s);
let busy = false;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/** "14:32" today, "18 Nov 14:32" on another day. */
function when(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  if (d.toDateString() === new Date().toDateString()) return hm;
  return `${d.toLocaleDateString([], { day: "numeric", month: "short" })} ${hm}`;
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function portalRow(host, p = {}) {
  const row = el("div", "row");
  row.append(el("div", "name", PORTAL_NAMES[host] || host));

  const open = el("button", "sui-btn small", "Open");
  open.type = "button";
  open.title = `Open ${host} in a new tab (sign in there if asked)`;
  open.setAttribute("aria-label", `Open ${host}`);
  const href = `https://${host}/mail/`;
  open.addEventListener("click", () => { chrome.tabs.create({ url: href }); window.close(); });
  row.append(open);

  const sub = el("div", "sub");
  if (p.signed_in === true) sub.append(el("span", "sui-tag", "Signed in ✓"));
  else if (p.signed_in === false) sub.append(el("span", "sui-tag warn", "Needs sign-in"));
  else sub.append(el("span", "sui-tag ghost", "Not checked"));
  if (p.signed_in === false) sub.append(el("span", "", "Open it, sign in, then Check now"));
  else sub.append(el("span", "", p.last_read ? `Last read ${when(p.last_read)}` : "Not read yet"));
  row.append(sub);
  return row;
}

function agentRow(port, a) {
  const row = el("div", "row agent");
  const dot = el("i", a && a.reachable ? "dot ok" : "dot");
  dot.setAttribute("aria-hidden", "true");
  row.append(dot, el("div", "name", agentLabel(a && a.agent, port)), el("span", "port", `:${port}`));
  const sub = el("div", "sub");
  if (!a || !a.checked_at) sub.append(el("span", "", "Not checked yet"));
  else if (a.reachable) sub.append(el("span", "", `Reachable · ${plural(a.jobs || 0, "job")} at last check`));
  else sub.append(el("span", "", "Offline (the agent isn't running)"));
  row.append(sub);
  return row;
}

async function load() {
  const { state = {}, ports } = await chrome.storage.local.get(["state", "ports"]);
  const pp = parsePorts(ports ?? DEFAULT_PORTS);
  const list = pp.ok && pp.ports.length ? pp.ports : [...DEFAULT_PORTS];

  const portals = $("#portals");
  portals.replaceChildren(...SITES.map((h) => portalRow(h, (state.portals || {})[h])));

  const agents = $("#agents");
  agents.replaceChildren(...list.map((port) => agentRow(port, (state.agents || {})[port])));
  if (!list.length) agents.replaceChildren(el("div", "empty", "No agent ports set."));

  const s = state.last_summary;
  $("#last-poll").textContent = state.last_poll
    ? `Last check ${when(state.last_poll)}${s ? ` · ${plural(s.jobs, "job")}` : ""}`
    : "Not checked yet";
  $("#meter").classList.toggle("run", busy || !!state.polling);
}

$("#check").addEventListener("click", async () => {
  const btn = $("#check");
  const note = $("#check-note");
  busy = true;
  btn.disabled = true;
  note.textContent = "Checking";
  $("#meter").classList.add("run");
  try {
    const r = await chrome.runtime.sendMessage({ type: "poll" });
    if (r && r.ok) {
      const s = r.summary;
      note.textContent = `${plural(s.agents, "agent")} · ${plural(s.jobs, "job")}`;
    } else {
      note.textContent = "Check failed";
    }
  } catch {
    note.textContent = "Check failed";
  } finally {
    busy = false;
    btn.disabled = false;
    load();
  }
});

$("#edit-ports").addEventListener("click", () => chrome.runtime.openOptionsPage());

// The service worker can't always tell Brave from Chrome; the popup page can.
if (navigator.brave) chrome.storage.local.set({ browser_hint: "Brave" });

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && (changes.state || changes.ports)) load();
});

load();
