#!/usr/bin/env bash
set -euo pipefail

# Usage: bash tests/DevOps/Lab9/test.sh SUBMISSION TOTAL_MARKS [GITHUB_USERNAME]
# Grade submitted evidence only. Never run student code, Docker, or Compose.
lab_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$lab_dir" "$@" <<'PY'
from pathlib import Path
import os
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata

from PIL import Image, ImageFilter, ImageOps, ImageStat

LAB_DIR = Path(sys.argv.pop(1))
sys.path.insert(0, str(LAB_DIR.parent))
import evidence_grader as grader

original = grader.evidence_problems
original_ocr = grader.run_ocr
original_grade = grader.grade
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
        "“": '"', "”": '"', "‘": "'", "’": "'", "−": "-", "‐": "-", "‑": "-",
    }))
    long_option = r"(?:format|name|volumes[-–—]from|quiet|eval|privileged|volume|publish|detach|filter|force|tag|rm)"
    text = re.sub(rf"(?<![\w-])(?:-[–—]|[–—]-?|--)[ \t]*(?={long_option}\b)", "--", text, flags=FLAGS)
    text = text.translate(str.maketrans({"–": "-", "—": "-"}))
    # Both glyphs recur in screenshots where the dollar prompt is clear to a
    # person. Restrict the replacement to a command in a shell-shaped line.
    text = re.sub(r"^((?:[^\n]{0,130}[@:/][^\n]{0,30})?)[§¢]"
                  r"(?=[ \t]+(?:sudo[ \t]+)?(?:docker|ls|cat|cd|echo|exit)\b)",
                  r"\1$", text, flags=FLAGS)
    text = re.sub(rf"({SHELL})decker(?=[ \t]+(?:build|run|exec|inspect|ps|rm|volume)\b)",
                  r"\1docker", text, flags=FLAGS)
    text = re.sub(rf"({SHELL})(?:1s|is)(?=[ \t]+(?:-[a-z]+[ \t]+)?(?:~/host|/|\$HOME/))",
                  r"\1ls", text, flags=FLAGS)
    text = re.sub(r"\b(anonymous|message|test)[ \t]*\.[ \t]*txt\b",
                  r"\1.txt", text, flags=FLAGS)
    text = re.sub(r"\b(host|data|db)[ \t]*/[ \t]*(?=test\.txt|anonymous\.txt|db(?:[ \t]|$))",
                  r"\1/", text, flags=FLAGS)
    text = re.sub(r"(?<!\w)[«‹~][ \t]*/[ \t]*host\b", "~/host", text, flags=FLAGS)
    text = re.sub(r"(^[ \t]*(?:>[ \t]*)?)-{0,2}volumes[ \t]*-[ \t]*from"
                  r"(?=[ \t]+(?:container[1il]|anonymous)\b)", r"\1--volumes-from", text, flags=FLAGS)
    text = re.sub(r"(^[^\r\n]*\bdocker[ \t]+run\b[^\r\n]*\\)[ \t]*[A°%,]+[ \t]*$"
                  r"(?=\n(?:[ \t]*\n){0,2}[ \t]*(?:>[ \t]*)?(?:--volumes-from|-v[ \t]+))",
                  r"\1", text, flags=FLAGS)
    # Keep the actual Docker data root. Only collapse spacing around a segment
    # of a path known to name one of the two lab volumes.
    segment = r"[a-z0-9_.-]+(?:[ \t]+(?=[-_.])[a-z0-9_.-]+){0,3}"
    text = re.sub(rf"((?:/[ \t]*{segment}){{1,26}}"
                  r"/(?:shared|mongo)[ \t]*-[ \t]*data[ \t]*/)(?:[ \t]*_[ \t]*|[ \t]+)data\b",
                  lambda m: re.sub(r"[ \t]+", "", m[1]) + "_data", text, flags=FLAGS)
    if filename.startswith("task5_mongodb_"):
        # The published lab does not pin a Mongo image tag. A versioned
        # official image still has to show the exact mount, ports and result.
        text = re.sub(r"\bmongo[ \t]*:[ \t]*[0-9]+(?:\.[0-9]+){0,3}(?:-[a-z0-9_.-]+)?(?=[ \t]*$)",
                      "mongo", text, flags=FLAGS)
        text = re.sub(r"""(?<=:)[ \t]*["']{2}(?=Docker\b)""", ' "', text, flags=FLAGS)
        text = re.sub(r"""(?<=Docker)["']{2}(?=[ \t]*[},])""", '"', text, flags=FLAGS)
        text = re.sub(r"(-p[ \t]+)27017[2;]27017(?=[ \t\\]|$)", r"\g<1>27017:27017", text, flags=FLAGS)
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


def mongodb_query():
    """Exact query (not the insert, a different DB, or another container)."""
    statement = r"db[ \t]*\.[ \t]*demo[ \t]*\.[ \t]*find[ \t]*\([ \t]*\)[ \t]*\.[ \t]*toArray[ \t]*\([ \t]*\)"
    boundary = r"(?:[ \t]+|[ \t]*(?:\\[ \t]*)?\n[ \t]*(?:>[ \t]*)?)"
    argument = rf"{boundary}{QUOTE}{statement}{QUOTE}[ \t]*[°]?"
    return DOCKER + r"exec[ \t]+mongodb-new[ \t]+mongosh(?:[ \t]+--quiet)?[ \t]+--eval" + argument + "$"


def query_returned_record(text):
    query = re.compile(mongodb_query(), FLAGS)
    record = (rf"^(?:\[[ \t]*)?(?:\{{[ \t]*)?(?:{QUOTE}_id{QUOTE}[ \t]*:[^\r\n]{{0,125}},[ \t]*)?"
              rf"{QUOTE}course{QUOTE}[ \t\n]*:[ \t\n]*{QUOTE}Docker{QUOTE}(?=[ \t,\r\n}}\]]|$)")
    for match in query.finditer(text):
        output = "\n".join(command_output(text[match.end():].splitlines(), 0, 18))
        if not ERROR.search(output) and search(record, output):
            return True
    return False


def pasted_mongodb_removal(check, text):
    # With pasted input, the terminal can show the next command(s) before
    # Docker returns the removed name and the replacement's container ID.
    # Recover only the exact sequence, with both results in their own order.
    remove = re.compile(DOCKER + r"(?:container[ \t]+)?rm[ \t]+(?:-f|--force)[ \t]+mongodb$", FLAGS)
    replacement = next(r["pattern"] for r in check["required"] if
                       r["label"] == "Start mongodb-new on the same named volume")
    new_run = re.compile(replacement, FLAGS)
    query = re.compile(mongodb_query(), FLAGS)
    for cmd in remove.finditer(text):
        later = text[cmd.end()+1:]
        if not search(r"^(?:sudo[ \t]+)?docker[ \t]+(?:container[ \t]+)?run\b", later.split("\n",1)[0]):
            continue
        start = new_run.match(later)
        if not start:
            continue
        output = later[start.end():]
        if output.startswith("\ndocker exec "):
            lookup = query.match(output[1:])
            if lookup:
                output = output[lookup.end()+1:]
        lines = list(command_output(output.splitlines(), 0, 12))
        if not lines or any(ERROR.search(line) for line in lines):
            continue
        removal = next((i for i, line in enumerate(lines) if re.fullmatch("mongodb", line, FLAGS)), None)
        if removal is None:
            continue
        for i in range(removal+1, min(removal+5, len(lines))):
            candidate = ""
            for line in lines[i:i+2]:
                piece = "".join(line.split()).lower()
                if not re.fullmatch(r"[0-9a-foli@¢£/]{10,70}", piece):
                    break
                candidate += piece
                if 48 <= len(candidate) <= 70 and len(re.findall(r"[0-9a-f]", candidate)) >= .85 * len(candidate):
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
    if filename == "task5_mongodb_persistence.png":
        if pasted_mongodb_removal(check, norm):
            recovered.add("Remove the original mongodb container")
        if query_returned_record(norm):
            recovered.add("Query mongodb-new and verify the saved Docker record")
    return [item for item in failures if item.removesuffix(" not detected") not in recovered]


RETRY_SCREENSHOTS = {
    "task1_container1_write.png",
    "task1_volume_inspect.png",
    "task3_bind_mount.png",
    "task5_mongodb_persistence.png",
    "task6_shared_data_inspect.png",
    "task6_volume_prune.png",
}


def terminal_reread(image):
    """At most one extra block-mode read; never edit the submitted image."""
    try:
        with TemporaryDirectory(prefix="lab9-terminal-reread-") as folder:
            prepared = Path(folder) / "terminal.png"
            with Image.open(image) as source:
                gray = ImageOps.exif_transpose(source).convert("L")
            if ImageStat.Stat(gray).mean[0] < 125:
                gray = ImageOps.invert(gray)
            gray = ImageOps.autocontrast(gray, cutoff=1)
            width, height = gray.size
            scale = min(2.2, max(1, 2200 / width), (6_000_000 / (width * height)) ** .5)
            if abs(scale - 1) > .12:
                gray = gray.resize((round(width * scale), round(height * scale)), Image.Resampling.LANCZOS)
            ImageOps.expand(gray.filter(ImageFilter.SHARPEN), border=14, fill="white").save(prepared)
            result = subprocess.run(
                ["tesseract", str(prepared), "stdout", "--psm", "6", "--dpi", "300"],
                capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=15,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            )
            return result.stdout if result.returncode == 0 else ""
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ""


def recognize(image, destination, criterion, username):
    text = original_ocr(image, destination)
    if criterion is None or not evidence_problems(criterion, text, username):
        return text
    extra = terminal_reread(image)
    if not extra.strip() or extra.strip() == text.strip():
        return text
    combined = text + "\n\n[Lab 9 terminal OCR reread]\n\n" + extra
    if evidence_problems(criterion, combined, username):
        return text
    audit = os.environ.get("OCR_AUDIT_DIR", "").strip()
    if audit:
        redacted = "[REDACTED: OCR contained a visible credential. Inspect the image privately.]\n"
        output = Path(audit) / destination.name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(redacted if grader.credential_visible(combined) else combined, encoding="utf-8")
    return combined


def grade_lab9(submission, maximum, username, rubric):
    retry_checks = {Path(check["filename"]).stem: check for check in rubric["screenshots"]
                    if check["filename"] in RETRY_SCREENSHOTS}

    def read(image, destination):
        return recognize(image, destination, retry_checks.get(destination.stem), username)

    # The shared scheduler still handles image validation and duplicate
    # checks before OCR and the original rubric/points after OCR.
    grader.run_ocr = read
    try:
        return original_grade(submission, maximum, username, rubric)
    finally:
        grader.run_ocr = original_ocr


if __name__ == "__main__":
    grader.evidence_problems = evidence_problems
    grader.grade = grade_lab9
    sys.argv.insert(1, str(LAB_DIR / "criteria.json"))
    raise SystemExit(grader.main())
PY
