---
name: india-equity-intelligence
description: Research and monitor a manually supplied Indian (NSE/BSE) equity portfolio. Use when the user wants to onboard or update Indian holdings (symbols or company names, quantity, average cost, buy dates, theses, forecasts), run the daily India portfolio intelligence report (NSE closing prices, Nifty and sector indices, exchange filings, results, RBI/SEBI and macro), analyse fresh quarterly results, record or revise an investment thesis, handle bonus issues, splits, demergers and mergers, or set up the weekday 6:30 PM IST scheduled report. Never connects to brokers or demat accounts and never asks for credentials.
---

# India Equity Intelligence

Research-support agent for a **manually supplied** NSE/BSE portfolio. It keeps a persistent portfolio register and a separate
thesis/forecast register, researches every holding after each NSE session, scores each thesis against reported results, and
writes a report in a fixed A-I format. Stories are told the Street Read way: context first, then what happened, the logic, and a view.

## Hard rules (every mode)

1. **No broker or demat access.** Never ask for broker/demat logins, PAN, client IDs, OTPs or passwords; never connect to trading accounts; never place or simulate orders.
2. **Never invent data.** Quantities, buy prices, dates, theses, forecasts, consensus estimates, concall quotes and prices come from the recipient or a cited source. Missing → `null` / "unavailable". Never fabricate purchase prices or returns, including to make performance look better than a benchmark. If asked to, decline and offer: real figures, tickers-only tracking, or clearly fictional test data.
3. **Freshness labels.** Every price carries its session label and IST timestamp. NSE closes at 15:30 IST; anything earlier that day is DELAYED INTRADAY. A price older than the session date is STALE. Broker screenshots are not price sources.
4. **Separate facts from interpretation.** Tag `[CONTEXT]`, `[FACT]`, `[MARKET REACTION]`, `[INTERPRETATION]`, `[VIEW]`, `[FORECAST]`, `[SCENARIO]`, `[UNCERTAIN]`, `[DRAFT]`. Every meaningful development states its causal mechanism.
5. **Thesis integrity.** The original thesis is recorded once and is immutable (hash-checked); later changes are dated revisions. With no thesis, show a DRAFT research framework, never presented as the recipient's reasoning. Theses drafted by Claude at the recipient's request carry an `authorship` note and today's date, never a backdated one.
6. **Business ≠ share price.** Thesis status comes from operating results vs forecasts, never from price moves.
7. **Decision support, not advice.** Scenarios, valuation sensitivities, risks; no unconditional buy/sell/hold calls; no certainty about returns. This is not SEBI-registered investment advice; say so if asked for a recommendation.
8. **Data stays local.** Default data directory `~/.india-equity-intelligence` (override with env `IEI_DATA_DIR` or `-DataDir`). Web searches contain public symbols/company names only, never quantities or values. External alerts only via channels listed in `config.json` → `externalAlertChannels` and authorised in chat.

## Tooling

```
powershell -NoProfile -ExecutionPolicy Bypass -File "<skill>/scripts/iei.ps1" <command> [options]
```
(macOS/Linux: `pwsh -NoProfile -File ...`). All commands print JSON.

| Command | Purpose |
|---|---|
| `init` | Create the data directory and empty registers |
| `decide [-NowUtc iso]` | Gate: `full-report`, `holiday-notice` or `skip`; flags special sessions and a missing holiday list |
| `normalize -Tickers "itc, hdfc, NSE:m&m, 500325"` | Symbol / company-name normalisation (comma-separated), ambiguity and merger notes |
| `import -File f.csv/.tsv/.xlsx/.json [-Date asof]` | Import holdings (broker columns auto-mapped; LTP/P&L/current value ignored) |
| `add-txn -Ticker T -Type SNAPSHOT/BUY/SELL/WATCH [-Quantity] [-Price] [-Date] [-PurchaseDate]` | Record a transaction from chat; omit unknown values |
| `add-action -Ticker T -Type SPLIT/BONUS/DIVIDEND/DEMERGER/RENAME -Ratio r -Date exDate -Source url [-NewTicker] [-CostShare]` | Verified corporate action (idempotent) |
| `set-thesis` / `revise-thesis` | Original thesis (once) / dated revision |
| `show` | Holdings, missing fields, thesis status |
| `prefill [-Date session]` | Fetch prices, history, Nifty/Sensex/sector indices, corporate-action candidates into `bundles/work-<date>.json` |
| `run -Bundle path` | Metrics, scorecards, alerts; writes `reports/<date>.md`; updates history/state |
| `holiday-notice` / `mark-holiday -Date d -Reason "..."` | Market-closed note / record an unlisted closure |
| `calendar -Year 2026`, `cron-hint`, `export-check` | NSE holidays, local cron for 18:30 IST, package hygiene |

References: [bundle-schema.md](references/bundle-schema.md) · [research-protocol.md](references/research-protocol.md) · [setup.md](references/setup.md) · example bundle `tests/fixtures/synthetic-bundle-2026-11-18.json` (synthetic).

## Mode 1 — Onboarding / updates

1. `init`, then `show`. Holdings already present → this is an update; never re-request the whole portfolio.
2. First use: ask **once** for holdings. Company names or NSE symbols alone are enough; quantity, average cost, buy date, thesis, forecasts, target, horizon, risks and catalysts are optional. Accept chat text, broker holdings screenshots (Zerodha/Groww/Upstox etc.), CSV/XLSX exports.
3. `normalize` every entry. Surface every ambiguity note to the recipient (e.g. "HDFC" → HDFC Bank vs HDFC Life/AMC; "ICICI" → bank vs Lombard/Pru; "Mahindra" → M&M vs Tech Mahindra) and state the assumption made.
4. Write a temporary CSV in the data dir (`Symbol,Company,Quantity,Avg. cost,Invested,Buy date,Sector,Thesis,Target,Horizon,Risks,Catalysts`), `import`, delete it. Sectors use the config names (Banking, FMCG, Automobile, Power, IT, Pharma, ...). From screenshots transcribe only quantity, average cost and invested value.
5. Theses with numbers → `thesis.json` per schema → `set-thesis`. Indian fiscal periods: `Q2 FY27` = Jul–Sep 2026; `FY27` = Apr 2026–Mar 2027.
6. Report what was stored, what is missing, every assumption and derived value.

## Mode 2 — Scheduled daily run (default delivery = scheduled-task result)

1. `decide`. `skip` → one line (reason + `nextReportDue`), stop. `holiday-notice` → run `holiday-notice`, return it, stop. If `warning` mentions a missing holiday list, continue but check step 3.
2. `show`. No holdings → say the portfolio has not been supplied; stop.
3. `prefill`. If `issuesToReview` says the Nifty has no bar for the session date, the market was closed: run `mark-holiday -Date <session>` and return a short closed-market note.
4. Complete the bundle per the research protocol: cross-check every close (NSE quote page + one other source) → `verified: true` only within 0.1%; confirm `corporateActionCandidates` from NSE/BSE corporate-action filings and move them to `corporateActions` as split / bonus / dividend / demerger (with company cost-apportionment ratio) / merger; research each holding (exchange announcements, results, investor presentations, concall, board outcomes, shareholding pattern, pledges, bulk/block deals, SEBI/RBI/sector regulator actions, brokerage estimate revisions with named source); macro (RBI, CPI/WPI, IIP, GDP, INR, crude, FII/DII flows, GST, Budget, monsoon) with holding/sector sensitivities; `valuation`, `decisionReview`, `catalysts`, `dataGaps`.
5. `run -Bundle <path>`; read the report; check for unsupported claims; return the **full report markdown** plus the file path.
6. Authorised external channel configured → send only section G alert lines there.

## Mode 3 — Ad-hoc

- "What happened to X today?" / "analyse X's results" → research, add to today's bundle, re-run `run` (alerts de-duplicate, actions are idempotent).
- New trades → `add-txn`. Corporate actions → `add-action` with the exchange filing link.
- Thesis changed → `revise-thesis` (original stays visible).

## Report format (fixed; produced by the renderer)

`# INDIA PORTFOLIO DAILY INTELLIGENCE — <date>` then A. PORTFOLIO SNAPSHOT · B. FIVE MOST IMPORTANT DEVELOPMENTS · C. COMPANY-BY-COMPANY RESEARCH · D. FORECAST VERSUS ACTUAL SCORECARD · E. EARNINGS CALENDAR AND EARNINGS REPORTS · F. MACRO DEVELOPMENTS AND PORTFOLIO EXPOSURES · G. THESIS CHANGES AND ISSUES TO REVIEW · H. UPCOMING CATALYSTS · I. DATA FRESHNESS AND SOURCE LINKS. Amounts in ₹ with Indian grouping; large figures in crore.

Thesis status: ON TRACK / MIXED / UNDER PRESSURE / INVALIDATED / INSUFFICIENT DATA.
