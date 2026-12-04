# {{title}}

{{about}}

This agent was made from the suite's template. It runs on this PC as a small local service on port {{port}}.

## What it does now

Nothing yet. `check()` in `agent.py` returns an empty list. Put your own work there. Return one dictionary per
finding, with a `ref` (a stable id), a `title` and a `detail`. Each new `ref` is written to the shared ledger as a
ping. The Orchestrator's day dial and your agents site show it.

## Commands

- `python agent.py once` runs one pass and prints the state.
- `python agent.py run` starts the service. It runs a pass every 30 minutes.

## Files

- `suite.json` tells the Suite installer and app how to start, stop and check this agent.
- `agent.toml` tells the Orchestrator that this agent exists (its number is {{num}}, its port is {{port}}).
- `agent.py` is the agent.
- `data/` is made at the first run. It holds `state.json`. It is not shared.

## How it is registered

`python -m suitekit add <id> "<title>"` (run from `_shared`) calls
`_shared/suitekit/addagent.py`, which copies this folder, fills the names and writes
one line for the agent into `_shared/ledger/extra_agents.json`. That file is read by the ledger (the dial colour and
name), the Orchestrator (health checks and the overview), the site publisher (it reads port {{port}}) and the site
builder (it adds this agent's page when `ui/index.html` exists). Nothing else needs editing.
