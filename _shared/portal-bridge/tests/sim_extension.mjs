// Plays the extension against a real local agent for tests/e2e_bridge.py (Outlook edition):
//   node tests/sim_extension.mjs --port 8781
// Uses the real core.js poll and the real lib.js rules. Only the browser tab is faked: each op returns what
// background.js's hidden Outlook tab would give back. No request ever leaves 127.0.0.1.
import { readFileSync } from "node:fs";
import { pollOnce } from "../core.js";
import { nextPortalState, stateHost } from "../lib.js";

const port = Number(process.argv[process.argv.indexOf("--port") + 1]);
if (!Number.isInteger(port)) { console.error("usage: node tests/sim_extension.mjs --port N"); process.exit(2); }

const LABELS = JSON.parse(readFileSync(new URL("./fixtures/outlook_calendar_labels.json", import.meta.url), "utf8")).labels;
const realFetch = globalThis.fetch;
const opened = [];

// The service worker itself only ever talks to 127.0.0.1.
globalThis.fetch = (input, init = {}) => {
  const url = typeof input === "string" ? input : input.url;
  if (new URL(url).hostname !== "127.0.0.1") throw new Error("the bridge must not fetch " + url);
  return realFetch(input, init);
};

/** What the hidden tab gives back. outlook.office.com plays "signed out" (sent to Microsoft sign-in). */
function tab(job, ok) {
  opened.push(job.op);
  if (job.url.startsWith("https://outlook.office.com/")) return { left_portal: true, final_url: "" };
  return ok;
}

const pinned = new Set();
const portals = {};
const deps = {
  now: () => new Date(),
  mail: async (job) => tab(job, {
    mail: { rows: [
      { conv: "c1", box: "Focused", sender: "Jane Doe", subject: "Interview slot confirmed", when: "10:42",
        preview: "Your slot is Friday 11:00", from: "jane@example.com", unread: true, flags: "Unread", aria: "Unread Jane Doe" },
      { conv: "c2", box: "Other", sender: "Newsletter Co", subject: "Weekly digest", when: "Mon 09:15",
        preview: "This week in brief", from: "news@example.org", unread: false, flags: "", aria: "Newsletter Co" },
    ], boxes: 2, url: job.url },
    url: job.url, final_url: job.url,
  }),
  mailpin: async (job) => {
    const { conv, pin } = job.args;
    const found = conv === "c1" || conv === "c2";
    const done = found && pinned.has(conv) !== pin;
    if (done) { if (pin) pinned.add(conv); else pinned.delete(conv); }
    return tab(job, { pin: { done, found, state: found ? (pinned.has(conv) ? "pinned" : "unpinned") : "unknown" }, url: job.url, final_url: job.url });
  },
  calendar: async (job) => tab(job, { cal: { labels: LABELS, weeks: job.args.weeks, url: job.url + "?sui-bridge=1" }, url: job.url, final_url: job.url }),
  onResult: (p, job, res) => {
    const host = stateHost(job);
    if (host && !String(res.error).startsWith("refused:")) portals[host] = nextPortalState(portals[host], res);
  },
  portals: async () => portals,
  browser: async () => "Brave",
};

const summary = await pollOnce([port], deps);
console.log(JSON.stringify({ summary, opened }));
