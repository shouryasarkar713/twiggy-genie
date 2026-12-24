"""Apply the current refusal wording check to a saved report's transcripts, so runs made with an
older scorer can be compared fairly. Only that one check is recomputed; nothing else changes.

    python -m evals.rescore evals/reports/llm_initial_intents.json
    python -m evals.rescore evals/reports/claude_haiku_5_5_medium/full_...   # a run folder: writes rescored_v<N>.json

The original report is never changed."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .run import EVAL_VERSION, says_unavailable

CHECKS = ("did not say it cannot serve the request", "request cannot be satisfied but Genie did not say so",
          "did not say the requested dish is unavailable")

def rescore_folder(folder: Path) -> None:
    changed, passed, total = [], 0, 0
    for path in sorted((folder / "cases").glob("*.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        failures = result["failures"]
        said = says_unavailable(" ".join(t["reply"] for t in result.get("transcript", [])))
        if said:
            failures = [f for f in failures if not f.endswith(CHECKS) and "did not clearly refuse" not in f]
        total += 1
        passed += not failures
        if not failures and not result["passed"]:
            changed.append(f"{result['suite']}:{result['case']}")
    before = json.loads((folder / "report.json").read_text(encoding="utf-8"))["summary"]["passed"]
    out = {"eval_version": EVAL_VERSION, "original_passed": before, "rescored_passed": passed, "total": total,
           "changed_by_scorer_only": changed}
    (folder / f"rescored_v{EVAL_VERSION}.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


for name in sys.argv[1:]:
    if Path(name).is_dir():
        rescore_folder(Path(name))
        continue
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
