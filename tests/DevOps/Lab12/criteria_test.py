"""Lab 12 evidence regressions using synthetic OCR, without student submissions."""
from pathlib import Path
import json
import unittest

import grade as lab

HERE = Path(__file__).resolve().parent
RUBRIC = lab.grader.load_rubric(HERE / "criteria.json")
CHECKS = {check["filename"]: check for check in RUBRIC["screenshots"]}
FIXTURES = json.loads((HERE / "lab12-ocr.json").read_text(encoding="utf-8"))
STUDENT = "fixture-student"


class Lab12CriteriaTests(unittest.TestCase):
    def problems(self, name, text=None, student=STUDENT):
        return lab.evidence_problems(CHECKS[name], FIXTURES[name] if text is None else text, student)

    def test_complete_lab_evidence(self):
        self.assertEqual(set(CHECKS), set(FIXTURES))
        self.assertEqual(len(CHECKS), 25)
        self.assertEqual(RUBRIC["solution_pdf"], "Lab12_Solution.pdf")
        self.assertEqual(len(set(RUBRIC["instructor_reference_git_blobs"])), 57)
        for name in CHECKS:
            with self.subTest(name=name):
                self.assertEqual(self.problems(name), [])

    def test_tolerates_ocr_spacing_and_preserves_identity(self):
        name = "task5_freestyle_script_console.png"
        text = FIXTURES[name].replace("jenkins-jobs", "jenkins – jobs")
        text = text.replace("freestyle-build.sh", "freestyle - build . sh")
        text = text.replace("fixture-student", "Fixture-Student")
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text, student="another-student"))

    def test_docker_run_requires_published_web_port(self):
        name = "task1_jenkins_running.png"
        text = FIXTURES[name].replace("8000->8080", "8080->8080")
        self.assertTrue(any("web port" in p for p in self.problems(name, text)))

    def test_available_plugin_does_not_prove_installation(self):
        name = "task2_jenkins_nodejs_plugin.png"
        text = FIXTURES[name].replace("pluginManager/installed", "pluginManager/available")
        text = text.replace("Installed plugins", "Available plugins").replace("Enabled  Name", "Install  Name")
        self.assertTrue(self.problems(name, text))

    def test_private_git_repo_can_use_a_different_default_branch(self):
        name = "task4_pull_repo_git_config.png"
        private = FIXTURES[name].replace("https://github.com/fixture-student/java-maven-app.git",
                                         "https://git.example.com/student/app.git").replace("*/main", "*/stable")
        self.assertEqual(self.problems(name, private), [])
        self.assertTrue(self.problems(name, private.replace("*/stable\n", "")))

    def test_test_count_and_skip_status_matter(self):
        name = "task5_maven_test_console.png"
        self.assertTrue(self.problems(name, FIXTURES[name].replace("Tests run: 1", "Tests run: 0")))
        self.assertTrue(self.problems(name, FIXTURES[name].replace("Skipped: 0", "Skipped: 1")))

    def test_jar_revision_is_not_hardcoded(self):
        name = "task5_maven_jar.png"
        self.assertEqual(self.problems(name, FIXTURES[name].replace("1.1.0-SNAPSHOT", "2.3.4")), [])
        no_jar = FIXTURES[name].replace("java-maven-app-1.1.0-SNAPSHOT.jar", "maven-archiver")
        self.assertTrue(self.problems(name, no_jar))

    def test_ocr_blank_lines_and_spaced_jar_extensions(self):
        config = "task4_pull_repo_git_config.png"
        config_text = FIXTURES[config].replace("\n*/main", "\n\n*/main")
        self.assertEqual(self.problems(config, config_text), [])
        for name in ("task5_maven_package_console.png", "task5_maven_jar.png"):
            with self.subTest(name=name):
                self.assertEqual(self.problems(name, FIXTURES[name].replace(".jar", ". jar")), [])

    def test_image_command_without_tagging_output_fails(self):
        name = "task6_docker_build_console.png"
        text = "\n".join(line for line in FIXTURES[name].splitlines() if "naming to" not in line)
        self.assertTrue(self.problems(name, text))

    def test_docker_hub_digest_does_not_satisfy_nexus_push(self):
        name = "task7_nexus_push_console.png"
        original = FIXTURES[name]
        digest = next(line for line in original.splitlines() if "digest:" in line)
        early = original.replace(digest + "\n", "")
        early = early.replace("+ docker push", digest + "\n+ docker push", 1)
        self.assertTrue(any("digest" in p for p in self.problems(name, early)))
        wrong_port = original.replace(":8007/", ":8006/")
        self.assertTrue(self.problems(name, wrong_port))

    def test_audit_redacts_jenkins_and_docker_secrets(self):
        path = "/var/jenkins_home/secrets/initialAdminPassword"
        self.assertTrue(lab.credential_visible("cat " + path + "\n" + "a9" * 16 + "\n"))
        self.assertTrue(lab.credential_visible("docker login -u example --password fake-secret-value"))
        self.assertTrue(lab.credential_visible("dckr_pat_testfixtureabc12345"))
        self.assertFalse(lab.credential_visible("ls /var/jenkins_home/secrets\ninitialAdminPassword\n"))
        self.assertFalse(lab.credential_visible('echo "$PASSWORD" | docker login -u "$USERNAME" --password-stdin'))


    def test_running_jenkins_lts_ocr_and_browser_prefixes(self):
        name = "task1_jenkins_running.png"
        self.assertFalse(self.problems(name, FIXTURES[name].replace("jenkins/jenkins:lts", "jenkins/jenkins:1ts")))
        self.assertTrue(self.problems(name, FIXTURES[name].replace("Up 2 minutes", "Exited (1) 2 minutes ago")))
        name = "task1_jenkins_dashboard.png"
        screenshot = FIXTURES[name]
        self.assertFalse(self.problems(name, screenshot.replace("http://192.0.2.25:8000/", "‹ ⟳ A Notsecure 192.0. 2.25:8000/")))
        wrong = screenshot.replace("http://192.0.2.25:8000/", "http://192.0.2.25:8080/\n0.0.0.0:8000 -> 8080/tcp")
        self.assertTrue(self.problems(name, wrong))

    def test_scm_fields_allow_ocr_split_values_but_require_a_clone_url(self):
        name = "task4_pull_repo_git_config.png"
        text = FIXTURES[name].replace("fixture-student/java-", "fixture-student /java-")
        text = text.replace("*/main", "Help\n* main")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace("https://github.com/fixture-student /java-maven-app.git", "https://github.com/settings")))

    def test_maven_zero_glyphs_and_impossible_counts(self):
        name = "task5_maven_test_console.png"
        text = FIXTURES[name].replace("Failures: 0, Errors: 0, Skipped: 0", "Failures: @, Errors: ©, Skipped: ®")
        text += "\n[INFO] Tests run: 1, Failures: 8, Errors: 0, Skipped: 6"
        self.assertFalse(self.problems(name, text))
        self.assertEqual(lab.evaluate(CHECKS[name], text, STUDENT)[1], "")
        self.assertTrue(self.problems(name, text.replace("Skipped: ®", "Skipped: 1")))
        self.assertTrue(self.problems(name, text + "\n[INFO] Tests are skipped."))

    def test_maven_plausible_conflicting_counts_are_reviewed(self):
        name = "task5_maven_test_console.png"
        text = FIXTURES[name] + "\n[INFO] Tests run: 1, Failures: 0, Errors: 0, Skipped: 1"
        problems, reason = lab.evaluate(CHECKS[name], text, STUDENT)
        self.assertFalse(problems)
        self.assertIn("conflicting", reason)

    def test_wrapped_package_jar_but_not_an_unrelated_or_original_jar(self):
        name = "task5_maven_package_console.png"
        text = FIXTURES[name].replace("target/java-maven-app-1.1.0-SNAPSHOT.jar", "target/java-\nMaven-app-1.1.@-SNAPSHOT. jar")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace("Maven-app", "other-app")))
        self.assertTrue(self.problems(name, text.replace(". jar", ". jar.original")))
        self.assertTrue(self.problems(name, FIXTURES[name].replace(next(line for line in FIXTURES[name].splitlines() if "Building jar" in line), "[INFO] Replacing main artifact with repackaged archive")))

    def test_local_docker_image_table_accepts_wrapped_columns(self):
        name = "task6_java_maven_image.png"
        text = FIXTURES[name].replace("docker images | grep java-maven-app", "docker image 1s java-maven-app:1.0").replace("1.0   089aaab4cdaa", "1.0\n089aaab4cdaa")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace("089aaab4cdaa   195MB", "")))
        self.assertTrue(self.problems(name, text.replace("java-maven-app:1.0\n089aaab4cdaa", "java-maven-app:1.6\n089aaab4cdaa")))

    def test_nexus_output_only_proves_the_matching_push(self):
        name = "task7_nexus_push_console.png"
        text = "\n".join(line for line in FIXTURES[name].splitlines() if not line.startswith("+ docker push"))
        self.assertFalse(self.problems(name, text.replace("1.0: digest: sha256", "1.@: digest: sha2S6")))
        wrong = text.replace("192.0.2.25:8007/java-maven-app", "fixture-student/java-maven-app")
        self.assertTrue(self.problems(name, wrong))
        unrelated = text.replace("b1a4cc0123a2: Layer", "The push refers to repository [fixture-student/java-maven-app]\nb1a4cc0123a2: Layer")
        self.assertTrue(self.problems(name, unrelated))
        self.assertTrue(self.problems(name, text.replace("1.0: digest", "1.6: digest")))

    def test_nexus_tree_tag_and_browser_address_ocr(self):
        name = "task7_nexus_image_tag.png"
        text = FIXTURES[name].replace("http://192.0.2.25:8006", "‹ ⟳ Notsecure 192.0. 2.25:8006").replace("tags\n1.0", "Btags\n1.@")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace("2.25:8006", "2.25:8007")))
        self.assertTrue(self.problems(name, text.replace("1.@", "1.8")))


    def test_nexus_digest_allows_ocr_punctuation_after_a_hex_prefix(self):
        name = "task7_nexus_push_console.png"
        text = FIXTURES[name]
        prefix = text.split("sha256:", 1)[0] + "sha256:"
        tail = "\nFinished: SUCCESS\nfixture-student@ubuntu:~$"
        self.assertFalse(self.problems(name, prefix + "ab1234cd: garbled output" + tail))
        self.assertTrue(self.problems(name, prefix + "ab1234c: garbled output" + tail))
        self.assertTrue(self.problems(name, prefix.replace(":8007/", ":8006/") + "ab1234cd:" + tail))

    def test_maven_home_may_wrap_below_its_label(self):
        name = "task3_maven_console.png"
        text = FIXTURES[name].replace("Maven home: /", "Maven home:\n/")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace("Maven home:\n/", "Maven home:\nnot a path /")))

    def test_console_accepts_extra_ocr_quotes_and_looks_like_the_upstream_job(self):
        name = "task3_nodejs_console.png"
        text = FIXTURES[name].replace("1st-Job", "“lst-Job")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace("lst-Job", "2nd-Job")))

    def test_downstream_radio_selection_needs_a_visual_check(self):
        name = "task3_downstream_trigger.png"
        text = FIXTURES[name].replace("Trigger only", "Tigger only")
        problems, review = lab.evaluate(CHECKS[name], text, STUDENT)
        self.assertFalse(problems)
        self.assertIn("selected", review)
        self.assertTrue(self.problems(name, text.replace("2nd-Job", "3rd-Job")))

    def test_jenkins_volume_paths_may_lose_underscores_during_ocr(self):
        name = "task1_jenkins_volume.png"
        text = FIXTURES[name].replace("/jenkins_home/_data", "/jenkins home/ data").replace("initialAdminPassword", "initial Admin Password")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace("initial Admin Password", "some-other-file")))

    def test_package_jar_can_be_listed_later_in_the_same_console(self):
        name = "task5_maven_package_console.png"
        text = FIXTURES[name]
        log = next(line for line in text.splitlines() if "Building jar:" in line)
        path = log.split("Building jar: ", 1)[1]
        text = text.replace(log, "[INFO] Replacing main artifact with repackaged archive")
        listing = f"-rw-r--r-- 1 jenkins jenkins 17M Dec 19 04:36 {path}"
        text = text.replace("Finished: SUCCESS", f"+ ls -lh {path}\n{listing}\nFinished: SUCCESS")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace(listing, "")))
        self.assertTrue(self.problems(name, text.replace(listing, listing + ".original")))
        self.assertTrue(self.problems(name, text.replace("BUILD SUCCESS", "BUILD FAILURE")))
        wrapped = FIXTURES[name].replace("Building jar: /", "Building jar:\n/")
        self.assertFalse(self.problems(name, wrapped))

    def test_docker_hub_tag_details_show_the_exact_pull_target(self):
        name = "task6_dockerhub_tag.png"
        text = (
            "https://hub.docker.com/r/fixture-student/java-maven-app/tags\n"
            "Repositories > java-maven-app > Tags\nFilter tags\n"
            "@10 docker pull fixture-student/java-maven-app:1.0\n"
            "fixture-student@ubuntu:~$"
        )
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace(":1.0", ":10")))
        wrong = text.replace("/java-maven-app/tags", "/my-app/tags").replace("> java-maven-app >", "> my-app >")
        self.assertTrue(self.problems(name, wrong))

    def test_docker_image_row_retains_version_when_image_id_has_ocr_noise(self):
        name = "task6_java_maven_image.png"
        text = FIXTURES[name].replace("java-maven-app:1.0   089aaab4cdaa", "Ljava-maven-app:1.0   089aa'ab4cdaa")
        self.assertFalse(self.problems(name, text))
        self.assertTrue(self.problems(name, text.replace(":1.0", ":1.8")))

    def test_nexus_accepts_the_tag_tree_icon_and_the_full_detail_path(self):
        name = "task7_nexus_image_tag.png"
        text = FIXTURES[name].replace("tags\n1.0", "Stags\nOB 1.0")
        self.assertFalse(self.problems(name, text))
        self.assertFalse(self.problems(name, text.replace("java-maven-app\nStags\nOB 1.0", "java-maven-app/tags/1.0")))
        self.assertTrue(self.problems(name, text.replace("1.0", "10")))


if __name__ == "__main__":
    unittest.main()
