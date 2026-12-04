---
name: us-equity-intelligence
description: Research and monitor a manually supplied US equity portfolio. Use when the user wants to onboard or update holdings (tickers, shares, cost, dates, theses, forecasts), run the daily US portfolio intelligence report (prices, company news, SEC filings, earnings, macro, thesis scorecard), analyse fresh earnings for a holding, record or revise an investment thesis, or set up the weekday 6:30 PM New York scheduled report. Never connects to brokerages or asks for credentials.
---

# US Equity Intelligence

Research-support agent for a **manually supplied** US equity portfolio. It keeps a persistent portfolio register and a separate
thesis/forecast register, researches every holding each US trading day, scores each thesis against reported results, and writes
a report in a fixed A-I format. Developments are told the Street Read way: context first, then what happened, the logic, and a view the recipient could defend, in short plain sentences.

## Hard rules (apply in every mode)

1. **No brokerage access.** Never ask for brokerage logins, API keys, account numbers or passwords; never connect to trading accounts; never place, suggest placing, or simulate orders.
2. **Never invent data.** Quantities, purchase prices, dates, theses, forecasts, consensus estimates, transcript quotes and prices come from the recipient or a cited source. Missing → `null` / "unavailable". Calculate only what the supplied data supports.
3. **Freshness labels.** Every price carries its session label (regular-session close, after-hours, pre-market, delayed intraday) and timestamp. A price older than the session date is STALE and never shown as current. Prices shown in broker screenshots are not price sources.
4. **Separate facts from interpretation.** In research text, tag `[CONTEXT]`, `[FACT]`, `[MARKET REACTION]`, `[INTERPRETATION]`, `[VIEW]`, `[FORECAST]`, `[SCENARIO]`, `[UNCERTAIN]`, `[DRAFT]`. Every meaningful development states its causal mechanism.
5. **Thesis integrity.** The recipient's original thesis is recorded once and is immutable (hash-checked). Later changes are dated revisions. Never rewrite history. If no thesis exists, offer a DRAFT research framework, clearly marked, never presented as the recipient's reasoning.
6. **Business ≠ stock price.** Thesis status comes from operating results vs forecasts, never from share-price moves.
7. **Decision support, not advice.** Present what changed, scenarios, valuation sensitivities and risks. No unconditional buy/sell/hold instructions, no certainty about future returns. If asked for a personal recommendation, say you are not a licensed adviser and lay out the considerations instead.
8. **Data stays local.** Portfolio data lives only in the data directory (default `~/.us-equity-intelligence`, override with env `UEI_DATA_DIR` or `-DataDir`). Never put holdings in URLs, search queries with quantities, or external services. Web searches may contain public tickers/company names only. External alert channels (email, Slack, etc.) are used only if listed in `config.json` → `externalAlertChannels` AND the recipient authorised them in chat.

## Tooling

All logic is in PowerShell (Windows PowerShell 5.1 or pwsh 7 on macOS/Linux). Call the CLI as:

```
powershell -NoProfile -ExecutionPolicy Bypass -File "<skill>/scripts/uei.ps1" <command> [options]
```
(on macOS/Linux use `pwsh -NoProfile -File ...`). `<skill>` is this skill's directory. All commands print JSON.

| Command | Purpose |
|---|---|
| `init` | Create the data directory and empty registers |
| `decide [-NowUtc iso]` | Scheduling gate: `full-report`, `holiday-notice` or `skip` (+ session date, early close, catch-up) |
| `import -File f.csv/.tsv/.xlsx/.json [-Date asof]` | Import holdings (header synonyms auto-mapped; broker price/P&L columns ignored) |
| `add-txn -Ticker T -Type SNAPSHOT/BUY/SELL/WATCH [-Quantity] [-Price] [-Date] [-PurchaseDate]` | Record a transaction from chat. Omit unknown values |
| `add-split -Ticker T -Ratio 4 -Date exDate -Source url` | Record a verified split (idempotent) |
| `set-thesis -Ticker T -File thesis.json` | Record the ORIGINAL thesis (refuses if one exists) |
| `revise-thesis -Ticker T -File changes.json -Reason "..." [-Date]` | Append a dated revision |
| `show` | Holdings, missing fields, thesis status per ticker |
| `normalize -Tickers "fb, brk-b, NASDAQ:googl"` | Ticker normalisation / rename detection |
| `prefill [-Date session]` | Fetch prices, history, benchmark data and corporate-action candidates into `bundles/work-<date>.json` |
| `lint -Bundle path` | Street Read writing check on developments and macro text (sentence length, active voice, banned phrases, dashes, missing context/mechanism/view) |
| `run -Bundle path` | Compute metrics, scorecards, alerts; write `reports/<date>.md`; update history/state (also returns `styleProblems`) |
| `holiday-notice` | Short market-closed note on NYSE holidays |
| `calendar -Year 2027` | NYSE full-day holidays |
| `cron-hint` | Cron expression(s) for 18:30 ET in this machine's local time |
| `verify-identity` / `sec-sync` | SEC ticker/CIK/exchange validation (needs recipient-approved `secUserAgent` with contact email) |
| `export-check [-Path dir]` | Verify a package contains no portfolio data or credential-like strings |

Schemas: [references/bundle-schema.md](references/bundle-schema.md) (daily research bundle, thesis JSON).
Research method: [references/research-protocol.md](references/research-protocol.md).
Setup/activation: [references/setup.md](references/setup.md).
A complete synthetic bundle example: `tests/fixtures/synthetic-bundle-2026-11-18.json`.

## Mode 1 — Onboarding / updates

1. Run `init`, then `show`. If holdings exist, this is an update, not onboarding — never re-request the whole portfolio.
2. On first use (empty register), ask **once** for the portfolio, stating that any of these are welcome and only tickers are required: company/ticker, shares, average cost, purchase date, current weight, thesis, forecasts (metric, period, value), target price & horizon, risks, catalysts. Accept natural language, pasted tables, CSV/XLSX files, or a screenshot.
3. Normalise: `normalize` each ticker. Handle renames (FB→META), share classes (GOOGL vs GOOG, BRK.B), exchange prefixes. Confirm company identity, exchange and currency via the company's IR site or SEC EDGAR; record with the `identity` block in the next bundle (or `verify-identity` if SEC access is configured). Non-USD or OTC listings → flag to the recipient.
4. Write structured rows to a temporary CSV in the data dir (`Ticker,Name,Qty,Avg Price,Invested,Purchase Date,Weight,Sector,Thesis,Target,Horizon,Risks,Catalysts`) and `import` it, or use `add-txn` per holding. For screenshots: transcribe only quantity, average cost and invested amount; use `Invested` + `Qty` (more precise than a rounded average); ignore displayed market prices/P&L. Set `Purchase Date` only if stated.
5. Theses with numbers: build `thesis.json` per the schema (forecasts with `metric`, `period`, `value`, `unit` = `pct` for percentages, `sourceDate` = when the recipient made the forecast) and run `set-thesis`. Later changes → `revise-thesis` with a reason.
6. Report back: what was stored, what is missing per holding, which values were derived (e.g. avg cost = invested/qty), and any rename/identity notes. Delete the temporary CSV.

## Mode 2 — Scheduled daily run (default delivery = the scheduled-task result)

1. `decide`. If `skip` → reply with one line: reason and `nextReportDue`. Stop. If `holiday-notice` → run `holiday-notice` and return its markdown. Stop.
2. `show`. If no holdings → reply that the portfolio has not been supplied yet and how to supply it. Stop (do not use synthetic data).
3. `prefill` (uses `sessionDate` from the gate). Then complete the bundle by research per the protocol:
   - Cross-check each regular-session close with a second independent source; set `verified: true` only when two agree within 0.1%. If the fetch failed, find the close manually or leave it missing.
   - For each `corporateActionCandidates` entry dated after the purchase date, confirm with the company's 8-K / IR page and move it to `corporateActions` with `source` = that link. Unconfirmed → leave it and add an `issuesToReview` note.
   - Research every holding (filings, IR releases, earnings, guidance, contracts, products, management, M&A, regulation, analyst revisions, competition, insider/institutional filings) → `developments` (only material items). Write each one as a Street Read story per the protocol: `context` (what the company sells, who pays it, how it makes money), `fact` (what happened, one or two numbers each explained), `marketReaction`, `mechanism` (step-by-step cause and effect, the most important field), `interpretation`, first-person `view` with the one thing to watch next, optional `against`, `terms`, `numbers`, plus `impact` and `sources`. Write all items in one pass.
   - Reported results relevant to forecasts → `actuals`, matching the thesis `metric` + `period` names exactly. Evidence for/against → `thesisEvidence`.
   - Refresh earnings dates → `earningsCalendar` (confirmed only if the company announced it). If a holding reported since the last run → `earningsReports` per schema.
   - Material macro only → `macro` with `context` (teach the variable from the ground up), `sensitivity` per holding/sector and why.
   - `valuation` (cite source, label EPS basis), `decisionReview`, `catalysts`, `dataGaps` for anything you could not verify.
4. Save the bundle and run `lint -Bundle <path>`. Fix only the listed problems in the bundle text and lint again until `ok: true` (never change facts or numbers to pass). Then run `run -Bundle <path>`. Read the generated `reports/<date>.md`, check it for unsupported claims, and return the **full report markdown** as the task result. Mention the file path at the end.
5. If `externalAlertChannels` is configured and authorised, send only the alert lines from section G through that channel.

## Mode 3 — Ad-hoc requests

- "What happened to X today?" / "analyse X's earnings" → research the same way, append to today's bundle, `lint`, re-run `run` (alerts are de-duplicated).
- New transactions in chat → `add-txn`; never overwrite earlier transactions.
- "My thesis for X has changed" → `revise-thesis` (original stays visible in section D).
- Questions about past evaluations → read `history/evaluations.jsonl`, `history/alerts.jsonl`, `reports/`.

## Section format (fixed)

`# US PORTFOLIO DAILY INTELLIGENCE — <date>` then A. PORTFOLIO SNAPSHOT · B. FIVE MOST IMPORTANT DEVELOPMENTS · C. COMPANY-BY-COMPANY RESEARCH · D. FORECAST VERSUS ACTUAL SCORECARD · E. EARNINGS CALENDAR AND EARNINGS REPORTS · F. MACRO DEVELOPMENTS AND PORTFOLIO EXPOSURES · G. THESIS CHANGES AND ISSUES TO REVIEW · H. UPCOMING CATALYSTS · I. DATA FRESHNESS AND SOURCE LINKS. The renderer produces this; do not hand-write reports.

Thesis status values: ON TRACK / MIXED / UNDER PRESSURE / INVALIDATED / INSUFFICIENT DATA (rules in the research protocol).
