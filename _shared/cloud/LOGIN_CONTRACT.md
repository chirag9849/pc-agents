# Site login contract (a design rule, design note)

Owner: the public site https://your-site.example shows visitors only the outline (agents, how many pings,
what type, statuses, stock tickers). Details are visible only after he signs in with his password. Hidden
texts are not removed: they show as blurred text, so a visitor sees that something is there.

"Hide the times": of his meetings, tasks, interviews, assignments and deadlines a visitor learns
only HOW MANY there are. Their times and dates are removed from the data, not blurred (see "Times" below).

## What visitors may see (public)
- Agent names, ping/event counts, kinds/types, when an agent last synced (not Guardian), channels, outcomes (handled/open), statuses, health.
- Equity: the stock tickers / company names he follows (never which ones he owns) and market news headlines.
- Everything else that is text about him is masked: task titles, mail, placement jobs (company, role, CTC,
  deadlines text), assignments and courses, equity prices (buy price, avg cost, quantity, P&L, values,
  weights), thesis, notes, reasons/"why", digests, ping titles and details of non-equity agents.

## Times (2026-12-22)
- Agents guardian, academic, placement, orchestrator. Gone from every signed-out answer and the live socket: start, end,
  due, finished, booked and next-reminder times, their labels ("Today 19:15"), durations, "Overdue" on a single item, and
  the order of lists (sorted by the hashed ref instead). Lists that are themselves a date ("Today", "Up next", due in 7
  days, the day's timeline) are empty.
- In their place: `"times_hidden": true` and `"how_many": {...}`: guardian open, late, stale, due_today, booked, booked_today,
  meetings_today; academic overdue, due_7d, due_later, undated, classes_today, classes_7d (and `classes_ahead` per
  course); placement open, deadlines, events; orchestrator tasks_overdue, tasks_today, tasks_next, academic_7d, needs_you.
- Mail and pings (owner, later on 2026-12-22: "visitors should stop seeing when emails arrived and when past reminders were
  sent"): no date, day, clock time or "2 h ago" of either, in any key, id, text or answer; nor when Guardian last checked.
  Dates of public news, research and prices stay.
- Ledger: every event has `"ts": ""` and `"untimed": true`, no `span`; `"handled": true` when he dealt with it. The answer
  says `"times_hidden": true`, `"day": ""`, `"days": []`, and `?day=` does nothing: a visitor gets the current list only.
- Pages show the counts only when `times_hidden` / `untimed` is there. The owner's answers and the PC's own pages never have them.
- Two twins, changed together: `redact.py` (hide_sent_times, hide_times, hide_event_times) and `src/times.js`, which also cleans rows already
  stored and an older publisher's copy when they are read. Tests: `tests/test_hide_times.py`, and `tests/test_hide_times_pages.py` in a browser.

## Masked value format (the only thing the two sides share)
- A masked value is a STRING that starts with U+2063 (INVISIBLE SEPARATOR) followed by filler letters
  with the same word-length shape as the original (e.g. "Northbridge Bank" -> "⁣Lorem ipsumdolor"),
  capped at 120 chars. Numbers (prices, quantities) become masks too ("⁣" + digit-shaped filler like
  "0000.00"). Booleans, nulls, ids, kinds, statuses and the times listed above as visible stay as they are.
  Refs stay when their kind is an opaque id (task, mail, role, role-deadline, stock, stock-news, system, agent);
  any other kind keeps only "<kind>:" plus a keyed hash (assess:..., course:... carry course codes and titles).
  Data used as a key name (a portal host name) is replaced. An agent with no rules is denied by default:
  every number and text masked, its own field names replaced, all its refs hashed.
- Python: `_shared/cloud/redact.py` -> `mask(value)`, `public_state(agent, state)`, `public_event(e)`.
- JS: `SUI.locked(v)` is true for such strings; the UI renders them as `<span class="sui-locked">filler</span>`
  (CSS blur, not selectable, a lock tooltip "Sign in to see"). Number formatting must check `SUI.locked` first.
- Public JSON carries `"redacted": true` at the top of /api/state and /api/ledger responses.

## API (Worker)
- `POST /api/login` {password} -> 200 + Set-Cookie `sui_owner=<signed>`; HttpOnly; Secure; SameSite=Strict;
  Path=/; Max-Age=2592000 (30 days). 401 on a wrong password, 429 after 8 tries per IP per hour,
  503 {"error":"login not set up"} when the SITE_PASSWORD secret is missing.
- `POST /api/logout` -> clears the cookie. `GET /api/session` -> {"owner": true|false}.
- Cookie value = b64url(JSON {exp, v}) + "." + b64url(HMAC-SHA256(PUSH_TOKEN, first part)); v = kv
  "session_version" (bumping it signs everyone out).
- `/api/state`, `/api/ledger`: full data with a valid cookie, the public version otherwise.
- `/api/live` WebSocket: owner sockets (valid cookie on upgrade) get full event broadcasts, viewers get public ones.
- Publisher pushes `{agent, state, public}` and events with a `pub` copy (public version), so redaction rules
  live in one Python file. The Worker stores both and serves by cookie.
- The password is the Worker secret SITE_PASSWORD, set by the owner himself:
  `npx.cmd wrangler secret put SITE_PASSWORD` in `_shared/cloud`. Nothing on the PC stores it.

## Backend refinements (2026-11-21, backend build)
- A mask ends with U+2064 (INVISIBLE PLUS) after the filler; numbers mask to a fixed `"\u20630000\u2064"` /
  `"\u20630000.00\u2064"` (no sign, no length: magnitude and gain/loss are private too). Empty strings stay "".
  Links to private pages (`url`, `link`, `jd_url`, `portal`...) are blanked to "" in the public copy, not masked;
  equity news / research links stay.
- Equity market prices (last, now.price, history closes, 52-week range, index levels, % moves) stay visible; his
  position (cost, target, return, notes, buy date), the view on it, the whole thesis, digests, reviews, mutes and broker
  actions are left out of the public copy, not masked (since 22 Dec 2026: a blurred block on one stock said that he owns
  it). `STOCK_PUBLIC` in redact.py and src/times.js lists what stays; a stock he owns must look like one he does not.
  Market headlines (news titles, highlights, briefs, ping titles, equity ledger lines) stay; one that mentions his
  own position or quotes his cost/target figures is left out (a ledger line is masked). His taps on a stock say "handled". Equity events with `needs_decision` are masked.
- Every public event carries `group` (Urgent, Deadlines, Reminders, ...), computed from the full title on the PC
  (`redact.group_of`, twin of `groupOf()` in `_shared/sui/agentpage.js`); the Worker does the same for old rows.
- Cookie payload is `{typ: "owner", exp, v}`: `typ` stops a phone-button token (same HMAC key) passing as a session.
  `Secure` is set when the request is https (left off only on plain-http `wrangler dev`).
- Rate limit counts FAILED sign-ins: 8 per IP per hour; then 429 for an hour (even with the right password from
  that IP). Each try is counted before the password is read, so parallel requests cannot pass the limit. Past 60
  failures an hour from everyone together, an address that has failed this hour waits, and a clean address still
  gets one try (strangers cannot lock the owner out).
- `POST /api/logout?all=1` with a valid cookie bumps `session_version` (signs out every browser, closes owner sockets).
- `/api/state` and `/api/ledger` answer `"redacted": true` (public) or `false` (owner), so a page can tell it is
  signed in without an extra `/api/session` request. `/api/health` adds `owners` and `login_set`.
- Login accepts JSON `{password}` or a form post. All `/api/*` JSON answers are `Cache-Control: no-store, private`,
  `Vary: Cookie`.
- Rows pushed before this (no public copy) are masked by the Worker with the same format (stricter: all text).
- The publisher pushes full copies only to a Worker that has the login (`login_set` in `/api/health`, checked at
  start and hourly); against an older Worker it pushes the public copies only, so nothing private leaks if the
  publisher restarts before the deploy.
