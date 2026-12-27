"""Lab 12 OCR normalization and audit redaction for the shared grader."""
from pathlib import Path
import re
import sys
import unicodedata

LAB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB_DIR.parent))
import evidence_grader as grader


SHARED_PROBLEMS = grader.evidence_problems
SHARED_REDACTION = grader.credential_visible

# Join OCR spaces around punctuation only in known Lab 12 names and paths.
PUNCTUATION_NAMES = (
    "Pull-Repo", "1st-Job", "2nd-Job", "jenkins-jobs", "docker-hosted",
    "java-maven-app", "freestyle-build.sh", "jenkins_home", "my-nodejs",
    "maven-3", "pom.xml", "build.xml", "changelog.xml", "docker.io",
    "hub.docker.com", "github.com", "pluginManager/installed",
    "pluginManager/available", "var/jenkins_home", "var/lib/docker/volumes",
    "jenkins_home/_data", "jobs/Pull-Repo", "workspace/Pull-Repo",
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


def normalize_ocr(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(CHARACTERS)
    for pattern, name in NORMALIZERS:
        text = pattern.sub(name, text)
    text = re.sub(r"\b(https?)[ \t]*:[ \t]*/[ \t]*/[ \t]*", r"\1://", text, flags=re.I)
    # The shared OCR modes can insert empty lines between a field and its value.
    return "\n".join(line for line in TIMESTAMP.sub("", text).splitlines() if line.strip())


def evidence_problems(check: dict, text: str, username: str) -> list[str]:
    return SHARED_PROBLEMS(check, normalize_ocr(text), username)


def credential_visible(text: str) -> bool:
    """Redact OCR audit text, without exposing the value or changing marks."""
    if SHARED_REDACTION(text) or DOCKER_TOKEN.search(text):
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
    grader.evidence_problems = evidence_problems
    grader.credential_visible = credential_visible
    sys.argv.insert(1, str(LAB_DIR / "criteria.json"))
    return grader.main()


if __name__ == "__main__":
    raise SystemExit(main())
