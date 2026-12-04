# Changelog

## v0.4.0 - 2026-12-04
- Orchestrator: the "needs you" list on the homepage is ordered by what you act on and what you ignore (`_shared/learn/rank.py`), with a one-line reason per item. On by default; `[learn] rank = false` in the Orchestrator's `config.toml` turns it off.
- Equity: an optional quieter mode behind one setting, `"rule45"` in `config.json` (off by default, so nothing changes unless you turn it on): news pings only when the news changes a stock's thesis, and per-stock digests instead. The research read's answer length is a setting (default 4500).
- Equity: web searches are capped per call, never retried, and counted in the budget.
- Guardian: `python tests/lean_report.py` ends with a verdict line (switch on, keep shadow, or too early) for the shorter mail prompt.
- Flow watchdog: the empty-paid-call alarm ends once the call works twice in a row again.
- README: the test list names `_shared/flow`.

## v0.3.0 - 2026-12-04
- Flow watchdog (`_shared/flow`): agents count each stage of their work (mail read, mail judged, headline judged...), and the Orchestrator opens one health incident when a flow stops while the service still answers. Counts only, never a subject, sender or ticker. On by default; `_shared/flow/data/config.json` with `{"enabled": false}` turns it off. `python _shared/flow/trial.py` reviews the alarms.
- Guardian: a shorter task list per mail call (`[claude] lean_prompt`). The default "shadow" only measures, for free, how often the short list would have held the right task, and still sends the full list; `python tests/lean_report.py` prints the numbers. "on" sends the short list, "off" turns it off.
- Guardian: mail triage and Outlook reading fixes.

## v0.2.0 - 2026-12-03
- A website of your own (optional): `_shared/cloud` deploys the homepage and agent pages to your Cloudflare account with `deploy_friend.py`. Visitors see masked copies; you sign in to see the details. `deploy_friend.py --help` prints the usage.
- Add your own agent: `_template` and `python -m suitekit add <id> "<title>"`. Added agents get a homepage card, a dial ring and the right "N of M agents active" count.
- Safety: every agent refuses requests that another website sends through your browser (a foreign Origin or Host header gets 403).
- Guardian demo: the day dial shows the made-up day's pings, the badge says "Made-up day", and a busy port gives a plain message.
- The event ledger skips a damaged line instead of stopping the dial, the agents and the site publisher.
- The Orchestrator's health checks work on Linux and macOS, check the site you set up (not a fixed address), and show agents you paused as "paused".
- Equity: a name Yahoo cannot search is "not found", not an outage; the page says "1 stock".
- The site setup refuses a password the sign-in page would always refuse (over 200 characters).
- Tests run on a fresh clone with made-up fixtures, and GitHub Actions runs them on every push.
- Removed personal details from test fixtures and docs.
- New guide `docs/own-site.md`: your own agents site step by step, what it needs (Node.js 20+, a free Cloudflare account), keeping it up to date, and removing it.
- The site build now writes a 404 page, so a wrong address no longer shows a blank page.
- A local page opened from another device on your network may call the agent it came from; other origins are still refused.
- Docs point to the code that holds each contract, instead of notes that are not in this repo.
- README: screenshots, a one-minute try-it block, your own site, adding an agent, and uninstall steps.

## v0.1.0 - 2026-12-02
- First public version.
- Outlook and Tasks Guardian (agent 01, dashboard on port 8781): reads Outlook mail and calendar, follows Google Tasks, books time blocks, sends digests and pings.
- Equity Intelligence (agent 04, port 8784): India and US watchlists, news, theses and daily reports.
- Orchestrator (agent 00, port 8780): the homepage and day dial. It shows only the agents whose folders are present.
- Shared pieces: the Sui design kit, the event ledger, the Claude wrapper with spending caps, a learning module, and the Portal Bridge browser extension for Outlook on the web.
- College mail details (domain, placement office, LMS and timetable senders) are optional settings in the Guardian's `config.toml`.
