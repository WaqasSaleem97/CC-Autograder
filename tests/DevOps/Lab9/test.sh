#!/usr/bin/env bash
set -euo pipefail

# Usage: bash tests/DevOps/Lab9/test.sh SUBMISSION TOTAL_MARKS [GITHUB_USERNAME]
# Grade submitted evidence only. Never run student code, Docker, or Compose.
lab_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$lab_dir" "$@" <<'PY'
from pathlib import Path
import re
import sys
import unicodedata

LAB_DIR = Path(sys.argv.pop(1))
sys.path.insert(0, str(LAB_DIR.parent))
import evidence_grader as grader

original = grader.evidence_problems
FLAGS = re.IGNORECASE | re.MULTILINE
SHELL = r"^[ \t]*(?:[^\r\n]{0,150}?[$#%][ \t]*)?(?:sudo[ \t]+)?"
DOCKER = SHELL + r"docker[ \t]+"
NEXT = re.compile(
    r"^[ \t]*(?:[^\r\n]{0,135}[$#%]|(?:docker|ls|cat|echo|sudo)[ \t]+)", FLAGS
)
ERROR = re.compile(
    r"^[ \t]*(?:Error(?: response from daemon)?\b|docker:|ls:|permission denied|no such (?:file|volume))", FLAGS
)
QUOTE = r"""["']{0,2}"""


def search(pattern, value):
    return re.search(pattern, value, FLAGS)


def normalize(text, filename):
    """Repair common OCR glyphs in the lab's known commands and file names."""
    # The OCR engine occasionally reads a closing quote as a single trademark
    # glyph. Limit the fix to JSON field punctuation, before NFKC expands it.
    text = re.sub(r'(?<=\w)™(?=[ \t]*[:,}\]])', '"', text)
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans({
        "“": '"', "”": '"', "‘": "'", "’": "'", "−": "-",
    }))
    long_option = r"(?:format|name|volumes[-–—]from|quiet|eval|privileged|volume|publish|detach|filter|force|tag|rm)"
    text = re.sub(rf"(?<![\w-])(?:-[–—]|[–—]-?|--)[ \t]*(?={long_option}\b)", "--", text, flags=FLAGS)
    text = text.translate(str.maketrans({"–": "-", "—": "-"}))
    text = re.sub(rf"({SHELL})decker(?=[ \t]+(?:build|run|exec|inspect|ps|rm|volume)\b)",
                  r"\1docker", text, flags=FLAGS)
    text = re.sub(rf"({SHELL})(?:1s|is)(?=[ \t]+(?:-[a-z]+[ \t]+)?(?:~/host|/|\$HOME/))",
                  r"\1ls", text, flags=FLAGS)
    text = re.sub(r"\b(anonymous|message|test)[ \t]*\.[ \t]*txt\b",
                  r"\1.txt", text, flags=FLAGS)
    text = re.sub(r"\b(host|data|db)[ \t]*/[ \t]*(?=test\.txt|anonymous\.txt|db(?:[ \t]|$))",
                  r"\1/", text, flags=FLAGS)
    text = re.sub(r"(?<!\w)[«‹~][ \t]*/[ \t]*host\b", "~/host", text, flags=FLAGS)
    # Keep the actual Docker data root. Only collapse spacing around a segment
    # of a path known to name one of the two lab volumes.
    segment = r"[a-z0-9_.-]+(?:[ \t]+(?=[-_.])[a-z0-9_.-]+){0,3}"
    text = re.sub(rf"((?:/[ \t]*{segment}){{1,26}}"
                  r"/(?:shared|mongo)[ \t]*-[ \t]*data[ \t]*/[ \t]*_[ \t]*data)\b",
                  lambda m: re.sub(r"[ \t]+", "", m[0]), text, flags=FLAGS)
    if filename.startswith("task5_mongodb_"):
        # The published lab does not pin a Mongo image tag. A versioned
        # official image still has to show the exact mount, ports and result.
        text = re.sub(r"\bmongo[ \t]*:[ \t]*[0-9]+(?:\.[0-9]+){0,3}(?:-[a-z0-9_.-]+)?(?=[ \t]*$)",
                      "mongo", text, flags=FLAGS)
        text = re.sub(r"""(?<=:)[ \t]*["']{2}(?=Docker\b)""", ' "', text, flags=FLAGS)
        text = re.sub(r"""(?<=Docker)["']{2}(?=[ \t]*[},])""", '"', text, flags=FLAGS)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def command_output(lines, index, limit):
    for line in lines[index + 1:index + 1 + limit]:
        if NEXT.search(line):
            break
        yield line


def generated_mount(text):
    """Keep the three fields together, even when the JSON is soft-wrapped."""
    name = re.compile(rf"""\bName{QUOTE}[ \t\n]*:[ \t\n]*{QUOTE}([a-z0-9áé¢£|@./' \t\n]{{35,110}})(?=["',\n}}])""", FLAGS)
    field = re.compile(rf"\bType{QUOTE}[ \t\n]*:[ \t\n]*{QUOTE}volume(?=[\s,'\"\}}])", FLAGS)
    destination = rf"\bDestination{QUOTE}[ \t\n]*:[ \t\n]*{QUOTE}/[ \t]*myvolume[1li](?=[\s,'\"\}}])"
    for part in re.split(r"[{}]", text):
        for match in field.finditer(part):
            # Do not combine the Name or Destination of another mount with
            # this Type when OCR dropped an object brace.
            record = re.split(rf"\bType{QUOTE}[ \t\n]*:", part[match.start():match.end()+1300], maxsplit=2)[1]
            if not search(destination, record):
                continue
            value = name.search(record)
            if value is None:
                continue
            chars = "".join(value[1].split()).lower()
            if 45 <= len(chars) <= 75 and len(re.findall(r"[0-9a-f]", chars)) >= len(chars)*.79:
                return True
    return False


def container_inspected(text):
    # Also allow a student to pretty-print the same inspection output.
    command = re.compile(DOCKER + r"(?:container[ \t]+)?inspect[ \t]+container[1li](?![\w.-])", FLAGS)
    for match in command.finditer(text):
        tail = text[match.end():].split("\n", 1)[0].strip()
        if not tail or tail == "\\":
            return True
        if re.fullmatch(r"\|[ \t]*(?:jq(?:[ \t]+\.)?|python3?[ \t]+-m[ \t]+json\.tool)", tail, FLAGS):
            return True
        if search(r"^(?:--format|-f)(?:[ \t]+|=).{0,70}\bMounts\b", tail):
            return True
        if search(r"^(?:--format|-f)(?:[ \t]+|=).{0,70}\bjson\b", tail) and search(
                r"\bMounts\b", text[match.end():match.end()+150]):
            return True
    return False


def mount_listing(text, volume, files):
    # Only award the inspection when the actual reported path is listed
    # and its output contains the requested kind of file.
    vol = re.escape(volume)
    if not search(DOCKER + rf"volume[ \t]+inspect[ \t]+{vol}$", text):
        return False
    path = rf"(?P<path>/(?:[a-z0-9._-]+/){{1,26}}{vol}/_data)"
    report = rf"^[ \t]*{QUOTE}Mount[ \t]*point{QUOTE}[ \t]*:?[ \t\n]*{QUOTE}{path}/?(?=[\s,'\"\}}]|$)"
    paths = {match["path"] for match in re.finditer(report, text, FLAGS)}
    listing = re.compile(SHELL + rf"ls(?:[ \t]+-[alh]+)?[ \t]+{QUOTE}{path}/?{QUOTE}$", FLAGS)
    lines = text.splitlines()
    for index, line in enumerate(lines):
        listed = listing.fullmatch(line)
        if not listed or listed["path"] not in paths:
            continue
        output = list(command_output(lines, index, 34))
        if any(ERROR.search(part) for part in output):
            continue
        if any(search(rf"(?<![\w./-])(?:{files})(?=[ \t]|$)", part) for part in output):
            return True
    return False


def completed_prune(text):
    # A real prune can print enough deleted IDs to push the result far
    # below the confirmation. Keep the question/result in one command.
    command = re.compile(DOCKER + r"volume[ \t]+prune$", FLAGS)
    prompt = re.compile(
        r"Are[ \t]+you[ \t]+sure[ \t]+you[ \t]+want[ \t]+to[ \t]+continue[ \t]*"
        r"\?[ \t]*[\[(][yn][ \t]*/[ \t]*[yn][\])][ \t]*(?P<answer>[yn])?(?:[ \t]*$|[ \t]+)",
        FLAGS,
    )
    result = r"\bTotal[ \t]+reclaimed[ \t]+space[ \t]*:[ \t\n]*[0-9]+(?:[ \t]*\.[ \t]*[0-9]+)?[ \t]*[kmgpt]?B\b"
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if not command.match(line):
            continue
        output = "\n".join(command_output(lines, index, 160))
        confirm = prompt.search(output)
        if confirm and (confirm["answer"] == "n" or confirm["answer"] == "N" or
                        search(result, output[confirm.end():])):
            return True
    return False


def evidence_problems(check, text, username):
    failures = original(check, text, username)
    if not failures or any(not item.endswith(" not detected") for item in failures):
        return failures
    # Preserve the same identity and forbidden-evidence rules as the shared
    # grader. Text recovery never overrides a missing student prompt.
    if "registered GitHub username@ubuntu prompt not detected" in failures:
        return failures
    filename = check["filename"]
    norm = normalize(text, filename)
    if any(search(rule["pattern"], norm) for rule in check.get("forbidden", [])):
        return failures
    recovered = {rule["label"] for rule in check["required"] if search(rule["pattern"], norm)}
    if filename == "task1_volume_inspect.png":
        if container_inspected(norm):
            recovered.add("Inspect container1")
        if generated_mount(norm):
            recovered.add("Generated volume name, type volume and /myvolume1 destination in the same mount")
    if filename == "task6_shared_data_inspect.png" and mount_listing(norm, "shared-data", r"message\.txt"):
        recovered.add("Inspect shared-data, then list files at its reported Mountpoint")
    if filename == "task6_mongo_data_inspect.png" and mount_listing(
            norm, "mongo-data", r"Wired[ \t]*Tiger(?:\.(?:wt|turtle|lock))?|(?:collection|index)-[a-z0-9-]+\.wt|storage\.bson"):
        recovered.add("Inspect mongo-data, then list files at its reported Mountpoint")
    if filename == "task6_volume_prune.png" and completed_prune(norm):
        recovered.add("Prune confirmation prompt with result or explicit cancellation")
    return [item for item in failures if item.removesuffix(" not detected") not in recovered]


if __name__ == "__main__":
    grader.evidence_problems = evidence_problems
    sys.argv.insert(1, str(LAB_DIR / "criteria.json"))
    raise SystemExit(grader.main())
PY
