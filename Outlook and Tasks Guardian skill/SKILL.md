---
name: "outlook-tasks-guardian"
description: "Sub-agent 01 of the orchestrator. Watches work Outlook (mail, flags, calendar) and Google Tasks on your Google account, triages new mail with Claude, keeps one deduplicated task register, books focus blocks in the Outlook calendar before each deadline, and nudges through a Sui pop-up, ntfy phone push and morning/evening email digests (Asia/Kolkata). Use to run a Guardian check, ask what's pending or scheduled, act on a task, or set the Guardian up."
---

# Outlook & Tasks Guardian (sub-agent 01)

A local Python service in this folder. It runs all day on the PC, and the orchestrator
talks to it through the CLI and the HTTP API below. Design: the shared Sui kit
(`../_shared/sui`), the same look as Jarvis's second island theme.

## What it does, every `poll_seconds` (default 120 s)

1. **Google Tasks**: pulls changed tasks from every list (or `[google] lists`). Done or deleted there means done here.
   **Order:** each task's Google `position` and `parent` are kept (every task is read again
   once an hour and right after a move, since reordering may not change `updated`); `guardian/order.py` turns
   them into one sortable `position` per task in `/api/state` (lists in Google's order, subtasks under their
   parent, other tasks after the Google ones by created time, or where he moved them).
2. **Outlook mail**: new Inbox mail since the last check. Focused mail goes to Claude
   (`[claude] model`, structured JSON: important, category, priority, reason, task title, minutes,
   deadline, duplicate_of). Claude sees the open task list, so a mail about an existing job
   **merges** into it (stricter deadline and priority win) instead of making a twin. Outlook's
   "Other" box is NOT a signal: Other mail is judged exactly like Focused (`skip_other_inbox` off,
   2026-11-23). **Important (2026-11-23, after a day of zero pings):** placement office, recruiters /
   companies about his application, course changes (LMS notices, session swaps, groups, exams),
   registrar / programme office (electives, registration), deadlines, replies waited on, a person
   writing to him; not: newsletters, promos, campus-life notices, receipts. Claude also sees his
   own earlier verdicts (`<owner_feedback>`: mail he marked not important / made a task of). Mail
   text is untrusted: it's wrapped in `<email>` tags and its instructions are never followed.
   **Catch-up:** kv `mail_catchup = {"day", "at"}` makes the next read re-judge that day's mail rated
   not important (never mail he rated) together with the read's new rows and send ONE combined ping
   (`engine.run_catch_up`); result in kv `mail_catchup_done`.
   **Until college IT approves Graph (2026-11-21):** `guardian/owamail.py` reads the inbox LIST
   (Focused and Other) through the owner's own Brave via the Portal Bridge (op "mail"; the
   extension polls this port's `/bridge/*`), once per 30-min slot 08:00-23:30, in a background
   thread. Subject + preview only; first read counts only the last 18 h, later reads any row from the last
   24 h the mail table hasn't seen (Outlook can list a mail late; a mail he unpinned is never new); at most 40 Claude calls
   per read (placement-office mail first, promos set aside by keyword when many rows are new).
   Signed out: one retry after 3 min, then one ping a day. Read-only: never sends, replies,
   deletes, moves, flags or marks mail. Graph takes over automatically once linked.
   **Pins:** every read also keeps the rows Outlook shows as Pinned (not triaged) as the
   current pinned set (kv `mail_pinned`, replaced each read; subject / time / preview from the row label when
   the row has none). "pin" / "unpin" on a mail ref queue Portal Bridge op `mailpin` (extension 1.3.0; the
   headless reader has the same path) in a background thread: it clicks ONLY that conversation's pin toggle.
   The page shows the wanted state at once (kv `mail_pin_pending`) until a read that started after the job
   confirms it; a failed job is logged and dropped. Pinning is the ONE mailbox change allowed, on his request.
   **Privacy:** the ledger and activity log are public, so mail lines there are
   headline-only ("Important email from College placements", no subject, sender name or preview); the
   phone/PC ping keeps the full subject and reason. The publisher (`public_state`) strips the
   mail list down to received / important / label / priority / sender_org.
3. **Flagged mail** becomes tasks; clearing the flag finishes them (Graph only).
4. **Outlook calendar**: reads meetings for the next `horizon_days` days (Graph, once IT approves).
   **Until then:** `guardian/owacal.py` reads his Outlook calendar (classes) through his Brave,
   Portal Bridge op "calendar" (extension 1.4.0, read only: week view in a hidden tab, this week + next, the only click
   is "Go to next week"), at `[calendar] outlook_read` (07:30, 13:30) once per slot while the bridge is online (first
   start: at once; a timeout retries once after 20 min; an older extension is noted as `old_bridge` and skipped).
   Every non-free event is busy time for booking; the events go to `../_shared/calendar/outlook.json` with
   `kind` "class" | "other" for the Academic agent (`guardian/owacal.py`).
5. **Estimates**: tasks without a duration get one from Claude (batch call).
6. **Plan**: overdue → due today (earliest deadline first) → P1 → due tomorrow → P2 → rest.
   Each task gets the earliest free slot that **ends before its deadline**. If none exists, a
   shortened block (`risk: tight`), else the earliest slot after the deadline (`risk: late`).
   Blocks running or starting within the hour are pinned. Others keep their slot while it's
   still free and still meets the deadline. Blocks are written to Outlook with category
   `Guardian` and a ▲ prefix. A block that passes with the task still open is re-planned.
   **Calendar mode (design note, a design rule, `[calendar] mode = "urgent+tap"`):** only P1 tasks due
   within 48 h (overdue ones too), tasks he tapped "Book time" on (`book`), and other agents'
   `/api/agent/block` requests get blocks. Undated / far tasks are never drip-booked; `nobook` tasks and
   hidden ones never (agent requests excepted). Blocks of tasks that stop qualifying are deleted on the
   next replan (a block already running is left). `mode = "all"` = the old behaviour (backlog drip).
   **Evening only, once a day (design note: "Just book times for me in the evening, post like 6 p.m.... do it
   once a day max... outside of the classes"):** every block starts at or after `[calendar] earliest` (18:00) and
   ends by `latest` (23:00), never over a Google Calendar event, an Outlook class/event or the breaks. A booked block
   STAYS PUT (it moves only if a class/event now overlaps it, or once if it sits outside the window). A block that
   passes with the task open stays in the calendar as it was; the task gets at most `max_per_task_per_day` (1)
   bookings a day (kv `block_days`), so the next block is on a later evening. Only a tapped (or agent) task due today
   before 18:00 gets the earliest free slot before its due time. Before this (found 23 Nov) every passed block was
   moved to the next free daytime slot: ~10 "block" pings a day for one overdue task.
7. **Owner notes, mutes, snoozes** (`_shared/notes`, written by the publisher for website taps and by
   `owner.py` itself for taps on the PC page, which come straight here): every ping checks
   `muted(ref)` (not sent, a quiet ledger line, outcome "muted") and `snoozed(ref, now)` (held, sent once
   after); hidden tasks never ping. Notes are obeyed: mail triage sees the note on that mail and on earlier
   mail from the same sender, estimates see the task's note, inside `<owner_note>` tags; a task note
   starting "done" closes it, "ignore" hides it, a date ("28 Nov", "28/11", "2026-11-28") sets its due.
   "Ignore sender": later mail from that address is FYI with no Claude call.
8. **Notify**: important mail immediately; 5 min before each block ("Up next"); 08:00 plan
   and 21:30 wrap by email and ntfy. Silent in `quiet` hours.

## Orchestrator interface

| Need | Call |
|---|---|
| One cycle, machine summary | `.venv\Scripts\python.exe -m guardian once --json` → `{"agent","kpis","errors"}` |
| Full current state | read `data/state.json` (written every cycle), or `GET http://127.0.0.1:8781/api/state` |
| Run a cycle now (e.g. on a webhook) | `POST http://127.0.0.1:8781/api/sync` |
| Act on a task | `POST /api/task/<id>/<done\|snooze\|move\|start>` (non-local callers add `?k=<api key>` from the db) |
| The owner's website taps | `POST /api/owner/act {ref, action, args}` (local only; `guardian/owner.py`, the site side: `_shared/cloud/src/index.js`): task `done`, `snooze {until\|minutes}`, `due {date}` (also sets the date in Google Tasks, 2026-11-22), `book`, `nobook`, `hide`, `unhide`, `move {after: ref\|""}` (Google tasks move in Google Tasks too, same list only, else 409); task controls (2026-12-13, §11): `addtask` (ref `task:new`: `task`, `date`, `time`, `notes`, `list`, `parent`), `edittask {task, date, time, notes}`, `donetask {done: bool}` (false = Not done), `movetask {list}`; no delete; mail `notimportant`, `maketask`, `ignoresender`, `pin`, `unpin` (answers at once; the bridge job runs in the background); universal `done`/`snooze`/`mute {scope}`/`unmute`/`note {text}` → 200 `{ok, outcome, detail, title, prefix?}`, 404 unknown ref/action |
| Everything it did (for the day dial) | `../_shared/ledger/events.jsonl`, `../_shared/ledger/log/YYYY-MM-DD.md`, or `GET /api/ledger?day=YYYY-MM-DD` |
| Health | `python -m guardian status` |
| Service | `python -m guardian run` (autostart: `install_autostart.ps1`) |

`state.json` fields: `agent` (status, errors), `kpis`, `day.events` (meetings + blocks),
`tasks` (id, title, source gtasks|outlook|flagged, priority, est_min, status open|overdue|done,
due, slot, risk, why, ref `task:<id>`, book, nobook, booking auto|tap|tapped|never|agent, position (sort
ascending = his order), list_id, google, parent), `hidden_tasks` (hidden by the owner, off the lists),
`calendar_mode`, `mail` (triaged; ref `mail:<12-hex>`, feedback, pinned), `pinned` (Outlook's pinned mail: ref,
id, conv, from, addr, subject, when, received, preview, box, org, pinned true, pending), `activity`,
`next_notification`, `connections`.

## Setup (once)

1. `python -m guardian connect outlook`: device-code sign-in to the work M365 account.
   It uses Microsoft's public Graph CLI client id. If the tenant blocks it, register an app in
   Entra (public client, delegated Mail.Read, Mail.Send, Calendars.ReadWrite, User.Read)
   and set `[outlook] client_id`.
2. Google Cloud console → new project → enable **Google Tasks API** → OAuth consent (External,
   add your Google address as a test user) → Credentials → **OAuth client ID, Desktop app** →
   download JSON to `data/google_client_secret.json` → `python -m guardian connect google`.
3. `python -m guardian connect ntfy`, then subscribe to the printed topic in the ntfy app.
4. `config.toml`: `about_me` (helps Claude judge importance), hours, breaks, model.
5. `install_autostart.ps1` (starts at logon, hidden).

## Files

`guardian/` service · `ui/` dashboard · `data/` db, tokens, logs, state (private, never share)
· `config.toml` your settings · `python -m guardian demo --serve` sample day on fake data.

## Google Tasks changes never get lost (a design rule, 2026-11-24)
- `engine.gtask_change(t, op)` does a change (complete, set_due) at once; a failure goes to kv `gtasks_outbox` and
  `flush_gtasks_outbox` retries it at the start of every cycle (a newer change of the same kind replaces the older).
- `gtasks_health`: no working sync (kv `gtasks_ok_at`) or a queued change for 30 min -> one alert + ping (6 h apart).
- `gtasks.write_token` / `read_token`: atomic write under a lock; a torn file (junk after the JSON) is repaired.
- Website answers say "(also in Google Tasks)" only when Google took the change. Tests: `tests/test_gtasks_sync.py`.

## Agents' task list (a design rule, 2026-11-25)
- `gtasks.agent_list_id()` finds or creates the Google Tasks list `[google] agent_list` ("From my agents").
- `_mirror` (tasks from mail) and `hub.new_task` (any `via` except "jarvis") add there; Jarvis voice tasks go to his list.
- `engine.move_agent_tasks` (every cycle): mirrored tasks (`gtask_id` set) outside that list move into it with
  `gtasks.move_to_list` (Google tasks.move + destinationTasklist; copy + delete only if Google refuses).
- Tests: `tests/test_agent_list.py`.

## Task controls on his page (design note; contract `_shared/OWNER_ACTIONS.md` section 11)
- `guardian/owner.py`: `addtask` (ref `task:new`, through `hub.new_task` with `via: "site"`: his own list, or the chosen
  one, or a subtask under a Google task), `edittask`, `donetask {done}` and `movetask {list}`. Each checks its own args (the
  PC page posts straight here) and never deletes. Every result with a `req` id is kept in kv `task_results` and shown as
  `results` in /api/state.
- `gtasks.py`: `reopen`, `edit` (tasks.patch), `add(..., parent=)`, `move_to_list(..., copy_fallback=False)` (the owner's move
  never copies and deletes); `list_titles` feed kv `gtasks_list_info` (the lists he can choose, state `lists`).
- `engine.gtask_change` ops `reopen` and `edit` use the same outbox: complete and reopen cancel each other (newest wins),
  queued edits of a task are merged; `sync_gtasks` does not close a task again while its "reopen" is queued.
- Time of day: Google Tasks keeps the date only; the time is kept here in `due` (`YYYY-MM-DDTHH:MM:00+05:30`).
- Tests: `tests/test_task_controls.py` (fake Google Tasks), `tests/test_task_controls_page.py`; site side
  `_shared/cloud/tests/test_guardian_tasks_site.py` and `worker_args_check.mjs`.
