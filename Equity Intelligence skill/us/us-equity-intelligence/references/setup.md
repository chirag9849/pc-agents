# Setup and activation (recipient side)

## 1. Install the skill
- Claude Code / desktop app: unzip so that `SKILL.md` sits at `~/.claude/skills/us-equity-intelligence/SKILL.md`.
- Requirements: Windows PowerShell 5.1 (built into Windows) or PowerShell 7 (`pwsh`) on macOS/Linux. No other runtime, no API keys.
- Verify: `powershell -NoProfile -ExecutionPolicy Bypass -File ~/.claude/skills/us-equity-intelligence/tests/Run-Tests.ps1` → all tests pass (synthetic data only).

## 2. Choose the data location
Default `~/.us-equity-intelligence` (inside the user profile, readable only by that OS account by default). To use another folder set the environment variable `UEI_DATA_DIR`. Keep this folder out of shared/synced drives unless the recipient wants that. Nothing in the skill folder contains portfolio data, so the skill can be updated or re-shared safely.

## 3. Supply the portfolio once
In a Claude session: "Set up my US portfolio" and paste a table, attach a CSV/XLSX, list holdings in plain language, or attach a broker screenshot. Tickers alone are enough to start. Then (optional) add theses and dated forecasts. No logins or account numbers are ever needed.

## 4. Create the scheduled task
The desktop app's scheduler uses the computer's **local** time. Run `uei.ps1 cron-hint` to get the right expression:

| Machine time zone | Cron (local) |
|---|---|
| America/New_York | `30 18 * * 1-5` |
| India (IST) | `0 4,5 * * 2-6` |
| UK | `30 22,23 * * 1-5` |
| Other | output of `cron-hint` |

Two firing times are normal: the gate (`decide`) runs exactly one report per US session, skips weekends, sends a short notice on NYSE holidays, and catches up a missed session. Use the prompt in `references/scheduled-task-prompt.md`. Scheduled tasks run while the Claude app is open; if it is closed at the due time, the run happens on next launch (the report is then labelled catch-up if a session was missed).

## 5. Optional
- **SEC identity validation:** SEC requires automated clients to send a contact email. If the recipient agrees, set `"secUserAgent": "Firstname Lastname name@example.com"` in `config.json`, then `uei.ps1 sec-sync` and `verify-identity`. Otherwise identity is confirmed from IR pages/EDGAR during research.
- **External alerts:** default delivery is the scheduled-task result. To also send alert lines elsewhere, add an entry to `externalAlertChannels` (e.g. `{"type":"slack","target":"#portfolio","authorizedOn":"2026-11-19"}`) and confirm in chat; the agent uses only connectors already installed and authorised.
- **Thresholds:** `alertThresholds` (daily move %, concentration %), `thesisTolerances`, `sectorBenchmarks`, `adHocMarketClosures` (add unscheduled NYSE closures, e.g. national days of mourning).

## 6. Known limits
- Price fetcher uses Yahoo Finance's public chart endpoint (unofficial, may change or rate-limit). Every close is cross-checked by web research before being marked verified; if the endpoint fails, prices are sourced manually and gaps are reported.
- Consensus estimates and transcripts are often paywalled; when not verifiable they are omitted, never estimated.
- NYSE holiday rules are computed (all standard holidays incl. Good Friday, Juneteenth, observed-day rules, 1 PM early closes); unscheduled closures must be added to config.
