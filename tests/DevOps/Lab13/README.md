# DevOps Lab 13 evidence grader

This grader uses the [published Lab 13 requirements](https://github.com/WaqasSaleem97/DevOps_F26/blob/bccd533d9f044c0b6c561f56ee0bc2276230c7d2/Labs/Lab13/README.md).
The existing GitHub Actions grading workflow already routes **DevOps** and
`Labs/Lab13` to `tests/DevOps/Lab13/test.sh`.

```bash
bash tests/DevOps/Lab13/test.sh /path/to/DevOps/Labs/Lab13 10 GitHubUsername
```

The 19 named screenshots and a readable `Lab13_Solution.pdf` are 20 equal
checks. The grader checks the registered Ubuntu prompt and task-specific
evidence; it ignores exam practice and does not execute student code. PDF
contents beyond basic validity are for instructor review.

Console evidence can earn an automatic pass. Maven's log that it wrote the
application JAR under target, together with BUILD SUCCESS, also proves
packaging when the command scrolls out of view. The grader accepts both
Pipeline Overview and the newer Stages view. When OCR can read the relevant
graph labels or form values but cannot establish an icon or
checkbox state, the grader awards provisional credit and flags the specific
item in the existing image audit. Keep **Manual review** enabled to confirm
those states before publishing. The grader also checks the shape of a
slashed zero when OCR reads it as 6, 8, or 9 in a required console version.
Such a recovery earns provisional credit for the reviewer to verify. When the
required evidence is otherwise present, a focused pass can reread a small
terminal next to the browser. It requires the exact registered username and
Ubuntu shell prompt. All existing review rules still apply.
OCR audit text is redacted when it appears to contain a visible credential.
The original evidence images are unchanged.

Run the focused tests with `python3 tests/DevOps/Lab13/criteria_test.py`, or
include them in the repository checks with `npm run check`.
