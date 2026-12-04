# Research protocol

## Source hierarchy (use the highest available; cite every item)

1. **Primary:** SEC EDGAR filings (10-K, 10-Q, 8-K, 6-K, DEF 14A, S-1, Forms 3/4/5, 13D/G, 13F), company investor-relations releases, earnings decks, official transcripts, exchange notices (NYSE/Nasdaq), Federal Reserve, BLS, BEA, Treasury, EIA, USTR.
2. **Reputable financial press:** Reuters, Bloomberg, WSJ, FT, CNBC, Barron's, AP. Use to locate primary sources and to report market reaction.
3. **Market data:** exchange/close data, Nasdaq.com historical quotes, Yahoo/Google Finance pages (single-source; cross-check).
4. Never use forums, social posts, AI-generated summaries or undated pages as the only source. If only weak sources exist, mark the item `[UNCERTAIN]` or leave it out.

EDGAR entry points (browser/WebFetch, no portfolio data in queries):
- Filing list: `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=<CIK or ticker>&type=8-K&dateb=&owner=include&count=40`
- Full-text search: `https://efts.sec.gov/LATEST/search-index?q="<company>"&dateRange=custom`

## Prices

- Session date = the gate's `sessionDate`. A close is `regular-close` only if timestamped at/after 16:00 ET (13:00 on early-close days) on that date.
- `verified: true` only when two independent sources agree within 0.1%. Otherwise leave `verified: false` (renders "CLOSE (single source)").
- After-hours / pre-market quotes go in `afterHours`; never replace the close with them.
- History must be split-adjusted daily closes. Never fill gaps by interpolation; period returns without enough history render `n/a`.

## Materiality filter (what goes into `developments`)

Include: earnings/guidance, pre-announcements, material contracts or customer losses, product launches that affect revenue, management/board changes at CEO/CFO level, M&A, buybacks/dividend changes, regulatory/legal actions, rating/estimate revisions from identifiable sources, competitor moves that change the economics, insider transactions that are large relative to holdings, 13D/G activist stakes, index changes, and price moves > 2x the stock's typical daily range.
Exclude: generic "stocks to watch" lists, repeated coverage of old news, price-target chatter without a named source, opinion pieces without new facts.

## How each development is written (Street Read style)

Every item follows one arc: context, what happened, the logic, the view. The reader may never have heard of the company and wants understanding, not a list of figures. Each item finds its own words; never copy a template sentence from one item to the next.

- `headline` – one plain sentence that names the company, says what kind of thing happened, and says what happened.
- `context` – "what is this, and why should I care", before any news. What the company sells, who pays it, how it makes money, where it stands against rivals. Two to four sentences. Vary the way in (the problem it solves, a contrast, a plain fact about its market); do not open more than two items a day with "X is a ...". Required for high/medium impact.
- `fact` – what happened, in time order: who did what, how big, what comes next (approvals, dates, the next decision). One or two numbers, each explained in the same sentence. Never a run of figures.
- `numbers` – optional, at most two `[figure, what it means]` pairs worth remembering a week later.
- `marketReaction` – observed price/volume response (session-labelled).
- `mechanism` – the most important field. "Why now" and "how does this work", cause and effect step by step (e.g. "hyperscaler capex guide up → more GPU orders → data-center revenue → operating leverage on fixed R&D"). Where the official reason and the real driver differ, give both. End on revenue, margins, cash flow, risk or the multiple. Required for high/medium impact.
- `interpretation` – what it means for the thesis; `uncertainty` – what is unknown.
- `view` – first person, 25 to 100 words, a stance the recipient could defend: what not to read too much into, and the one thing to watch next. Add something the fact did not say. Vary the angle across the day (valuation, competition, policy risk, a second-order effect, what the market may be mispricing, what would change your mind) and the opening words. Required for high/medium impact. A view is research, never an instruction to trade.
- `against` – optional, the strongest counter-argument in one or two sentences.
- `terms` – optional, up to three `[term, one plain sentence]` pairs for technical terms used (e.g. RPO, gross margin, capex, EPS guide).
- `impact` – high / medium / low (drives ranking for section B, weighted by position size).

Macro items (`macro[]`) teach from the ground up: `context` says what the variable is, what moves it and who it helps or hurts, before `fact` says what changed. Optional `view`.

### Writing standard (checked by `uei.ps1 lint`)

Write most of each item in Simplified Technical English (ASD-STE100) and use the rest for rhythm and judgement, so it reads like a sharp analyst talking.
1. One idea per sentence. Most sentences 8 to 18 words; never over 28 (lint also flags an average above 18).
2. Active voice; name who acts (the Fed, the buyer, the CFO). Lint flags more than two "was ... by" sentences per item.
3. Simple tenses; a verb, not a noun made from a verb ("Microsoft bought", not "made an acquisition"); one word for one meaning.
4. Put a condition first ("If 10-year yields stay above 4.5%, ..."). Do not tack an "-ing" clause onto the end of a sentence.
5. Keep the real terms (RPO, EV/EBITDA, operating margin, capex, buyback) and explain each once in plain words.
6. In `mechanism` and `view`, link cause and effect with "because", "so" and "but".

Never write: dashes as punctuation (em dash or spaced en dash); "not just X but Y" / "not only"; lists of three for effect; inflated words (pivotal, landmark, watershed, crucial, robust, unprecedented, game-changer, landscape, delve, testament, seamless, navigate); vague attributions ("experts say": name the source); "additionally", "moreover", "furthermore", "it is worth noting"; a closing line that only repeats the item.

Run `lint -Bundle <path>` before `run`; fix only the listed problems and lint again until `ok: true`. `run` reports the remaining count as `styleProblems`.

## Thesis scoring rules (implemented in `Get-UEIThesisScorecard`)

- Variance: `unit: "pct"` metrics → percentage points (actual − forecast); others → % of |forecast|. Positive = better than forecast; `higherIsBetter: false` flips the sign.
- Per metric: MET if performance ≥ −2% (−0.5pp); MISSED down to −10% (−2pp); MAJOR MISS beyond. Tolerances in `config.json`.
- Status: any recipient invalidation criterion breached → INVALIDATED (flagged for recipient confirmation). Otherwise with scored metrics: majority missed and ≥1 major miss → UNDER PRESSURE; any miss → MIXED; else ON TRACK. No numeric forecasts → INSUFFICIENT DATA unless the bundle supplies `qualitativeStatus` WITH supporting/challenging evidence (rendered as "qualitative").
- Match `actuals` to forecasts by identical `metric` and `period`. Use the same definitions as the forecast (GAAP vs adjusted, fiscal vs calendar quarter). If definitions differ, do not score; add an `issuesToReview` note.

## Earnings

- Calendar: confirmed only when announced by the company; otherwise "estimated".
- Consensus: include only with a named source and date. Otherwise omit (the report shows "not verified").
- GAAP vs adjusted: report both when available; list reconciling items in `nonRecurring`.
- `callTakeaways`: only from an actual transcript or webcast you accessed; paraphrase; quote only verbatim text you saw. Empty is acceptable.
- Link the press release, 8-K and 10-Q/10-K in `officialLinks`.

## Macro section

Include only developments that plausibly move a holding or its sector: FOMC decisions/minutes/speeches with new information, CPI/PCE, payrolls, GDP, 2y/10y yield moves > 10bp, DXY moves > 1%, oil moves > 3%, tariff/export-control actions, fiscal/regulatory changes, credit stress, major global events. For each, list affected holdings/sectors, direction and mechanism (discount rate, input cost, demand, FX translation, regulation).

## Decision review

Answer for every holding: what changed; thesis stronger/weaker; does valuation need reassessment; are forecast assumptions defensible; what analysis would justify maintaining / reducing / increasing exposure; which upcoming events could change the view. Scenarios must state assumptions; label them `[SCENARIO]`. Never phrase as an instruction.
