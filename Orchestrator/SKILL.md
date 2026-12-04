---
name: sub-agents-orchestrator
description: Sub-agent 00. Shows every sub-agent on one day dial and answers "what did my agents do today / anything I need to do" from one local endpoint.
---

# Orchestrator (sub-agent 00)

Local service on `127.0.0.1:8780` (stdlib
`ThreadingHTTPServer`, own `.venv` with `tzdata`), autostart task "Sub-Agent 00 - Orchestrator"
(`install_autostart.ps1`). Read-only: it never books, notifies or writes live ledger lines.

## What it does
- Every 30 s polls each agent's `GET /api/state` (8781 Guardian, 8784 Equity)
  and today's shared ledger, and keeps `/api/overview` (also at `/api/state`, saved to
  `data/state.json`). Fields: see `orchestrator/overview.py`.
- Serves the homepage UI (`ui/`): hero explaining the system, one card per agent, the shared
  `SUI.dial` with every agent, a live feed, the last 7 days, and what needs the owner next.
- The cloud publisher mirrors `/api/state` as agent `orchestrator`; the public homepage at `/`
  reads it (and `/api/ledger`, `/api/live`).

## Commands
- `python -m orchestrator run` (the service) · `python -m orchestrator overview` (print JSON).

## Endpoints
`GET /api/overview` · `GET /api/state` (same) · `GET /api/ledger?day=&agent=` · `GET /api/health`.
Anything else under `/` serves `ui/`; `/_shared/sui/*` serves the Sui kit. POST → 405.

## Homepage and PC actions (2026-11-22)
- The homepage is the older showcase page for everyone (four agent cards, dial, today's pings); a functional
  homepage was tried and retired at the owner's request.
- 2026-11-22 evening: beside the dial, Tasks (Overdue / Today / Up next) | Mail today, Classes, Stocks, from
  `/api/overview` `home` (overview.py home_*); replay 06:00-24:00 of the day on the dial; costs in rupees (costs.py
  `*_inr`, `usd_inr`; since 28 Nov, a design rule, running calls only: testing rows are left out, see
  `_shared/claude/test_runs.json` and `CLAUDEKIT_TEST=1`); page up to 1840 px (1920x1080), 2 columns under 1400 px, 1 on phones.
- 2026-11-22 ~21:30: tasks once per section, overdue shows days only; Mail today = important then Other (dimmed),
  hover choices for the owner on mail and tasks (actions: `_shared/cloud/src/index.js`); visitors see blurred mail with a "Sign in to see the details" label.
- `POST /api/owner/act` on 8780 (PC only): forwards owner actions to the agent's local route, stores notes / mutes /
  snoozes in `_shared/notes`, writes the same ledger ack / note line as the publisher.
