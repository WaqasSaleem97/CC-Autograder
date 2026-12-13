#!/usr/bin/env bash
set -euo pipefail

# DevOps_F26/Labs/Lab11: 15 guided screenshots and Lab11_Solution.pdf.
# Usage: bash tests/DevOps/Lab11/test.sh SUBMISSION TOTAL_MARKS [GITHUB_USERNAME]
# Read submitted evidence only. Never run student code, Docker or registry calls.
lab_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$lab_dir" "$@" <<'PY'
from argparse import ArgumentParser
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata

from PIL import Image, ImageChops, ImageOps, ImageStat

LAB_DIR = Path(sys.argv.pop(1))
sys.path.insert(0, str(LAB_DIR.parent))
import evidence_grader as grader
from ocr_screenshot import _dark_panel_bounds

FLAGS = re.I | re.M
HUB_REGISTRY = r"(?:docker[.]io|index[.]docker[.]io|registry-1[.]docker[.]io)"
NAMESPACE = r"[a-z0-9][a-z0-9_.-]{0,127}"
HOST = r"(?:[a-z0-9][a-z0-9.-]{0,252}|\[[0-9a-f:]+\])"
HUB_IMAGE = re.compile(rf"(?:{HUB_REGISTRY}/)?(?P<owner>{NAMESPACE})/my-app:1[.]0", re.I)
NEXUS_ADDRESS = re.compile(rf"(?P<host>{HOST}):8007", re.I)
NEXUS_IMAGE = re.compile(rf"(?P<host>{HOST}):8007/my-app:1[.]0", re.I)
PLACEHOLDERS = {"dockerhub_username", "nexus_host", "your_dockerhub_username"}
TAG_VALUE = r"(?<![\w.:/-])1[.]0(?![\w.:/-])"
WEB_START = r"^[\t |│ⓘ©!?●>+]*(?:(?:Not[ \t]+secure|Insecure)[ \t]+)?(?:https?://)?"
PROMPT = re.compile(
    r"^[ \t]*(?:(?:[A-Za-z0-9_.-]+[ \t]*[@©][ \t]*[A-Za-z0-9_.-]+"
    r"(?:[ \t]*:[^#$%§¢\r\n]{0,155})?|[~/][^#$%§¢\r\n]{0,155})"
    r"[#$%§¢]|[#$%§¢](?=[ \t]|$))[ \t]*(?P<command>.*)$"
)
BARE_BOUNDARY = re.compile(
    r"^[ \t]*(?:(?:sudo[ \t]+)?(?:d[oe]cker(?:-compose)?|git|cat|grep|cd|ls|"
    r"clear|export|curl|whoami|hostname|nano|vim|sed))(?=[ \t]|$)", re.I
)
DOCKER_START = re.compile(r"^(?:sudo[ \t]+)?d[oe]cker(?:-compose)?(?=[ \t]|$)", re.I)
COMMAND_FAILURE = (
    r"^[ \t]*(?:Error(?: response from daemon)?[ \t]*:|docker:[ \t]*error|"
    r"denied[ \t]*:|unauthorized[ \t]*:|[Ff]ailed to\b)|\b(?:no such image|"
    r"error during connect|cannot connect to the Docker daemon|pull access denied|failed to solve)\b"
)
AUTH_DENIAL = (
    r"\b(?:unauthorized|authentication required|no basic auth credentials|"
    r"insufficient[_ -]scope|access to the resource is denied|"
    r"push access denied|access(?:\s+is)? denied|authorization failed|access forbidden)\b"
)
PUSH_DIGEST = r"^[ \t]*(?:1[.]0|my-app:1[.]0)[ \t]*:[ \t]*digest[ \t]*:[ \t]*sha[ \t]*256[ \t]*:[ \t]*[a-f0-9]{8,}\b"
LOGIN_OK = r"^[ \t]*Login[ \t]+Succeeded[.!]?[ \t]*$"
WEB_REPO = re.compile(
    rf"{WEB_START}hub[.]docker[.]com/(?:r|repository/docker|repositories?)/"
    rf"(?P<owner>{NAMESPACE})/my-app(?=/|[?#\s]|$)", FLAGS,
)
SERVICE_ROW = re.compile(
    r"^[ \t|│]*(?:(?:[A-Za-z0-9][A-Za-z0-9_.-]*)[-_])?"
    r"(?P<name>mongo-express|mongodb|mongo|my-app)(?:[-_][1-9][0-9]*)?(?=[ \t]|$)",
    re.I,
)
PLAYING = r"\b(?:Up(?:[ \t]+(?:[0-9]+|About|Less|a|an|a few)(?:\b|[ \t]))|Running)\b"
DOT_IP = re.compile(r"(?<![\d.])(?:[0-9]{1,3}[ \t]*[.][ \t]*){3}[0-9]{1,3}(?![\d.])")
REDACTION = (
    r"\bdckr_(?:pat|oat)_[a-z0-9_-]{12,}\b|"
    r"""["']auth["'][ \t]*:[ \t]*["'][a-z0-9+/]{8,}={0,2}["']|"""
    r"""docker[ \t]+login\b[^\r\n]*[ \t]+(?:-p[ \t]+|--password[=\t ]+)[^ \t\r\n]+"""
)


def has(pattern, text):
    return bool(re.search(pattern, text, FLAGS))


def normalize_ocr(text):
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans({
        "“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-",
        "−": "-", "‑": "-", "│": "|", "¥": "✓",
    })).replace("→", "->")
    text = DOT_IP.sub(lambda m: re.sub(r"[ \t]", "", m[0]), text)
    for word in ("my-app", "mongo-express", "docker-hosted"):
        text = re.sub(word.replace("-", r"[ \t]*-[ \t]*"), word, text, flags=re.I)
    text = re.sub(r"(?<=\b1)[ \t]*[.][ \t]*(?=0\b)", ".", text)
    text = re.sub(r"\bdocker[ \t]*[.][ \t]*io\b", "docker.io", text, flags=re.I)
    text = re.sub(r"\bhub[ \t]*[.][ \t]*docker[ \t]*[.][ \t]*com\b", "hub.docker.com", text, flags=re.I)
    text = re.sub(r"\bhttp(s)?[ \t]*:[ \t]*/[ \t]*/", r"http\1://", text, flags=re.I)
    text = re.sub(r"(?<=\w)[ \t]*:[ \t]*(?=(?:3000|8006|8007|8080)\b)", ":", text)
    text = re.sub(r"(?<=my-app)[ \t]*:[ \t]*(?=1[.]0\b)", ":", text, flags=re.I)
    # Spaces around a registry separator, or in the mapping arrow, are OCR noise.
    text = re.sub(r"(?<=\w)[ \t]*/[ \t]*(?=my-app[:/\s]|my-app$)", "/", text, flags=FLAGS)
    text = re.sub(r"(?<=docker[.]io)[ \t]*/[ \t]*(?=[a-z0-9])", "/", text, flags=re.I)
    return re.sub(r"(?<=\d)[ \t]*-[ \t]*>[ \t]*(?=\d)", "->", text)


def docker_command(command):
    if not DOCKER_START.match(command):
        return None
    try:
        argv = shlex.split(command)
    except ValueError:
        return None
    if argv and argv[0].casefold() == "sudo":
        argv = argv[1:]
    if not argv:
        return None
    compose = argv[0].casefold().endswith("-compose")
    args = argv[1:]
    if args and args[0].casefold() in {"compose", "conpose", "campose"}:
        compose, args = True, args[1:]
    if compose:
        # Skip leading Compose options such as "-f compose.yaml".
        for i, value in enumerate(args):
            if value.casefold() in {"up", "ps", "pull"}:
                return "compose " + value.casefold(), args[i + 1:]
        return None
    if args and args[0].casefold() in {"image", "buildx"}:
        args = args[1:]
    if not args:
        return None
    operation = "rmi" if args[0].casefold() == "rm" and argv[1].casefold() == "image" else args[0].casefold()
    return operation, args[1:]


class Evidence:
    def __init__(self, raw):
        self.text = normalize_ocr(raw)
        self.runs = []
        self.screen_lines = []
        current = None
        output = []
        for line in self.text.splitlines():
            prompt = PROMPT.match(line)
            command = prompt["command"].strip() if prompt else line.strip()
            boundary = bool(prompt or BARE_BOUNDARY.match(line))
            if boundary:
                if current:
                    self.runs.append((*current, "\n".join(output)))
                current, output = docker_command(command), []
            else:
                self.screen_lines.append(line)
                if current:
                    output.append(line)
        if current:
            self.runs.append((*current, "\n".join(output)))
        self.screen = "\n".join(self.screen_lines)

    def matching(self, operation, selector):
        return [(target, output) for op, args, output in self.runs
                if op == operation and (target := selector(args))]

    def address(self, port):
        return has(rf"{WEB_START}{HOST}:{port}(?=$|[/?#\s])", self.screen)

    def visible_tag(self):
        # A version in a browser URL or a docker command isn't a visible tag row.
        return any(has(TAG_VALUE, line) and not has(rf"{WEB_START}(?:{HOST}[:/]|hub[.]docker[.]com)", line)
                   for line in self.screen_lines)


def hub_image(value):
    match = HUB_IMAGE.fullmatch(value)
    return match["owner"].casefold() if match and match["owner"].casefold() not in PLACEHOLDERS else ""


def nexus_address(value):
    match = NEXUS_ADDRESS.fullmatch(value.rstrip("/"))
    return match["host"].casefold() if match and match["host"].casefold() not in PLACEHOLDERS else ""


def nexus_image(value):
    match = NEXUS_IMAGE.fullmatch(value)
    return match["host"].casefold() if match and match["host"].casefold() not in PLACEHOLDERS else ""


def image_arg(args, parse):
    return next((reference for value in args if (reference := parse(value))), "")


def build_tag(args):
    for i, value in enumerate(args):
        if value in ("-t", "--tag") and i + 1 < len(args):
            if owner := hub_image(args[i + 1]):
                return owner
        elif value.startswith("--tag="):
            if owner := hub_image(value[6:]):
                return owner
        elif value.startswith("-t") and not value.startswith("--"):
            if owner := hub_image(value[2:]):
                return owner
    return ""


def registry_argument(args):
    if any(value in {"&&", "||", ";", "|"} for value in args):
        return None
    positions = []
    values = iter(args)
    for value in values:
        if value in {"-u", "--username", "-p", "--password"}:
            next(values, None)
        elif not value.startswith("-"):
            positions.append(value)
    return positions[0] if len(positions) == 1 else "" if not positions else None


def docker_hub(value):
    if value is None:
        return False
    return not value or bool(re.fullmatch(rf"(?:https?://)?{HUB_REGISTRY}(?:/v1)?/?", value, re.I))


def hub_account(args):
    return docker_hub(registry_argument(args))


def nexus_account(args):
    return nexus_address(registry_argument(args) or "")


def complete(pattern):
    return lambda _target, output: has(pattern, output) and not has(COMMAND_FAILURE, output)


def command_check(operation, selector):
    return lambda evidence: bool(evidence.matching(operation, selector))


def result_check(operation, selector, validate):
    return lambda evidence: any(validate(target, output) for target, output in evidence.matching(operation, selector))


def build_succeeded(owner, output):
    repo = rf"(?:{HUB_REGISTRY}/)?{re.escape(owner)}/my-app:1[.]0(?![\w.-])"
    return has(rf"\b(?:naming[ \t]+to|Successfully[ \t]+tagged|\btagged[ \t]+as)[ \t]+{repo}", output) and not has(COMMAND_FAILURE, output)


def tag_removed(owner, output):
    repo = rf"(?:{HUB_REGISTRY}/)?{re.escape(owner)}/my-app:1[.]0(?![\w.-])"
    return (has(rf"^[ \t]*Untagged[ \t]*:[ \t]*{repo}", output)
            or has(r"^[ \t]*Deleted[ \t]*:[ \t]*sha256[ \t]*:[ \t]*[0-9a-f]{8,}", output)) and not has(COMMAND_FAILURE, output)


def published_hub_repo(evidence):
    return any(m["owner"].casefold() not in PLACEHOLDERS for m in WEB_REPO.finditer(evidence.screen))


def compose_registry_config(evidence):
    # Common editor gutters add a leading line number to each visible YAML line.
    clean = re.sub(r"^[ \t]*[0-9]{1,5}[ \t]+(?=[\w-]+[ \t]*:)", "", evidence.text, flags=re.M)
    lines = clean.splitlines()
    for i, line in enumerate(lines):
        if not has(r"^[ \t]*my-app[ \t]*:[ \t]*(?:#.*)?$", line):
            continue
        service = []
        for row in lines[i + 1:]:
            if PROMPT.match(row) or has(r"^[ \t]*(?:services|mongo(?:db|-express)?|volumes|networks)[ \t]*:[ \t]*(?:#.*)?$", row):
                break
            service.append(row)
        block = "\n".join(service)
        for image in re.finditer(r"""^[ \t]*image[ \t]*:[ \t]*["']?([^"' \t\r\n#]+)""", block, FLAGS):
            if hub_image(image[1]) and not has(r"^[ \t]*build[ \t]*:", block):
                return True
    return False


def detached(args):
    return any(value in {"-d", "--detach", "--detach=true"} for value in args)


def pulled_and_started(_target, output):
    pulled = has(
        rf"(?<![\w./:-])(?:Image[ \t]+)?(?:(?:{HUB_REGISTRY}/)?{NAMESPACE}/)?my-app"
        r"(?::1[.]0)?[ \t]+(?:Pulling|Pulled|Downloaded)\b", output,
    )
    started = has(
        r"\b(?:Container[ \t]+[\w.-]*(?:my-app|mongo(?:db|-express)?)[\w.-]*[ \t]+(?:Started|Running)|"
        r"Creating[ \t]+[\w.-]*(?:my-app|mongo(?:db|-express)?)[\w.-]*[ .\t]+done)\b", output,
    )
    return pulled and started and not has(COMMAND_FAILURE, output)


def running_services(evidence):
    for _target, output in evidence.matching("compose ps", lambda _args: True):
        rows = {}
        current = None
        for line in output.splitlines():
            if start := SERVICE_ROW.match(line):
                current = start["name"].casefold()
                # The published staging compose.yaml calls service mongodb's
                # container "mongo"; Docker Compose ps prints its Name first.
                if current == "mongo":
                    current = "mongodb"
                rows[current] = [line]
            elif current and len(rows[current]) < 3 and line.strip():
                rows[current].append(line)
        if set(rows) != {"my-app", "mongodb", "mongo-express"}:
            continue
        rows = {name: " ".join(parts) for name, parts in rows.items()}
        if not all(has(PLAYING, row) and not has(r"\b(?:Exited|Restarting|Dead)\b", row) for row in rows.values()):
            continue
        if has(r"(?<!\d)3000[ \t]*->[ \t]*3000\b", rows["my-app"]) and has(
            r"(?<!\d)8080[ \t]*->[ \t]*8081\b", rows["mongo-express"]
        ):
            return True
    return False


def named_logout(target, output):
    for line in re.finditer(
        r"^[ \t]*(?:Removing login credentials for|Logged out (?:of|from))[ \t]+(\S+)", output, FLAGS,
    ):
        endpoint = line[1].strip("\"'")
        if (docker_hub(endpoint) if target is True else nexus_address(endpoint) == target):
            return True
    return False


def logout_output(target, output):
    return not has(COMMAND_FAILURE, output) and (
        named_logout(target, output) or has(r"^[ \t]*Logout[ \t]+Succeeded[.!]?[ \t]*$", output)
    )


HUB_ARG = lambda args: image_arg(args, hub_image)
NEXUS_ARG = lambda args: image_arg(args, nexus_image)
ANY_ARGS = lambda _args: True
CHECKS = [
    ("task1_image_build.png", "Task 1: Build and tag the Docker Hub image", [
        ("docker build with a Docker Hub namespace and my-app:1.0 tag", command_check("build", build_tag)),
        ("Successful build output naming the same tagged image", result_check("build", build_tag, build_succeeded)),
    ]),
    ("task1_push_denied.png", "Task 1: Show the signed-out push denial", [
        ("docker push targeting the namespaced Docker Hub image", command_check("push", HUB_ARG)),
        ("Registry authentication or access denial after that push", result_check("push", HUB_ARG, lambda _t, out: has(AUTH_DENIAL, out))),
    ]),
    ("task1_docker_login.png", "Task 1: Sign in to Docker Hub", [
        ("docker login for Docker Hub, not the Nexus endpoint", command_check("login", hub_account)),
        ("Login Succeeded after the Docker Hub login", result_check("login", hub_account, complete(LOGIN_OK))),
    ]),
    ("task1_image_push.png", "Task 1: Publish tag 1.0 to Docker Hub", [
        ("docker push for the Docker Hub my-app:1.0 image", command_check("push", HUB_ARG)),
        ("Final tag 1.0 registry digest confirming a completed push", result_check("push", HUB_ARG, complete(PUSH_DIGEST))),
    ]),
    ("task1_dockerhub_tag.png", "Task 1: Verify the published Docker Hub tag", [
        ("Browser address for the Docker Hub my-app repository", published_hub_repo),
        ("Docker Hub tag listing visibly shows 1.0", lambda e: has(r"\bTags?\b", e.screen) and e.visible_tag()),
    ]),
    ("task1_local_image_removed.png", "Task 1: Remove the local image tag", [
        ("docker rmi or docker image rm for the namespaced image tag", command_check("rmi", HUB_ARG)),
        ("Untagged or deleted output after the image removal", result_check("rmi", HUB_ARG, tag_removed)),
    ]),
    ("task2_registry_compose.png", "Task 2: Use the published image in Compose", [
        ("my-app service uses the Docker Hub image and has no active build key", compose_registry_config),
    ]),
    ("task2_compose_pull.png", "Task 2: Pull the image and start the Compose stack", [
        ("docker compose up in detached mode", command_check("compose up", detached)),
        ("Compose shows the app image pull and a stack service starting or running", result_check("compose up", detached, pulled_and_started)),
    ]),
    ("task2_compose_ps.png", "Task 2: Verify running containers and ports", [
        ("docker compose ps command", command_check("compose ps", ANY_ARGS)),
        ("my-app, mongodb and mongo-express running with app port 3000 and Mongo Express port 8080 published", running_services),
    ]),
    ("task2_mongo_express_webpage.png", "Task 2: Open Mongo Express", [
        ("Browser address for port 8080", lambda e: e.address(8080)),
        ("Authenticated Mongo Express page showing the database interface",
         lambda e: has(r"\bMongo[- \t\n]+Express\b", e.screen) and has(r"\bDatabases\b|\bCreate[ \t\n]+Database\b|\bDatabase[ \t\n]+Name\b", e.screen)),
    ]),
    ("task2_profile_webpage.png", "Task 2: Open the Node.js profile page", [
        ("Browser address for port 3000", lambda e: e.address(3000)),
        ("Visible User profile page", lambda e: has(r"\bUser[ \t\n]+Profile\b", e.screen)),
    ]),
    ("task3_nexus_login.png", "Task 3: Sign in to the Nexus Docker registry", [
        ("docker login targeting the Nexus Docker connector on port 8007", command_check("login", nexus_account)),
        ("Login Succeeded after login to Nexus", result_check("login", nexus_account, complete(LOGIN_OK))),
    ]),
    ("task3_nexus_push.png", "Task 3: Publish tag 1.0 to Nexus", [
        ("docker push to Nexus port 8007 for my-app:1.0", command_check("push", NEXUS_ARG)),
        ("Final tag 1.0 registry digest confirming the Nexus push", result_check("push", NEXUS_ARG, complete(PUSH_DIGEST))),
    ]),
    ("task3_nexus_tag.png", "Task 3: Verify the tag in Nexus Browse", [
        ("Browser address for the Nexus UI port 8006", lambda e: e.address(8006)),
        ("Nexus Browse shows docker-hosted, my-app and tag 1.0",
         lambda e: all(has(p, e.screen) for p in (r"\bdocker-hosted\b", r"\bmy-app\b", r"\btags?\b")) and e.visible_tag()),
    ]),
    ("task4_registry_logout.png", "Task 4: Log out of both registries", [
        ("Docker Hub logout command and its confirmation", result_check("logout", hub_account, logout_output)),
        ("Nexus port 8007 logout command and its confirmation", result_check("logout", nexus_account, logout_output)),
    ]),
]
PREDICATES = {filename: rules for filename, _label, rules in CHECKS}

# Git blob IDs of the sample images bundled with the Lab 11 README.
INSTRUCTOR_IMAGES = [
    "f16d34a33bfe4b05dc3f008b1dfe383f7cc8feff",
    "67c63c6eda10aad921860c2619e285a2423393a3",
    "aea2b2e1952002b2a5839295394b974c5ae2a67f",
    "806b679e56dc74633e871d9ec3187e524d520f41",
    "6f817ebc45830c5032bf1cb3ffa625c93dc2a87a",
    "f0cfc447e02e9edc992c97447d803b26fbe6dc9e",
    "f2f0d9413f0bfb61ce7ef5138334ecaa7858bb60",
]


def original_evidence_problems(check, text, username):
    if not text.strip():
        return ["unreadable OCR"]
    evidence = Evidence(text)
    problems = []
    if not grader.prompt_matches(username, evidence.text):
        problems.append("registered GitHub username@ubuntu prompt not detected")
    for description, predicate in PREDICATES[check["filename"]]:
        if not predicate(evidence):
            problems.append(description + " not detected")
    return problems

BROWSER_CHECKS = {
    "task1_dockerhub_tag.png", "task2_mongo_express_webpage.png",
    "task2_profile_webpage.png", "task3_nexus_tag.png",
}
TERMINAL_CHECKS = set(PREDICATES) - BROWSER_CHECKS - {"task2_registry_compose.png"}
IDENTITY_FAILURE = "registered GitHub username@ubuntu prompt not detected"
HUB_ORIGIN = r"(?<![a-z0-9./-])(?:https?://)?hub[.]docker[.]com(?=/|[ \t]|$)"
PORT_ADDRESS = rf"(?<![a-z0-9./-])(?:https?://)?{HOST}:(?P<port>3000|8006|8080)(?![0-9]|[ \t]*->)(?=[/?#\s]|$)"
FINISHED_DIGEST = (
    r"^[ \t|]*1[.]0[ \t]*:[ \t]*digest[ \t]*:[ \t]*sha[ \t]*256[ \t]*:"
    r"[ \t]*(?P<digest>[a-z0-9@£€¢?][a-z0-9@£€¢? \t]{7,110})[ \t]+size[ \t]*:[ \t]*[1-9]\d*\b"
)
REGISTRY_REF = re.compile(r"\bThe push refers to repository[ \t]*\[([^\]\s]+)\]", re.I)
SHELL_CONTEXT = re.compile(
    r"\b(?:(?:curl|wget|ssh)[ \t]+\S|docker(?:-compose)?[ \t]+"
    r"(?:build|login|logout|push|pull|tag|image|images|rmi|ps|exec|compose|up)\b)", re.I,
)
HUB_VARIABLE = re.compile(r"^\$(?:\{)?(?:DH_USER|DOCKERHUB_USERNAME)(?:\})?/my-app:1[.]0$", re.I)


def repair_terminal_text(raw):
    text = normalize_ocr(raw)
    # Common prompt, subcommand, version and registry punctuation errors in
    # actual screenshots. Do not guess a different numeric version or port.
    text = re.sub(r"(?mi)^([ \t]*)[{}|>\[\]\"'*]+(?=[\w.-]+[@©])", r"\1", text)
    text = re.sub(r"(?<=\w)@@+(?=ubunt[ou]\b)", "@", text, flags=re.I)
    text = re.sub(r"(?mi)^(?P<prefix>[ \t]*[^\r\n$#%]{0,155}?"
                  r"(?:nodejs[- /]app[- ]stag\w*|ubunt[ou]:[^\r\n]{0,100}?))"
                  r"[}>&§¢][ \t]*(?=(?:sudo[ \t]+)?d(?:ocker|ecker|ccker)\b)",
                  r"\g<prefix>$ ", text)
    text = re.sub(r"(?mi)^[ \t]*[\w.-]{2,25}[$#][ \t]*(?=(?:sudo[ \t]+)?docker\b)", "$ ", text)
    text = re.sub(r"(?i)\b(?:decker|dccker)(?=[ \t]+(?:compose|conpose|login|logout|build|push|rm[1il](?:i)?|emi)\b)", "docker", text)
    text = re.sub(r"(?i)\bdocker[ \t]+(?:rm[1il](?:i)?|emi)(?=[ \t]+\S)", "docker rmi", text)
    text = re.sub(r"(?i)\bmy[ \t]*[-]{1,3}[ \t]*app\b", "my-app", text)
    text = re.sub(r"(?i)(my-app[ \t]*:[ \t]*1[.])[@o](?=$|[ \t\r\n])", r"\g<1>0", text)
    text = re.sub(r"(?mi)(^[ \t|]*1[.])[@o](?=[ \t]*:[ \t]*digest)", r"\g<1>0", text)
    text = re.sub(r"(?i)\b(index[.][ \t]*docker[.]io)/v[il]/", r"\1/v1/", text)
    text = re.sub(r"(?mi)^([ \t]*Removing login credentials for)[ \t]*\n[ \t]*"
                  rf"(?=(?:https?://)?{HUB_REGISTRY}\b|{HOST}:8007\b)", r"\1 ", text)
    text = re.sub(rf"(?mi)(^Removing login credentials for (?:https?://)?{HUB_REGISTRY}/v1)[,;][ \t]*$", r"\1/", text)
    text = re.sub(r"(?i)\b(?:localhost|locallhost)[ \t]*:[ \t]*8[@o][@o]7\b", "localhost:8007", text)
    text = re.sub(r"(?i)\b(?:localhost|locallhost)(?=[ \t]*:[ \t]*8007\b)", "localhost", text)
    text = re.sub(r"(?mi)^([ \t]*)(?:[vVwW/✓✔√]{1,4})[ \t]*(?=(?:Image|Container|my-app)\b)", r"\1", text)
    text = re.sub(r"(?mi)(\b(?:naming[ \t]+to|unpacking[ \t]+to|Successfully[ \t]+tagged))[ \t]*\n"
                  rf"[ \t|=>]*((?:{HUB_REGISTRY}/)?{NAMESPACE}/my-app:1[.]0\b)", r"\1 \2", text)
    text = re.sub(r"(?mi)(\bdocker[ \t]+(?:build[ \t]+(?:-t|--tag)|push|rmi)[ \t]+[a-z0-9_.-]+)"
                  r"[ \t]*\n[ \t]*(?=[a-z0-9_.-]{1,10}/my-app:1[.]0\b)", r"\1", text)
    return text


def browser_text(raw):
    text = repair_terminal_text(raw)
    lines = []
    for line in text.splitlines():
        # Never borrow a port or a URL from a command beside the browser.
        if shell := SHELL_CONTEXT.search(line):
            line = line[:shell.start()]
        lines.append(line)
    return "\n".join(lines)


def browser_address(screen, port):
    lines = screen.splitlines()
    for i, line in enumerate(lines):
        for m in re.finditer(PORT_ADDRESS, line, re.I):
            if int(m["port"]) != port:
                continue
            prefix = line[:m.start()]
            if port_prefix(prefix):
                return True
            # The address bar's "Not secure" label can occupy two rows.
            if re.search(r"\bNot[ \t]+$", prefix, re.I) and i + 1 < len(lines):
                if re.match(r"[ \t]*secure\b", lines[i + 1], re.I) and port_prefix(prefix + "secure "):
                    return True
    return False


def port_prefix(prefix):
    # Chrome may have navigation glyphs and a "Not secure" warning before the
    # address. Do not treat a URL in a command, a container table or prose as one.
    if len(prefix) > 48 or has(r"[$#]", prefix):
        return False
    if re.fullmatch(r"[^a-z0-9]{0,20}|[^a-z0-9]{0,15}(?:[AGCQ][ \t\\]+){1,5}", prefix, re.I):
        return True
    icons = r"(?:[^a-z0-9]{0,8}[ACGQO]{1,3}){0,5}[^a-z0-9]{0,8}"
    if re.fullmatch(rf"{icons}(?:Not[ \t]*secure|Insecure)[ \t\\]*", prefix, re.I):
        return True
    # Chrome/Firefox toolbar icons sometimes OCR as G @®, € G, or Cc.
    # Without a security label, a visible navigation glyph is required.
    return bool(has(r"[<€©®@«‹>]", prefix) and re.fullmatch(icons, prefix, re.I))


def browser_hub(screen):
    for line in screen.splitlines():
        for url in re.finditer(HUB_ORIGIN, line, re.I):
            prefix = line[:url.start()]
            if len(prefix) > 50 or has(r"(?:[$#][ \t]+\w|\b(?:curl|wget|docker|docs)\b)", prefix):
                continue
            # A complete address is strongest. At typical split-screen widths,
            # Chrome truncates the end; require the repo name on the page too.
            path = line[url.end():]
            full = re.match(rf"/(?:r|repository/docker|repositories?)/({NAMESPACE})/my-app(?=[/?#\s]|$)", path, re.I)
            if full and full[1].casefold() not in PLACEHOLDERS:
                return True
            clipped = re.match(
                rf"/(?:r|repository/docker|repositories?)/({NAMESPACE})(?:/(?:m|my|my-|my-a|my-ap)?)?"
                r"(?:[.…]{1,3})?(?=[\s|]|$)", path, re.I,
            )
            if clipped and clipped[1].casefold().rstrip(".") not in PLACEHOLDERS and (
                has(r"\bRepositories[ \t/>]+my-app\b", screen)
                or has(rf"\b{re.escape(clipped[1].rstrip('.'))}/my-app\b", screen)
            ):
                return True
    return False


def browser_tag(screen):
    # OCR sometimes attaches the tag to a status dot. Require a tag printed as
    # a UI value; neither a repository URL nor a terminal digest alone counts.
    return any(has(r"(?:^[ \t|@©®●•+<>vV\\/\[\]iIeE]*|[ \t|]+)1[.]0"
                   r"(?=[ \t]*(?:$|(?:[A-Za-z]{1,2}[ \t]+)?Image\b|sha256\b|"
                   r"\d+[ \t]+(?:day|minute|second|hour)))", line)
               and not has(r"1[.]0[ \t]*:[ \t]*digest", line)
               for line in screen.splitlines())


def browser_checks(filename, raw, layout):
    original_screen = browser_text(raw)
    combined_screen = original_screen + "\n" + browser_text(layout)
    if filename == "task1_dockerhub_tag.png":
        return browser_hub(combined_screen) and has(r"\bTags?\b", combined_screen) and browser_tag(combined_screen)
    if filename == "task2_mongo_express_webpage.png":
        return browser_address(combined_screen, 8080) and has(r"\bMongo[- \t\n]+Express\b", combined_screen) and has(
            r"\bDatabases\b|\bCreate[ \t\n]+Database\b|\bDatabase[ \t\n]+Name\b", combined_screen,
        )
    if filename == "task2_profile_webpage.png":
        return browser_address(combined_screen, 3000) and has(r"\bUser[ \t\n]+Profile\b", combined_screen)
    component_tag = (
        has(r"^[ \t|]*Version[ \t]+1[.]0[ \t]*$", combined_screen)
        and has(r"^[ \t|]*Component[ \t]+my-app[ \t]*$", combined_screen)
        and has(r"\bBrowse\b", combined_screen)
    )
    return browser_address(combined_screen, 8006) and all(
        has(p, combined_screen) for p in (r"\bdocker-hosted\b", r"\bmy-app\b", r"\b(?:tags?|[BE]tags)\b")
    ) and (browser_tag(combined_screen) or component_tag)


def digest_proven(output):
    if has(PUSH_DIGEST, output):
        return True
    for match in re.finditer(FINISHED_DIGEST, output, FLAGS):
        value = re.sub(r"[ \t]", "", match["digest"])
        # A complete SHA-256 digest has 64 hex digits. Allow a few missing
        # or misread glyphs, but not arbitrary text followed by a size.
        hex_digits = len(re.findall(r"[0-9a-f]", value, re.I))
        if 56 <= len(value) <= 72 and hex_digits >= max(50, len(value) - 10):
            return True
    return False


def partial_push_target(args, repository, selector):
    if len(args) != 1:
        return False
    arg = args[0].casefold()
    if selector is HUB_ARG and HUB_VARIABLE.fullmatch(arg):
        return True
    if not has(r"^(?:[\w.-]+[/:]|[\w.-]+/m(?:y(?:-a(?:p)?)?)?)$", arg):
        return False
    return re.sub(rf"^{HUB_REGISTRY}/", "", repository.casefold()).startswith(
        re.sub(rf"^{HUB_REGISTRY}/", "", arg)
    )


def push_proven(evidence, selector):
    for op, args, output in evidence.runs:
        if op != "push" or has(COMMAND_FAILURE, output) or has(AUTH_DENIAL, output):
            continue
        expected = selector(args)
        echoed = [(m[1], selector([m[1] + ":1.0"])) for m in REGISTRY_REF.finditer(output)]
        # Only an exact accepted target or a visible partial/variable target
        # backed by the daemon's concrete repository response is sufficient.
        matches = expected and (not any(owner for _, owner in echoed) or any(owner == expected for _, owner in echoed))
        partial = any(owner and partial_push_target(args, ref, selector) for ref, owner in echoed)
        if (matches or partial) and digest_proven(output):
            return True
    return False


def build_proven(evidence):
    for op, args, output in evidence.runs:
        if op != "build" or has(COMMAND_FAILURE, output):
            continue
        for match in re.finditer(r"\b(?:naming to|unpacking to|Successfully tagged)[ \t]+(\S+)", output, FLAGS):
            actual = hub_image(match[1])
            if actual and (actual == build_tag(args) or any(HUB_VARIABLE.fullmatch(x) for x in args)):
                return True
    return False


def remove_proven(evidence):
    for op, args, output in evidence.runs:
        if op != "rmi" or has(COMMAND_FAILURE, output):
            continue
        for m in re.finditer(r"^[ \t]*(?:Untagged|Untageged)[ \t]*:[ \t]*(?:\n[ \t]*)?(\S+)", output, FLAGS):
            actual = hub_image(m[1])
            if actual and (actual == HUB_ARG(args) or any(HUB_VARIABLE.fullmatch(x) for x in args)
                           or (len(args) == 1 and has(rf"^{re.escape(actual)}/my(?:-app)?$", args[0]))):
                return True
    return False


def logout_proven(evidence):
    logouts = [(args, out) for op, args, out in evidence.runs if op == "logout"]
    for index, (args, out) in enumerate(logouts[:-1]):
        next_args, next_out = logouts[index + 1]
        nexus = nexus_account(next_args)
        # A pasted pair of commands may both be printed before the two outputs.
        # Each named registry still needs its own confirmation.
        if hub_account(args) and nexus and not has(COMMAND_FAILURE, out + "\n" + next_out):
            if named_logout(True, out + "\n" + next_out) and named_logout(nexus, next_out):
                return True
    return False


def compose_table_text(raw):
    text = repair_terminal_text(raw)
    # Only repair letter/zero lookalikes inside Docker's published-port
    # pairs. Never turn a different numeric port into the requested one.
    def port_pair(match):
        left, right = (m.casefold().translate(str.maketrans({"@": "0", "o": "0"})) for m in match.groups())
        return left + "->" + right if (left, right) in {("3000", "3000"), ("8080", "8081")} else match[0]

    text = re.sub(r"(?<![\w@])([38][0-9@o]{3})[ \t]*->[ \t]*([38][0-9@o]{3})(?=/|,|[ \t\r\n]|$)",
                  port_pair, text, flags=re.I)
    text = re.sub(r"\bUp[ \t]+Abou[ \t]*\n[ \t]*t[ \t]*(?=a[ \t]+minute\b)", "Up About ", text, flags=re.I)
    # Row parsing still checks all three service statuses and both port
    # mappings, with the docker compose ps command as the output boundary.
    return re.sub(
        r"(?mi)^([ \t]*[\w.-]{2,64})gubuntu(?=:[^\n$#]{0,155}[$#][ \t]*(?:sudo[ \t]+)?docker[ \t]+compose[ \t]+ps\b)",
        r"\1@ubuntu", text,
    )


def terminal_checks(check, text):
    evidence = Evidence(compose_table_text(text) if check["filename"] == "task2_compose_ps.png" else repair_terminal_text(text))
    specialized = {
        "task1_image_build.png": build_proven,
        "task1_image_push.png": lambda e: push_proven(e, HUB_ARG),
        "task1_local_image_removed.png": remove_proven,
        "task3_nexus_push.png": lambda e: push_proven(e, NEXUS_ARG),
        "task4_registry_logout.png": logout_proven,
    }
    return all(test(evidence) for _label, test in PREDICATES[check["filename"]]) or (
        check["filename"] in specialized and specialized[check["filename"]](evidence)
    )


def spatial_rows(tsv):
    words = []
    for line in tsv.splitlines()[1:]:
        f = line.split("\t", 11)
        if len(f) == 12 and f[0] == "5" and f[-1].strip():
            try:
                left, top, width, height = map(int, f[6:10])
                if height > 0 and float(f[10]) >= 15:
                    words.append((top + height / 2, left, height, width, f[-1]))
            except ValueError:
                continue
    rows = []
    for center, left, height, width, word in sorted(words):
        if rows and abs(rows[-1][0] - center) <= .5 * min(rows[-1][1], height):
            rows[-1][2].append((left, width, word))
        else:
            rows.append((center, height, [(left, width, word)]))
    return "\n".join(" ".join(word for _, _, word in sorted(row)) for _, _, row in rows)


def browser_panel(source):
    width, height = source.size
    # Only cut off a pane that resembles a separate terminal at one edge;
    # dark theme across the whole screen is not a reliable split marker.
    panels = [bounds for bounds in _dark_panel_bounds(source)
              if .23 * width < bounds[2] - bounds[0] < .72 * width
              and bounds[3] - bounds[1] > .18 * height
              and (bounds[0] < .10 * width or bounds[2] > .90 * width)]
    if not panels:
        return None
    left, _top, right, _bottom = max(panels, key=lambda box: (box[2] - box[0]) * (box[3] - box[1]))
    start, end = (right, width) if left < .10 * width else (0, left)
    return source.crop((start, 0, end, round(height * .90)))


def supplemental_layout(path, browser=False, isolate_browser=False):
    # Preserve physical lines when Tesseract's usual sparse pass splits Docker's
    # columns. One bounded pass; it never makes a failed submission ungradable.
    try:
        with Image.open(path) as opened:
            source = ImageOps.exif_transpose(opened).convert("RGB")
        if isolate_browser:
            source = browser_panel(source)
            if source is None:
                return ""
        elif browser:
            source = source.crop((0, 0, source.width, max(60, int(source.height * .25))))
        else:
            dark = _dark_panel_bounds(source)
            if dark:
                source = source.crop(max(dark, key=lambda box: (box[2] - box[0]) * (box[3] - box[1])))
        source.thumbnail((3100, 1900) if isolate_browser else (2350, 1400))
        if isolate_browser and source.width < 2100 and source.width * source.height < 2_000_000:
            scale = min(2.3, 3100 / source.width, 1900 / source.height)
            source = source.resize((round(source.width * scale), round(source.height * scale)), Image.Resampling.LANCZOS)
        elif not isolate_browser and source.width < 1450 and source.height * source.width < 1_500_000:
            source = source.resize((source.width * 2, source.height * 2), Image.Resampling.LANCZOS)
        gray = source.convert("L")
        if ImageStat.Stat(gray).mean[0] < 128:
            red, green, blue = source.split()
            gray = ImageOps.invert(ImageChops.lighter(ImageChops.lighter(red, green), blue))
        gray = ImageOps.autocontrast(gray, cutoff=1)
        with BytesIO() as buffer:
            ImageOps.expand(gray, border=10, fill="white").save(buffer, format="PNG")
            result = subprocess.run(
                ["tesseract", "stdin", "stdout", "--psm", "11" if browser or isolate_browser else "6", "--dpi", "300", "tsv"],
                input=buffer.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"}, check=False, timeout=10,
            )
        return spatial_rows(result.stdout.decode("utf-8", errors="replace")) if not result.returncode else ""
    except (OSError, ValueError, Image.DecompressionBombError, subprocess.TimeoutExpired):
        return ""


def focused_read(check, raw, username, path):
    filename = check["filename"]
    browser = filename in BROWSER_CHECKS
    # If the browser is already clear, focus the retry on the adjacent
    # terminal prompt instead of rereading only the browser's address bar.
    identity_only = browser and not grader.prompt_matches(username, raw) and browser_checks(filename, raw, "")
    first = supplemental_layout(path, browser=browser and not identity_only)
    if browser and (grader.prompt_matches(username, raw) or grader.prompt_matches(username, first)):
        if not browser_checks(filename, raw, first):
            # Some genuine split-screen browser windows show the URL near
            # the top and the tag much lower. Read that single pane without
            # letting adjacent terminal text break either of those lines.
            separated = supplemental_layout(path, isolate_browser=True)
            if separated:
                return first + "\n" + separated
    return first


def recover(check, raw, username, layout=""):
    filename = check["filename"]
    if not grader.prompt_matches(username, raw) and not grader.prompt_matches(username, layout):
        return False
    if filename in BROWSER_CHECKS:
        return browser_checks(filename, raw, layout)
    # The command and its outcome must pass together in a single reading.
    return terminal_checks(check, raw) or bool(layout and terminal_checks(check, layout))


@dataclass(frozen=True)
class VerifiedRead:
    problems: tuple


def evidence_problems(check, text, username):
    if isinstance(text, VerifiedRead):
        return list(text.problems)
    problems = original_evidence_problems(check, text, username)
    return [] if problems and recover(check, text, username) else problems


def resilient_ocr(read, checks, username):
    indexed = {Path(check["filename"]).stem: check for check in checks}

    def read_image(image, destination):
        text = read(image, destination)
        check = indexed.get(destination.stem)
        if check is None:
            return text
        problems = evidence_problems(check, text, username)
        filename = check["filename"]
        if not problems or filename not in TERMINAL_CHECKS | BROWSER_CHECKS:
            return VerifiedRead(tuple(problems))
        extra = focused_read(check, text, username, image)
        if extra and recover(check, text, username, extra):
            audit = os.environ.get("OCR_AUDIT_DIR", "").strip()
            if audit:
                combined = text + "\n\n[Independent Lab 11 OCR reread]\n" + extra
                output = "[REDACTED: OCR contained a visible credential. Inspect the image privately.]\n" if grader.credential_visible(combined) else combined
                (Path(audit) / destination.name).write_text(output, encoding="utf-8")
            return VerifiedRead(())
        return VerifiedRead(tuple(problems))

    return read_image


def main():
    parser = ArgumentParser(description="Grade DevOps Lab 11 screenshot and PDF evidence.")
    parser.add_argument("submission", type=Path)
    parser.add_argument("total_marks")
    parser.add_argument("github_username", nargs="?")
    args = parser.parse_args()
    try:
        total = Decimal(args.total_marks)
        if not total.is_finite() or total <= 0:
            raise ValueError("TOTAL_MARKS must be a positive finite number")
        for tool in ("git", "tesseract", "pdfinfo"):
            if not shutil.which(tool):
                raise RuntimeError("Required grading tool missing: " + tool)
        if len(CHECKS) != 15 or len(PREDICATES) != len(CHECKS):
            raise ValueError("Invalid Lab 11 evidence list")
        rubric = {
            "lab": "11",
            "screenshot_count": 15,
            "solution_pdf": "Lab11_Solution.pdf",
            "instructor_reference_git_blobs": INSTRUCTOR_IMAGES,
            "screenshots": [
                {"filename": filename, "label": label, "required": [{"label": d} for d, _ in rules]}
                for filename, label, rules in CHECKS
            ],
        }
        provided = args.github_username or os.environ.get("STUDENT_GITHUB_USERNAME", "")
        username = grader.normalize_username(provided) if provided else grader.detect_username(args.submission)
        grader.evidence_problems = evidence_problems
        shared_redaction = grader.credential_visible
        # Suppress recognized registry credentials in saved OCR, without changing marks.
        grader.credential_visible = lambda raw: shared_redaction(raw) or has(REDACTION, raw)
        grader.run_ocr = resilient_ocr(grader.run_ocr, rubric["screenshots"], username)
        result = grader.grade(args.submission, total, username, rubric)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 0
    except Exception as error:
        print(f"DevOps Lab 11 evidence check failed ({type(error).__name__}); no marks were changed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
PY
