#!/usr/bin/env python3
"""Lab 10 evidence adapters; the shared file, identity and scoring rules still apply."""
from dataclasses import dataclass
from io import BytesIO
import math
import os
from pathlib import Path
import re
import subprocess
import sys

from PIL import Image, ImageChops, ImageOps, ImageStat

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import evidence_grader as grader
from ocr_screenshot import _dark_panel_bounds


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
# Keep transcript boundaries tied to an actual prompt or a bare command.
# Structured service logs can contain "$date", "#" or "%" as input data.
TRANSCRIPT_BOUNDARY = re.compile(
    r"^[ \t]*(?:(?:[a-zA-Z0-9_.-]+@[a-zA-Z0-9_.-]+[ \t]*:[^\r\n]{0,115}?"
    r"|[~/][^\r\n]{0,115}?)[#$%§¢]|[#$%§¢](?=[ \t]|$)"
    r"|(?:sudo[ \t]+)?(?:docker(?:-compose)?|curl|cat|echo|printf|cd|ls|exit|hostname|whoami)(?=[ \t]|$))",
)
CURL_HTML = re.compile(
    r"^[ \t]*(?:<[ \t]*(?:title|h1)[ \t]*>[ \t]*Welcome[ \t]+to[ \t]+nginx\b"
    r"|(?:<[a-z][a-z0-9]{0,7}[ \t]*)?Welcome[ \t]+to[ \t]+nginx[!.]?[ \t]*</(?:title|h1)[ \t]*>)",
    re.I,
)
CURL_ERROR = re.compile(r"^[ \t]*curl:[ \t]*\([0-9]+\)", re.I)
APP_STARTUP = re.compile(
    r"^[ \t]*(?:[a-z0-9_.-]*[ \t]*\|[ \t]*)?"
    r"(?:app[ \t]+listening[ \t]+on[ \t]+port[ \t]+3[0o@©]{3}\b"
    r"|Mongo[ \t-]+Express[ \t]+server[ \t]+listening[ \t]+at[ \t]+http[ \t]*:[ \t]*/[ \t]*/"
    r"[a-z0-9.@©:\[\]-]+[ \t]*:[ \t]*8[0o@©]81\b)",
    re.I,
)
BROWSER_IP = re.compile(
    r"^([^\r\n]{0,65}(?:\bnot[ \t]*secure|https?://)[ \t]*)"
    r"(?<![\w.])([0-9]{1,3}(?:[ \t]*[.,][ \t]*[0-9]{1,3}){3})"
    r"(?=[ \t]*(?::[ \t]*[0-9]|/wp[-–—]admin\b))", re.I | re.M,
)
IDENTITY_PROBLEM = "registered GitHub username@ubuntu prompt not detected"
CLEANUP_SUFFIXES = ("_compose_down.png", "_compose_down_volumes.png")
TERMINAL_REREAD_SUFFIXES = (*CLEANUP_SUFFIXES, "_compose_ps.png")
TERMINAL_REREAD_NAMES = {
    "task1_nginx_curl.png", "task1_nginx_ping.png", "task5_compose_files.png", "task7_compose_logs.png",
}
BROWSER_PROMPT_REREAD_NAMES = {
    "task1_nginx_webpage.png", "task2_flask_webpage.png", "task3_flask_updated_page.png",
    "task5_counter_page.png", "task6_wordpress_dashboard.png", "task7_mongo_express_webpage.png",
    "task7_profile_webpage.png",
}
REDACTED = "[REDACTED: OCR contained a visible credential. Inspect the image privately.]\n"


@dataclass(frozen=True)
class TerminalImage:
    text: str
    image: Path
    audit_name: str


def terminal_ocr_reader(read):
    def read_screenshot(image, destination):
        text = read(image, destination)
        filename = destination.stem + ".png"
        if (filename.endswith(TERMINAL_REREAD_SUFFIXES) or filename in TERMINAL_REREAD_NAMES
                or filename in BROWSER_PROMPT_REREAD_NAMES):
            return TerminalImage(text, image, destination.name)
        return text
    return read_screenshot


def word_rows(tsv):
    """Keep terminal tokens on their physical rows when OCR splits columns."""
    words = []
    for line in tsv.splitlines()[1:]:
        fields = line.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5" or not fields[-1].strip():
            continue
        left, top, width, height = map(int, fields[6:10])
        if height > 0 and float(fields[10]) >= 15:
            words.append((top + height / 2, height, left, width, fields[-1]))

    rows = []
    for center, height, left, width, word in sorted(words):
        if rows and abs(rows[-1][0] - center) <= 0.51 * min(height, rows[-1][1]):
            rows[-1][2].append((left, width, word))
        else:
            rows.append((center, height, [(left, width, word)]))

    result = []
    for _, height, words in rows:
        tokens = []
        end = None
        for left, width, word in sorted(words):
            if end is not None and left - end > 22 * height:
                # Keep distant panes/columns from supplying a missing status.
                tokens.append("|")
            tokens.append(word)
            end = left + width
        result.append(" ".join(tokens))
    return "\n".join(result)


def terminal_layouts(path):
    """Reread a dark terminal pane with foreground color and row positions."""
    try:
        with Image.open(path) as opened:
            source = ImageOps.exif_transpose(opened).convert("RGB")
    except OSError:
        return
    bounds = _dark_panel_bounds(source)
    if not bounds and ImageStat.Stat(source.convert("L")).mean[0] < 95:
        bounds = [(0, 0, source.width, source.height)]

    panels = []
    for box in bounds[:2]:
        panel = source.crop(box)
        if panel.width * panel.height > 6_000_000:
            panel.thumbnail((2400, 1500))
        scale = min(3, max(1, math.ceil(2200 / panel.width)))
        while scale > 1 and panel.width * panel.height * scale * scale > 8_000_000:
            scale -= 1
        if scale > 1:
            panel = panel.resize((panel.width * scale, panel.height * scale), Image.Resampling.LANCZOS)
        red, green, blue = panel.split()
        # Luminance OCR can lose colored terminal output on black.
        panels.append(ImageChops.lighter(ImageChops.lighter(red, green), blue))

    for psm in ("6", "11"):
        for peak in panels:
            if psm == "6":
                threshold = max(55, min(120, round(ImageStat.Stat(peak).mean[0] + 35)))
                contrast = peak.point(lambda value: 0 if value >= threshold else 255)
            else:
                contrast = ImageOps.autocontrast(ImageOps.invert(peak))
            with BytesIO() as buffer:
                ImageOps.expand(contrast, border=12, fill="white").save(buffer, format="PNG")
                try:
                    ocr = subprocess.run(
                        ["tesseract", "stdin", "stdout", "--psm", psm, "--dpi", "300", "tsv"],
                        input=buffer.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        env={**os.environ, "OMP_THREAD_LIMIT": "1"}, timeout=10, check=False,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    continue  # A supplemental pass must not interrupt grading.
            if not ocr.returncode:
                yield word_rows(ocr.stdout.decode("utf-8", errors="replace"))


def save_terminal_audit(read, recovered):
    directory = os.environ.get("OCR_AUDIT_DIR", "").strip()
    if directory:
        output = Path(directory) / read.audit_name
        text = read.text + "\n\n" + recovered
        output.write_text(REDACTED if grader.credential_visible(text) else text, encoding="utf-8")


def visible_shell_prompt(username, text):
    """Find the actual registered account, not similar or nearby words."""
    match = re.search(
        rf"^[ \t]*{re.escape(username)}[ \t]*@[ \t]*ubuntu[ \t]*:"
        r"[ \t]*(?:[~/][^\r\n]{0,110}?)?[ \t]*[$#](?=[ \t]|$)",
        text, re.I | re.M,
    )
    return match.group(0).strip() if match else ""


def command_output(criterion, text):
    """View blocks after the exact required command, up to the next prompt."""
    command = re.compile(criterion["required"][0]["pattern"], re.I)
    active, block = False, []
    for line in text.splitlines():
        if command.search(line):
            if block:
                yield block
            active, block = True, []
        elif active and (TRANSCRIPT_BOUNDARY.search(line) or len(block) >= 180):
            if block:
                yield block
            active, block = False, []
        elif active:
            block.append(line)
    if block:
        yield block


def recognizable_transcript(criterion, text):
    """Recover concrete output misread as markup or interrupted by log JSON."""
    name = criterion["filename"]
    if len(criterion["required"]) != 2:
        return False
    if name == "task1_nginx_curl.png":
        return any(
            any(CURL_HTML.search(row) for row in block) and not any(CURL_ERROR.search(row) for row in block)
            for block in command_output(criterion, text)
        )
    if name == "task7_compose_logs.png":
        # In some screenshots OCR reads the first dash of --tail as a tilde.
        text = re.sub(r"(?im)^(.*\bdocker(?:[ \t]+|-)compose[ \t]+logs[ \t]+)~-(?=tail\b)", r"\1--", text)
        return any(any(APP_STARTUP.search(row) for row in block) for block in command_output(criterion, text))
    return False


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
    cleanup_check = filename.endswith(CLEANUP_SUFFIXES)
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
        # A YAML list's ASCII dash is sometimes read as an em dash or two
        # hyphens. Leave values and valid YAML document separators unchanged.
        text = re.sub(r"^([ \t]*(?:\d+[ \t|:]+)?)(?:[–—]-?|--)(?=[ \t]+)", r"\1-", text, flags=re.M)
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


def same_row_ps_evidence(criterion, text, problems=None):
    """Require each missed (or all) service statuses and ports on its own row."""
    command, *services = criterion["required"]
    missed = {rule["label"]: rule["pattern"] for rule in services
              if problems is None or rule["label"] + " not detected" in problems}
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

    def _problems(self, criterion, text, username):
        problems = self.check(criterion, text, username)
        name = criterion["filename"]
        if (problems and IDENTITY_PROBLEM not in problems
                and all(problem.endswith(" not detected") for problem in problems)):
            normalized = normalize_ocr(name, text)
            if (normalized != text and not self.check(criterion, normalized, username)
                    and (not name.endswith("_compose_ps.png")
                         or same_row_ps_evidence(criterion, normalized, problems))):
                return []
            if recognizable_transcript(criterion, normalized):
                return []
        return problems

    def __call__(self, criterion, evidence, username):
        read = evidence if isinstance(evidence, TerminalImage) else None
        text = read.text if read else evidence
        problems = self._problems(criterion, text, username)
        name = criterion["filename"]
        if read and name in BROWSER_PROMPT_REREAD_NAMES:
            # The full image must already prove the page and its address.
            # Use a terminal reread only to verify the exact missing prompt.
            if problems == [IDENTITY_PROBLEM]:
                for layout in terminal_layouts(read.image):
                    prompt = visible_shell_prompt(username, layout)
                    if prompt:
                        save_terminal_audit(read, prompt)
                        return []
            return problems
        if read and problems and (
            problems == ["unreadable OCR"] or all(problem.endswith(" not detected") for problem in problems)
        ):
            for layout in terminal_layouts(read.image):
                # Use only an independently passing terminal pane. Don't
                # combine a command or status from separate OCR views.
                if not self._problems(criterion, layout, username):
                    if name.endswith("_compose_ps.png") and not same_row_ps_evidence(
                        criterion, normalize_ocr(name, layout),
                    ):
                        continue
                    save_terminal_audit(read, layout)
                    return []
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
    grader.run_ocr = terminal_ocr_reader(grader.run_ocr)
    sys.argv.insert(1, str(HERE / "criteria.json"))
    raise SystemExit(grader.main())
