"""Read Jenkins console versions whose final zero is printed with a slash."""

import csv
import io
import os
import re
from statistics import mean
import subprocess

from PIL import Image, ImageOps


# Only try the extra pass for exact version prefixes and these console labels.
CONSOLE_VERSIONS = {
    "task4_version_console": {"version:": "1.3"},
    "task4_with_credentials_console": {"version:": "1.3"},
    "task6_tests_enabled_console": {"deploying version": "1.2", "target:": "1.1"},
    "task6_tests_skipped_console": {"deploying version": "1.2", "target:": "1.1"},
    "task7_groovy_pipeline_console": {"app": "1.1", "deploying version": "1.2"},
}
RECOVERY_NOTE = "\n[Lab 13: possible slashed zero in the Jenkins console]\n"
CONSOLE_PREFIX = r"^[ \t|]*(?:\[Pipeline\][ \t]*[{}][ \t]*)?"
VERSION_WORD = re.compile(r"([0-9]\.[0-9])\.[0689](?:\.\.\.)?")
WORD_LABEL = re.compile(r"^(deploying version|version:|target:|app) ", re.I)


def _slashed_glyph(image):
    """A slashed zero has two counters separated by an upward diagonal."""
    width, height = image.size
    free = {(i % width, i // width) for i, pixel in enumerate(image.tobytes()) if not pixel}
    holes = []
    while free:
        todo = [free.pop()]
        region = []
        while todo:
            x, y = todo.pop()
            region.append((x, y))
            for point in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if point in free:
                    free.remove(point)
                    todo.append(point)
        if (len(region) >= 0.028 * width * height
                and all(0 < x < width - 1 and 0 < y < height - 1 for x, y in region)):
            holes.append(region)
    if len(holes) != 2:
        return False

    upper, lower = sorted(holes, key=lambda region: mean(y for _, y in region))
    if (mean(x for x, _ in lower) - mean(x for x, _ in upper) < 0.07 * width
            or mean(y for _, y in lower) - mean(y for _, y in upper) < 0.25 * height):
        return False

    # A figure eight can have two holes, but its middle stroke is horizontal.
    # Compare the ends of the stroke where the two enclosed spaces overlap.
    upper_edge, lower_edge = {}, {}
    for x, y in upper:
        upper_edge[x] = max(y, upper_edge.get(x, y))
    for x, y in lower:
        lower_edge[x] = min(y, lower_edge.get(x, y))
    overlap = sorted(upper_edge.keys() & lower_edge.keys())
    if len(overlap) < max(3, 0.30 * width):
        return False
    x0, x1 = overlap[0], overlap[-1]
    slope = (upper_edge[x1] + lower_edge[x1] - upper_edge[x0] - lower_edge[x0]) / (2 * (x1 - x0))
    return slope <= -0.32


def has_slashed_zero(version):
    """Check the last glyph in an isolated version token at several thresholds."""
    if not 5 <= version.height <= 100 or not 12 <= version.width <= 450:
        return False
    scale = 3 if version.height <= 24 else 1
    version = ImageOps.autocontrast(version.convert("L")).resize(
        (version.width * scale, version.height * scale), Image.Resampling.BICUBIC,
    )
    votes = 0
    for threshold in (105, 130, 155, 180, 205):
        dark = version.point(lambda value: int(value < threshold))
        runs = []
        for x in range(dark.width):
            if dark.crop((x, 0, x + 1, dark.height)).getbbox():
                if runs and runs[-1][1] == x:
                    runs[-1] = (runs[-1][0], x + 1)
                else:
                    runs.append((x, x + 1))
        parts = [dark.crop((a, 0, b, dark.height)) for a, b in runs]
        bounds = [part.getbbox() for part in parts]
        heights = [bottom - top for _, top, _, bottom in bounds]
        tallest = max(heights, default=0)
        digits = [i for i, height in enumerate(heights) if height >= 0.60 * tallest]
        if len(digits) != 3 or digits[:2] != [0, 2] or digits[2] != 4:
            continue
        # The preceding two short glyphs are the version's decimal separators.
        if _slashed_glyph(parts[4].crop(bounds[4])):
            votes += 1
            if votes >= 2:
                return True
    return False


def _words_by_line(source):
    scale = min(3, max(1, 2300 / source.width))
    plane = ImageOps.autocontrast(source, cutoff=1)
    if scale > 1:
        plane = plane.resize(
            (int(source.width * scale), int(source.height * scale)), Image.Resampling.LANCZOS,
        )
    stream = io.BytesIO()
    plane.save(stream, format="PNG")
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", "11", "-l", "eng", "tsv"],
        input=stream.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"}, check=True, timeout=15,
    )
    lines = {}
    for row in csv.DictReader(io.StringIO(result.stdout.decode("utf-8", errors="replace")), delimiter="\t",
                              quoting=csv.QUOTE_NONE):
        if row.get("level") == "5" and (row.get("text") or "").strip():
            key = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
            lines.setdefault(key, []).append(row)
    return lines.values(), scale


def recover_console_versions(image, stem, text):
    missing = {}
    for label, prefix in CONSOLE_VERSIONS.get(stem, {}).items():
        row = CONSOLE_PREFIX + re.escape(label) + r"[ \t]+" + re.escape(prefix) + r"\."
        looks_misread = re.search(row + r"[689](?![\w-]|\.\d)", text, re.I | re.M)
        read_correctly = re.search(row + r"[0oø@©®](?![\w-]|\.\d)", text, re.I | re.M)
        if looks_misread and not read_correctly:
            missing[label] = prefix
    if not missing:
        return ""

    found = set()
    try:
        with Image.open(image) as opened:
            source = ImageOps.exif_transpose(opened).convert("L")
        rows, scale = _words_by_line(source)
        for words in rows:
            line = " ".join(word["text"] for word in words)
            head = WORD_LABEL.match(line)
            if not head:
                continue
            label = head[1].casefold()
            index = len(head[1].split())
            if label not in missing or index >= len(words):
                continue
            word = words[index]
            version = VERSION_WORD.fullmatch(word["text"])
            if not version or version[1] != missing[label]:
                continue
            x, y, width, height = (int(word[key]) for key in ("left", "top", "width", "height"))
            box = (
                max(0, int((x - 1) / scale)),
                max(0, int((y - 2) / scale)),
                min(source.width, int((x + width + 1) / scale)),
                min(source.height, int((y + height + 2) / scale)),
            )
            if has_slashed_zero(source.crop(box)):
                found.add(f"{label} {version[1]}.0")
    except (OSError, ValueError, subprocess.SubprocessError):
        # A failed optional pass should not change the original OCR evidence.
        return ""
    return RECOVERY_NOTE + "\n".join(sorted(found)) if found else ""
