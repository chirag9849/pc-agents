# Scheduled task prompt (copy into the scheduler)

Task id: `us-portfolio-daily-intelligence` · Schedule: output of `uei.ps1 cron-hint` (local time).
Replace `~` with the absolute home path on Windows (`powershell -File` does not expand `~`).

```
Run the US PORTFOLIO DAILY INTELLIGENCE report using the us-equity-intelligence skill.

1. Read the skill's SKILL.md (at ~/.claude/skills/us-equity-intelligence/SKILL.md) and follow "Mode 2 - Scheduled daily run" exactly, including the hard rules.
2. The CLI is: powershell -NoProfile -ExecutionPolicy Bypass -File "~/.claude/skills/us-equity-intelligence/scripts/uei.ps1" <command>   (pwsh on macOS/Linux). Data directory: default (~/.us-equity-intelligence) unless UEI_DATA_DIR is set.
3. Start with `decide`. If it says skip, reply with a single line (reason + next report due) and stop. On a holiday, return the holiday notice and stop.
4. Otherwise: `prefill`, then research every holding per references/research-protocol.md (SEC filings, investor-relations releases, earnings, reputable financial press, macro), complete the bundle (developments in the Street Read arc: context, fact, mechanism, view), run `lint -Bundle <bundle path>` and fix the listed writing problems until clean, then run `run -Bundle <bundle path>`.
5. Return the full generated report markdown (sections A-I) as this task's result. Do not send it anywhere else unless config.json lists an authorised external alert channel.
Never request credentials, never connect to brokerage accounts, never place orders, never invent numbers, and label every price with its session and timestamp.
```
