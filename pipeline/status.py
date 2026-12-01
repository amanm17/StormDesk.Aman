"""Write public/data/refresh_status.json after every scheduled run, pass or fail.

The site reads this file to warn when the numbers on screen are older than they should be.
Usage: python -m pipeline.status <success|failure|cancelled> [run_url]
"""
from __future__ import annotations

import json
import sys

from .common import PUBLIC_DATA, now_iso

PATH = PUBLIC_DATA / "refresh_status.json"


def main(outcome: str, run_url: str = "") -> dict:
    old = json.loads(PATH.read_text()) if PATH.exists() else {}
    ok = outcome == "success"
    status = {
        "last_attempt": now_iso(),
        "last_outcome": outcome,
        "last_success": now_iso() if ok else old.get("last_success"),
        "consecutive_failures": 0 if ok else int(old.get("consecutive_failures", 0)) + 1,
        "run_url": run_url or old.get("run_url"),
        "expected_interval_hours": 6,
        "degraded_sources": [],
    }
    health = PUBLIC_DATA / "data_health.json"
    if ok and health.exists():
        h = json.loads(health.read_text())
        status["degraded_sources"] = [s["label"] for s in h.get("sources", [])
                                      if s.get("status") in ("failed", "stale")]
    PATH.write_text(json.dumps(status, indent=1))
    return status


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1] if len(sys.argv) > 1 else "success",
                          sys.argv[2] if len(sys.argv) > 2 else "")))
