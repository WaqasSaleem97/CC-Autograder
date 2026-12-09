#!/usr/bin/env python3
"""Lab 10 evidence adapters; the shared file, identity and scoring rules still apply."""
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import evidence_grader as grader


COMPOSE_COMMAND = re.compile(
    r"^([ \t]*(?:[^\r\n]{0,155}?[$#%§¢][ \t]*)?(?:sudo[ \t]+)?)"
    r"d[oe]cker(?:[ \t]+|-)(?:compose|conpose|campose)"
    r"(?=[ \t]+(?:ps|down|logs)\b)", re.I | re.M,
)
TASK_SERVICE = re.compile(
    r"(?<![a-z0-9_-])task([2456])¥?[-_–—]+[ \t]*"
    r"(web|redis|db|wordpress)[ \t]*[-_–—][ \t]*([1-9][0-9]*)(?![\w-])", re.I,
)
DOWN_ROW = re.compile(
    r"^[ \t]*(?:[vVyYwWJflPlI1¥✓✔√⠿⠋/+>#~©&|\[\]‘’“”@\\]{1,3}[ \t]*)?"
    r"(Container|Volume)[ \t]+([a-z0-9_.-]+(?:[ \t]+[a-z0-9_.-]+){0,4})"
    r"[ \t]+(Removed)\b", re.I | re.M,
)
PS_NAME = re.compile(
    r"^([ \t]*)(?:[iIl|][ \t]*)?"
    r"(ubuntu[ _]+container|nginx[ _]+container|task[2456]-(?:web|redis|db|wordpress)-[1-9][0-9]*"
    r"|mongo(?:[ \t]*[-–—][ \t]*express|db)?|my[ \t]*[-–—~]+[ \t]*app)"
    r"(?=[ \t]+[^\r\n]{1,370}\bUp[ \t]+(?:[0-9]+|About\b|Less\b))",
    re.I | re.M,
)
COMMAND_BOUNDARY = re.compile(
    r"^[ \t]*(?:[^\r\n]{0,155}?[$#%][ \t]*\S|(?:docker(?:-compose)?|cat|echo|ls)[ \t]+)",
    re.I,
)
BROWSER_IP = re.compile(
    r"^([^\r\n]{0,65}(?:\bnot[ \t]*secure|https?://)[ \t]*)"
    r"(?<![\w.])([0-9]{1,3}(?:[ \t]*[.,][ \t]*[0-9]{1,3}){3})"
    r"(?=[ \t]*(?::[ \t]*[0-9]|/wp[-–—]admin\b))", re.I | re.M,
)
IDENTITY_PROBLEM = "registered GitHub username@ubuntu prompt not detected"


def normalize_removed_row(match):
    kind, resource, status = match.groups()
    original = match[0]
    resource = resource.casefold().rstrip(".")
    if kind.casefold() == "volume":
        resource = re.sub(
            r"^(?:(task6)[_ \t]+)?(wp|db)[_ \t]+data$",
            lambda m: "_".join(p for p in m.groups() if p) + "_data", resource,
        )
        resource = re.sub(
            r"^(nodejs-app-staging)[_ \t]+mongo[ \t]*[-–—][ \t]*data$",
            r"\1_mongo-data", resource,
        )
    if not re.fullmatch(r"[a-z0-9_.-]+", resource):
        return original
    return f"{kind} {resource} {status}"


def normalize_ocr(filename, text):
    """Repair common OCR layout glitches without supplying missing evidence."""
    ps_check = filename.endswith("_compose_ps.png")
    cleanup_check = filename.endswith(("_compose_down.png", "_compose_down_volumes.png"))
    if ps_check or cleanup_check or filename == "task7_compose_logs.png":
        text = COMPOSE_COMMAND.sub(
            lambda m: m[1].replace("§", "$").replace("¢", "$") + "docker compose", text,
        )
        text = re.sub(r"[–—]-?(?=(?:volumes|tail|follow|all)\b)", "--", text)
        text = re.sub(r"[–—]-?(?=v[ \t]*\r?$)", "-", text, flags=re.M)
    if ps_check or cleanup_check:
        # Retain the actual task number, service and instance, even when a
        # line cursor is read as part of the name or the dash is doubled.
        text = TASK_SERVICE.sub(r"task\1-\2-\3", text)
    if cleanup_check:
        return DOWN_ROW.sub(normalize_removed_row, text)
    if ps_check:
        return PS_NAME.sub(
            lambda m: m[1] + re.sub(r"[ \t]+", "_", re.sub(r"[ \t]*[-–—~]+[ \t]*", "-", m[2])),
            text,
        )
    if filename == "task7_compose_logs.png":
        # A structured MongoDB log includes "$date" and can be very long.
        # Those log rows are output, not shell prompts or startup proof.
        return re.sub(
            r'^[ \t]*(?:mongo(?:db)?[ \t]*\|[ \t]*)?\{[ \t]*["“]t["”]'
            r'[ \t]*:[ \t]*\{[ \t]*["“][\$§]date["”][^\r\n]*',
            "", text, flags=re.I | re.M,
        )
    if filename in ("task1_compose_yaml.png", "task5_compose_files.png"):
        text = re.sub(
            r"^([ \t]*(?:\d+[ \t|:]+)?)(container|depends)[ _\t]+(name|on)(?=[ \t]*:)",
            r"\1\2_\3", text, flags=re.I | re.M,
        )
        return re.sub(
            r"^[ \t]*==>[ \t]*(infra|compose)[ \t]*\.[ \t]*(ya?ml)[ \t]*<==[ \t]*$",
            r"\1.\2", text, flags=re.I | re.M,
        )
    if filename.endswith("_webpage.png") or filename in ("task5_counter_page.png", "task6_wordpress_dashboard.png"):
        return BROWSER_IP.sub(lambda m: m[1] + re.sub(r"[ \t]*[.,][ \t]*", ".", m[2]), text)
    return text


def same_row_ps_evidence(criterion, text, problems):
    """A recovered ps check must show each missed service's own status/ports."""
    command, *services = criterion["required"]
    missed = {rule["label"]: rule["pattern"] for rule in services
              if rule["label"] + " not detected" in problems}
    if not missed:
        return True
    candidates = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if not re.search(command["pattern"], line, re.I):
            continue
        for row in lines[index + 1:index + 27]:
            if COMMAND_BOUNDARY.search(row):
                break
            candidates.append(line + "\n" + row)
    return all(any(re.search(pattern, candidate, re.I | re.M) for candidate in candidates)
               for pattern in missed.values())


class CounterEvidence:
    """Reuse the shared checks, then compare each submission's two visit counts."""

    def __init__(self, evidence_problems):
        self.check = evidence_problems
        self.first_counts = set()

    def __call__(self, criterion, text, username):
        problems = self.check(criterion, text, username)
        name = criterion["filename"]
        if (problems and IDENTITY_PROBLEM not in problems
                and all(problem.endswith(" not detected") for problem in problems)):
            normalized = normalize_ocr(name, text)
            if (normalized != text and not self.check(criterion, normalized, username)
                    and (not name.endswith("_compose_ps.png")
                         or same_row_ps_evidence(criterion, normalized, problems))):
                problems = []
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
