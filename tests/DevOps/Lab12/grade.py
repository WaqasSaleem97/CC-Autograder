"""Lab 12 OCR normalization and audit redaction for the shared grader."""
from functools import partial
from pathlib import Path
import re
import sys
import unicodedata

LAB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB_DIR.parent))
import evidence_grader as grader


# Join OCR spaces around punctuation only in known Lab 12 names and paths.
PUNCTUATION_NAMES = (
    "Pull-Repo", "1st-Job", "2nd-Job", "jenkins-jobs", "docker-hosted",
    "java-maven-app", "freestyle-build.sh", "jenkins_home", "my-nodejs",
    "maven-3", "pom.xml", "build.xml", "changelog.xml", "docker.io",
    "hub.docker.com", "github.com", "pluginManager/installed",
    "pluginManager/available", "var/jenkins_home", "var/lib/docker/volumes",
    "jenkins_home/_data", "jobs/Pull-Repo", "workspace/Pull-Repo", "jenkins/jenkins",
)
NORMALIZERS = tuple(
    (
        re.compile(
            "".join(
                r"[ \t]*" + re.escape(ch) + r"[ \t]*" if ch in "-_./" else re.escape(ch)
                for ch in name
            ),
            re.IGNORECASE,
        ),
        name,
    )
    for name in PUNCTUATION_NAMES
)
CHARACTERS = str.maketrans({
    "“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "−": "-",
    "‑": "-", "│": "|", "→": "->", "›": ">",
})
TIMESTAMP = re.compile(r"^[ \t]*\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?[ \t]+", re.M)
BOOTSTRAP_CONTEXT = re.compile(
    r"\binitial[ \t]*admin[ \t]*password\b|"
    r"\binitial[ \t]+administrator[ \t]+password\b|"
    r"\bplease[ \t]+use[ \t]+the[ \t]+following[ \t]+password\b|"
    r"\bjenkins[ \t]+initial[ \t]+setup[ \t]+is[ \t]+required\b",
    re.I,
)
BOOTSTRAP_SECRET = re.compile(r"^[ \t|]*(?:[a-f0-9][ \t]*){32}[ \t|]*$", re.I | re.M)
DOCKER_TOKEN = re.compile(r"\bdckr_(?:pat|oat)_[a-z0-9_-]{12,}\b", re.I)
DOCKER_LOGIN_SECRET = re.compile(
    r"\bdocker[ \t]+login\b[^\n]*?[ \t]+(?:-p[ \t]+|--password(?:=|[ \t]+))"
    r"""["']?([^\s"']+)""",
    re.I,
)
GITHUB_REPO_URL = re.compile(
    r"\bhttps://github\.com[ \t]*/[ \t]*([a-z0-9_][a-z0-9_.-]*)"
    r"[ \t]*/[ \t]*([a-z0-9_][a-z0-9_.-]*)",
    re.I,
)
APP_JAR_PREFIX = re.compile(
    r"\bjava[ \t]*-[ \t]*(?:\n[ \t]*)?(?:m{1,2}aven|naven)"
    r"[ \t]*-[ \t]*(?:\n[ \t]*)?app(?=[ \t]*-)",
    re.I,
)
JAR_CONTINUATION = re.compile(
    r"(\bjava-maven-app[ \t]*-)[ \t]*\n[ \t]*(?=[0-9@©®])|"
    r"(\bjava-maven-app-[a-z0-9_.+-]+[ \t]*\.)[ \t]*\n[ \t]*(?=jar\b)|"
    r"(\btarget[ \t]*/)[ \t]*\n[ \t]*(?=java-maven-app-)",
    re.I,
)
JAR_VERSION_ZERO = re.compile(
    r"(\bjava-maven-app-)([0-9.@©®]+)(?=[-.])",
    re.I,
)
SUREFIRE_COUNTS = re.compile(
    r"\bTests[ \t\r\n]+run\s*[:,;]?\s*(\d+)[ \t]*,?\s+"
    r"Failures\s*[:,;]?\s*(\d+|[o@©®ø])[ \t]*,?\s+"
    r"Errors\s*[:,;]?\s*(\d+|[o@©®ø])[ \t]*,?\s+"
    r"Skipped\s*[:,;]?\s*(\d+|[o@©®ø])(?!\w)",
    re.I,
)
JENKINS_HOME_PATH = re.compile(
    r"(/(?:var|volumes))[ \t]*/[ \t]*jenkins(?:[ \t]*_[ \t]*|[ \t]+)home"
    r"(?=[ \t]*(?:/|[\"']|$))",
    re.I | re.M,
)
VOLUME_DATA_PATH = re.compile(
    r"(/var/lib/docker/volumes/jenkins_home)[ \t]*/[ \t]*(?:_[ \t]*)?data\b",
    re.I,
)


def normalize_ocr(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(CHARACTERS)
    for pattern, name in NORMALIZERS:
        text = pattern.sub(name, text)
    text = re.sub(r"\b(https?)[ \t]*:[ \t]*/[ \t]*/[ \t]*", r"\1://", text, flags=re.I)
    # The shared OCR modes can insert empty lines between a field and its value.
    text = "\n".join(line for line in TIMESTAMP.sub("", text).splitlines() if line.strip())
    text = GITHUB_REPO_URL.sub(r"https://github.com/\1/\2", text)
    text = JENKINS_HOME_PATH.sub(r"\1/jenkins_home", text)
    text = VOLUME_DATA_PATH.sub(r"\1/_data", text)
    text = APP_JAR_PREFIX.sub("java-maven-app", text)
    text = JAR_CONTINUATION.sub(lambda m: next(x for x in m.groups() if x), text)
    return JAR_VERSION_ZERO.sub(lambda m: m[1] + m[2].translate(str.maketrans("@©®", "000")), text)


def evidence_problems(check: dict, text: str, username: str) -> list[str]:
    return evaluate(check, text, username)[0]


def evaluate(check: dict, text: str, username: str) -> tuple[list[str], str]:
    normalized = normalize_ocr(text)
    problems = grader.evidence_problems(check, normalized, username)
    if problems:
        return problems, ""
    if check["filename"] == "task3_downstream_trigger.png":
        return [], "verify that Trigger only if build is stable is selected"
    if check["filename"] != "task5_maven_test_console.png":
        return [], ""
    # OCR passes occasionally disagree about the same numerical summary. A
    # report cannot skip or fail more tests than it ran. Flag plausible
    # contradictions for a person to resolve instead of discarding a clear pass.
    for count, *counts in SUREFIRE_COUNTS.findall(normalized):
        nonpassing = sum(int(value) for value in counts if value.isdecimal())
        if 0 < nonpassing <= int(count):
            return [], "verify conflicting failure, error, or skip counts in the Maven test output"
    return [], ""


def credential_visible(text: str) -> bool:
    """Redact OCR audit text, without exposing the value or changing marks."""
    if grader.credential_visible(text) or DOCKER_TOKEN.search(text):
        return True
    if BOOTSTRAP_CONTEXT.search(text) and BOOTSTRAP_SECRET.search(text):
        return True
    for match in DOCKER_LOGIN_SECRET.finditer(text):
        value = match[1]
        if not (
            value.startswith(("$", "<"))
            or re.fullmatch(r"[*•.]+|REDACTED|MASKED|HIDDEN", value, re.I)
        ):
            return True
    return False


def main() -> int:
    return grader.main(
        rubric_path=LAB_DIR / "criteria.json",
        evaluate=evaluate,
        read_ocr=partial(grader.run_ocr, needs_redaction=credential_visible),
    )


if __name__ == "__main__":
    raise SystemExit(main())
