#!/usr/bin/env bash
set -euo pipefail

# Usage: bash tests/DevOps/Lab8/test.sh SUBMISSION TOTAL_MARKS [GITHUB_USERNAME]
# Only inspect submitted evidence; never run student Docker commands or code.
lab_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$lab_dir" "$@" <<'PY'
from pathlib import Path
import re
import sys
import unicodedata

LAB_DIR = Path(sys.argv.pop(1))
sys.path.insert(0, str(LAB_DIR.parent))
import evidence_grader as grader

# Try the published rubric first. These Lab 8 fallbacks recover specific OCR
# layouts without changing screenshot names, identity checks, or points.
original_problems = grader.evidence_problems
FLAGS = re.IGNORECASE | re.MULTILINE
CLI = r"^[ \t]*(?:[^\n]{0,160}?[$#%][ \t]*)?(?:sudo[ \t]+)?docker[ \t]+"
NEXT_PROMPT = re.compile(r"(?:^|[ \t])[a-z0-9.-]+@[a-z0-9.-]+:[^\n]{0,140}[$#%]|^[ \t]*[$#%][ \t]+[a-z]", FLAGS)
NEXT_COMMAND = re.compile(CLI + r"[a-z]", FLAGS)
ERROR = re.compile(r"^[ \t]*(?:error response from daemon\b|docker:|error:|fatal:)", FLAGS)
HUB = r"(?:(?:docker[ \t]*\.[ \t]*io[ \t]*/[ \t]*)?library[ \t]*/[ \t]*)?"
DASH = r"[ \t]*-[ \t]*"
COLON = r"[ \t]*:[ \t]*"


def search(pattern, text):
    return re.search(pattern, text, FLAGS)


def image_tag(image, version=None):
    name = DASH.join(map(re.escape, image.split("-")))
    if version is None:
        return HUB + name + rf"(?:{COLON}latest)?"
    tag = r"[ \t]*\.[ \t]*".join(re.escape(part) for part in version.split("."))
    return HUB + name + COLON + tag


def readings(text):
    """Common OCR punctuation/spacing, restricted to fallback checks."""
    # Tesseract sometimes reads the closing quote as ™ before the final ].
    # Correct that exact punctuation sequence before NFKC expands it to TM.
    text = re.sub(r"(\bHello[ \t]+from[ \t]+ENTRYPOINT)™(?=[ \t]*\])",
                  r'\1"', text, flags=FLAGS)
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans({
        "–": "-", "—": "-", "−": "-", "“": '"', "”": '"', "‘": "'", "’": "'",
    }))
    # In these recipes @ is not valid in the numeric version or port. Do not
    # turn another actual digit into the expected one.
    text = re.sub(r"(\bmy[ \t]*-[ \t]*(?:ubuntu|app)[ \t]*:[ \t]*1[ \t]*\.[ \t]*)[@©](?!\w)",
                  r"\g<1>0", text, flags=FLAGS)
    text = re.sub(r"(?<![\w@])(?:3[0o@©]{3}|8[0o@©]{2}1|27[0o@©]17)(?![\w@])",
                  lambda match: re.sub(r"[o@©]", "0", match[0], flags=re.I), text)
    text = re.sub(r"^([^\n]{0,160}?[$#%][ \t]*(?:sudo[ \t]+)?)decker"
                  r"(?=[ \t]+(?:build|run|ps|network)\b)", r"\1docker", text, flags=FLAGS)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


BUILDS = {
    "task1_image_build.png": ("my-ubuntu", "1.0"),
    "task2_image_build.png": ("my-ubuntu", "1.1"),
    "task3_cmd_build.png": ("my-image", "cmd"),
    "task3_entrypoint_build.png": ("my-image", "entrypoint"),
    "task6_image_build.png": ("my-app", "1.0"),
}


def build_evidence(text, target):
    tag = image_tag(*target)
    option = r"(?:--no-cache|--pull|--load|--progress(?:[ \t]+|=)(?:plain|tty|auto))"
    options = rf"(?:[ \t]+{option})*"
    command = search(CLI + rf"(?:build|buildx[ \t]+build){options}[ \t]+"
                     rf"(?:-t[ \t]+|--tag(?:[ \t]+|=)){tag}{options}[ \t]+\.[ \t]*$", text)
    # BuildKit's display can wrap before "to" or the image name. Still require
    # the intended tag in a tagging/export result, not just a FINISHED heading.
    tagged = search(rf"(?:\bSuccessfully[ \t]+tagged|\b(?:naming|unpacking)[ \t\n]+to)"
                    rf"[ \t\n]+{tag}(?=[ \t\n]|$)", text)
    return command, tagged


def command_output(lines, start, limit):
    for line in lines[start:start + limit]:
        if NEXT_COMMAND.search(line) or NEXT_PROMPT.search(line):
            break
        yield line


HEX_LINE = re.compile(r"^[ \t]*[|']?((?:[0-9a-foli@¢€][ \t]*){12,70})[.']?$", FLAGS)
HEX_FIX = str.maketrans({"o": "0", "@": "0", "l": "1", "i": "1", "¢": "c", "€": "c"})


def result_ids(output):
    # A detached run or network create prints a long ID. Do not use a short
    # layer ID or pull digest, a shell command, or output following an error.
    if any(ERROR.search(line) for line in output):
        return set()
    ids = set()
    for index, line in enumerate(output):
        value = ""
        for part in output[index:index + 3]:
            match = HEX_LINE.fullmatch(part)
            if not match:
                break
            value += "".join(match[1].lower().split())
            if 48 <= len(value) <= 68 and len(re.findall(r"[0-9a-f]", value)) >= .84 * len(value):
                ids.add(value.translate(HEX_FIX)[:12])
                break
            if len(value) > 68:
                break
    return ids


RUN = re.compile(CLI + r"(?:container[ \t]+)?run[ \t]+(.*)$", FLAGS)
DETACH = r"(?:-d|--detach(?:=true)?|-(?=[dit]*d)[dit]{2,3})"
OPTION_GAP = r"(?:[ \t]+|[ \t]*=[ \t]*)"


def run_evidence(text, image, version, name, *, network=None, port=None, env=()):
    """Read options only from one run command, then look at its own output."""
    tag = image_tag(image, version)
    options = [DETACH, "--name" + OPTION_GAP + DASH.join(map(re.escape, name.split("-")))]
    if network:
        options.append("--network" + OPTION_GAP + DASH.join(map(re.escape, network.split("-"))))
    if port:
        options.append(rf"(?:-p[ \t]+|--publish{OPTION_GAP}){port}{COLON}{port}(?:/tcp)?")
    for key, value in env:
        options.append(rf"(?:-e[ \t]+|--env{OPTION_GAP})[\"']?{key}[ \t]*=[ \t]*{value}[\"']?")
    matchers = [re.compile(rf"^[ \t]*(?:{option})(?=[ \t]|$)", FLAGS) for option in options]
    tag_on_own_line = re.compile(rf"^{tag}$", FLAGS)

    def complete(arguments):
        remaining = list(matchers)
        for _ in matchers:
            for candidate in remaining:
                match = candidate.match(arguments)
                if match:
                    arguments = arguments[match.end():]
                    remaining.remove(candidate)
                    break
            else:
                return False
        return bool(re.fullmatch(rf"[ \t]+{tag}[ \t]*", arguments, FLAGS))

    commands, ids = False, set()
    lines = text.splitlines()
    for index, line in enumerate(lines):
        start = RUN.match(line)
        if not start:
            continue
        args = start[1].removesuffix("\\").rstrip()
        for next_index in range(index + 1, min(len(lines) + 1, index + 10)):
            if complete(args):
                commands = True
                ids.update(result_ids(list(command_output(lines, next_index, 15))))
                break
            if next_index == len(lines):
                break
            part = re.sub(r"^>[ \t]*", "", lines[next_index]).removesuffix("\\").strip()
            if not (re.match(r"^--?(?:[dep]\b|name\b|network\b|env\b|publish\b|detach\b)", part, FLAGS)
                    or tag_on_own_line.fullmatch(part)):
                break
            args += " " + part
    return commands, ids


def dockerfile_evidence(name, text):
    instruction = r"^[ \t]*(?:\d+[ \t|:]+)?"
    space = r"[ \t\n]{0,12}"
    if name == "task1_dockerfile.png":
        # Same trusted URL and destination, with OCR spaces only around its
        # punctuation (including a misread underscore in community_logos).
        dot = r"[ \t]*\.[ \t]*"
        slash = r"[ \t]*/[ \t]*"
        logo = (rf"https{COLON}/{slash}(?:www{dot})?python{dot}org{slash}"
                rf"static{slash}community(?:[ \t]*_[ \t]*|[ \t]+)logos{slash}python{DASH}logo{dot}png")
        if search(instruction + rf"ADD[ \t]+{logo}[ \t\n]{{1,12}}/app/?[ \t]*$", text):
            return {"ADD the Python logo URL"}
    if name == "task2_web_files.png":
        # Maintain the port and bind address from the lab, even when OCR
        # wraps an exec-form array or reads a zero in the address as @ or O.
        zero = r"[0o@©]"
        bind = r"[ \t]*\.[ \t]*".join([zero] * 4)
        args = (r"python3", r"-m", r"http[ \t]*\.[ \t]*server", r"3000", r"--bind", bind)
        joined = (space + "," + space).join(rf"""["']?{arg}["']?""" for arg in args)
        if search(instruction + rf"CMD[ \t]*\[{space}{joined}{space}\][ \t]*$", text):
            return {"Exec-form HTTP server on port 3000"}
    if name in ("task3_cmd_dockerfile.png", "task3_entrypoint_dockerfile.png"):
        keyword = "CMD" if name == "task3_cmd_dockerfile.png" else "ENTRYPOINT"
        greeting = rf"""["']Hello[ \t]+from[ \t]+{keyword}["']"""
        if search(instruction + rf"""{keyword}[ \t]*\[{space}["']?echo["']?{space},{space}{greeting}{space}\][ \t]*$""", text):
            return {keyword + " echoes the required greeting"}
    return set()


def network_evidence(text, network):
    lines = text.splitlines()
    name = DASH.join(map(re.escape, network.split("-")))
    list_cmd = re.compile(CLI + r"network[ \t]+(?:ls|list|[1i]s)[ \t]*$", FLAGS)
    create_cmd = re.compile(CLI + rf"network[ \t]+create[ \t]+{name}[ \t]*$", FLAGS)
    gap = r"(?:[ \t]+|[ \t]*\n[ \t]*)"
    entry = re.compile(rf"^([0-9a-foli@¢€]{{12,64}}){gap}{name}{gap}bridge(?:{gap}local)?$", FLAGS)
    listings = {}
    creations = {}
    for index, line in enumerate(lines):
        if list_cmd.match(line):
            output = "\n".join(command_output(lines, index + 1, 38))
            listings[index] = {row[1].lower().translate(HEX_FIX)[:12] for row in entry.finditer(output)}
        if create_cmd.match(line):
            output = list(command_output(lines, index + 1, 10))
            if not any(ERROR.search(part) or search(r"already exists|permission denied|failed to create", part) for part in output):
                creations[index] = (result_ids(output), output)
    created = False
    for index, (ids, output) in creations.items():
        if ids:
            created = True
            break
        # When the return ID is partly read, its prefix must also identify
        # the named bridge in a later network listing. A listing on its own
        # is not evidence that this command created a new network.
        row_ids = {rid for after, listing in listings.items() if index < after <= index + 18 for rid in listing}
        for part in output:
            candidate = HEX_LINE.fullmatch(part)
            if candidate and "".join(candidate[1].split()).lower().translate(HEX_FIX)[:12] in row_ids:
                created = True
                break
    listed = any(listings.values())
    before_and_after = any(before < index < after and after - before <= 45
                           for index in creations for before in listings for after, ids in listings.items() if ids)
    return bool(listings), created, listed, before_and_after


def web_container_row(text):
    rows = text.splitlines()
    row_id = r"[0-9a-foli@¢€]{12}"
    first = re.compile(rf"^{row_id}[ \t]+(?:[=~][ \t]*)?{image_tag('my-ubuntu', '1.1')}(?=[ \t]|$)", FLAGS)
    next_row = re.compile(rf"^{row_id}(?=[ \t]|$)", FLAGS)
    for index, line in enumerate(rows):
        if not re.fullmatch(CLI + r"(?:ps|container[ \t]+ls)", line, FLAGS):
            continue
        output = list(command_output(rows, index + 1, 35))
        for position, line in enumerate(output):
            if not first.match(line):
                continue
            cells = [line]
            for more in output[position + 1:position + 5]:
                if next_row.match(more):
                    break
                cells.append(more)
            row = " ".join(cells)
            status = search(r"\b(?:Up[ \t]+(?:\d|Less\b|About\b)|Exited[ \t]*\(|Created\b|Restarting\b|Dead\b|Paused\b)", row)
            if status and status[0].split()[0].lower() == "up" and search(
                      rf"\b3000[ \t]*-+[ \t]*>"
                      rf"[ \t]*3000[ \t]*/[ \t]*tcp\b[^\n]*?my{DASH}ubuntu{DASH}web\b(?![-\w])", row[status.end():]):
                return True
    return False


def browser_web_title(text, check):
    # OCR can merge the favicon or the next tab into the title line. Require
    # a tab cue plus a rendered heading near the browser address, not the same
    # words typed into the terminal or the Dockerfile.
    title = r"^(?:[vV]?[ \t]*[@©®●○()5]{1,5}[ \t]+)?DevOps(?:[ \t]+[x×])?$"
    browser_chrome = r"\bDevOps[ \t]+(?:[x×][ \t]+[+|&]|-[ \t]+(?:Chromium|Chrome|Firefox))"
    address = check["required"][0]["pattern"]
    lines = text.splitlines()
    for index, candidate in enumerate(lines):
        if search(r"docker|->|[$#%]|3000[ \t]*/[ \t]*tcp", candidate) or not search(address, candidate):
            continue
        tabs = lines[max(0, index - 5):index]
        if not any(search(title, tab) or search(browser_chrome, tab) for tab in tabs):
            continue
        if any(re.fullmatch(r"[il][ \t]*am[ \t]+a[ \t]+DevOps[ \t]+engineer!?", line, FLAGS)
               for line in lines[index + 1:index + 13]):
            return True
    return False


def mongo_url(text, host):
    authority = r"(?:[^\s/:@\"']{1,128}[ \t]*:[ \t]*[^\s/@\"']{1,128}[ \t]*@[ \t]*)?"
    return search(rf"^(?:\d+[ \t]*[:|][ \t]*)?(?:(?:let|const|var)[ \t]+)?"
                  rf"mongoUr[li]Local[ \t]*=[ \t\n]*[\"']mongodb{COLON}/[ \t]*/[ \t]*"
                  rf"{authority}(?:{host}){COLON}27017(?=[ \t]*[/?\"'])", text)


def recover(check, text):
    name = check["filename"]
    if name in ("task1_dockerfile.png", "task2_web_files.png",
                "task3_cmd_dockerfile.png", "task3_entrypoint_dockerfile.png"):
        return dockerfile_evidence(name, text)
    if name == "task4_network_setup.png":
        _, created, listed, ordered = network_evidence(text, "app-net")
        _, nginx_ids = run_evidence(text, "nginx", "alpine", "nginx", network="app-net")
        return {label for ok, label in (
            (created, "Network creation returns an ID"),
            (listed, "app-net bridge in the listing"),
            (ordered, "Network list before and after app-net creation"),
            (nginx_ids, "Starting the named NGINX Alpine container returns an ID"),
        ) if ok}
    if name == "task5_images_network.png":
        list_cmd, created, listed, _ = network_evidence(text, "mongo-network")
        return {label for ok, label in (
            (list_cmd, "List Docker networks"),
            (created, "mongo-network is created and returns an ID"),
            (listed, "mongo-network in the network list"),
        ) if ok}
    if name in BUILDS:
        command, output = build_evidence(text, BUILDS[name])
        return {r["label"] for r in check["required"]
                if (command and r["label"] in ("Docker build uses the required image tag and context", "Build my-app:1.0"))
                or (output and r["label"] in ("Build output tags the image", "Successful my-app:1.0 image tag"))}
    if name == "task2_container_running.png":
        command, _ = run_evidence(text, "my-ubuntu", "1.1", "my-ubuntu-web", port=3000)
        return {label for ok, label in (
            (command, "Run the named web container with host port 3000"),
            (web_container_row(text), "Web container Up with port 3000 mapped"),
        ) if ok}
    if name == "task2_webpage.png" and browser_web_title(text, check):
        return {"DevOps browser tab title", "Page heading"}
    if name == "task3_cmd_run.png":
        # Lowercase l is often read as 1. The command alone is ambiguous;
        # require a real long-format permissions row in that command's output.
        lines = text.splitlines()
        command = re.compile(CLI + rf"run[ \t]+{image_tag('my-image', 'cmd')}[ \t]+(?:ls|[1i]s)[ \t]+-[ \t]*[l1i]$", FLAGS)
        listing = r"^[dlbcps-][rwxst-]{9}[.+@]?[ \t]+\d+[ \t]+\S+[ \t]+\S+[ \t]+\d+[ \t]+\S"
        if any(command.match(line) and any(search(listing, row) for row in command_output(lines, i + 1, 12))
               for i, line in enumerate(lines)):
            return {"Explicit ls -l replaces CMD and lists files"}
    if name == "task6_server_js.png" and mongo_url(text, r"localhost|127[ \t]*\.[ \t]*0[ \t]*\.[ \t]*0[ \t]*\.[ \t]*1"):
        return {"Saved MongoDB URL points to localhost on port 27017"}
    if name == "task6_container_server_js.png" and mongo_url(text, "mongodb"):
        return {"Saved MongoDB URL names mongodb on port 27017"}
    if name == "task6_container_webpage.png":
        _, ids = run_evidence(text, "my-app", "1.0", "my-app", network="mongo-network", port=3000)
        if ids:
            return {"Named my-app container starts on mongo-network with port 3000 mapped and returns an ID"}
    if name == "task5_containers_run.png":
        secret = r"[^ \t\n\"']{1,200}"
        _, mongo = run_evidence(text, "mongo", None, "mongodb", network="mongo-network",
                                env=(("MONGO_INITDB_ROOT_USERNAME", "admin"),
                                     ("MONGO_INITDB_ROOT_PASSWORD", secret)))
        _, express = run_evidence(text, "mongo-express", None, "mongo-express", network="mongo-network", port=8081,
                                  env=(("ME_CONFIG_MONGODB_ADMINUSERNAME", "admin"),
                                       ("ME_CONFIG_MONGODB_ADMINPASSWORD", secret),
                                       ("ME_CONFIG_MONGODB_SERVER", "mongodb")))
        if any(sum(a != b for a, b in zip(left, right)) >= 4 for left in mongo for right in express):
            return {r["label"] for r in check["required"]}
    return set()


def evidence_problems(check, text, username):
    failures = original_problems(check, text, username)
    if not failures or any(not failure.endswith(" not detected") for failure in failures):
        return failures
    # Check normalization and narrow recovery only for missing required
    # evidence. Keep the original identity result and all forbidden evidence.
    if "registered GitHub username@ubuntu prompt not detected" in failures:
        return failures
    normalized = readings(text)
    if any(search(rule["pattern"], normalized) for rule in check.get("forbidden", [])):
        return failures
    recovered = recover(check, normalized)
    for requirement in check["required"]:
        if search(requirement["pattern"], normalized):
            recovered.add(requirement["label"])
    return [failure for failure in failures if failure.removesuffix(" not detected") not in recovered]


if __name__ == "__main__":
    grader.evidence_problems = evidence_problems
    sys.argv.insert(1, str(LAB_DIR / "criteria.json"))
    raise SystemExit(grader.main())
PY
