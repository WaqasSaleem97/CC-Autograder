"""Offline rubric regression tests; no Docker or student code is run."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import evidence_grader as grader
from lab10_evidence import CounterEvidence, TerminalImage, terminal_ocr_reader, word_rows

LAB = 10
RUBRIC = grader.load_rubric(HERE / "criteria.json")
SAMPLES = json.loads((HERE / f"lab{LAB}-ocr.json").read_text(encoding="utf-8"))
CHECKS = {check["filename"]: check for check in RUBRIC["screenshots"]}
USER = "student-name"


class CriteriaTests(unittest.TestCase):
    def problems(self, name, text, username=USER):
        return CounterEvidence(grader.evidence_problems)(CHECKS[name], text, username)

    def test_every_published_file_has_a_passing_fixture_and_identity_check(self):
        self.assertEqual(len(CHECKS), 25)
        self.assertEqual(list(CHECKS), list(SAMPLES))
        self.assertEqual(RUBRIC["solution_pdf"], f"Lab{LAB}_Solution.pdf")
        for name, text in SAMPLES.items():
            with self.subTest(filename=name):
                self.assertEqual(self.problems(name, text), [])
                self.assertTrue(self.problems(name, text, "other-student"))
                self.assertTrue(self.problems(name, "student-name@ubuntu:~$ echo complete"))

    def test_wrong_task_evidence_fails(self):
        for name, cases in NEGATIVE.items():
            for source, target in cases:
                with self.subTest(filename=name, mutation=source):
                    self.assertIn(source, SAMPLES[name])
                    self.assertTrue(self.problems(name, SAMPLES[name].replace(source, target)))

    def test_after_refresh_must_show_an_actual_increase(self):
        first = "task4_counter_first_visit.png"
        after = "task4_counter_after_refresh.png"
        evaluate = CounterEvidence(grader.evidence_problems)
        def seen(filename, value):
            original = 1 if filename == first else 3
            return evaluate(CHECKS[filename], SAMPLES[filename].replace(
                f"page {original} times", f"page {value} times"), USER)
        self.assertEqual(seen(first, 7), [])
        self.assertTrue(seen(after, 7))
        self.assertTrue(seen(after, 6))
        self.assertEqual(seen(after, 8), [])
        # Missing first evidence doesn't cost a second mark if the refresh
        # screenshot independently shows more than one count.
        self.assertEqual(CounterEvidence(grader.evidence_problems)(
            CHECKS[after], SAMPLES[after], USER), [])
        self.assertTrue(CounterEvidence(grader.evidence_problems)(
            CHECKS[after], SAMPLES[after].replace("page 3 times", "page 1 times"), USER))

    def test_cleanup_reads_noisy_checkmarks_and_keeps_all_removal_requirements(self):
        name = "task6_compose_down_volumes.png"
        text = (SAMPLES[name].replace("docker compose down -v", "decker conpose down —-volumes")
                .replace("✔ Container", "JvContainer").replace("✔ Volume", "¥ Volume")
                .replace("task6_wp_data", "task6 wp data").replace("task6_db_data", "task6_ db_ data"))
        self.assertTrue(grader.evidence_problems(CHECKS[name], text, USER))
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text, "other-student"))
        self.assertTrue(self.problems(name, text.replace("wp data Removed", "wp data Removing")))
        self.assertTrue(self.problems(name, text.replace("task6 wp data", "task2 wp data")))
        self.assertTrue(self.problems(name, text + "\nError response from daemon\n"))

    def test_color_cleanup_reread_requires_complete_evidence_in_one_view(self):
        name = "task7_compose_down_volumes.png"
        example = SAMPLES[name]
        without_status = example.replace(" Removed", "")
        command, _, resources = example.partition("\n")

        def grade(original, views):
            item = TerminalImage(original, Path(name), "cleanup.txt")
            with patch("lab10_evidence.terminal_layouts", return_value=iter(views)), \
                    patch.dict(os.environ, {"OCR_AUDIT_DIR": ""}):
                return self.problems(name, item)

        self.assertEqual(grade(without_status, [example]), [])
        self.assertTrue(grade(without_status, [command, resources]))
        self.assertTrue(grade(without_status, [example.replace("Student-Name", "other-student")]))
        self.assertTrue(grade(without_status, [example.replace("my-app Removed", "my-app Stopping")]))
        self.assertTrue(grade(without_status, [example.replace("--volumes", "")]))
        self.assertTrue(grade(without_status + "\nError response from daemon\n", [example]))
        with patch("lab10_evidence.terminal_layouts") as optional:
            self.assertEqual(self.problems(name, TerminalImage(example, Path(name), "cleanup.txt")), [])
            optional.assert_not_called()

    def test_status_words_are_aligned_to_the_correct_image_row(self):
        header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
        words = [(10, 20, "Volume"), (70, 20, "task6_wp_data"),
                 (10, 45, "Volume"), (70, 45, "task6_db_data"),
                 (230, 20, "Removing"), (230, 46, "Removed"),
                 (1020, 20, "Removed")]
        data = header + "\n" + "\n".join(
            f"5\t1\t1\t1\t1\t1\t{x}\t{y}\t45\t14\t91\t{word}" for x, y, word in words
        )
        self.assertEqual(word_rows(data).splitlines(), [
            "Volume task6_wp_data Removing | Removed", "Volume task6_db_data Removed",
        ])

    def test_recovered_ocr_keeps_credentials_out_of_the_audit_file(self):
        name = "task2_compose_down.png"
        text = SAMPLES[name].replace(" Removed", "")
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"OCR_AUDIT_DIR": directory}), \
                patch("lab10_evidence.terminal_layouts", return_value=iter([
                    SAMPLES[name] + "\npassword=sample-private-value\n",
                ])):
            item = TerminalImage(text, Path(name), "cleanup.txt")
            self.assertEqual(self.problems(name, item), [])
            self.assertIn("[REDACTED:", (Path(directory) / "cleanup.txt").read_text())

    def test_terminal_reread_can_recover_compose_ps_without_borrowing_ports(self):
        name = "task4_compose_ps.png"
        current = SAMPLES[name].replace("Up 8 seconds\n0.0.0.0:", "Up 8 seconds 0.0.0.0:")
        original = current.replace("8000->5000/tcp", "8001->5000/tcp")
        reader = terminal_ocr_reader(lambda *_: original)
        image = reader(Path(name), Path(name).with_suffix(".txt"))
        self.assertIsInstance(image, TerminalImage)
        self.assertEqual(reader(Path(name), Path("task4_counter_first_visit.txt")), original)
        with patch.dict(os.environ, {"OCR_AUDIT_DIR": ""}), \
                patch("lab10_evidence.terminal_layouts", return_value=iter([current])):
            self.assertEqual(self.problems(name, image), [])
        other_row = current.replace("0.0.0.0:8000", '\nsidecar alpine "health" sidecar 7 days ago Up 7 days 0.0.0.0:8000')
        with patch("lab10_evidence.terminal_layouts", return_value=iter([other_row])):
            self.assertTrue(self.problems(name, image))

    def test_compose_yaml_preserves_required_list_values_when_dash_is_misread(self):
        name = "task5_compose_files.png"
        text = SAMPLES[name].replace('- "8000:5000"', '—- "8000:5000"')
        self.assertTrue(grader.evidence_problems(CHECKS[name], text, USER))
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text.replace("8000:5000", "8001:5000")))

    def test_profile_with_name_and_email_does_not_require_interests(self):
        name = "task7_profile_webpage.png"
        text = SAMPLES[name].replace("Interests: coding\n", "")
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text.replace("Email: demo@example.test", "Updated profile")))
        self.assertTrue(self.problems(name, text.replace(":3000", ":3001")))

    def test_browser_reread_requires_exact_prompt_and_separately_verified_page(self):
        name = "task7_mongo_express_webpage.png"
        body = SAMPLES[name].replace("Student-Name@ubuntu:~$ docker compose ps\n", "")
        reader = terminal_ocr_reader(lambda *_: body)
        item = reader(Path(name), Path(name).with_suffix(".txt"))
        self.assertIsInstance(item, TerminalImage)
        self.assertTrue(self.problems(name, body))
        with patch.dict(os.environ, {"OCR_AUDIT_DIR": ""}), \
                patch("lab10_evidence.terminal_layouts", return_value=iter(["STUDENT-NAME@ubuntu:~/DevOps$ ls"])):
            self.assertEqual(self.problems(name, item), [])
        for wrong in ("student-name-other@ubuntu:~$ ls", "student-name@wrong-host:~$ ls",
                      "echo student-name@ubuntu:~$ test", "student-name\nubuntu\n"):
            with patch("lab10_evidence.terminal_layouts", return_value=iter([wrong])):
                self.assertTrue(self.problems(name, item))
        with patch("lab10_evidence.terminal_layouts") as reread:
            bad_port = TerminalImage(body.replace(":8080", ":8081"), Path(name), "unused.txt")
            self.assertTrue(self.problems(name, bad_port))
            reread.assert_not_called()

    def test_curl_html_recovery_stays_with_its_command(self):
        name = "task1_nginx_curl.png"
        text = "\n".join(line.replace("<title>", "<titles") for line in SAMPLES[name].splitlines()
                         if not line.startswith("<h1>"))
        self.assertTrue(grader.evidence_problems(CHECKS[name], text, USER))
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text.replace("<titles", "Student-Name@ubuntu:~$ cat index.html\n<titles")))
        self.assertTrue(self.problems(name, text.replace("http://nginx_container", "http://some-other-server")))
        self.assertTrue(self.problems(name, text.replace("<!DOCTYPE html>", "curl: (6) Could not resolve host")))

    def test_long_logs_still_need_a_command_and_the_expected_startup_output(self):
        name = "task7_compose_logs.png"
        command = SAMPLES[name].splitlines()[0] + " ~-tail=10"
        record = 'mongo | {"t":{"$date":"2000-01-01"}, "msg":"' + "x" * 490 + '"}'
        text = "\n".join([command, *([record] * 64),
                          "my-app | app listening on port 3000!"])
        self.assertTrue(grader.evidence_problems(CHECKS[name], text, USER))
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text.replace("port 3000!", "port 3001!")))
        self.assertTrue(self.problems(name, text.replace("docker compose logs", "docker compose ps")))
        self.assertTrue(self.problems(name, text.replace("\nmy-app", "\nStudent-Name@ubuntu:~$ ls\nmy-app")))

    def test_compose_ps_never_borrows_a_neighbor_rows_ports_on_recovery(self):
        name = "task7_compose_ps.png"
        text = SAMPLES[name].replace("\nmongo-express", "\n|mongo-express").replace("\nmy-app", "\nmy~-app")
        self.assertTrue(grader.evidence_problems(CHECKS[name], text, USER))
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text.replace("8080->8081", "8081->8081")))
        self.assertTrue(self.problems(name, text.replace(
            "0.0.0.0:8080->8081/tcp",
            '\nsidecar alpine "sleep infinity" sidecar 12 seconds ago Up 11 seconds 0.0.0.0:8080->8081/tcp',
        )))

    def test_compose_file_headers_dont_require_a_specific_editor(self):
        name = "task5_compose_files.png"
        text = (SAMPLES[name].replace("cat infra.yaml", "tail -n +1 *.yaml\n==> infra.yaml <==")
                .replace("student-name@ubuntu:~$ cat compose.yaml", "==> compose.yaml <=="))
        self.assertTrue(grader.evidence_problems(CHECKS[name], text, USER))
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text.replace("==> infra.yaml <==", "==> other.yaml <==")))
        self.assertTrue(self.problems(name, text.replace("- infra.yaml", "- other.yaml")))

    def test_mongodb_json_log_is_not_mistaken_for_a_shell_prompt(self):
        name = "task7_compose_logs.png"
        text = SAMPLES[name].replace("my-app  |", 'mongo | {"t":{"$date":"2000-01-01"},'
                                     '"msg":"' + "x" * 490 + '"}\nmy-app  |')
        self.assertTrue(grader.evidence_problems(CHECKS[name], text, USER))
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text.replace("on port 3000", "on port 3001")
                                      .replace(":8081", ":8082")))
        self.assertTrue(self.problems(name, text.replace("\nmy-app", "\nstudent-name@ubuntu:~$ ls\nmy-app")))

    def test_browser_ip_ocr_punctuation_does_not_change_the_port(self):
        name = "task7_mongo_express_webpage.png"
        text = SAMPLES[name].replace("http://192.0.2.24", "A Notsecure 192.0,2.24")
        self.assertTrue(grader.evidence_problems(CHECKS[name], text, USER))
        self.assertEqual(self.problems(name, text), [])
        self.assertTrue(self.problems(name, text.replace(":8080", ":8081")))
        self.assertTrue(self.problems(name, text.replace(":8080", ":8080->8081/tcp")))


NEGATIVE = {
    "task1_compose_yaml.png": [("9000:80", "9001:80"), ("sleep", "exit"), ("ubuntu:latest", "debian:latest")],
    "task1_compose_ps.png": [("9000->80", "9000->81"), ("Up 2 seconds", "Exited (0)")],
    "task1_nginx_curl.png": [("curl http://nginx_container", "curl http://another-host"),
                             ("Welcome to nginx!", "404 Not Found")],
    "task1_nginx_ping.png": [("icmp_seq=1", "Destination Host Unreachable")],
    "task1_nginx_webpage.png": [(":9000", ":9001")],
    "task2_compose_ps.png": [("8000->5000", "8000->5001"), ("task2-web-1", "task4-web-1")],
    "task2_flask_webpage.png": [("Flask inside Docker", "Flask updated with Compose Watch!"), (":8000", ":8001")],
    "task2_compose_down.png": [("task2-web-1 Removed", "task2-web-1 Removing")],
    "task3_compose_watch.png": [("Detected change in '/code/app.py', reloading", "Debugger active"),
                                 ("/code/app.py", "/code/other.py")],
    "task3_flask_updated_page.png": [("Flask updated with Compose Watch", "Flask inside Docker")],
    "task4_compose_ps.png": [
        ("Up 8 seconds   6379/tcp", "Exited (0) 6379/tcp"),
        ("0.0.0.0:8000->5000/tcp, [::]:8000->5000/tcp",
         'task4-db-1 postgres "p" db 12 sec ago Up 8 seconds 0.0.0.0:8000->5000/tcp'),
    ],
    "task4_counter_first_visit.png": [("page 1 times", "page 0 times")],
    "task4_counter_after_refresh.png": [("page 3 times", "counter disabled")],
    "task4_compose_down.png": [("task4-redis-1 Removed", "task4-redis-1 Running")],
    "task5_compose_files.png": [
        ("cat infra.yaml", "cat unrelated.yaml"), ("- infra.yaml", "- different.yaml"),
        ("image: redis:alpine", "image: postgres:latest"), ("- redis", "- db"),
    ],
    "task5_counter_page.png": [("page 3 times", "page 1 times"), (":8000", ":9000")],
    "task5_compose_down.png": [("task5-web-1", "task4-web-1")],
    "task6_compose_ps.png": [("80->80", "80->8080"), ("task6-db-1", "task6-other-1")],
    "task6_wordpress_dashboard.png": [("/wp-admin/", "/wp-login.php"), ("Dashboard", "Log in"),
                                       ("192.0.2.24/wp-admin", "192.0.2.24:8000/wp-admin")],
    "task6_compose_down_volumes.png": [("compose down -v", "compose down"),
                                        ("task6_wp_data Removed", "task6_wp_data Removing")],
    "task7_mongo_express_webpage.png": [("Databases\nCreate Database", "Login required"), (":8080", ":8081")],
    "task7_profile_webpage.png": [("User profile", "Internal Server Error")],
    "task7_compose_ps.png": [("8080->8081", "8081->8081"), ("27017->27017", "27018->27017")],
    "task7_compose_logs.png": [
        ("app listening on port 3000!\nmongo-express | Mongo Express server listening at http://0.0.0.0:8081",
         "failed to start"),
    ],
    "task7_compose_down_volumes.png": [("my-app Removed", "my-app Removing"),
                                        ("nodejs-app-staging_mongo-data Removed", "nodejs-app-staging_mongo-data Removing")],
}


if __name__ == "__main__":
    unittest.main()
