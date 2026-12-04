"""python -m claude summary   (run from _shared): Claude spend per agent, today and this month, vs the cap."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claudekit  # noqa: E402

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "summary"
    if cmd == "summary":
        claudekit.print_summary()
    else:
        print("usage: python -m claude summary")
        sys.exit(2)
