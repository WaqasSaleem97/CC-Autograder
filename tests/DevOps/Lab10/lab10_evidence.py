#!/usr/bin/env python3
"""Lab 10's two visit-count screenshots are graded in the rubric's order."""
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import evidence_grader as grader


class CounterEvidence:
    """Reuse the shared checks, then compare each submission's two visit counts."""

    def __init__(self, evidence_problems):
        self.check = evidence_problems
        self.first_counts = set()

    def __call__(self, criterion, text, username):
        problems = self.check(criterion, text, username)
        name = criterion["filename"]
        if name not in ("task4_counter_first_visit.png", "task4_counter_after_refresh.png"):
            return problems
        if name == "task4_counter_first_visit.png":
            self.first_counts.clear()
        if problems:
            return problems
        rule = next(rule for rule in criterion["required"] if "(?P<visits>" in rule["pattern"])
        counts = {int(m["visits"]) for m in re.finditer(rule["pattern"], text, re.I | re.M)}
        if name == "task4_counter_first_visit.png":
            self.first_counts = counts
        elif min(counts) <= max(self.first_counts, default=1):
            # Keep the two checks independently gradable when the first
            # image is missing. Ambiguous OCR is left for instructor review.
            return ["A higher visit count after the refresh was not demonstrated"]
        return problems


if __name__ == "__main__":
    grader.evidence_problems = CounterEvidence(grader.evidence_problems)
    sys.argv.insert(1, str(HERE / "criteria.json"))
    raise SystemExit(grader.main())
