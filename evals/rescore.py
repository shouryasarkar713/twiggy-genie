"""Apply the current refusal wording check to a saved report's transcripts, so runs made with an
older scorer can be compared fairly. Only that one check is recomputed; nothing else changes.

    python -m evals.rescore evals/reports/llm_initial_intents.json"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .run import says_unavailable

CHECKS = ("did not say it cannot serve the request", "request cannot be satisfied but Genie did not say so",
          "did not say the requested dish is unavailable")

for name in sys.argv[1:]:
    data = json.loads(Path(name).read_text(encoding="utf-8"))
    passed, changed = 0, []
    for result in data["results"]:
        failures = result["failures"]
        if says_unavailable(" ".join(t["reply"] for t in result["transcript"])):
            failures = [f for f in failures if f not in CHECKS]
        if not failures and not result["passed"]:
            changed.append(result["id"])
        passed += not failures
    print(f"{Path(name).name}: scored {data['summary']['passed']}/{data['summary']['total']} at the time, "
          f"{passed}/{data['summary']['total']} with the current wording check (changed: {changed})")
