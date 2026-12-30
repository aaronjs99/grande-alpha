"""Whether build.py refuses everything that the oldest web view of the app does not know, and whether dist/ is what src/ gives now.
Snippets as JSON in, {"style": [...], "script": [...]}; out comes what is wrong, as sentences."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build


def refused(text: str, kind: str) -> bool:
    try:
        build.refuse_too_new(text, kind, "snippet")
    except SystemExit:
        return True
    return False


def main() -> None:
    snippets, wrong = json.load(sys.stdin), []
    for kind, texts in snippets.items():
        wrong += [f"build.py lets {text} pass" for text in texts if not refused(text, kind)]
        wrong += [f"no snippet tries {what}" for pattern, what in build.TOO_NEW[kind].items() if not any(re.search(pattern, text) for text in texts)]
    for target, names in build.PAGES.items():
        if (build.HERE / "dist" / target).read_text(encoding="utf-8") != build.page(*names):
            wrong.append(f"dist/{target} is not what src/ gives; run build.py")
    print(json.dumps(wrong))


if __name__ == "__main__":
    main()
