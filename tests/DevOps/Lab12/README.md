# DevOps Lab 12 evidence grader

Grades the [Jenkins Freestyle CI lab](https://github.com/WaqasSaleem97/DevOps_F26/blob/main/Labs/Lab12/README.md). Select the `DevOps` repository and `Labs/Lab12` in the existing grading workflow.

Run from the autograder checkout:

```bash
bash tests/DevOps/Lab12/test.sh /path/to/DevOps/Labs/Lab12 10 student-github-username
```

The 25 guided screenshots and `Lab12_Solution.pdf` receive equal credit. The grader uses the shared username prompt, screenshot filename, duplicate evidence, and PDF checks. It does not score exam screenshots or execute commands from submissions.

The rubric checks for outputs tied to the requested actions, such as the Jenkins port mapping, Maven test counts and JAR creation, a tagged image, and a digest after a push to the Nexus registry. A downstream trigger screenshot receives provisional credit until the selected threshold is reviewed. Detected credentials are redacted in saved OCR audit text.

The Maven checks accept OCR substitutions for zero and wrapped JAR paths. The package screenshot still needs a JAR filename, either from Maven itself or a file listing in the same successful console. Conflicting but plausible test counts are flagged for manual review.

Run the synthetic evidence regression checks with:

```bash
python3 tests/DevOps/Lab12/criteria_test.py
```
