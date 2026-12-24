// "Hide the times": visitors see how many meetings, tasks, interviews, assignments and deadlines there
// are, never when. The twin of hide_times() and hide_event_times() in redact.py: the publisher cleans its public copy, and
// the Worker cleans it again here at read time, because stored rows and an older publisher still carry the times. Change
// both together (tests/test_hide_times.py compares them). Deny by default: in these agents' states a string that is, holds
// or stands for a time is emptied wherever it is, unless it sits in one of the places listed as kept. The owner's answers
// never come through here.
// Second decision of the same day: "visitors should stop seeing when emails arrived and when past reminders were sent".
// hideSentTimes below runs first, for EVERY agent and on every copy, also one already marked `times_hidden`.
export const TIMED_AGENTS = new Set(["guardian", "academic", "placement", "orchestrator"]);
const EVENT_AGENTS = new Set(["guardian", "academic", "placement"]);
const LOCK = "\u2063", END = "\u2064";
const MASKS = new RegExp(`${LOCK}[^${END}]*${END}`, "g");
const TIMEISH = /^\d{4}-\d{2}-\d{2}([T ]\d{2}(:\d{2}){0,2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})?)?$|^\d{1,2}:\d{2}(:\d{2})?$/;
// kept: the site's own times (sync, publish, health) and when a post was made. What sits under last_ping / pings / equity
// was cleaned by hideSentTimes before this runs
const SYNC_KEYS = new Set(["generated_at", "published_at", "last_sync", "now", "posted", "last_push", "as_of"]);
const KEEP_UNDER = new Set(["health", "connections", "monitoring", "bridge", "last_refresh", "costs", "last_ping", "pings",
  "equity", "apps_today"]);
const MAIL_LISTS = new Set(["mail", "pinned", "mail_rest"]);
const WHEN_KEYS = new Set(["at", "ts", "t", "d", "date", "day", "start", "end", "due", "when", "received", "posted", "written",
  "updated", "added", "deadline", "until", "since", "due_label", "due_raw", "deadline_label", "tag", "time", "book_by", "slot",
  "next", "position", "when_iso", "first_discovered", "created", "report", "booking", "risk"]);
const TIME_KEY = /(_at|_date|_ts|_time)$/;
const LENGTHS = /(^|_)(mins?|minutes|hours?|h|days|secs?|seconds|left|late)$/;      // durations: they give an end time away
const SCHEDULE_FLAGS = new Set(["closing48", "missed", "moved", "book", "nobook", "changed"]);   // true only near a date
const MON3 = "(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*";
const HAS_TIME = new RegExp("(?<!\\d)\\d{4}-\\d{2}-\\d{2}|(?<!\\d)\\d{1,2}:\\d{2}(?!\\d)|\\b\\d{1,2}(?:st|nd|rd|th)?\\s+" + MON3 + "\\b" +
  "|\\b" + MON3 + "\\s+\\d{1,2}\\b|\\b\\d{1,2}(?:\\.\\d{2})?\\s?[ap]m\\b|(?<!\\d)1[5-9]\\d{8}(?:\\d{3})?(?!\\d)" +
  "|^(?:today|tonight|tomorrow|tmrw|yesterday|overdue|(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*)\\b", "i");
// keys that hold a mail, a ping, or one of Equity's digests, briefs and reviews; keys that say when one was sent or read
const MAIL_ZONE = /(^|_)(e?mails?|inbox|pinned)(_|$)/, PING_ZONE = /(^|_)(pings?|pinged|reminders?|nudges?|notifications?|alerts?)(_|$)/;
const OWN_ZONE = /(^|_)(digests?|briefs?|reviews?)(_|$)/;
const SENT_KEY = /^(received|arrived|sent|delivered|pinged|alerted|notified|reminded)(_(at|on|ts|time|date|day))?$|^last_(e?mail|ping|alert|reminder|digest|brief)(_(at|on|ts|time|date))?$|^next_brief_at$|^digest_time$|^report_time$/;
const ZONE_WHEN = /^(at|ts|t|time|date|day|when|since|until)$|_(at|date|ts|time)$/, CHECK_KEY = /^last_|^next_check$|checked|(_at|_ts|_time)$/;
const DATE_IN = /\d{4}-\d{2}-\d{2}/;
const REF_KEYS = new Set(["ref", "source_ref", "parent_ref"]);
const ENDED = new Set(["submitted", "done", "held", "ongoing"]);
// lists whose order is not a time order; every other list of items is put in the order of its (hashed) refs
const ORDERED = new Set(["subjects", "sessions", "agents", "courses", "lists", "connections", "monitoring", "announcements", "pings",
  "equity", "incidents", "apps", "cards", ...MAIL_LISTS]);

// the agent's own block keeps its check times, but nothing about what comes next for him (next_ping holds the time of his
// next reminder); next_check is only the countdown to the agent's next look
const AHEAD = /^(next|upcoming|due|deadline|until|slot|start|end)/;
const agentBlock = (o) => Array.isArray(o) ? o.map(agentBlock) : !isObj(o) ? o
  : Object.fromEntries(Object.entries(o).map(([k, v]) => [k, k !== "next_check" && AHEAD.test(k) ? null : agentBlock(v)]));

const isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);
const dicts = (v) => (Array.isArray(v) ? v.filter(isObj) : []);
const dayOf = (v) => (typeof v === "string" && /^\d{4}-\d{2}-\d{2}/.test(v) ? v.slice(0, 10) : "");
const stateDay = (st) => dayOf(isObj(st.day) ? st.day.date : st.day) || dayOf(st.generated_at);
const addDays = (day, n) => { const t = Date.parse(day + "T00:00:00Z"); return isNaN(t) ? "" : new Date(t + n * 864e5).toISOString().slice(0, 10); };
// memoised: the strings left readable are the same few words ("open", "P2", "gtasks") on hundreds of rows
const TIMED = new Map();
function hasTime(s) {
  let v = TIMED.get(s);
  if (v === undefined) {
    v = HAS_TIME.test(s.indexOf(LOCK) < 0 ? s : s.replace(MASKS, ""));
    if (TIMED.size > 5000) TIMED.clear();
    TIMED.set(s, v);
  }
  return v;
}
const classes = (sub) => dicts([sub.next_class]).concat(dicts(sub.later_classes)).filter((c) => c.cancelled !== true);
const some = (list, fn) => list.reduce((n, x) => n + (fn(x) ? 1 : 0), 0);

// how many there are, by whole days as of the state's own day, so a count never moves at the exact time
function timeCounts(agent, st) {
  const today = stateDay(st), week = addDays(today, 7);
  if (agent === "guardian") {
    const left = dicts(st.tasks).filter((t) => t.status !== "done"), ev = dicts(isObj(st.day) ? st.day.events : null);
    return { open: left.length, late: some(left, (t) => t.status === "overdue" && t.risk !== "stale"),
      stale: some(left, (t) => t.risk === "stale"), due_today: some(left, (t) => today && dayOf(t.due) === today),
      booked: some(left, (t) => t.slot), booked_today: some(ev, (e) => e.kind === "block"), meetings_today: some(ev, (e) => e.kind === "meeting") };
  }
  if (agent === "academic") {
    const subs = dicts(st.subjects);
    const dues = subs.flatMap((s) => dicts(s.assessments)).filter((a) => a.done !== true && !ENDED.has(a.status)).map((a) => dayOf(a.due_at || a.due));
    const cls = subs.flatMap(classes).map((c) => dayOf(c.at));
    return { overdue: some(dues, (d) => d && d < today), due_7d: some(dues, (d) => d && today <= d && d <= week),
      due_later: some(dues, (d) => d && d > week), undated: some(dues, (d) => !d),
      classes_today: some(cls, (d) => d && d === today), classes_7d: some(cls, (d) => d && today <= d && d <= week) };
  }
  if (agent === "placement") {
    const roles = dicts(st.roles).filter((r) => r.status !== "closed");
    return { open: roles.length, deadlines: some(roles, (r) => r.deadline), events: dicts(st.events).length };
  }
  const home = isObj(st.home) ? st.home : {}, tk = isObj(home.tasks) ? home.tasks : {};
  return { tasks_overdue: dicts(tk.overdue).length, tasks_today: dicts(tk.today).length, tasks_next: dicts(tk.next).length,
    academic_7d: dicts(home.academic).length, needs_you: dicts(st.needs_you).length };
}

// what a key says about its value, worked out once per name
const KEYS = new Map();
function kindOf(k) {
  let f = KEYS.get(k);
  if (f === undefined) {
    f = { keep: SYNC_KEYS.has(k), under: KEEP_UNDER.has(k), when: WHEN_KEYS.has(k) || TIME_KEY.test(k),
      length: k === "missed" || LENGTHS.test(k), flag: SCHEDULE_FLAGS.has(k), id: REF_KEYS.has(k) || k === "id" || k.endsWith("_id"),
      dated: DATE_IN.test(k) || TIMEISH.test(k), ordered: ORDERED.has(k),
      zone: MAIL_ZONE.test(k) ? "mail" : PING_ZONE.test(k) ? "ping" : OWN_ZONE.test(k) ? "own" : "",
      sent: SENT_KEY.test(k), stamp: ZONE_WHEN.test(k), check: CHECK_KEY.test(k) };
    if (KEYS.size > 5000) KEYS.clear();
    KEYS.set(k, f);
  }
  return f;
}

// top: the state's own first key; under: is a kept place above this value; deep: how many keys down
function strip(o, key, top, under, deep) {
  if (under || o === null || o === undefined || o === "") return o;   // a kept place: as it is
  if (typeof o === "object") {
    if (Array.isArray(o)) return o.map((x) => strip(x, key, top, under, deep));
    const out = {};
    let n = 0;
    for (const k of Object.keys(o)) {
      n++;
      const f = kindOf(k), first = deep ? top : k, v = o[k], kept = under || f.under;
      out[f.dated ? "k" + n : k] = !deep && k === "agent" ? agentBlock(v) : kept || v === null || v === "" ? v
        : typeof v === "object" ? k === "slot" ? null : strip(v, k, first, false, deep + 1) : leaf(v, k, f, first, deep + 1);
    }
    return out;
  }
  return leaf(o, key, kindOf(key), top, deep);
}
function leaf(o, key, f, top, deep) {
  if (f.keep) return o;
  if ((top === "day" && deep <= 2) || (key === "when" && top === "agents" && deep === 2)) return o;   // the state's own day; the agents' check times
  if (typeof o === "boolean") return f.flag ? null : o;
  if (typeof o === "number") return f.length || Math.abs(o) >= 1e9 ? null : o;
  if (typeof o !== "string") return "";
  if (f.id) return o;                                                 // the Worker hashes every ref and id after this
  if (key === "status") return o.toLowerCase() === "overdue" ? "open" : o;
  if (f.when || top === "kpis") return "";                            // a masked label goes too: its shape says "Overdue 2 d"
  if (o.charCodeAt(0) === 0x2063 && o.indexOf(END) === o.length - 1) return o;
  return hasTime(o) ? "" : o;
}

// ---- when mail arrived and when pings went out. Safe to run twice. By zone:
//   mail  (under mail, pinned, inbox, ...)          any string or number that is or holds a time goes
//   ping  (under pings, last_ping, alerts, ...)     time fields go; from a text only the words that say when it was sent
//   own   (a digest, brief or review of Equity's)   its own at / date go: a ping went out with it
//   check (Guardian's agent block and connections)  when it last looked goes
// A ping about public news has the news' own date in `at` and the sent time in `sent_at`: the news date stays.
const DAYWORD = "(?:today|tonight|yesterday|(?:mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday)?|\\d{4}-\\d{2}-\\d{2}(?:[T ][\\d:.]+(?:Z|[+-]\\d{2}:?\\d{2})?)?" +
  "|\\d{1,2}\\s+" + MON3 + "(?:\\s+\\d{4})?|" + MON3 + "\\s+\\d{1,2}(?:,?\\s+\\d{4})?)";
const CLOCKWORD = "(?:\\d{1,2}:\\d{2}(?::\\d{2})?(?:\\s?[ap]m)?(?:\\s+IST)?|\\d{1,2}\\s?[ap]m)";
const AGOWORD = "(?:(?:\\d+|an?|half\\s+an|a\\s+few)\\s*(?:secs?|seconds?|mins?|minutes?|hrs?|hours?|days?|weeks?|[smhdw])\\s+ago|just\\s+now)";
const WHENWORD = `(?:(?:at|on)\\s+)?(?:${AGOWORD}|${DAYWORD}|${CLOCKWORD})`;
const SENTWORD = "(?:\\b(?:was|were)\\s+)?\\b(?:sent|pinged|received|arrived|delivered|notified|alerted|reminded)\\b" +
  "(?:\\s+(?:you|me|them|to\\s+(?:your\\s+|my\\s+)?phone))?:?\\s+";
const AGO = new RegExp(`\\b${AGOWORD}\\b`, "i");
const SENT_WORDS = new RegExp(`${SENTWORD}(?:${WHENWORD}[\\s,]+)*(?:at\\s+)?(?:${AGOWORD}|${CLOCKWORD})\\b` +        // sent [today] at 09:14
  `|(?:(?<=^)|(?<=[·(,|])|(?<=[·(,|]\\s))${SENTWORD}${WHENWORD}(?=\\s*(?:$|[·),|.:]))` +                          // "· sent on 21 Dec"
  "|,\\s*\\d{1,2}:\\d{2}\\s*IST(?=\\))", "gi");                                                                   // "(delayed, 14:05 IST)"
const ONLY_WHEN = new RegExp(`^\\s*${WHENWORD}(?:[\\s,]+${WHENWORD})*\\s*$`, "i");
const TIME_TAIL = new RegExp(`\\s+(?:at|since|on)\\s+(?:${DAYWORD}[\\s,]+)?(?:${CLOCKWORD}|${DAYWORD})\\s*$`, "i");
const wholeMask = (s) => s.charCodeAt(0) === 0x2063 && s.indexOf(END) === s.length - 1;

// a ping's text without the words that say when it was sent; dates of the news itself stay
export function cutSent(s) {
  if (!s || wholeMask(s)) return s;
  const parts = s.replace(SENT_WORDS, "").split(" · "), kept = parts.filter((p) => !ONLY_WHEN.test(p));
  if (parts.join(" · ") === s && kept.length === parts.length) return s;
  return kept.join(" · ").replace(/\s*\(\s*\)/g, "").replace(/ {2,}/g, " ").replace(/\s*·\s*(?=·|$)/g, "").replace(/^[\s·:,|]+|[\s·:,|(]+$/g, "");
}
// a status line without the part that says when something was last read ("Signed in · read 11:08" -> "Signed in")
const timedText = (s) => hasTime(s) || AGO.test(s);
export function cutChecks(s) {
  if (!s || wholeMask(s) || !timedText(s)) return s;
  return s.split(" · ").map((p) => p.replace(TIME_TAIL, "")).filter((p) => !timedText(p)).join(" · ");
}

const MAIL_READERS = new Set(["guardian", "placement", "outlook", "mail", "email"]);   // an item with this id says when his mail was last looked at
function sentLeaf(o, key, zone) {
  if (o === null || o === undefined || typeof o === "boolean" || o === "") return o;
  const f = kindOf(key);
  if (typeof o === "number") return ((zone || f.sent || f.zone) && Math.abs(o) >= 1e9) || ((zone === "mail" || zone === "ping") && (key === "age" || f.length)) ? null : o;
  if (typeof o !== "string" || f.id) return o;
  if (f.sent || (f.zone && TIMEISH.test(o))) return "";
  if (zone === "check") return f.check ? "" : cutChecks(o);
  if (!zone || wholeMask(o)) return o;
  if (f.stamp || TIMEISH.test(o)) return "";
  return zone === "mail" ? (timedText(o) ? "" : o) : cutSent(o);
}
// The date the news came out, or "": `at` is that date only when the ping has its own `sent_at` (a cleaned copy keeps an
// empty one); a price-move ping and an older kind have only the moment they were sent.
const newsPing = (p) => (typeof p.at === "string" && typeof p.sent_at === "string" && p.sent_at !== p.at && !p.move ? p.at : "");
function sent(o, key, zone, agent) {
  if (Array.isArray(o)) {
    const rows = o.map((x) => sent(x, key, zone, agent));
    return zone === "check" ? rows.filter((x) => x !== "") : rows;
  }
  if (!o || typeof o !== "object") return sentLeaf(o, key, zone);
  if (key === "day_alerts") return {};                                    // {day: {stock: [headlines sent that day]}}
  const reader = MAIL_READERS.has(String(o.id || "")), out = {};
  let n = 0;
  for (const k of Object.keys(o)) {
    n++;
    const v = o[k], f = kindOf(k);
    const sub = !v || typeof v !== "object" ? (reader && !zone ? "check" : zone)
      : f.zone === "mail" || f.zone === "ping" ? f.zone : agent === "equity" && k === "held" ? "ping" : f.zone
      || ((agent === "guardian" || agent === "placement") && !key && (k === "agent" || k === "connections") ? "check" : zone === "own" ? "" : zone);   // only the digest's own date: its sources keep theirs
    out[(zone === "mail" || zone === "ping") && f.dated ? "k" + n : k] = agent === "equity" && k === "since" && !zone && dayOf(v) ? dayOf(v)   // a price signal's day; its ping went out within minutes
      : sent(v, k, sub, agent);
  }
  if (agent === "equity" && zone === "ping" && key === "pings" && "at" in o) { out.at = newsPing(o); out.sent_at = ""; }
  return out;
}
// A pinned mail that is in the mail list too is listed once: the page told it by the arrival time, which goes.
function pinnedOnce(pub) {
  const mail = dicts(pub.mail).map((m) => ({ ...m })), pinned = [];
  for (const p of dicts(pub.pinned)) {
    const twin = p.received ? mail.find((m) => m.received === p.received) : null;
    if (twin) twin.pinned = true; else pinned.push(p);
  }
  return { ...pub, mail, pinned };
}
export function hideSentTimes(agent, pub) {
  if (!isObj(pub)) return pub;
  const out = sent(agent === "guardian" && Array.isArray(pub.mail) && Array.isArray(pub.pinned) ? pinnedOnce(pub) : pub, "", "", agent);
  if (agent === "guardian") {
    for (const k of ["generated_at", "published_at"]) if (k in out) out[k] = "";
    if (isObj(out.day) && "now" in out.day) out.day.now = "";
  } else if (agent === "orchestrator") {
    for (const e of dicts(isObj(out.home) ? out.home.equity : null)) if ("ts" in e) e.ts = "";       // a price-move ping's sent time, a headline's or a price's: never said which
    for (const i of dicts(isObj(out.health) ? out.health.incidents : null)) if ("since" in i) i.since = "";   // his alert went out then
  }
  return out;
}

const EMPTY = { guardian: ["next_notification", "activity"], placement: ["activity", "decode_queue"], orchestrator: [],
  academic: ["today", "tomorrow", "radar", "due_next", "upcoming", "activity", "mail_changes"] };
const MARKET = new Set(["equity", "counter"]);
const empty = (o, keys) => { for (const k of keys) if (Object.hasOwn(o, k)) o[k] = Array.isArray(o[k]) ? [] : isObj(o[k]) && (k === "radar" || k === "tomorrow") ? {} : null; };

// What a visitor's copy of one stock may hold (22 Dec 2026): a masked block, a chip or a signal turned by his own target told
// visitors which stocks he owns, so nothing that rests on his holding, his thesis or his taps is there at all. Deny by
// default. Twins: STOCK_PUBLIC and hide_holdings in redact.py; only the headlines that quote his own figures need the PC.
export const STOCK_PUBLIC = ["symbol", "yahoo", "name", "sector", "currency", "ref", "last", "last_date", "chg_pct", "chg_7d_pct", "chg_1m_pct", "now",
  "range52", "history", "history_1m", "news", "research_read", "pending", "card"];
const HIS_WORDS = /\b(?:thesis|theses)\b/i;
const noThesis = (v) => (typeof v !== "string" || !HIS_WORDS.test(v) ? v
  : v.replace(/\bchanges the thesis\b/gi, "big news").split(/(?<=[.!?])\s+/).filter((x) => !HIS_WORDS.test(x)).join(" "));
const newsRows = (rows) => rows.map((n) => { if (!isObj(n)) return n; const { thesis_break: _t, ...o } = n;
  for (const k of ["title", "why", "summary", "headline"]) if (k in o) o[k] = noThesis(o[k]); return o; });
function publicStock(s) {
  if (!isObj(s)) return s;
  const o = Object.fromEntries(Object.entries(s).filter(([k]) => STOCK_PUBLIC.includes(k)));
  if ("card" in o) {                                      // the word of the facts alone, never the one his own reasons turned
    const c = isObj(o.card) ? o.card : {}, k = isObj(c.case) && c.case.signal ? c.case : null;
    o.card = k ? { signal: k.signal, meaning: k.why || "", if_out: k.if_out || "", if_own: k.if_own || "", what: c.what || "", case: k } : null;
  }
  if (Array.isArray(o.news)) o.news = newsRows(o.news);
  if (isObj(o.now) && Array.isArray(o.now.highlights)) o.now = { ...o.now, highlights: o.now.highlights.map(noThesis).filter(Boolean) };
  return o;
}
export function hideHoldings(pub) {
  if (!isObj(pub)) return pub;
  const { held: _h, added: _a, ...out } = pub;            // what he snoozed, added or changed
  if (Array.isArray(out.pings)) out.pings = newsRows(out.pings);
  if (!isObj(out.markets)) return out;
  const markets = {};
  for (const k in out.markets) {
    const m = isObj(out.markets[k]) ? { ...out.markets[k] } : out.markets[k];
    if (isObj(m) && Array.isArray(m.stocks)) m.stocks = m.stocks.map(publicStock);
    if (isObj(m) && isObj(m.brief)) { const { reviews: _r, ...b } = m.brief; m.brief = b; }     // the reviews he asked for
    markets[k] = m;
  }
  return { ...out, markets };
}

// -> the agent's visitors' copy without any time of his schedule, plus `how_many` and `times_hidden`, in no order of time.
// view: the last step (refs and ids hashed). fromPublisher: the copy came from redact.py; one it has already cleaned
// (`times_hidden`) is not walked a second time, which keeps a read as cheap as before.
export function hideTimes(agent, raw, view, fromPublisher = false) {
  const given = hideSentTimes(agent, agent === "equity" ? hideHoldings(raw) : raw);
  if (!TIMED_AGENTS.has(agent) || !isObj(given) || (fromPublisher && given.times_hidden === true && isObj(given.how_many))) {
    // a copy a running publisher cleaned with older rules: its small agent block is always cleaned here again
    return view(TIMED_AGENTS.has(agent) && isObj(given) && "agent" in given ? { ...given, agent: agentBlock(given.agent) } : given);
  }
  const { how_many: _n, times_hidden: _hidden, ...pub } = given;
  const counts = timeCounts(agent, given), today = stateDay(given);
  // items whose place in a list is itself a date ("Today", "Up next", "due in 7 days") go; only their number stays
  empty(pub, EMPTY[agent]);
  if (agent === "guardian") {
    if (isObj(pub.day)) pub.day = { ...pub.day, events: [] };
  } else if (agent === "academic") {
    if ("subjects" in pub) pub.subjects = dicts(pub.subjects).map((s) => ({ ...s,
      classes_ahead: some(classes(s), (c) => dayOf(c.at) && dayOf(c.at) >= today),
      ...("next_class" in s && { next_class: null }), ...("later_classes" in s && { later_classes: [] }) }));
    // priority P1 and the draft's stage follow the due time
    if ("assignments" in pub) pub.assignments = dicts(pub.assignments).map((a) => ({ ...a, priority: "", draft_state: "", blocks: [], draft: null }));
  } else if (agent === "orchestrator") {
    if ("needs_you" in pub) pub.needs_you = dicts(pub.needs_you).filter((n) => MARKET.has(n.agent));
    if ("agents" in pub) pub.agents = dicts(pub.agents).map((a) => ("needs_you" in a && !MARKET.has(a.id) ? { ...a, needs_you: [] } : a));
    if (isObj(pub.home)) {
      pub.home = { ...pub.home };
      if (isObj(pub.home.tasks)) pub.home.tasks = { ...pub.home.tasks, overdue: [], today: [], next: [] };
      empty(pub.home, ["academic"]);
    }
  }
  const out = strip(pub, "", "", false, 0);
  out.how_many = counts;
  out.times_hidden = true;
  return shuffleLists(view(out));
}

// After the refs and ids are hashed: every list of items in the order of those hashes, so its order says nothing about time.
const sortKey = (x) => String(x.ref || x.id || "");
const later = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
function shuffleLists(o, key = "") {
  if (Array.isArray(o)) {
    for (const x of o) if (x && typeof x === "object") shuffleLists(x, key);
    if (o.length > 1 && !kindOf(key).ordered && o.every(isObj)) {
      const keyed = o.map((x) => [sortKey(x), x]).sort((a, b) => later(a[0], b[0]) || later(JSON.stringify(a[1]), JSON.stringify(b[1])));
      for (let i = 0; i < o.length; i++) o[i] = keyed[i][1];
    }
  } else if (o && typeof o === "object") {
    for (const k in o) if (o[k] && typeof o[k] === "object" && !(kindOf(k).under)) shuffleLists(o[k], k);
  }
  return o;
}

// One ledger event: no booked slot, no moment and no day, whichever agent (`untimed`); a headline keeps the dates of the
// news itself.
export function hideEventTimes(e) {
  if (!isObj(e)) return e;
  const out = { ...e }, his = EVENT_AGENTS.has(e.agent);
  if (out.span) out.span = null;
  for (const k in out) {
    const v = out[k], f = kindOf(k);
    if (typeof v !== "string" || f.id) continue;
    if (f.when || f.sent || TIMEISH.test(v)) out[k] = "";
    else if (k === "outcome") out[k] = timedText(v) ? "handled" : v;
    else if (!wholeMask(v)) out[k] = his && timedText(v) ? "" : cutSent(v);
  }
  if (e.agent === "equity") {
    if (e.kind === "ack" || e.kind === "note") { if (out.outcome) out.outcome = "handled"; out.detail = ""; }   // "bought", "sold": his taps
    for (const k of ["title", "detail"]) if (typeof out[k] === "string") out[k] = noThesis(out[k]);
  }
  out.ts = "";
  out.untimed = true;
  return out;
}
// The visitors' list, from events still in the order they happened: finished items last, in the order of their hashed ids,
// so their place says nothing; a ping he dealt with later says so (`handled`), since the page read that off the times.
const finished = (e) => ["done", "ack", "replan"].includes(e.kind) && !(e.channels && e.channels.length);
const closes = (e) => e.kind === "ack" || e.kind === "done" || (e.kind === "replan" && /snoozed|by you/i.test(e.detail || ""));
export function untimedLast(events) {
  const closed = new Set(), out = [];
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    out.push(e.ref && closed.has(e.ref) ? { ...e, handled: true } : e);
    if (e.ref && closes(e)) closed.add(e.ref);
  }
  out.reverse();
  return out.filter((e) => !finished(e)).concat(out.filter(finished).map(({ handled: _h, ...e }) => e).sort((a, b) => (String(a.id) < String(b.id) ? -1 : 1)));
}
