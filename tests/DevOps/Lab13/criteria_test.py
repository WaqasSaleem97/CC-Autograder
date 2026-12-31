"""Regression checks using synthetic OCR, not student submissions."""
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

import grade as lab
from prompt_ocr import exact_prompt
import version_ocr

DIR = Path(__file__).resolve().parent
RUBRIC = lab.grader.load_rubric(DIR / "criteria.json")
CHECKS = {check["filename"]: check for check in RUBRIC["screenshots"]}
FIXTURES = json.loads((DIR / "lab13-ocr.json").read_text(encoding="utf-8"))
USER = "student-name"


class Lab13CriteriaTest(unittest.TestCase):
    def evaluate(self, name, text=None):
        return lab.evaluate(CHECKS[name], text if text is not None else FIXTURES["console"][name], USER)

    def test_all_required_cases_have_a_passing_fixture(self):
        self.assertEqual(RUBRIC["screenshot_count"], 19)
        self.assertEqual(RUBRIC["solution_pdf"], "Lab13_Solution.pdf")
        self.assertEqual(list(CHECKS), list(FIXTURES["console"]))
        for name in CHECKS:
            with self.subTest(name=name):
                problems, review = self.evaluate(name)
                self.assertEqual(problems, [])
                self.assertEqual(bool(review), bool(CHECKS[name].get("review")))

    def test_pipeline_overview_alternatives_are_reviewed(self):
        self.assertEqual(set(FIXTURES["overview"]), {name for name, c in CHECKS.items() if "overview" in c})
        for name, text in FIXTURES["overview"].items():
            with self.subTest(name=name):
                for requirement in CHECKS[name]["overview"]["required"]:
                    re.compile(requirement["pattern"])
                problems, review = self.evaluate(name, text)
                self.assertEqual(problems, [])
                self.assertTrue(review)
                self.assertTrue(self.evaluate(name, text.replace("student-name@ubuntu", "other-user@ubuntu"))[0])

    def test_student_scm_url_and_branch(self):
        name = "task1_pipeline_scm_config.png"
        text = FIXTURES["console"][name]
        self.assertFalse(self.evaluate(name, text.replace("student-name/", "STUDENT - NAME / "))[0])
        self.assertTrue(self.evaluate(name, text.replace("student-name/", "WaqasSaleem47/"))[0])
        self.assertTrue(self.evaluate(name, text.replace("*/jenkins-jobs", "*/main"))[0])

    def test_missing_jenkinsfile_distinct_from_checkout_failure(self):
        name = "task1_missing_jenkinsfile.png"
        text = FIXTURES["console"][name]
        self.assertTrue(self.evaluate(name, text.replace("Unable to find Jenkinsfile", "Failed to fetch"))[0])
        self.assertTrue(self.evaluate(name, text.replace("Finished: FAILURE", "Finished: SUCCESS"))[0])

    def test_github_editor_is_not_a_committed_root_file(self):
        name = "task1_jenkinsfile_on_github.png"
        text = FIXTURES["console"][name]
        uncommitted = text.replace("/blob/", "/new/").replace("Code   Blame   Raw", "Edit Preview Commit changes")
        self.assertTrue(self.evaluate(name, uncommitted)[0])
        nested = text.replace("jenkins-jobs/Jenkinsfile", "jenkins-jobs/ci/Jenkinsfile").replace("java-maven-app / Jenkinsfile", "java-maven-app / ci / Jenkinsfile")
        self.assertTrue(self.evaluate(name, nested)[0])

    def test_post_failure_requires_the_test_error_and_a_skipped_deploy(self):
        name = "task2_post_failure.png"
        text = FIXTURES["console"][name]
        for wrong in (
            text.replace("ERROR: Forcing failure in test stage", "ERROR: docker failed"),
            text.replace('Stage "Deploy" skipped due to earlier failure(s)', 'Stage "Deploy" failed'),
            FIXTURES["console"]["task2_post_success.png"],
            FIXTURES["overview"]["task2_post_success.png"],
        ):
            with self.subTest(output=wrong):
                self.assertTrue(self.evaluate(name, wrong)[0])

    def test_parity_uses_the_current_url_before_history_numbers(self):
        name = "task3_build_even.png"
        text = FIXTURES["console"][name]
        self.assertFalse(self.evaluate(name, text + "\nBuild History\n#13\n#12")[0])
        self.assertTrue(self.evaluate(name, text.replace("/14/console", "/15/console"))[0])
        self.assertIsNone(lab.visible_build_number("#13\n#12\nBuild time: 4s"))
        self.assertIsNone(lab.visible_build_number("App version 1.3.0\n[INFO] 20 files"))
        self.assertEqual(lab.visible_build_number("Dashboard > my-pipeline › #24\n#23\n#22".replace("›", ">")), 24)

    def test_odd_run_must_skip_build_not_test(self):
        name = "task3_build_odd.png"
        text = FIXTURES["console"][name]
        self.assertTrue(self.evaluate(name, text.replace("/15/console", "/14/console"))[0])
        self.assertTrue(self.evaluate(name, text.replace('Stage "Build" skipped', 'Stage "Test" skipped'))[0])
        self.assertTrue(self.evaluate(name, text.replace('Stage "Build" skipped due to when conditional', "building the application..."))[0])

    def test_audit_redacts_ambiguous_credentials_without_repeating_values(self):
        name = "task4_environment_credentials_console.png"
        text = FIXTURES["console"][name]
        self.assertTrue(lab.credential_visible(text))  # Generic label could contain a password.
        self.assertFalse(lab.credential_visible(text.replace("lab-docker-user", "****")))
        self.assertTrue(self.evaluate(name, text.replace("****", "synthetic-unmasked-value"))[0])
        self.assertTrue(self.evaluate(name, text.replace("Docker Hub credentials lab-docker-user", ""))[0])
        self.assertNotIn("synthetic-unmasked-value", str(self.evaluate(name, text.replace("****", "synthetic-unmasked-value"))))

    def test_scoped_password_requires_a_mask(self):
        name = "task4_with_credentials_console.png"
        text = FIXTURES["console"][name]
        self.assertFalse(lab.credential_visible(text))
        self.assertFalse(self.evaluate(name, text.replace("****", "* * ✱ *"))[0])
        self.assertFalse(self.evaluate(name, text + "\nDocker Hub password: ***")[0])
        unsafe = text + "\nDocker Hub password: ****synthetic-unmasked-value"
        self.assertTrue(lab.credential_visible(unsafe))
        self.assertTrue(self.evaluate(name, unsafe)[0])

    def test_maven_matches_the_tool_name_and_packaged_jar(self):
        tool = "task5_maven_tool_config.png"
        package = "task5_maven_package_console.png"
        self.assertTrue(self.evaluate(tool, FIXTURES["console"][tool].replace("Name\nMaven", "Name\nmaven-3"))[0])
        text = FIXTURES["console"][package]
        self.assertFalse(self.evaluate(package, text.replace("1.1.0-SNAPSHOT.jar", "1.1.7. jar"))[0])
        self.assertTrue(self.evaluate(package, text.replace("mvn package", "mvn test"))[0])
        self.assertTrue(self.evaluate(package, text.replace("target/", "old/"))[0])
        self.assertTrue(self.evaluate(package, text.replace("BUILD SUCCESS", "BUILD FAILURE"))[0])

    def test_form_selected_version_not_the_description_values(self):
        name = "task6_build_parameters.png"
        text = FIXTURES["console"][name]
        self.assertFalse(self.evaluate(name, text.replace("VERSION 1.2.0\nSelect the deployment Version", "VERSION\nSelect the deployment Version\n1.2.0"))[0])
        self.assertTrue(self.evaluate(name, text.replace("VERSION 1.2.0", "VERSION 1.3.0"))[0])
        self.assertTrue(self.evaluate(name, text.replace("EXEC_TESTS", "executeTests"))[0])

    def test_parameters_are_used_even_when_the_test_stage_is_skipped(self):
        enabled = "task6_tests_enabled_console.png"
        skipped = "task6_tests_skipped_console.png"
        for name in (enabled, skipped):
            with self.subTest(name=name):
                self.assertTrue(self.evaluate(name, FIXTURES["console"][name].replace("Target: 1.1.0", "Target: 1.3.0"))[0])
        self.assertTrue(self.evaluate(enabled, FIXTURES["console"][skipped])[0])
        self.assertTrue(self.evaluate(skipped, FIXTURES["console"][enabled])[0])

    def test_groovy_run_needs_the_build_app_output_and_success(self):
        name = "task7_groovy_pipeline_console.png"
        text = FIXTURES["console"][name]
        self.assertTrue(self.evaluate(name, text.replace("App 1.1.0...", "App 1.3.0..."))[0])
        self.assertTrue(self.evaluate(name, text.replace("Finished: SUCCESS", "Finished: FAILURE"))[0])
        self.assertTrue(self.evaluate(name, FIXTURES["console"]["task6_tests_enabled_console.png"])[0])


    def test_console_result_can_wrap_or_share_a_line_with_the_other_pane(self):
        name = "task1_missing_jenkinsfile.png"
        text = FIXTURES["console"][name].replace("Finished: FAILURE", "Finished:\nFAILURE")
        self.assertFalse(self.evaluate(name, text)[0])
        self.assertFalse(self.evaluate(name, text.replace("FAILURE", "FAILURE Terminal"))[0])
        self.assertTrue(self.evaluate(name, text.replace("FAILURE", "SUCCESS"))[0])

    def test_stages_view_uses_the_current_build_number_and_allows_omitted_nodes(self):
        def stages(number, row, details=""):
            return f"Jenkins | my-pipeline v | #{number} v Stages\n< #{number}\n{row}\n{details}\n#2\nstudent-name@ubuntu:~$"

        all_stages = "Checkout SCM Build Test Deploy Post Actions"
        cases = [
            ("task1_pipeline_success.png", stages(2, all_stages)),
            ("task2_post_success.png", stages(3, all_stages, "Pipeline finished\nPipeline succeeded")),
            ("task2_post_failure.png", stages(5, "Checkout SCM Build Test Post Actions", "Pipeline finished\nPipeline failed")),
            ("task3_test_branch_condition.png", stages(9, "Checkout SCM Build Deploy Post Actions")),
            ("task3_build_even.png", stages(14, all_stages)),
            ("task3_build_odd.png", stages(15, "Checkout SCM Test Deploy Post Actions")),
        ]
        for name, text in cases:
            with self.subTest(name=name):
                problems, review = self.evaluate(name, text)
                self.assertFalse(problems)
                self.assertTrue(review)
        self.assertTrue(self.evaluate("task3_build_odd.png", stages(14, "Checkout SCM Test Deploy Post Actions"))[0])
        self.assertTrue(self.evaluate("task2_post_success.png", cases[1][1] + "\nFinished: FAILURE")[0])
        self.assertTrue(self.evaluate("task2_post_failure.png", cases[2][1].replace("Pipeline failed", ""))[0])

    def test_current_build_heading_resolves_conflicting_ocr_urls(self):
        text = (
            "http://lab-host.invalid:8000/job/my-pipeline/12/console\n"
            "http://lab-host.invalid:8000/job/my-pipeline/14/console\n"
            "#14 - my-pipeline - Jenkins\n#9\n#11"
        )
        self.assertEqual(lab.visible_build_number(text), 14)
        self.assertIsNone(lab.visible_build_number(text.replace("#14 -", "#18 -")))

    def test_branch_field_can_be_separated_by_ocr_controls(self):
        name = "task1_pipeline_scm_config.png"
        text = FIXTURES["console"][name].replace("*/jenkins-jobs", "Help\nBuild options\n*/jenkins-jobs")
        self.assertFalse(self.evaluate(name, text)[0])
        self.assertTrue(self.evaluate(name, text.replace("*/jenkins-jobs", "*/main"))[0])

    def test_maven_package_can_be_proven_by_its_wrapped_jar_output(self):
        name = "task5_maven_package_console.png"
        text = FIXTURES["console"][name].replace("+ mvn package\n", "")
        text = text.replace("target/java-maven-app-1.1.0-SNAPSHOT.jar", "t arget /java-maven-\napp-1.1.0-\nSNAPSHOT. jar")
        self.assertFalse(self.evaluate(name, text)[0])
        self.assertTrue(self.evaluate(name, text.replace("SNAPSHOT. jar", "SNAPSHOT. jar.original"))[0])
        self.assertTrue(self.evaluate(name, text.replace("BUILD SUCCESS", "BUILD FAILURE"))[0])

    def test_maven_tool_exact_name_with_side_pane_text(self):
        name = "task5_maven_tool_config.png"
        text = FIXTURES["console"][name].replace("Name\nMaven", "Name Terminal\nMaven request time")
        self.assertFalse(self.evaluate(name, text)[0])
        self.assertTrue(self.evaluate(name, text.replace("Maven request time", "maven-3 request time"))[0])

    def test_build_form_values_can_be_reversed_and_mixed_with_sidebar(self):
        name = "task6_build_parameters.png"
        text = (
            "Build with Parameters\nVERSION Swap usage: 0%\n"
            "Stages Select the deployment Version\nPipeline Syntax 1.2.0 v\n"
            "ENVIRONMENT\nVersion to display on prod (e.g.,\n1.1.0, 1.2.0, 1.3.0)\n"
            "Configure 1.1.0 /tcp\nEXEC_TESTS\nstudent-name@ubuntu:~$"
        )
        problems, review = self.evaluate(name, text)
        self.assertFalse(problems)
        self.assertTrue(review)
        self.assertTrue(self.evaluate(name, text.replace("Pipeline Syntax 1.2.0 v", "Pipeline Syntax 1.1.0 v"))[0])
        self.assertTrue(self.evaluate(name, text.replace("Configure 1.1.0 /tcp", ""))[0])

    def test_console_versions_accept_zero_glyphs_but_reject_a_wrong_digit(self):
        name = "task6_tests_enabled_console.png"
        text = FIXTURES["console"][name].replace("Deploying version 1.2.0", "[Pipeline] } Deploying version 1.2.@ Terminal")
        text = text.replace("Target: 1.1.0", "Target:\n1.1.O")
        self.assertFalse(self.evaluate(name, text)[0])
        self.assertTrue(self.evaluate(name, text.replace("1.2.@", "1.2.8"))[0])
        self.assertTrue(self.evaluate(name, text.replace("1.1.O", "1.1.0.5"))[0])

    def test_console_version_recovery_requires_a_visible_slashed_zero(self):
        # Synthetic digit shapes, independent of runner fonts and student data.
        one = ("00100", "01100", "00100", "00100", "00100", "00100", "00100", "00100", "01110")
        dot = ("00",) * 7 + ("11", "11")
        glyphs = {
            "slashed zero": ("0011100", "0100010", "1000001", "1000111", "1001101",
                            "1011001", "1110001", "0100010", "0011100"),
            "six": ("0011100", "0100000", "1000000", "1000000", "1111100",
                    "1000010", "1000010", "0100010", "0011100"),
            "eight": ("0011100", "0100010", "0100010", "0100010", "0011100",
                      "0100010", "0100010", "0100010", "0011100"),
            "nine": ("0011100", "0100010", "0100010", "0100010", "0011110",
                     "0000010", "0000010", "0000100", "0011000"),
        }
        name = "task6_tests_enabled_console.png"
        text = FIXTURES["console"][name].replace("Target: 1.1.0", "Target: 1.1.8")
        with TemporaryDirectory() as tmp:
            for form, glyph in glyphs.items():
                with self.subTest(glyph=form):
                    lines = ["00" + "00".join(parts) + "00" for parts in zip(one, dot, one, dot, glyph)]
                    picture = Image.new("L", (len(lines[0]), len(lines)), "white")
                    picture.putdata([255 if pixel == "0" else 0 for line in lines for pixel in line])
                    path = Path(tmp) / "version.png"
                    picture.save(path)
                    words = [[{"text": "Target:"},
                              {"text": "1.1.8", "left": "0", "top": "0",
                               "width": str(picture.width), "height": str(picture.height)}]]
                    with patch.object(version_ocr, "_words_by_line", return_value=(words, 1)):
                        recovered = lab.enhance_console_ocr(path, Path(name).stem, text)
                    problems, review = self.evaluate(name, recovered)
                    if form == "slashed zero":
                        self.assertFalse(problems)
                        self.assertIn("slashed zero", review)
                        self.assertTrue(self.evaluate(name, recovered.replace("1.2.0", "1.1.0"))[0])
                    else:
                        self.assertEqual(recovered, text)
                        self.assertTrue(problems)

    def test_focused_prompt_requires_exact_username_and_ubuntu(self):
        self.assertTrue(exact_prompt("STUDENT-NAME@ubuntu:~/DevOps$ pwd", USER))
        for line in (
            "other-student@ubuntu:~$",
            "other-student-name@ubuntu:~$",
            "student-name@ubuntu-server:~$",
            "student-name@ubuntu",
            "student-name@ubuntu: connected",
        ):
            with self.subTest(line=line):
                self.assertEqual(exact_prompt(line, USER), "")

    def test_retry_confirms_only_the_missing_prompt(self):
        name = "task4_version_console.png"
        text = FIXTURES["console"][name].replace("student-name@ubuntu", "other-user@other-host")
        problems, _ = self.evaluate(name, text)
        self.assertEqual(problems, [lab.grader.MISSING_PROMPT])
        with patch.object(lab, "recover_prompt", return_value="STUDENT-NAME@ubuntu:~$") as recover:
            new_problems, review = lab.retry_terminal_prompt(Path("evidence.png"), CHECKS[name], text, USER, problems)
            self.assertFalse(new_problems)
            self.assertFalse(review)
            recover.assert_called_once()
            recover.reset_mock()

            wrong_version = text.replace("1.3.0", "1.2.0")
            problems, _ = self.evaluate(name, wrong_version)
            self.assertTrue(lab.retry_terminal_prompt(Path("evidence.png"), CHECKS[name], wrong_version, USER, problems)[0])
            recover.assert_not_called()


if __name__ == "__main__":
    unittest.main()
