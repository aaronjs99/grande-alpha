"""What the real judge says about moments of the made-up engine: the arguments of phone_view.view as JSON in, its answers out."""

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from build import load_engine


def main() -> None:
    load_engine()
    from grande_alpha.execution.check_words import said
    from grande_alpha.interfaces.phone_view import for_phone, view

    answers = []
    for status, last, day, device, known in json.load(sys.stdin):
        for check in day["checks"]:
            check["said"] = said(check)
        seen = datetime.fromisoformat(known["seen"]) if known.get("seen") else None
        answers.append(view(status, last, day, device, now=datetime.fromisoformat(known["now"]), stopped=known["stopped"], seen=seen))
    print(for_phone(json.dumps(answers, default=datetime.isoformat)))


if __name__ == "__main__":
    main()
