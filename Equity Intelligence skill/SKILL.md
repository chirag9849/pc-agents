---
name: equity-intelligence
description: Sub-agent 04. Watches NSE and US stocks (tickers only), pings only news that changes a stock's thesis through the Guardian hub, and sends one analyst digest per stock at its own time of day once a design rule is switched on (a design rule, 2026-12-02: built, behind the `rule45` switch, off until the owner's PC sets it; until then the pings work as before).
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
  (`fast_model`, Haiku 5.5, structured output), which judges whether each directly changes valuation.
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
  its first price check. Visitors' copy has neither his position nor his thesis (22 Dec 2026; `hide_holdings` in redact.py). No analyst consensus is fetched (Yahoo's quoteSummary needs a crumb): "what research says" fills
  from headlines that name a broker, as for every stock.

## Remove a stock, buy more, sell some (2026-12-13, owner: "why is there no delete button ... add and subtract positions and stocks entirely")
- Actions `removestock`, `restorestock` and `position` {op: buy|sell, qty, price, date, remove?} on `stock:<TICKER>`
  (contract: `_shared/OWNER_ACTIONS.md` section 12; code `core.stock_act`, tests `tests/test_stock_controls.py`). Tracking
  records only: no money moves. A removed stock is archived (config.json `removed`, with its thesis), not deleted, and
  can be added back from the page's folded "Removed" list. Buy = weighted average; sell = quantity down, average
  unchanged, sales kept in `position.sales`; selling all keeps a watch (qty 0) unless he also removes it; selling more
  than held, or with no quantity recorded, is refused. /api/state gains `removed` and `results` (owner only: the site
  drops both for visitors).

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
  (`aliases`, `title_aliases`, `exclude`, `context` per stock in config.json). A short or ordinary name (a ticker,
  one word, only the start of the full name) also needs a business word in the headline (`BUSINESS`) and none of the known other
  uses (`OTHER_USE`); `public_state` hides older stored rows the same way. `junk()` never drops a headline that reports
  a company event. `same_story()` never matches two different event kinds. Over-budget items wait for the next cycle.
- Research (`research_scan`, every judge cycle): reputed outlet (`REPUTED`) + broker name (`BROKERS`) + rating/target
  word -> one Haiku call checked against the headline -> `research[]` entry {broker, rating, target, kind, prev_target,
  prev_rating, date, added, source, url, by:"agent"}; a rating change or 10%+ target change by a `MAJOR` broker pings once.
- `stocks[].view` (`position_view`): {stance, why, shaky:[{text, source, url, date}], expected_return:{pct, target,
  currency, basis, source, date, url}, updated, basis}. Decision support, not advice.
- Page (ui/eq.js): list columns PRICE / 1D / 7D / 1M with a legend; stock detail = My position now (stance, why, shaky,
  expected return, his holding) -> Latest research and News folds (newest 3, Show all) -> "Why I own it" closed fold.

## A design rule (2026-12-02): thesis pings, one analyst digest per stock, research reader
Owner: "It should act more like an analyst who has given me some sort of thesis and an analysis of the stock, based
on the news, macro trends, and all that, instead of just a news repeater." Earlier sections above that describe
pings for all big news, the 8% move ping, broker pings and the daily brief are the old behaviour; each comes back
with one config key.
- **One setting (2026-12-04, built on branch `close-misses`, not live):** a design rule is behind this switch and is on only
  from the date his PC sets `"rule45": true` (until then nothing below runs). `rule45` in config.json. false (the default, also when the key is
  missing) = the pings exactly as before a design rule (any big news, 8% move ping, broker pings, the market wrap; no
  digests, no research reads, the judge without the thesis). true = everything below. A key he sets himself
  (`live_news_pings`, `market_brief`, `move_pings`, `research_pings`, `digests`) wins over either set (`core.r45`).
- **Live pings** (`ping_worthy`, config `live_news_pings` "thesis" | "big" | "off"): the judge (Haiku) now sees each
  stock's thesis (`thesis_lines`: up to 3 reasons owned, 5 holds, 4 shaky) and marks `thesis_break`. Only material,
  fresh, non-repeat news with `thesis_break` pings at once, titled "NVDA · changes the thesis (negative)". A design rule's
  cap of 3 a day per stock still holds. "big" restores the 2026-11-20 rule.
- **Analyst digest** (`run_digests`, `write_digest`, `DG_SCHEMA`, `data/digests.json`, last 10 per stock): each stock
  has its own time (`digest_slots`): US stocks spread over 08:00 to 13:00 IST (after the US close), India stocks
  over 16:00 to 21:30 IST; config `digest_windows`, or `digest_slots` {"NVDA": "09:15"} for a fixed time. At its
  time a stock gets a digest when there is something to say (`digest_reasons`: material news since the last digest,
  a move of `move_alert_pct` today or since the last digest, new broker research or a research read, a thesis
  revision, a review he asked for) or after `digest_every_days` (3) on a market weekday; at most one a day, none
  after 23:00 IST, at most `max_digests_per_cycle` (2) per 15-minute cycle. One Claude call (`digest_model`, default
  Haiku for cost, a design rule): title with the substance, a two-line phone push, thesis status, a 3-5 sentence take, 2-5
  sourced points, analysts, macro, large move, what to watch. Title and push never carry his cost, target,
  quantity, return or a buy/sell/hold call (the ledger is public). Push: hub `kind: "digest"`, normal priority,
  phone; mutes, snoozes and done keep it on the page only. A review he asks for is served by the stock's
  next digest within about 15 minutes (`stance`, shown as "Latest review of my position").
- **Research reader** (`read_research`, `data/research_reads.json`): just before a stock's digest, at most every
  `research_read_days` (14), or 3 days after a new broker action. One Claude call with web search
  (`claudekit.request(web_search=N)`, `research_max_searches` 3, `research_max_tokens` 6000 (at 3000 the first live reads on 4 Dec 2026 were cut, paid for and lost), `research_model` default Haiku, basic search tool on
  Haiku) looks for free reports (Indian broker PDFs, Morningstar/CFRA/Zacks summaries, articles quoting a named
  broker's note). `clean_read` keeps only reports whose link the searches actually returned. Reports with
  a rating or target join `research` with `by: "web"`. Monthly limit `research_searches_month` (60, about Rs 56 of
  searches at $10 per 1,000).
- **Off by default, config brings back:** `market_brief` (the daily market wrap), `move_pings` (8% move ping),
  `research_pings` (broker pings). Large moves and broker actions are inside the digest instead.
- **Page:** stock detail adds an "Analyst digest" fold (status, title, take, points with links, analysts, macro,
  move, watch, its time) and, in "Latest research", the newest read plus a chart of analyst targets (90 days, dots)
  against today's price (line). Visitors get no blurred part: a hidden research read is left out, and the digest, the broker actions and the chart are not in their copy (22 Dec 2026).
- Tests: `tests/test_digest.py` (slots, reasons, pings, research links, the web-search pause/resume and cost,
  review, mutes, redaction). Not run live: no paid call was made.


## Assets section (2026-12-13, owner: "commodities or assets ... the right time to buy gold, these REITs ... alternate ideas")
India only; code `equity/assets.py`, state `state["assets"]` (file `data/assets.json`), page box "Assets" (`#asset-<SYMBOL>` from a ping).
- **Assets** (config.json "assets" `list`, he can edit): GOLDBEES, SILVERBEES, REITs EMBASSY, MINDSPACE, BIRET, NXST, Nifty 50 (^NSEI), Nifty 200 Momentum 30 (MOM30IETF.NS, MOMENTUM.NS if it has no series). Prices: `core.chart(sym, "2y", events=True)`, at most hourly.
- **Rules** (each on / off / not available, one line with its numbers): under the 200-day average; fall from the 52-week closing high (gold 10, silver 15, REITs 8, indices 8, momentum 10 %); gold-silver ratio (COMEX GC=F / SI=F; silver at 80 or more, gold at 65 or less); REIT yield (12 months of distributions from Yahoo / price) minus the 10-year government bond yield, on at -0.5 points or more (3+ payouts needed). Signal ON = 2 rules on (`need_rules`); OFF only after 3 days short (`off_days`).
- **10-year yield**: Trading Economics' public India page (a sentence with the yield and date; last good reading kept 7 days). No fresh reading: the REIT yield shows alone and its rule is off, said on the card. Not usable: DBnomics OECD (ends 2024), Stooq, FRED, CCIL, Investing.
- **Ping**: "SYMBOL · price signal on", one when a signal turns on (hub, a design rule mutes honoured, link `#asset-<SYMBOL>`), with one line of the case for and against; none while it stays on; first run pings nothing. A price signal is about price only and is never called a reason to buy.
- **The case for and against** (2026-12-22; replaces the web-search reading of 2026-12-13): every asset always has one, signal on or off. `equity/asset_case.py` (shape, checks, the call, store, when to read), `equity/asset_sources.py` (free evidence), file `data/asset_cases.json` (case, last 6 versions, tries, last failure). `equity/asset_cases_seed.json` holds the first cases (cloud research, 22 Dec 2026) and is used until the agent has a newer one.
  - Evidence first, free: a fixed plan of pages per kind (`PLANS`, `SYMBOL_PLANS`) plus Google News headlines from known outlets. https and planned hosts only, on every redirect; 3 MB, 25 s and 45,000 characters at most. HTML only: a PDF is a named gap (reading one would need the `pypdf` package). A page that fails is always a line under "What we could not find or check".
  - Then ONE structured `claudekit.request` per asset, no web search, page text fenced as data. Code checks every line (`build`): the quote is on the cited page; each number stands near the quote or beside the point's own words, not just somewhere on the page; no chart argument; no order to buy or sell. What fails is dropped and counted. Under two points a side or two publishers: "not enough evidence". Earlier checked points can be kept word for word for up to 180 days.
  - Paid reads start by themselves only with config `assets.research.auto_paid` true (default false, his word 22 Dec 2026: no new charges without approval). Off: the cases stay, free headlines are still checked, and the page says updates are off.
  - Read again: after 30 days (`refresh_days`), when a price signal turns on and the case is 7+ days old, or when two known outlets report an event that matters (`MATERIAL`, only while under 60% of the cap is used). One asset a pass (`per_run`).
  - A failed or thin read keeps the last good case and says the true cause (`WHY`) and when the next try is: after 6 hours, then daily, at most 3 paid tries a week per asset.
  - Money: US$2 a month for `equity_assets` is a hard limit (the smaller of `caps.json` and `cap_usd`), checked with the call's worst case (about US$0.10) before any page is fetched and again before the call. Config `research`: `case_model`, `effort`, `max_tokens`, `cap_usd` and the keys above; the older `model`, `min_days` and `trusted` are no longer read.
  - Check the sources on this PC, free: `python -m equity --check-asset-sources [SYMBOL ...] [--text]` (reached / refused / no text for each page).
- **Site** (changed 22 Dec 2026): visitors see the research on an asset too, field by field (`ASSET_CASE_KEEP`, `CARD_ASSET_KEEP` in redact.py), because it is our own reading of public sources; a field not named there stays hidden, and so does the ping's text (`redact._asset_leaf`, `public_event`).
- Tests: `tests/test_assets.py`, `test_asset_case.py`, `test_asset_sources.py` (fake prices, clock, pages, Claude, hub), `_shared/cloud/tests/test_redact_assets.py`. No paid case has been written live yet.
- **Any test here must `import _sandbox` first** (`tests/_sandbox.py`): its own data folder, no key, no network. `tests/test_sandbox.py` proves it.

## The score, and the rare chance (2026-12-22, messages 329 to 332)
The card's signal and its one figure come from code, never from a model: `equity/case.py` (tables of checks and weights at the top; no call, no network).
- **"Score", out of 100** (`strength` in the data): how much of what we check holds at today's price; never the chance of making money. Each check gives full, half or no marks; what is not known earns none and is named.
- **The word follows the number's band** (`case.BANDS`, on the page once as `BANDS` in `ui/eq.js`, a test keeps them equal): 0 to 19 Sell, 20 to 44 Reduce, 45 to 84 Hold, 85 and up Buy slowly (one company: only when every gate of the rare chance passes; until then 84 at most). Watch is a word inside the Hold band.
- **What lowers the number**: one failed key check (return, debt, cash) caps it at 64, "keep it, but don't add to it"; two, or one hard warning (`HARD`: a loss that burns cash, over 10% new shares in a year), at 44; a near miss (`just_short`) counts as half; a sum under 45 without any of these stops at 45, however high the price: price alone never says Reduce (round 7); a past figure found wrong, or an auditor who left, at 19; a price that cannot be judged or facts over 130 days past a result at 64; a price above our fair price (the middle of the three cases) lowers the most it can be in a straight line (`case.ceiling`), and earns no price marks, for every company. Rounded down, never up. A Sell must be sturdy (`case.sturdy`, every company and fund): if one figure 5% off or the worth 10% off would lift it, it is Reduce at 20, "Close to a Sell". Only the Sell has this: it is hard to undo, buying slowly in parts is forgiving.
- **No number at all**: an unknown must-pass or facts over 200 days past a result ("No signal yet"); accounts under investigation (Reduce, checks greyed, worth hidden; blocker `accounts_in_doubt` with `kind` "open"); banks, utilities, gold and silver.
- **Banks (kind `lender`) and price-regulated utilities (`regulated`)**: five figures that fit them (`five` in the sheet, limits in `case.FIVE`) give Hold or Reduce, never a Buy, plus their price against their own past average (`multiple`: over 25% above = don't add, however far).
- **A group with a lender inside** (M&M): return, debt and cash are judged without it (`use_for_checks` in the sheet), and the arm gets the bank check beside it (`lender_figures`; missing = Hold at most, weak = Reduce). A one-off paper gain is not counted as profit (ITC, 2025).
- **One window, and the present** (round 6): return and cash use the five newest full years (`case.WINDOW`), debt the last three. `case.today`: a key check that fails over its window but passes on the last full year and on the last 12 months is a half, "was weak, now passes"; the reverse is "was fine, now weak". Never a failed key check, never a pass for the rare chance. When cash fails because everything was spent, "expansion" is left out ("counted once") and the rest counts to 100.
- **How sure** (`sure`, `closes`): said only when it "could easily change": each figure 5% up and down, the worth 10%, and, with two failed key checks, a number within 2 points of a Sell. While the price waits on the other side of a line it says "Close to the line" and how many closes have passed.
- **Debt** (`c_debt`) is net debt against operating profit and interest cover; negative free cash counts only in the cash check. **Past data** (`CHANCE`): shown once, in Full research and only when a key check failed; when the closest figures disagree it says "The past gives no clear answer here". **Price in words** (`case.price_words`): one place, by distance alone. **What an estimate rests on** (`case.drives`): growth, tax, multiple, each stake with its date. Why it is not a rare chance (`not_rare`): the finding, the same main reason as the card. **Not scored** (`unscored`): the row says why.
- **What changed** (`case.changed`): the last change of the word in `data/case_log.jsonl`, else "First scored on" with its date; a change that comes only from new rules (`RULES`) says so.
- **Our own choices, from no study**: no points for the price trend in a fund table; the cap of 64 when the price cannot be judged; a worth is not used once the bad case is 97% of the middle one or more; his own reasons may turn the word towards more care; a sum alone never makes a Reduce (it stops at 45).
- **Card on top of the facts**: `card.care` moves the word only towards more care (his reason broken, his own target reached, fresh bad news); then the list shows no number and the card says what the facts alone give. `card.steady` (round 7): a word that only the price or the calendar would change waits for 10 closes in a row (`HOLD_CLOSES`) on the other side; the number stays inside the old word's band. A new result, a filed figure, an event or new rules (`RULES`) change it at once: `case.basis` marks the figures, and the last day the word stood is asked again with today's figures at that day's price. Today's price is not a close while the market is open. The word waits, the action does not: when today's checks alone would not make a "Buy slowly" card a buy, for any reason, it says "Wait" at once with that reason (`wait`: above the highest price that is still a buy, `card.buy_line`; fell too far; the whole market is in a crash; the event is over a year old), its chip is not green, and the block on top does not count it. A rare chance waits its 10 closes too, with "Close to the line ... so far none" from the first day. "What changed" gives the reason from `case_log.jsonl` (`text`).
- **Assets** have their own tables (`ASSETS`). A cheap price earns an index fund at most 10, a dear one costs nothing, the price trend earns nothing; a property trust is set against the government bond (`bonds` in `asset_facts.json`, 45 days good) and stays at 84 (one trust owns a few buildings); one failed key check caps any of them at 64, two at 44, and a low sum stops at 45, as for a company; gold and silver say "Small share only". A research lean never makes a Reduce or a Sell by itself.
- **Two lines on every card** (`card.LINES`): "If you don't own it" and "If you own it", from one small fixed set. A failed check names its years and when the next accounts could change it (`case.when`).
- **Facts**: `equity/company_facts.json` (public figures, a source on each, never what he owns; not in the public copy) and `equity/asset_facts.json` (each figure has `good_days`). A broken entry is refused whole: that company says "Not enough facts yet". New sheets: `python -m equity.case import DIR`; look: `python -m equity.case show`.
- **Court cases, inquiries, disputed bills** (round 8): every sheet carries `legal` {on, where, matters: [{kind, what, claim, owed, date, source}]}; `case.LEGAL` is the one table of what each kind costs of the "Open problem" marks (private and settled 0, official inquiry without a charge a quarter, official case or disputed official bill half, criminal charge all; official claims together under 5% of a year's profit nothing, over 50% all). The worst one counts, never the sum, and never on top of the named problem: the heavier of the two. "None found" shows only with the day and the places searched, and goes to "not searched" after `STALE_DAYS`. The list is in Full research on every card. A new matter goes into the sheet by hand. Round 9: each bill counts once. A settled or final bill is money owed: `owed` (0 when paid) comes off the worth as `worth.bills_off` {amount, per_share, what} and costs no marks; one disputed or under appeal is a `claim`, costs marks and stays in the worth. `case.problems` refuses a sheet that breaks this. Only claims on the group itself count towards the size.
- **Worth, one rule for all** (round 8): old growth from the last full year that ended by 31 March 2020; three years of regular dividends in the middle and good case; a yearly rate 5 points above a safe government bond in the money of the sums (`case.RATES`: dollars 10%, rupees 12%). The sheet's `worth.inputs` keeps the figures before round 8.
- **Round 9** (22 Dec 2026): `worth.assume.basis` / `multiple.basis` say whether an average multiple is on past-year ("past") or next-year ("next") figures; `case.beside` puts a few words beside the number of a Hold, by rule from its own parts; one government bond yield (the newer of the daily reading and `bonds`) for the payout check and the price rule; `answered` in `asset_facts.json` shows the answer to a research gap a check has closed; index levels are in points; a sentence that names our fair price carries `own` and shows as "Our estimate, using figures from". What expires when: DESIGN.md section 13.
- **On the card** (round 8): a dear company that says "Keep it" gives one line why (`card.WHY_KEEP`); under the bar only the tapped check, what explains the number is under "About the score" in Full research, "Could easily change" too (only a wait of 10 closes stays on the card); forecasts stand below the signs; "What changed" starts with the sheet's `news`; "Before you act" once per page. A fund's record check glides between half and full marks (`case.SOFT`).
- **Rare chance block** on top: names that pass every gate, else the closest two with one line why each stops and one line what would change it (a sheet's `short`, used only while code finds the same gate), no figure. A wider search goes in with `python -m equity.case search DIR 2026-12-22 ADBE INFY` (closest first); it counts for 45 days, and its names get no card.
- **Record**: every score with its marks and price goes to `data/case_log.jsonl` (append only).
- **Site**: visitors see a company's case (`card.case`, `redact.CASE_KEEP`), and the block; nothing that rests on his holding, thesis or taps is in their copy, not even blurred. `redact.hide_holdings` keeps the fields in `STOCK_PUBLIC` only (twin `hideHoldings` in `_shared/cloud/src/times.js`) and gives the card the public case's own words; a new field stays out until it is listed in both. `tests/test_visitor_same.py`: the copy and the page of a stock he owns equal those of one he does not. `chance.held_back` never leaves. On a visitor's card nothing is blurred: a hidden part is left out (`dropLocked` in `ui/eq.js`).
- Tests: `tests/test_case.py`, `tests/test_card.py`, `tests/test_visitor_same.py`, `_shared/cloud/tests/test_holdings_hidden.py`, `test_redact_assets.py`. Look at the page without the service: `python3 tests/preview.py --port 8899 --view owner|visitor` (the sheets' own prices, a made-up holding, no network).
