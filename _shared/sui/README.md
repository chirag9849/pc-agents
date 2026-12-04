# Sui — the look of every sub-agent

design note: every sub-agent app uses the same theme as Jarvis's **second island
theme, "Sui"** (the Jarvis project (`jarvis/island.py`), from the Sui brand identity on Behance).
Link the kit; don't copy or fork the colours.

```html
<link rel="stylesheet" href="/_shared/sui/sui.css">
<script src="/_shared/sui/sui.js"></script>
```
Each sub-agent's local server maps `/_shared/` to this folder (see the Guardian's `server.py`).

## Rules
- **Black, not grey.** Page `#020306`, panels `#06080e` with a 1 px `#283450` outline, 5 px corners (blocky).
- **Blue means the agent.** Electric blue `#1e6cff` for what the agent did or will do (blocks, chips, the tag triangle). Warn `#ff7050` for at-risk or overdue items, red `#ff4848` only for refusals and failures.
- **Gradients are stepped**, never smooth: 7 flat bands black → navy → blue → white (`.sui-stepped`, `SUI.ramp`).
- **Texture:** fine dot grid (`.sui-dots`), grain (`body.sui-grain`), and sliding block rows in the header (`SUI.blocks(canvas)`). One motion area per screen, and none under text.
- **Type:** Segoe UI Light for content. Consolas uppercase for labels, times and buttons (`.sui-label`, `.sui-btn`). Status uses the white tag with a blue triangle (`.sui-tag`).
- **Meter:** four stepped bars (`.sui-meter`, `.run` animates) where Jarvis shows its orb.
- **Results:** the diagonal blue streak (`SUI.streak(el)`) when new data lands.
- Respect `prefers-reduced-motion`. Mobile: one column, 16 px gutters.

## Ports
Sub-agent NN serves its dashboard on `127.0.0.1:87NN` (01 → 8781) and its demo on `87(NN+10)`
(01 → 8791). 8766 belongs to Jarvis's whisper-server.

## Pop-ups
Windows notifications are a Sui island (black, tag, light text, stepped blocks on the right,
mono action labels) at the bottom right, because Jarvis's island owns the bottom centre. Reference:
`Outlook and Tasks Guardian skill/guardian/popup.py`.

## Agent pages (2026-11-22, a design rule)
Every agent page uses `workspace.css` (after `sui.css`): a calm header with one summary line, a jump bar that never
hides, boxes of lists on the left, the selected item in full on the right, one-click actions with a 5 s undo, an
inline note box, colour only for meaning (warn = late/urgent, light Sui blue = planned by an agent). Pattern and
reference: Guardian's `ui/`. Placement and Academic are portals (pick a role / course on the left,
its page on the right). The homepage (Orchestrator) keeps the older showcase design for everyone (2026-11-22 evening: boxes beside the dial, 1840 px wide).
Pages are sized for a 1920x1080 screen: `.v2` max 1840 px, 1 column under 860 px. `owner.js` adds
the site's Sign in; `sui.js` has `SUI.text` / `SUI.locked` to blur masked values for visitors.
