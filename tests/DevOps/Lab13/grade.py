"""Evaluate Lab 13 console and Pipeline Overview evidence without running Jenkins."""
from functools import partial
from pathlib import Path
import re
import sys
import unicodedata

LAB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB_DIR.parent))
import evidence_grader as grader  # noqa: E402
from prompt_ocr import recover_prompt  # noqa: E402
from version_ocr import RECOVERY_NOTE, recover_console_versions  # noqa: E402


PUNCTUATION = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", "‑": "-", "−": "-",
    "│": "|", "→": ">", "›": ">", "»": ">",
    "✱": "*", "∗": "*", "✳": "*", "•": "*",
})
NAMES = (
    "github.com", "my-pipeline", "jenkins-jobs", "java-maven-app",
    "EXEC_TESTS", "script.groovy",
)
COMPACT = tuple(
    (re.compile("".join(
        r"[ \t]*" + re.escape(ch) + r"[ \t]*" if ch in "-_." else re.escape(ch)
        for ch in name
    ), re.IGNORECASE), name)
    for name in NAMES
)
FORK = re.compile(
    r"\bgithub\.com[ \t]*/[ \t]*([a-z0-9]+(?:[ \t]*-[ \t]*[a-z0-9]+)*)"
    r"[ \t]*/[ \t]*java-maven-app(?:[ \t]*\.[ \t]*git)?(?=$|[^a-z0-9._-])",
    re.I,
)
ROOT_BLOB = re.compile(r"[ \t]*/[ \t]*blob[ \t]*/[ \t]*jenkins-jobs[ \t]*/[ \t]*Jenkinsfile\b", re.I)
TIMESTAMP = re.compile(r"^[ \t]*(?:\[)?\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?(?:\])?[ \t]+", re.M)
APP_ARTIFACT = re.compile(
    r"\bjava[ \t]*-[ \t]*(?:\n[ \t]*)?(?:m{1,2}aven|naven)"
    r"[ \t]*-[ \t]*(?:\n[ \t]*)?app(?=[ \t]*-)",
    re.I,
)
JAR_HYPHEN_WRAP = re.compile(
    r"(\bjava-maven-app(?:-[a-z0-9_.@©®+-]+)?-)[ \t]*\n[ \t]*(?=[a-z0-9][a-z0-9_.@©®+-]*[ \t]*\.[ \t]*jar\b)",
    re.I,
)
JAR_EXTENSION_WRAP = re.compile(
    r"(\bjava-maven-app-[a-z0-9_.@©®+-]+[ \t]*\.)[ \t]*\n[ \t]*(?=jar\b)",
    re.I,
)
BUILD_NUMBER = (
    re.compile(r"/[ \t]*job[ \t]*/[ \t]*my-pipeline[ \t]*/[ \t]*(\d{1,12})(?=$|[/\s?#])", re.I),
    re.compile(
        r"\bmy-pipeline[ \t>|/vV§-]+#[ \t]*(\d{1,12})\b"
        r"|#[ \t]*(\d{1,12})[ \t]*-[ \t]*my-pipeline\b",
        re.I,
    ),
    re.compile(
        r"^[ \t|<>]*"
        r"(?:#[ \t]*|Build[ \t]+(?:#[ \t]*|(?:Number|No\.?)[ \t]*[:#]?[ \t]*))"
        r"(\d{1,12})(?=$|[ \t|])",
        re.I | re.M,
    ),
)
ENV_OUTPUT = re.compile(
    r"^[ \t|]*Docker[ \t]+Hub[ \t]+credentials(?:[ \t]*:[ \t]*|[ \t]+)(\S[^\r\n]*)$",
    re.I | re.M,
)
SCOPED_PASSWORD = re.compile(
    r"^[ \t|]*Docker[ \t]+Hub[ \t]+password[ \t]*:[ \t]*(\S[^\r\n]*)$",
    re.I | re.M,
)
# Require four stars in a passing screenshot. Other OCR passes may read fewer
# of the same stars, which is not itself evidence of a visible password.
MASK_LIKE = re.compile(r"(?:\*[ \t]*)+[ \t|]*")
TOKEN = re.compile(r"\b(?:dckr_(?:pat|oat)_[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{16,}|github_pat_[a-z0-9_]{20,})\b", re.I)


def normalize_ocr(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(PUNCTUATION)
    for pattern, canonical in COMPACT:
        text = pattern.sub(canonical, text)
    text = FORK.sub(lambda m: "github.com/" + re.sub(r"[ \t]", "", m[1]) + "/java-maven-app", text)
    text = ROOT_BLOB.sub("/blob/jenkins-jobs/Jenkinsfile", text)
    # Tesseract may insert empty lines between a heading and its field.
    text = "\n".join(line for line in TIMESTAMP.sub("", text).splitlines() if line.strip())
    text = APP_ARTIFACT.sub("java-maven-app", text)
    text = JAR_HYPHEN_WRAP.sub(r"\1", text)
    return JAR_EXTENSION_WRAP.sub(r"\1", text)


def visible_build_number(text: str) -> int | None:
    # Prefer the current build's URL or breadcrumb over build-history entries.
    candidates = [
        {int(value) for match in pattern.finditer(text) for value in match.groups() if value and int(value) > 0}
        for pattern in BUILD_NUMBER
    ]
    url, heading, bare = candidates
    if len(url) == 1:
        return next(iter(url))
    options = url & heading if url else heading or bare
    return next(iter(options)) if len(options) == 1 else None


def evaluate(check: dict, text: str, username: str) -> tuple[list[str], str]:
    normalized = normalize_ocr(text)
    problems = grader.evidence_problems(check, normalized, username)
    visual = check.get("review", "")
    overview = check.get("overview")
    if problems and overview:
        alternate = {**check, "required": overview["required"]}
        if not grader.evidence_problems(alternate, normalized, username):
            problems = []
            visual = overview["review"]

    if check.get("student_fork"):
        owners = {re.sub(r"[ \t]", "", m[1]).casefold() for m in FORK.finditer(normalized)}
        if username.casefold() not in owners:
            problems.append("GitHub repository URL for the registered account not detected")

    parity = check.get("build_parity")
    if parity:
        number = visible_build_number(normalized)
        if number is None:
            problems.append("one unambiguous Jenkins build number not detected")
        elif bool(number % 2) != (parity == "odd"):
            problems.append(f"build number is not {parity}")

    if check.get("scoped_password") and any(
        not MASK_LIKE.fullmatch(value) for value in SCOPED_PASSWORD.findall(normalized)
    ):
        problems.append("unmasked scoped password line detected")
    if not problems and RECOVERY_NOTE in text:
        visual = "verify the version output with the slashed zero in the Jenkins console"
    return problems, visual if not problems else ""


def credential_visible(text: str) -> bool:
    normalized = normalize_ocr(text)
    if grader.credential_visible(normalized) or TOKEN.search(normalized):
        return True
    # Both environment-binding echo statements have the same label, so treat
    # any unmasked value on those lines as sensitive when saving the OCR audit.
    return any(
        not MASK_LIKE.fullmatch(value)
        for pattern in (ENV_OUTPUT, SCOPED_PASSWORD)
        for value in pattern.findall(normalized)
    )


def retry_terminal_prompt(image: Path, check: dict, text: str, username: str, problems: list[str]):
    # This pass can confirm student identity only. Any other evidence problem
    # must still be judged by the original criteria.
    if problems != [grader.MISSING_PROMPT]:
        return problems, ""
    prompt = recover_prompt(image, username)
    if not prompt:
        return problems, ""
    return evaluate(check, text + "\n" + prompt, username)


def enhance_console_ocr(image: Path, stem: str, text: str) -> str:
    return text + recover_console_versions(image, stem, normalize_ocr(text))


if __name__ == "__main__":
    sys.exit(grader.main(
        rubric_path=LAB_DIR / "criteria.json",
        evaluate=evaluate,
        retry_evidence=retry_terminal_prompt,
        read_ocr=partial(
            grader.run_ocr, needs_redaction=credential_visible, enhance_text=enhance_console_ocr,
        ),
    ))
