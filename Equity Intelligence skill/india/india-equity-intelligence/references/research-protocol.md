# Research protocol (India)

## Source hierarchy (cite every item)

1. **Primary:** NSE and BSE corporate announcements (results, board-meeting outcomes, investor presentations, concall transcripts/audio, credit ratings, shareholding pattern, pledges, SAST/insider disclosures, bulk and block deals, corporate actions), company investor-relations pages and annual reports, RBI (MPC statements, minutes, bulletins), SEBI circulars and orders, MoSPI (CPI, IIP, GDP), Ministry of Finance / GST Council, CERC/IRDAI/TRAI and other sector regulators, IMD (monsoon).
2. **Reputable financial press:** The Economic Times, Mint, Business Standard, Moneycontrol news, Reuters, Bloomberg, CNBC-TV18. Use them to find primary sources and to report market reaction.
3. **Market data:** NSE/BSE quote pages, Yahoo/Google Finance (single source; cross-check).
4. Never rely only on Telegram/X tips, forums, "target price" listicles, AI summaries or undated pages. Weak or single sources → `[UNCERTAIN]`, or leave the item out.

## Prices

- NSE regular session 09:15–15:30 IST. `regular-close` only when timestamped at/after 15:30 IST on the session date (use the NSE closing price, not the last traded price, where they differ).
- `verified: true` only when two independent sources agree within 0.1%.
- Special sessions (Muhurat, Budget-day Sundays) are listed in `config.json` → `specialSessions`; the report labels them.
- History = split/bonus-adjusted daily closes. Never interpolate missing data.

## Corporate actions (India specifics)

- **Bonus** a:b → `ratio = (a + b) / b` (1:1 → 2; 3:2 → 2.5). **Split** face value F→f → `ratio = F / f`.
- **Demerger:** `ratio` = new-company shares per parent share; `costShare` = fraction of the original cost of acquisition the company says to allocate to the new entity (it publishes this for tax purposes). If no ratio is published, omit `costShare` (the report then shows the child's cost as unavailable).
- **Merger / share swap:** `type: "merger"`, `newTicker`, `ratio` = new shares per old share (e.g. HDFC → HDFC Bank 42/25 = 1.68).
- Use the record/ex-date from the exchange filing; link it in `source`.

## Materiality filter

Include: quarterly results and guidance, board outcomes (fund-raise, buyback, dividend, bonus, split, M&A), order wins (with size relative to revenue), management changes, promoter stake changes and pledges, bulk/block deals, credit-rating actions, SEBI/RBI/regulator actions, tax or duty changes (cigarette taxes, GST rates), tariff orders, brokerage estimate changes from a named house, competitive moves, index inclusion/exclusion, unusual price/volume moves.
Exclude: generic market wraps, unsourced price targets, recycled stories, politics without an economic channel.

## How each development is written (Street Read style)

- `context` — what the business is, who pays it and how it makes money, in 1–2 sentences, so a reader who has never heard of the company follows.
- `fact` — what happened, in time order, with the one or two numbers that matter, each explained in the same sentence.
- `marketReaction` — observed price/volume response, session-labelled.
- `mechanism` — the causal chain to revenue, margins, cash flow, risk or the multiple ("repo cut → external-benchmark loans reprice first → NIM compresses until deposits reprice").
- `interpretation` and `view` — a first-person stance the recipient could defend, plus the one thing to watch next; `against` = the strongest counter-argument.
- Writing: mostly short active sentences (8–18 words, never over 28), one idea per sentence, keep the real terms (NIM, CASA, EBITDA margin, order book, OFS, QIP) and explain each once. No "not just X but Y", no inflated words (pivotal, robust, landmark, unprecedented), no vague "experts say".

## Thesis scoring (implemented in code)

- `unit: "pct"` → percentage points; other units → % difference. `higherIsBetter: false` for metrics like GNPA, credit cost, cost-to-income.
- MET ≥ −2% (−0.5pp); MISSED to −10% (−2pp); MAJOR MISS beyond. INVALIDATED when a recipient criterion is breached (flagged for confirmation). Status from business results only.
- Match `actuals` to forecasts by identical `metric` + `period`. Use the same basis as the forecast: standalone vs consolidated, reported vs adjusted for exceptional items. If bases differ, do not score; add an `issuesToReview` note.

## Results season

- Board-meeting intimations give results dates: `confirmed` only from the exchange intimation.
- Consensus only with a named source and date; otherwise omit (report shows "not verified").
- Banks: NII, NIM, advances and deposit growth, CASA, GNPA/NNPA, slippages, credit cost, PCR, CET1. Non-financials: revenue, EBITDA and margin, PAT, EPS, volume growth, segment results, net debt/cash.
- `callTakeaways` only from a transcript or recording actually accessed; paraphrase; never invent quotes.

## Macro (only what moves holdings)

RBI repo rate / stance / liquidity (banks, NBFCs, rate-sensitives, utilities as bond proxies), CPI and food inflation, IIP and GDP, INR/USD (exporters, importers, crude), Brent crude (OMCs, paints, FMCG input costs, auto), FII/DII flows, GST collections and rate changes, Union Budget and excise/cess (cigarettes), monsoon and rural demand (FMCG, tractors, two-wheelers), US Fed and bond yields (FII flows), commodity prices (steel, aluminium, PET resin, sugar). For each: affected holdings/sectors, direction, mechanism.

## Decision review

For every holding: what changed; thesis stronger/weaker; does valuation (P/E, P/B for banks, EV/EBITDA) need reassessment; are forecast assumptions defensible; what analysis would justify maintaining / reducing / increasing exposure; which events (results date, policy meeting, record dates) could change the view. Scenarios state assumptions and are labelled `[SCENARIO]`. Never phrase as an instruction.
