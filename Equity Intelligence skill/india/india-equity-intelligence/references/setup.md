# Setup and activation (India)

## 1. Install
- Claude desktop app / Claude Code: unzip so `SKILL.md` is at `~/.claude/skills/india-equity-intelligence/SKILL.md`.
- Needs Windows PowerShell 5.1 (built into Windows) or PowerShell 7 (`pwsh`) on macOS/Linux. No API keys.
- Verify: `powershell -NoProfile -ExecutionPolicy Bypass -File ~/.claude/skills/india-equity-intelligence/tests/Run-Tests.ps1` → all pass (synthetic data only).

## 2. Data location
Default `~/.india-equity-intelligence` (per user account). Override with env `IEI_DATA_DIR`. The skill folder never holds portfolio data.

## 3. Supply holdings once
"Set up my Indian portfolio" + names/symbols, a broker holdings screenshot or CSV/XLSX export. Names alone are enough; add quantity and average cost later for returns and weights. Never share broker logins, PAN or OTPs.

## 4. Scheduled task
Scheduler uses local time; `iei.ps1 cron-hint` prints it. IST machine: `30 18 * * 1-5`. Holidays, weekends, Muhurat/Budget special sessions and missed days are handled by the gate (a weekend special session is reported as a catch-up on Monday). The app must be open; missed runs fire on next launch. Prompt: `references/scheduled-task-prompt.md`.

## 5. Yearly maintenance
NSE publishes next year's holiday list in December (circular NSE/CMTR/...). Add it to `config.json` → `nseHolidays."<year>"` (list of `{date, name}`) and add Muhurat/Budget sessions to `specialSessions` once timings are announced. Until then the gate warns and the run detects closures from the Nifty 50 (`mark-holiday`).

## 6. Optional
- `externalAlertChannels` for alert lines (only with recipient authorisation in chat).
- Thresholds: `alertThresholds`, `thesisTolerances`, `sectorBenchmarks` / `benchmarkNames`.

## Limits
- Prices come from Yahoo Finance's public chart endpoint (unofficial, may rate-limit); every close is cross-checked before being marked verified.
- NSE's own website blocks most automated fetches; filings are read through the browser/search during research.
- Consensus estimates and concall transcripts are often paywalled; unverifiable items are omitted, never estimated.
