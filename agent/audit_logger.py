
import json
from pathlib import Path
from datetime import datetime, timezone


AUDIT_FILE = Path("data/audit/audit.jsonl")


def log_event(event, details):

    AUDIT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "details": details
    }

    with AUDIT_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")

    print(f"[AUDIT] Recorded event: {event}")
