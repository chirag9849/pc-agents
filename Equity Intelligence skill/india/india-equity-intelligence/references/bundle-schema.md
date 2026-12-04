# Data schemas (India)

JSON, UTF-8. Dates `yyyy-MM-dd`; timestamps ISO-8601 or suffixed `IST`. Amounts in INR (rupees, not crore) unless the unit says otherwise. Unknown = `null` or omit.
Full worked example (synthetic): `tests/fixtures/synthetic-bundle-2026-11-18.json`.

## Daily research bundle (`bundles/work-<session>.json`)

| Key | Shape | Notes |
|---|---|---|
| `sessionDate` | `"2026-11-18"` | NSE session date from `decide` |
| `prices.<SYMBOL>` | `{price, prevClose, asOf, session, verified, source, history[{date, close}]}` | `session`: `regular-close` \| `delayed-intraday` |
| `benchmarks.<index>` | same | `^NSEI` (Nifty 50), `^BSESN` (Sensex), sector indices from config |
| `identity.<SYMBOL>` | `{name, exchange, isin, sector, currency, verified}` | verified only from the NSE/BSE company page |
| `corporateActions.<SYMBOL>[]` | `{type:"split"|"bonus", ratio, exDate, source}` · `{type:"dividend", amountPerShare, exDate, source}` · `{type:"demerger", newTicker, newName, newSector, ratio, costShare, exDate, source}` · `{type:"merger", newTicker, ratio, exDate, source}` | Applied to the register, idempotent; `source` required |
| `corporateActionCandidates.<SYMBOL>[]` | from prefill | Not applied until confirmed and moved |
| `developments[]` | `{ticker, headline, category, impact, context, fact, marketReaction, mechanism, interpretation, view, against, uncertainty, sources[{title,url,date}]}` | category: results, guidance, order, product, management, M&A, regulatory, rating, analyst, competitive, promoter, deal, valuation |
| `actuals.<SYMBOL>[]` | `{metric, period, value, unit, source, date}` | Names/periods must match thesis forecasts (`Q2 FY27`, `FY27`) |
| `thesisEvidence.<SYMBOL>` | `{supporting[], challenging[], wouldStrengthen[], wouldInvalidate[], watchNext[], qualitativeStatus?}` | |
| `earningsCalendar[]` | `{ticker, fiscalPeriod, date, timing, confirmed, source{title,url}}` | `confirmed` = exchange board-meeting intimation |
| `earningsReports[]` | `{ticker, fiscalPeriod, releaseDate, officialLinks[], metrics[{name, unit:"INR"|"INR/share"|"pct", actual, consensus, consensusSource, priorYear}], segments[], guidance[], cashFlowBalanceSheet[], nonRecurring[], thesisImplications[], callTakeaways[], openQuestions[]}` | INR metrics render in crore; pct metrics show pp differences |
| `macro[]` | `{topic, impact, fact, interpretation, sensitivity[{target, direction, why}], sources[]}` | target = symbol or sector |
| `valuation.<SYMBOL>` | `{trailingPE, forwardPE, forwardEps, forwardEpsBasis, pb, evEbitda, dividendYield, asOf, source}` | forwardEps + forwardPE enable the sensitivity grid |
| `decisionReview.<SYMBOL>` | `{changed, thesisDirection, valuation, assumptions, furtherAnalysis, upcomingEvents, scenarios[{name, assumption, impliedValue}], risks[]}` | |
| `catalysts[]`, `issuesToReview[]`, `dataGaps[]` | | |

## Thesis (`set-thesis -File`)

```json
{
  "statement": "Why the recipient owns it",
  "sourceDate": "2026-11-19",
  "source": "recipient chat 2026-11-19",
  "authorship": "optional: e.g. drafted by Claude at the recipient's request and adopted on 2026-11-19",
  "targetPrice": 1900, "horizon": "3 years",
  "risks": ["..."], "catalysts": ["..."],
  "forecasts": [
    { "metric": "advances_growth_yoy", "period": "FY27", "value": 15, "unit": "pct", "sourceDate": "2026-11-19" },
    { "metric": "gnpa_ratio", "period": "Q4 FY27", "value": 1.5, "unit": "pct", "higherIsBetter": false },
    { "metric": "pat", "period": "FY27", "value": 520000000000, "unit": "INR" }
  ],
  "invalidationCriteria": [ { "metric": "nim", "operator": "<", "value": 3.2 } ]
}
```

## Register files (data directory only; never exported)

`portfolio.json` (securities + append-only transactions: SNAPSHOT, BUY, SELL, WATCH, SPLIT, BONUS, DIVIDEND, DEMERGER, RENAME), `thesis.json` (immutable originals with SHA-256 integrity, revisions, draft frameworks), `earnings.json`, `state.json`, `config.json` (incl. `nseHolidays`, `specialSessions`), `history/evaluations.jsonl`, `history/alerts.jsonl`, `reports/`, `bundles/`, `earnings-reports/`.
