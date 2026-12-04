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
