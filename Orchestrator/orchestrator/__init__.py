"""Sub-agent 00: the orchestrator. Polls every sub-agent's local service and the shared
ledger, serves /api/overview (for the homepage and Jarvis) and the homepage UI on 8780."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                      # Sub-Agents/Orchestrator
SUBAGENTS = ROOT.parent                 # Sub-Agents/
SHARED = SUBAGENTS / "_shared"
sys.path.insert(0, str(SHARED / "ledger"))
import ledger  # noqa: E402,F401

PORT, DEMO_PORT = 8780, 8790


def present_agents() -> dict:
    """ledger.AGENTS limited to the agents whose folder is next to this one (an agent.toml with that
    number). A copy that holds only some agents then shows only those on the dial, the boxes and the
    health line; on the full PC folder nothing changes. Added 2026-12-02 (public copy)."""
    import tomllib
    nums = set()
    for f in SUBAGENTS.glob("*/agent.toml"):
        try:
            nums.add(tomllib.loads(f.read_text(encoding="utf-8")).get("number"))
        except (OSError, ValueError):
            continue
    return {aid: m for aid, m in ledger.AGENTS.items() if m.get("num") in nums}


# Agents taken off the homepage and the site (design note: "remove Placement Intelligence completely from my
# website, but keep the skill"). They still run and the supervisor still watches them; they are only not shown.
HIDDEN = frozenset({"placement"})

# Agents the owner switched off on purpose (2026-11-27; design note: "Placement and Academic stay off";
# 2026-12-13: "old academic down alert should be hidden"). No "is down" alert is opened for them, an old one is
# left out of the Health line, and their chip reads "paused", never red "down".
OFF = frozenset({"placement", "academic"})


def shown_agents() -> dict:
    """present_agents() without HIDDEN: what the homepage, its health line and the site list."""
    return {aid: m for aid, m in present_agents().items() if aid not in HIDDEN}
