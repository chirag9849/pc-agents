---
name: equity-intelligence
description: Sub-agent 04. Watches NSE and US stocks (tickers only), pings material news through the Guardian hub, and writes a daily brief per market at 18:30 IST and 18:30 ET.
---

# Equity Intelligence (sub-agent 04, port 8784, ledger id `equity`)

Builds on the two imported skills in `india/` and `us/` (their rules apply: never invent data,
label freshness, decision support not advice, Street Read style). This folder adds a small Python
service beside them; their PowerShell is untouched.

**Holdings:** `config.json`. Tickers, plus a `position` (cost, quantity, target, buy date) only where you gave one (with "+ Add stock", below). The theses start as drafts written by Claude; replace them with your own (see Theses below).
Brief and Now highlights report real news (company, sector, macro) and how it affects each stock, never a
restated price move (`NEWS_RULE` in core.py).

## What it does
- **News watch** (every 15 min): Google News RSS per stock; new headlines go to Claude
  (`claude-opus-5-5`, structured output), which judges whether each directly changes valuation.
  Material and fresh (< 3 h): `POST 127.0.0.1:8781/api/agent/notify` (`agent: "equity"`, urgent when
  big, max 3 a cycle). The Guardian logs the ping to the ledger; if the hub is down, the agent logs it.
- **Daily brief:** India 18:30 IST, US 18:30 ET, weekdays. Prices from Yahoo's chart API (`.NS` for
  NSE; benchmarks `^NSEI`, `SPY`). One Claude call: headline, 2-4 macro points, one micro line per
  stock. Ledger `digest` (popup, email) + a non-urgent Guardian notify.
- **Highlights "as of now"** (one Claude call per market, about hourly while it is open, plus one after the
  close): 2-4 plain lines per stock on what is moving it and why, only from today's prices and Google News
  headlines. Each stock's `now` block carries price, today's move and a freshness label: `live` (< 5 min old
  while open), `delayed` or `last close` (Yahoo's trading period, so holidays count as closed).
- **Theses** (`data/theses.json`): per stock an `original` block (written once, sha256-checked, never
  overwritten by the agent), dated `revisions`, `expected_return` (average analyst target with source and
  date; upside is computed against the current price) and `research` (broker notes with source, link, date).
  The 2026-11-19 originals are labelled DRAFTS ("Draft thesis, written 19 Nov 2026, replace with yours")
  with an authorship note: the owner gave none. To use your own, replace the text, set `status` to
  `owner` and delete `sha256`. When new material news arrives (checked at most every 3 h per market), one
  Claude call per affected stock adds new "still holds" / "shaky" points as a new dated revision and adds broker
  views only when the headline itself names the broker. The code keeps the points on record as written: one is
  removed only when the answer names a headline from that call as overturning it (listed in the revision's
  `removed`). A new point takes its source and date from the headline it links to. The prompt says a broker's rating
  or target is never a holds / shaky point (only the prompt enforces this): it belongs under `research`.
- Verdicts are cached in `data/judged.json`; state in `data/state.json`; log in `data/service.log`.

## Commands
- `python -m equity run`: the service (127.0.0.1:8784). `install_autostart.ps1` registers it at logon.
- `python -m equity once`: one refresh, no pings (`--ping` to allow them).

## API (local only)
- `GET /api/state`: `{version, generated_at, agent:{status, status_level, last_check}, markets:{india|us:
  {name, currency, report_time, price_as_of, last_brief_at, next_brief_at, benchmark:{symbol, name, last,
  chg_pct, chg_7d_pct, history}, stocks:[{symbol, name, sector, last, chg_pct, chg_7d_pct, chg_1m_pct, history:[{d, close}], history_1m,
  now:{at, freshness, price, chg_pct, highlights[], highlights_at}, range52:{low, high}, thesis:{status, label,
  authorship, written, intact, why_own[], liked_since, holds[], shaky[], updated, revisions, last_change,
  expected_return:{basis, target, analysts, rating, source, url, date, price, upside_pct}}, research:[{broker,
  rating, target, currency, date, view, source, url}],
  news:[{at, title, source, url, material, why, impact}]}], brief:{at, headline, macro, micro:[{symbol, text}]}}},
  pings:[{at, market, symbol, title, why, url, impact}]}`
- `GET /api/ledger?day=&agent=`: the day dial, like the other agents.
- `POST /api/trigger`: refresh now.

## Website page and owner actions (2026-11-22, rules 26, 33-34)
- Page (`ui/index.html` + `eq.js` + `eq.css`, also served on the PC at http://127.0.0.1:8784/): Holdings (India, US)
  and News and briefs; pick a stock to see price, ranges, his position and thesis (owner only), research, news.
  Old page: `ui/classic.html`.
- Actions: mutestock / unmutestock (no news pings for that stock), review (a long-term view in the next brief:
  decision support, never buy/sell advice), note (read by Claude in news judging and briefs, inside <owner_note>).

## Add stock (2026-11-22, owner: "an option to add stock, so it goes through an agent and adds it for me")
- "+ Add stock" in the page header (signed-in owner on the site, always on the PC; key A) opens a form in the right
  panel (phones: a box above the lists). Only the stock is required: name or ticker, market (auto / India / US),
  bought at, quantity, bought on, holding until (his target), my thesis, what would make me sell, a one-line note.
  A stock's panel has "Edit my position and thesis" (same form, only filled boxes change anything).
- Action `addstock` on `stock:new` (code `core.add_stock`). The agent
  resolves the listing on Yahoo Finance (NSE `.NS` first, US primary listing; a Haiku call only when Yahoo knows
  nothing for the words typed, and its tickers are checked on Yahoo), refuses anything not real, writes config.json
  (`position` from the owner: avg_cost, qty, target, buy_date) and theses.json (his thesis as `status: "owner"`,
  sell condition and note under `mine`; an earlier thesis is kept under `earlier`), then refreshes in the background.
  The sell condition also goes into "Review my position" prompts. Results: `data/added.json`, `added` in /api/state.
- `/api/state` reads positions fresh from config.json, and a just-added stock shows at once with `pending: true` until
  its first price check. Visitors see his position and thesis blurred (redact.py masks every `position` and
  `thesis` value). No analyst consensus is fetched (Yahoo's quoteSummary needs a crumb): "what research says" fills
  from headlines that name a broker, as for every stock.

## Big news and big moves (2026-11-23, owner: "Jensen Huang returned, stock went up 30%. I didn't get a news for that.")
- Cause: the free "same story" copy (`same_story`, word overlap) matched "Nvidia reinstates Jensen Huang as CEO" to an
  old "NVIDIA Stock Falls 3.3% Following Analyst Downgrade" through a chain of look-alikes that shared only "nvidia",
  "stock", "jensen", "huang"; the reinstatement headlines got that old verdict (not big, negative) and Claude never saw
  them. A junk-filtered headline could also be copied as a twin.
- Now: `same_story` ignores the stock's own name, ticker and generic market words, needs 2+ telling words in common, and
  never matches a reversal (returns, reinstated, called off, overturned...) to the story it reverses, or an up story to a
  down one. Twins are copied only from headlines Claude itself judged within 48 h (`TWIN_HOURS`; cache entries now carry
  `at`), never from a filtered one or a copy. The judge prompt says a reversal is NEW news and a returning CEO is a CEO
  change. 383 copied verdicts were cleared from judged.json on 23 Nov (backup in that day's scratchpad).
- **Price-move safety net** (`move_alerts`, config `move_alert_pct` 8, `move_skip_after_news_hours` 6): a stock he owns or
  tracks that moves 8% or more in today's session pings once that session ("NVDA +33.7% today: <best headline>"; the best
  headline is big news, then material, then any non-junk from the last 24 h, never one pointing the other way; none found
  = the move alone). It counts as one of the stock's 3 a day, obeys mutes / snoozes, and stays quiet
  when a news alert for that stock went out in the last 6 h. State: `moved` {SYM:session-date}.
- Tests: `tests/test_news_moves.py`.

## A design rule (2026-11-25): feeds, research, `view`, page
- Feeds (`stock_feed`): old query + `intitle:` title query (`when:2d`) + a research query on judge runs; up to
  `news_per_stock` items; duplicates and filler sources (`LOW_SOURCES`) dropped; India headlines must name the stock
  (`aliases`, `title_aliases`, `exclude`, `context` per stock in config.json). `junk()` never drops a headline that reports
  a company event. `same_story()` never matches two different event kinds. Over-budget items wait for the next cycle.
- Research (`research_scan`, every judge cycle): reputed outlet (`REPUTED`) + broker name (`BROKERS`) + rating/target
  word -> one Haiku call checked against the headline -> `research[]` entry {broker, rating, target, kind, prev_target,
  prev_rating, date, added, source, url, by:"agent"}; a rating change or 10%+ target change by a `MAJOR` broker pings once.
- `stocks[].view` (`position_view`): {stance, why, shaky:[{text, source, url, date}], expected_return:{pct, target,
  currency, basis, source, date, url}, updated, basis}. Decision support, not advice.
- Page (ui/eq.js): list columns PRICE / 1D / 7D / 1M with a legend; stock detail = My position now (stance, why, shaky,
  expected return, his holding) -> Latest research and News folds (newest 3, Show all) -> "Why I own it" closed fold.
