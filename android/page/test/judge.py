"""What the real judge says about moments of the made-up engine: the arguments of phone_view.view as JSON in, its answers out.
A moment that the real engine could not hand out would prove nothing, so it is refused."""

import json
import re
import sys
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from build import load_engine


def shapes() -> tuple[set, set]:
    """The names in a real status and in a real day."""
    from grande_alpha.execution.day_records import blank_day
    from grande_alpha.execution.session_worker import SessionWorker
    from grande_alpha.execution.worker_control import WorkerControlStore

    with tempfile.TemporaryDirectory() as directory, closing(WorkerControlStore(Path(directory) / "grande_alpha.db")) as control:
        return set(SessionWorker(control, SimpleNamespace(research_status=dict)).status()), {*blank_day(), "unread"}


def main() -> None:
    load_engine()
    from grande_alpha.execution.check_words import CHECKS, REASONS, said
    from grande_alpha.interfaces.phone_view import for_phone, view

    answers, (of_status, of_day) = [], shapes()
    for number, (status, last, day, device, known) in enumerate(json.load(sys.stdin)):
        cycle, afterwards = status.get("last_cycle") or {}, {"night_order", "order_side", "order_open", "order_over", "order_unclear", "order_elsewhere"}  # Known once something was traded.
        unknown = [name for name in re.findall(r"[A-Z]+(?:_[A-Z]+)+", " ".join(cycle.get("reasons", []))) if name not in REASONS]
        if status.get("worker_reachable") is not False and set(status) - afterwards != of_status - afterwards or set(day) != of_day or cycle and cycle["status"] not in CHECKS or unknown:
            raise SystemExit(f"Moment {number} cannot happen: {sorted(set(status) ^ of_status)}, {sorted(set(day) ^ of_day)}, {cycle.get('status')}, {unknown}")
        for check in day["checks"]:
            check["said"] = said(check)
        seen = datetime.fromisoformat(known["seen"]) if known.get("seen") else None
        answers.append(view(status, last, day, device, now=datetime.fromisoformat(known["now"]), stopped=known["stopped"], seen=seen))
    print(for_phone(json.dumps(answers, default=datetime.isoformat)))


if __name__ == "__main__":
    main()
