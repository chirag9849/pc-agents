# Data schemas

All files are JSON (UTF-8). Dates `yyyy-MM-dd`; timestamps ISO-8601 with offset or suffixed `ET`. Unknown = `null` or omit.
Full worked example: `tests/fixtures/synthetic-bundle-2026-11-18.json` (synthetic).

## Daily research bundle (`bundles/work-<session>.json`, input to `run`)

| Key | Shape | Notes |
|---|---|---|
| `sessionDate` | `"2026-11-18"` | Must be an NYSE trading day (from `decide`) |
| `prices.<T>` | `{price, prevClose, asOf, session, verified, source, afterHours?{price, asOf}, history[{date, close}]}` | `session`: `regular-close` \| `after-hours` \| `pre-market` \| `delayed-intraday` |
| `benchmarks.<ETF>` | same as prices | SPY, QQQ and sector ETFs from config |
| `identity.<T>` | `{name, exchange, cik, sector, currency, verified}` | `verified: true` only from SEC/IR confirmation |
| `corporateActions.<T>[]` | `{type:"split", ratio, exDate, source}` or `{type:"dividend", amountPerShare, exDate, source}` | Applied to the register (idempotent). Must have `source` |
| `corporateActionCandidates.<T>[]` | as above + `note` | From prefill; NOT applied until moved to `corporateActions` |
| `developments[]` | `{ticker, headline, category, impact, context, fact, numbers?[[figure, meaning]], marketReaction, mechanism, interpretation, view, against?, uncertainty?, terms?[[term, meaning]], sources[{title,url,date}]}` | category: earnings, guidance, contract, product, management, M&A, regulatory, analyst, competitive, insider, valuation. Street Read arc; `context`, `mechanism`, `view` required for high/medium impact (`lint`). `numbers` ≤ 2, `terms` ≤ 3; pairs may also be `{figure, meaning}` / `{term, meaning}` |
| `actuals.<T>[]` | `{metric, period, value, unit, source, date}` | Names must match thesis forecasts |
| `thesisEvidence.<T>` | `{supporting[], challenging[], wouldStrengthen[], wouldInvalidate[], watchNext[], qualitativeStatus?}` | |
| `earningsCalendar[]` | `{ticker, fiscalPeriod, date, timing:"BMO"/"AMC", confirmed, source{title,url}}` | Merged into `earnings.json` |
| `earningsReports[]` | `{ticker, fiscalPeriod, releaseDate, officialLinks[], revenue{actual, consensus, consensusSource, priorYear}, epsGaap{...}, epsAdjusted{...}, operatingIncome{...}, freeCashFlow{...}, segments[], guidance[], cashFlowBalanceSheet[], nonRecurring[], thesisImplications[], callTakeaways[], openQuestions[]}` | Revenue/income in USD (not millions); EPS per share |
| `macro[]` | `{topic, impact, context, fact, interpretation, view?, sensitivity[{target, direction, why}], sources[]}` | target = ticker or GICS sector. `context` teaches the variable first; required for high impact |
| `valuation.<T>` | `{trailingPE, forwardPE, forwardEps, forwardEpsBasis, evToSales?, fcfYield?, asOf, source}` | forwardEps + forwardPE enable the sensitivity grid |
| `decisionReview.<T>` | `{changed, thesisDirection, valuation, assumptions, furtherAnalysis, upcomingEvents, scenarios[{name, assumption, impliedValue}], risks[]}` | |
| `catalysts[]` | `{date, ticker, event, confirmed}` | |
| `issuesToReview[]`, `dataGaps[]` | strings | |

## Thesis (`set-thesis -File`)

```json
{
  "statement": "Why the recipient owns it, in their words",
  "sourceDate": "2025-03-03",
  "source": "recipient chat 2026-11-19",
  "targetPrice": 75, "horizon": "3 years",
  "risks": ["..."], "catalysts": ["..."],
  "forecasts": [
    { "metric": "revenue_growth_yoy", "period": "FY2026", "value": 25, "unit": "pct", "sourceDate": "2025-03-03" },
    { "metric": "eps_diluted_gaap", "period": "FY2026", "value": 4.10, "unit": "USD/share", "sourceDate": "2025-03-03" },
    { "metric": "capex", "period": "FY2026", "value": 60000, "unit": "USDm", "higherIsBetter": false }
  ],
  "invalidationCriteria": [ { "metric": "revenue_growth_yoy", "operator": "<", "value": 10 } ]
}
```
Revision file (`revise-thesis`): any subset, e.g. `{"forecasts":[...], "statement":"..."}`. Revised forecasts override originals for scoring but both are shown.

## Register files (data directory; never exported)

- `portfolio.json` — `securities` (identity per ticker, former tickers) + append-only `transactions` (SNAPSHOT, BUY, SELL, SPLIT, DIVIDEND, WATCH, RENAME). Positions are derived by folding transactions.
- `thesis.json` — per ticker `original` (immutable, SHA-256 `integrity`), `revisions[]`, `draftFramework`.
- `earnings.json` — calendar + analysed flags. `state.json` — last report session, last holiday notice.
- `history/evaluations.jsonl` — one line per run (price, status, weight per ticker). `history/alerts.jsonl` — issued alerts (dedup keys).
- `reports/<date>.md`, `bundles/<date>.json`, `earnings-reports/<T>-<period>.json`.
