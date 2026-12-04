"""python -m suitekit check <suite.json or folder> ...   |   python -m suitekit add <id> "<title>" [...]   |   list"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import addagent  # noqa: E402
import contract  # noqa: E402


def main(argv):
    if argv and argv[0] == "check":
        bad = 0
        for p in argv[1:]:
            for line in contract.check_file(p):
                print(f"{p}: {line}")
                bad += 1
        return 1 if bad else 0
    return addagent.main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
