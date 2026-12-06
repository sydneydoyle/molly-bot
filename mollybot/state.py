"""Bot memory, committed back to the repo by the GitHub Actions workflows."""
from __future__ import annotations

import json
from pathlib import Path

from .config import ROOT

PATH = ROOT / "data" / "state.json"
EMPTY = {
    "seen_threads": [],   # forum thread ids already processed
    "events": {},         # deadlines detected from patch notes (or approved by officers)
    "pending": {},        # detections waiting for an officer to approve/reject
    "sent": {},           # reminder key -> time sent
    "skips": [],          # content:YYYY-MM-DD skipped via the Manage workflow
    "warned": {},         # one-off leadership warnings already posted
    "officer_notes": [],  # notes saved for the weekly officer digest
    "last_digest": "",    # server-time date the digest was last posted (one per day)
}


def load(path: Path = PATH) -> dict:
    data = json.loads(path.read_text()) if path.exists() else {}
    for key, default in EMPTY.items():
        data.setdefault(key, type(default)())
    return data


def save(state: dict, path: Path = PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    state["seen_threads"] = state["seen_threads"][-500:]
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
