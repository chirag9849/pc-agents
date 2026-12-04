/* options.js: edit the list of local agent ports (chrome.storage.local "ports"). */

import { DEFAULT_PORTS, parsePorts } from "./lib.js";

const $ = (s) => document.querySelector(s);
let ports = [];

function note(text, bad = false) {
  const n = $("#note");
  n.textContent = text;
  n.classList.toggle("bad", bad);
}

function draw() {
  const list = $("#list");
  list.replaceChildren();
  if (!ports.length) {
    const e = document.createElement("div");
    e.className = "empty";
    e.textContent = "No ports. The bridge won't ask any agent for work.";
    list.append(e);
  }
  for (const p of ports) {
    const row = document.createElement("div");
    row.className = "port-row";
    const label = document.createElement("span");
    label.textContent = `127.0.0.1:${p}`;
    const rm = document.createElement("button");
    rm.className = "sui-btn";
    rm.type = "button";
    rm.textContent = "Remove";
    rm.setAttribute("aria-label", `Remove port ${p}`);
    rm.addEventListener("click", () => { ports = ports.filter((x) => x !== p); draw(); note("Not saved yet"); });
    row.append(label, rm);
    list.append(row);
  }
}

$("#add-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const input = $("#new-port");
  const r = parsePorts([...ports, input.value.trim()]);
  if (!r.ok) { note(r.reason, true); return; }
  ports = r.ports;
  input.value = "";
  draw();
  note("Not saved yet");
});

$("#save").addEventListener("click", async () => {
  const r = parsePorts(ports);
  if (!r.ok) { note(r.reason, true); return; }
  await chrome.storage.local.set({ ports: r.ports });
  note("Saved. Checking the agents now");
  try { await chrome.runtime.sendMessage({ type: "poll" }); note("Saved and checked"); } catch { note("Saved"); }
});

$("#reset").addEventListener("click", () => {
  ports = [...DEFAULT_PORTS];
  draw();
  note("Not saved yet");
});

(async () => {
  const { ports: stored } = await chrome.storage.local.get("ports");
  const r = parsePorts(stored ?? DEFAULT_PORTS);
  ports = r.ok ? r.ports : [...DEFAULT_PORTS];
  draw();
})();
