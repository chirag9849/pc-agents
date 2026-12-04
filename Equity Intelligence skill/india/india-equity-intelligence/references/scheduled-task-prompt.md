# Scheduled task prompt (India)

Task id `india-portfolio-daily-intelligence` · schedule from `iei.ps1 cron-hint` (IST machine: `30 18 * * 1-5`). On Windows replace `~` with the absolute home path.

```
Run the INDIA PORTFOLIO DAILY INTELLIGENCE report using the india-equity-intelligence skill.
1. Read ~/.claude/skills/india-equity-intelligence/SKILL.md and follow "Mode 2 - Scheduled daily run" and all hard rules.
2. CLI: powershell -NoProfile -ExecutionPolicy Bypass -File "~/.claude/skills/india-equity-intelligence/scripts/iei.ps1" <command>. Data directory: default (~/.india-equity-intelligence).
3. `decide`: skip -> one line and stop; holiday-notice -> return the notice and stop.
4. `prefill`, research every holding per references/research-protocol.md, complete the bundle, `run -Bundle <path>`.
5. Return the full report markdown (sections A-I) and the file path. No external sending unless config.json lists an authorised channel.
Never request credentials, never connect to broker/demat accounts, never place orders, never invent numbers; label every price with session and IST timestamp.
```
