#!/usr/bin/env bash
set -euo pipefail

# Usage: bash tests/DevOps/Lab13/test.sh SUBMISSION TOTAL_MARKS [GITHUB_USERNAME]
# Inspect evidence only. Do not run Jenkins or submitted code.
lab_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# Keep Lab 13-specific retries here. Use the existing grader for the rubric,
# marks, duplicate detection, redaction, and JSON sent to the workflow.
exec python3 -I - "$lab_dir" "$@" <<'PY'
from functools import lru_cache, partial
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, sys.argv.pop(1))
import grade as lab
from PIL import Image, ImageFilter, ImageOps, ImageStat
from prompt_ocr import _read_pane, exact_prompt
from version_ocr import CONSOLE_VERSIONS, _words_by_line

CONTROLS = {
    "task1_pipeline_script_sandbox.png": ("use", "groovy", "sandbox"),
    "task6_build_parameters.png": ("exec_tests",),
}
PARAMETERS = "task6_build_parameters.png"
PARAMETER_UI = {"ENVIRONMENT": "1.1.0", "VERSION": "1.2.0"}
# Checkout anchors the graph. The remaining states are in Build/Test/Deploy
# order, followed by Post Actions where the rubric requires it.
GRAPHS = {
    "task1_pipeline_success.png": ("ran", "ran", "ran"),
    "task2_post_success.png": ("ran", "ran", "ran", "ran"),
    "task2_post_failure.png": ("ran", "failed", "skipped", "ran"),
    "task3_test_branch_condition.png": ("ran", "skipped", "ran"),
    "task3_build_even.png": ("ran", None, None),
    "task3_build_odd.png": ("skipped", "ran", "ran"),
}
OPTIONAL_OCR_ERRORS = lab.grader.INVALID_IMAGE_ERRORS + (subprocess.SubprocessError,)
original_ocr = partial(lab.grader.run_ocr, needs_redaction=lab.credential_visible,
                       enhance_text=lab.enhance_console_ocr)
images = {}


def read_ocr(image, destination):
    text = original_ocr(image, destination)
    images[destination.stem + ".png"] = image
    return text


def open_rgb(image):
    with Image.open(image) as source:
        return ImageOps.exif_transpose(source).convert("RGB")


@lru_cache(maxsize=32)
def positioned_words(image):
    # Read the label and look only next to that label for its control.
    gray = open_rgb(image).convert("L")
    rows, scale = _words_by_line(gray)
    return [
        (row["text"].strip(":"),
         tuple(round(int(row[key]) / scale) for key in ("left", "top", "width", "height")))
        for words in rows for row in words if float(row["conf"]) >= 55
    ]


def label_positions(words, caption):
    words = [(word.casefold(), box) for word, box in words]
    for name, box in words:
        if name != caption[0]:
            continue
        x, y, width, height = box
        if height < 5:
            continue
        right = x + width
        for token in caption[1:]:
            matches = [
                (a, w) for word, (a, b, w, h) in words
                if word == token and -height / 4 <= a - right <= 1.5 * height
                and abs((b + h / 2) - (y + height / 2)) <= 0.45 * height
            ]
            if len(matches) != 1:
                break
            a, w = matches[0]
            right = a + w
        else:
            yield (x, y, right - x, height)


def regions(points):
    points = set(points)
    while points:
        component = [points.pop()]
        for x, y in component:
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1),
                           (-1, -1), (-1, 1), (1, -1), (1, 1)):
                neighbor = (x + dx, y + dy)
                if neighbor in points:
                    points.remove(neighbor)
                    component.append(neighbor)
        yield component


def box_for(points):
    xmin = min(a for a, _ in points)
    ymin = min(b for _, b in points)
    return xmin, ymin, max(a for a, _ in points) - xmin + 1, max(b for _, b in points) - ymin + 1


def has_tick(ink):
    return (any(a <= 0.44 and 0.32 <= b <= 0.64 for a, b in ink)
            and any(0.34 <= a <= 0.62 and b >= 0.51 for a, b in ink)
            and any(a >= 0.56 and 0.22 <= b <= 0.51 for a, b in ink))


def has_chevrons(points, width, height):
    parts = sorted(box_for(part) for part in regions(points) if len(part) >= max(3, 0.007 * width * height))
    if len(parts) != 2:
        return False
    for (left, top, w, h), target in zip(parts, (0.40, 0.65)):
        if (not 0.13 <= w / width <= 0.30 or not 0.24 <= h / height <= 0.48
                or abs((left + w / 2) / width - target) > 0.08
                or abs((top + h / 2) / height - 0.50) > 0.09):
            return False
    return True


def read_control(source, label):
    x, y, _, h = label
    pixels = source.load()
    area = [(a, b) for b in range(max(0, y - h), min(source.height, y + 2 * h))
            for a in range(max(0, x - 4 * h), x)]
    states = set()
    for color, predicate in (
        ("blue", lambda r, g, b: b - r >= 35 and b - g >= 12),
        ("outline", lambda r, g, b: max(r, g, b) - min(r, g, b) <= 18 and 60 <= r <= 221),
    ):
        for component in regions(point for point in area if predicate(*pixels[point])):
            left, top, width, height = box_for(component)
            gap = x - left - width + 1
            if (not max(8, 0.75 * h) <= min(width, height) <= max(width, height) <= 2.7 * h
                    or not 0.83 <= width / height <= 1.20 or not 0.25 * h <= gap <= 1.7 * h
                    or abs(top + height / 2 - y - h / 2) > 0.55 * h):
                continue

            fill = len(component) / (width * height)
            interior = [(a / width, b / height, pixels[left + a, top + b])
                        for b in range(height) for a in range(width)
                        if 0.18 <= a / width <= 0.82 and 0.19 <= b / height <= 0.81]
            if color == "blue" and 0.73 <= fill <= 0.985:
                # A blue square alone is not evidence. Require a small light
                # tick with a low centre and an upward stroke on the right.
                light = [(a, b) for a, b, rgb in interior if min(rgb) >= 167]
                if 0.012 <= len(light) / (width * height) <= 0.15 and has_tick(light):
                    states.add("checked")
            elif color == "outline" and 0.10 <= fill <= 0.44:
                # To call a control unchecked, require all four border edges
                # and a completely blank interior. Faint marks stay in review.
                if (all(min(rgb) >= 234 for _, _, rgb in interior)
                        and all(sum(abs(axis - edge) <= 1 for axis in coords) >= length * 0.6
                                for coords, edge, length in (
                                    ([b for _, b in component], top, width),
                                    ([b for _, b in component], top + height - 1, width),
                                    ([a for a, _ in component], left, height),
                                    ([a for a, _ in component], left + width - 1, height),
                                ))):
                    states.add("unchecked")
    return next(iter(states)) if len(states) == 1 else ""


def form_values(words, control):
    # The description can list all three possible values. Read the visible
    # value just below each left-aligned field label, before the next field.
    cx, cy, _, ch = control
    labels = {}
    for name in PARAMETER_UI:
        found = [(x, y, h) for word, (x, y, _, h) in words
                 if word == name and y < cy and 0 < cx - x <= 4.5 * ch]
        if len(found) != 1:
            return {}
        labels[name] = found[0]
    if labels["ENVIRONMENT"][1] >= labels["VERSION"][1]:
        return {}
    observed = {}
    for name, (x, y, h) in labels.items():
        limit = labels["VERSION"][1] if name == "ENVIRONMENT" else cy
        values = {word for word, (a, b, _, _) in words
                  if re.fullmatch(r"\d+\.\d+\.\d+", word)
                  and 0 <= a - x <= 2.8 * h and y + 2.4 * h <= b < min(limit, y + 9 * h)}
        if len(values) == 1:
            observed[name] = next(iter(values))
    return observed


def stage_badges(source, label):
    x, y, w, h = label
    center = x + w / 2
    pixels = source.load()
    area = [(a, b) for b in range(max(0, y - 5 * h), min(source.height, y + 6 * h))
            for a in range(max(0, round(center - 2.3 * h)), min(source.width, round(center + 2.3 * h)))]
    for state, background, foreground in (
        ("ran", lambda r, g, b: g - r >= 17 and g - b >= 8,
         lambda r, g, b: r < 160 and g - r >= 35 and g - b >= 18),
        ("failed", lambda r, g, b: r - g >= 22 and r - b >= 18,
         lambda r, g, b: g < 150 and r - g >= 70 and r - b >= 55),
        ("skipped", lambda r, g, b: 220 <= r <= 244 and 2 <= g - r <= 15 and 6 <= b - r <= 25,
         lambda r, g, b: r < 169 and g - r >= 12 and b - r >= 31),
    ):
        for component in regions(point for point in area if background(*pixels[point])):
            left, top, width, height = box_for(component)
            cx, cy = left + width / 2, top + height / 2
            if (not max(9, 1.3 * h) <= min(width, height) <= max(width, height) <= 4 * h
                    or not 0.83 <= width / height <= 1.20
                    or not 0.54 <= len(component) / (width * height) <= 0.89
                    or abs(cx - center) > 0.45 * h
                    or not 0.85 * h <= abs(cy - y) <= 4.8 * h):
                continue
            ink = [(a, b) for b in range(height) for a in range(width)
                     if 0.23 <= a / width <= 0.77 and 0.23 <= b / height <= 0.77
                     and foreground(*pixels[left + a, top + b])]
            if len(ink) < 5:
                continue
            marks = [(a / width, b / height) for a, b in ink]
            if state == "ran" and not has_tick(marks):
                continue
            if state == "failed" and not all(
                any((a < 0.45 if l else a > 0.55) and (b < 0.45 if t else b > 0.55)
                    for a, b in marks) for l in (True, False) for t in (True, False)
            ):
                continue
            if state == "skipped" and not has_chevrons(ink, width, height):
                continue
            yield cx, cy, height, state


def graph_states(source, words, include_post):
    captions = ["checkout scm", "build", "test", "deploy"]
    if include_post:
        captions.append("post actions")
    badges = [[badge for label in label_positions(words, tuple(caption.split()))
               for badge in stage_badges(source, label)] for caption in captions]
    graphs = []
    for x, y, size, state in badges[0]:
        if state != "ran":
            continue
        result = []
        for candidates in badges[1:]:
            valid = [(a, kind) for a, b, h, kind in candidates
                     if a - x >= 2.2 * size and abs(b - y) <= 2.15 * size and 0.7 <= h / size <= 1.45]
            if len(valid) != 1:
                break
            x, kind = valid[0]
            result.append(kind)
        else:
            graphs.append(tuple(result))
    return graphs[0] if len(graphs) == 1 else ()


def evaluate(check, text, username):
    problems, review = lab.evaluate(check, text, username)
    name = check["filename"]
    form_only = name == PARAMETERS and problems and all(
        p.startswith(("ENVIRONMENT set to ", "VERSION set to ")) for p in problems
    )
    if name not in images or not (name in CONTROLS or name in GRAPHS) or (not form_only and not review):
        return problems, review
    image = images[name]
    try:
        words = positioned_words(image)
        source = open_rgb(image)
        if name in CONTROLS:
            labels = list(label_positions(words, CONTROLS[name]))
            if len(labels) == 1:
                state = read_control(source, labels[0])
                if state == "unchecked":
                    return ["the required Jenkins checkbox is unchecked"], ""
                if name == PARAMETERS:
                    observed = form_values(words, labels[0])
                    for field, wanted in PARAMETER_UI.items():
                        if (value := observed.get(field)) in {"1.1.0", "1.2.0", "1.3.0"} and value != wanted:
                            return [f"Jenkins form shows {field} {value}, expected {wanted}"], ""
                    if observed != PARAMETER_UI:
                        return problems, review
                if state == "checked":
                    return [], ""
        else:
            expected = GRAPHS[name]
            states = graph_states(source, words, include_post=len(expected) == 4)
            if states:
                for stage, want, got in zip(("Build", "Test", "Deploy", "Post Actions"), expected, states):
                    if want and want != got:
                        return [f"Jenkins graph shows {stage} {got}, expected {want}"], ""
                    if want is None and got == "failed":
                        return [f"Jenkins graph shows {stage} failed"], ""
                return [], ""
    except OPTIONAL_OCR_ERRORS:
        pass
    return problems, review


def focused_text(image):
    """Reread the whole screen and overlapping panes without mixing their text."""
    source = open_rgb(image).convert("L")
    width, height = source.size
    bounds = [(0, width)]
    if width >= 900:
        bounds += [(0, round(width * 0.67)), (round(width * 0.33), width)]
    for left, right in bounds:
        pane = source.crop((left, 0, right, height))
        if ImageStat.Stat(pane).mean[0] < 115:
            pane = ImageOps.invert(pane)
        pane = ImageOps.autocontrast(pane, cutoff=1)
        scale = min(3, max(1, 2800 // pane.width))
        while scale > 1 and pane.width * height * scale**2 > 8_000_000:
            scale -= 1
        if scale > 1:
            pane = pane.resize((pane.width * scale, height * scale), Image.Resampling.LANCZOS)
        try:
            yield _read_pane(ImageOps.expand(pane.filter(ImageFilter.SHARPEN), 10, "white"))
        except subprocess.SubprocessError:
            continue


def wrong_printed_version(check, text):
    # Do not turn a clearly different deployment/build version into a pass
    # because a crop happened to read one of its digits differently.
    stem = Path(check["filename"]).stem
    for label, prefix in CONSOLE_VERSIONS.get(stem, {}).items():
        values = re.findall(r"^[ \t|]*" + re.escape(label)
                            + r"[ \t]+(\d+\.\d+)\.(\d+)\b", lab.normalize_ocr(text), re.I | re.M)
        if (values and (prefix, "0") not in values
                and all(line != prefix or ending not in {"0", "6", "8", "9"}
                        for line, ending in values)):
            return True
    return False


def retry_evidence(image, check, text, username, problems):
    # Keep explicit wrong outcomes (failed Jenkins runs, wrong build parity,
    # exposed passwords, etc.) even if a retry crops out the conflicting line.
    if any(not (p.endswith(" not detected") or p == "unreadable OCR") for p in problems):
        return problems, ""
    if problems == [lab.grader.MISSING_PROMPT] and (prompt := lab.recover_prompt(image, username)):
        return evaluate(check, text + "\n" + prompt, username)
    if wrong_printed_version(check, text):
        return problems, ""
    try:
        rereads = [text]
        for reread in focused_text(image):
            rereads.append(reread)
            prompt = next((p for t in rereads if (p := exact_prompt(t, username))), "")
            if not prompt:
                continue
            for candidate in rereads:
                # Only the exact prompt may come from a different pane. Keep
                # all task evidence together and never combine partial results.
                result = evaluate(check, candidate + "\n" + prompt, username)
                if not result[0] or result[0][0].startswith(("Jenkins graph shows ", "Jenkins form shows ",
                                                             "the required Jenkins checkbox is unchecked")):
                    return result
    except OPTIONAL_OCR_ERRORS:
        pass
    return problems, ""


if __name__ == "__main__":
    sys.argv[0] = "test.sh"
    raise SystemExit(lab.grader.main(rubric_path=lab.LAB_DIR / "criteria.json",
                                   evaluate=evaluate, read_ocr=read_ocr,
                                   retry_evidence=retry_evidence))
PY
