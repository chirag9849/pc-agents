"""Outlook & Tasks Guardian — sub-agent 01 of the orchestrator.

Watches Outlook (work M365, via Microsoft Graph) and Google Tasks, triages new mail with
Claude, keeps one deduplicated task register, books focus blocks in the Outlook calendar
and nudges through a Sui pop-up, ntfy (phone) and email digests. All times Asia/Kolkata.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # the skill folder
DATA = ROOT / "data"
UI = ROOT / "ui"
SHARED = ROOT.parent / "_shared"                       # Sub-Agents/_shared (Sui kit)
__version__ = "0.1.0"
