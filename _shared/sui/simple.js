/* Public-site clean-up for the agent pages: plain section names and a red LIVE badge that
   reflects the real-time connection (/api/live). Injected by _shared/cloud/build.py. */
(() => {
  const NAMES = { "Day dial": "Alerts", "Task register": "Tasks", "Outlook triage": "Mail", "Agent activity": "Activity",
    "Next notifications": "Coming up", "Connections": "Status", "Monitoring": "Status", "Events & changes": "Updates",
    "Synopsis": "Summary", "Full analysis queue": "Analysis queue", "Today's lectures": "Lectures",
    "Announcements & changes": "Updates", "Deadline radar": "Deadlines", "Ask my courses": "Questions" };
  document.querySelectorAll(".head-title").forEach((el) => { const n = NAMES[el.textContent.trim()]; if (n) el.textContent = n; });
  const h1 = document.querySelector(".hero h1");
  if (!h1) return;
  const badge = document.createElement("span");
  badge.className = "sui-live off simple-live";
  badge.innerHTML = "<i></i><span>Connecting</span>";
  const row = document.createElement("div");
  row.append(badge);
  h1.after(row);
  const set = (on, t) => { badge.className = "sui-live simple-live" + (on ? "" : " off"); badge.lastChild.textContent = t; };
  let wait = 1000;
  const open = () => {
    let ws;
    try { ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live`); } catch (_) { return; }
    ws.onopen = () => { wait = 1000; set(true, "Live"); };
    ws.onclose = () => { set(false, "Reconnecting"); setTimeout(open, wait); wait = Math.min(30000, wait * 2); };
  };
  open();
})();
