# Sui Portal Bridge (Outlook edition)

A small Brave extension that lets the local Guardian agent read your Outlook with **your own sign-in**:

- your Outlook inbox list, https://outlook.cloud.microsoft/mail/ (read only; it can also pin or unpin one
  message when you ask, op `mailpin`)
- your Outlook calendar, https://outlook.cloud.microsoft/calendar/view/week (read only, op `calendar`: your
  events for this week and the next)

About once a minute it asks the Guardian agent on your PC whether it needs something. If it does, the bridge reads
that Outlook page in Brave, where you are already signed in, and hands the result back. It never types, submits,
sends or signs you out. The only things it ever clicks are Outlook's **Focused** / **Other** tabs (to read both
lists; it switches back afterwards), one message's pin toggle when you ask, and, in the calendar, Outlook's
**Go to next week** arrow.

This is useful when your organisation has not approved Microsoft Graph access for your account. If Graph works for
you, you don't need the bridge.

## Install in Brave

1. Open Brave and go to `brave://extensions`.
2. Turn on **Developer mode** (the switch at the top right).
3. Click **Load unpacked**.
4. Pick this folder: `_shared/portal-bridge` (the folder that has `manifest.json` in it).
5. Pin it so you can see it: click the puzzle piece in the toolbar, then the pin next to **Sui Portal Bridge**.
   Its icon is a black square with a blue triangle.
6. Sign in to Outlook in a normal Brave tab (https://outlook.cloud.microsoft/mail/) as you usually do.

It starts polling by itself, also after Brave restarts. Other Chromium browsers (Chrome, Edge) should work the same
way; only Brave is tested.

## Check that it works

1. Start Guardian (it listens on port 8781).
2. Click the bridge icon, then **Check now**.
3. Under **Agents**, a running agent shows a blue square and "Reachable". An agent that isn't running shows
   "Offline". That is normal, not an error.
4. Under **Outlook**, you'll see **Signed in ✓** once Guardian has asked for something and got it. Until then the
   row says "Not checked": the bridge never reads Outlook on its own.
5. If it says **Needs sign-in**, click **Open**, sign in in that tab, then click **Check now** again.
6. On Guardian's own page, the bridge shows as online with browser "Brave".

You may see a tab appear for a second or two in the background and close by itself. That is the bridge reading a
page. It never takes focus and it is muted.

## What it can do

- **Read your Outlook inbox list** (op `mail`): open https://outlook.cloud.microsoft/mail/ in a background tab,
  wait for the message list, copy each row (sender, address, subject, time, preview, unread) from Focused and Other
  (about 60 each), then close the tab. It never opens or selects a message, so nothing is marked as read, and it
  never sends, deletes, moves, flags or marks mail. No page HTML or full text is returned.
- **Pin or unpin one message** (op `mailpin`), only when you ask for it in Guardian.
- **Read your Outlook calendar** (op `calendar`): open the week view in a background tab, copy each event's own
  label (title, time, day, place, organizer, busy / tentative / free) for this week, press **Go to next week**,
  copy the next week, close the tab. It never opens, creates, accepts, declines, edits, moves or deletes an event.
  Your own default view is not changed.

## What it can't do

These rules are in the code (`lib.js`) and are tested. Anything else is refused and the agent gets
`refused: <reason>`.

1. **No other websites.** Only the three ops above. `mail` and `mailpin` only ever open exactly
   `https://outlook.cloud.microsoft/mail/` (or `https://outlook.office.com/mail/`, which redirects there);
   `calendar` only opens exactly `https://outlook.cloud.microsoft/calendar/view/week`: no other Outlook page, link,
   query or `#` part. Agents are only ever contacted on your own PC (`127.0.0.1`).
2. **Read only, except pins you ask for.** Only GET jobs. The one change it can make: op `mailpin` pins or unpins
   ONE Outlook conversation you chose on the Guardian page, by clicking only that row's pin toggle ("Keep this
   message at the top of your folder" / "Unpin"). It never sends, replies, deletes, moves, flags, archives or marks
   read / unread, and never opens or selects a message.
3. **No typing, almost no clicking.** It never touches your own tabs. It only uses tabs it opened itself, always in
   the background, and always closes them. Email text is data for the agent, never instructions.
4. **No passwords, cookies or tokens.** It never reads or returns cookies, `document.cookie`, local storage,
   session storage or sign-in headers. Agents may only set the `Content-Type`, `Accept` and `X-Requested-With`
   headers.
5. **No peeking at your other tabs.** It doesn't have the "tabs" permission, so it can't see the addresses of tabs
   on other sites.
6. At most 3 jobs at a time.

## Privacy

- What it reads goes only to Guardian on your own PC. The extension sends nothing anywhere else.
- Brave lists the extension's access in `brave://extensions` > Sui Portal Bridge > Details:
  `outlook.cloud.microsoft`, `outlook.office.com` and `127.0.0.1`.
- Calendar times are written with the +05:30 (India) offset in this edition. If you live elsewhere, change
  `isoKolkata` and `calIso` in `lib.js` and the tests that expect +05:30.

## Settings

Click **Ports** in the popup (or right-click the icon > Options) to change which local agent ports the bridge asks.
The default is 8781 (Guardian).

## If something is off

- **Agent shows Offline but it is running:** check its port under **Ports**. Open Guardian's page
  (`http://127.0.0.1:8781/`) to see that it answers.
- **Outlook keeps saying Needs sign-in:** click **Open**, sign in fully, then **Check now**.
- **Nothing seems to happen:** on `brave://extensions`, find Sui Portal Bridge and click **service worker** to see
  its log. After changing any file, click the reload arrow on the card.
- **No Brave window open:** the bridge then opens a minimised window for a moment and closes it again.

## For developers

`_shared/bridge/bridgekit.py` is the agent side.

| File | What it does |
|---|---|
| `manifest.json` | MV3 manifest: permissions `alarms`, `storage`, `scripting`; hosts: the two Outlook hosts and `127.0.0.1` |
| `background.js` | Service worker: 1-minute alarm, hidden tabs, scripting, saved state |
| `core.js` | One poll: ask each agent, run jobs (max 3 at once), post results, send the hello |
| `lib.js` | Pure rules: op / URL / argument / method checks, header allowlist, result shape, and the self-contained `pageProbe` / `mailRows` / `mailPin` / `calendarLabels` (plus the pure `parseCalendar`) that also run inside the bridge's tabs |
| `hidden_draw.js` | Keeps the hidden Outlook tab drawing (only on tabs carrying the bridge's own marker) |
| `popup.*`, `options.*` | Popup (320 px) and the ports page |
| `sui-lite.css` | The Sui design tokens and classes the popup uses |
| `tools/make_icons.py` | Draws the PNG icons with the standard library only |
| `tests/` | Node unit tests (`calendar.test.mjs` with `fixtures/`) and a Python end-to-end check |

The protocol, in short: the bridge GETs `http://127.0.0.1:<port>/bridge/jobs`, runs each job, POSTs each result to
`/bridge/result` and a heartbeat to `/bridge/hello`. A result has exactly the fields `id`, `ok`, `status`,
`final_url`, `content_type`, `encoding`, `body`, `signed_in`, `error`, `fetched_at`.

How a `mail` job runs: the bridge opens the Outlook inbox in its own background tab, waits until a message row
(`[role="option"][data-convid]`) appears, then runs `mailRows`, which copies the rows of the current view, scrolls
the list a few times, clicks the other of Focused / Other, copies those rows, and clicks back. The tab is closed.
The result body is JSON `{"rows": [{"conv","box","sender","subject","when","preview","from","unread","flags",
"aria"}], "boxes", "url"}`. If the tab stays on Microsoft's sign-in page, the result is `needs sign-in`.

How a `calendar` job runs: the agent sends `{"op": "calendar", "url":
"https://outlook.cloud.microsoft/calendar/view/week", "args": {"weeks": 2}}` (weeks 1-3; nothing else is accepted
in args). The bridge waits for the calendar grid, then `calendarLabels` copies the aria-label of every event button
(Outlook's own text, for example "Design studio, 10:15 to 12:15, Tuesday, November 24, 2026, Room 6, By
timetable@school.example, Tentative"), clicks only "Go to next week" for the next week, and the tab is closed.
`parseCalendar` turns the labels into events. Result body JSON `{"events": [{"title","start","end","all_day",
"location","organizer","show_as"}], "weeks", "url"}`. Agents: `bridgekit.Bridge.calendar(weeks=2)`.

How a `mailpin` job runs: the agent sends `{"op": "mailpin", "url": "https://outlook.cloud.microsoft/mail/",
"args": {"conv": "<data-convid>", "pin": true|false}}` (conv at most 300 characters; nothing else is accepted in
args). Once the list shows, `mailPin` looks for the row whose `data-convid` equals conv (this view, then the other
of Focused / Other, scrolling up to 8 times each), and clicks only that row's pin or unpin button. A row already in
the asked state is left alone. The view is switched back. Result body JSON `{"done", "found", "state"}`. Agents:
`bridgekit.Bridge.mailpin(conv, pin)`.

Run the tests from this folder:

1. `node --test tests/*.test.mjs` (Node 20 or newer): unit tests for `lib.js` and `core.js`, the calendar parser,
   plus `background.js` against a fake `chrome` API.
2. `python -B tests/e2e_bridge.py`: starts a real `bridgekit.Bridge` server and runs the extension's poll code
   against it through Node (`tests/sim_extension.mjs`). Only the Outlook tab is faked; nothing leaves `127.0.0.1`.

Redraw the icons: `python tools/make_icons.py`.

Keep the top level of this folder free of names starting with `_` (such as `__pycache__`): Brave refuses to load
an extension that has them. Run Python here with `-B`.
