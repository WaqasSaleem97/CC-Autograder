"""Offline rubric regression tests; no Docker or student code is run."""
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import evidence_grader as grader

LAB = 9
RUBRIC = grader.load_rubric(HERE / "criteria.json")
SAMPLES = json.loads((HERE / f"lab{LAB}-ocr.json").read_text(encoding="utf-8"))
CHECKS = {check["filename"]: check for check in RUBRIC["screenshots"]}
USER = "student-name"


class CriteriaTests(unittest.TestCase):
    def problems(self, name, text, username=USER):
        return grader.evidence_problems(CHECKS[name], text, username)

    def test_every_published_file_has_a_passing_fixture_and_identity_check(self):
        self.assertEqual(len(CHECKS), 13)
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

    def test_prune_cancellation_and_zero_reclaim_both_count(self):
        name = "task6_volume_prune.png"
        confirmed = SAMPLES[name].replace("[y/N] n", "[y/N] y\nTotal reclaimed space: 0B")
        self.assertEqual(self.problems(name, confirmed), [])
        self.assertEqual(self.problems(name, SAMPLES[name]), [])


NEGATIVE = {
    "task1_image_build.png": [("-t volume-demo .", "-t other-image ."),
                              ("naming to", "unrelated output"),
                              ("FINISHED", "ERROR: failed to solve")],
    "task1_container1_write.png": [("cat myfile\nData", "cat myfile\nDifferent data"),
                                        ("cd /myvolume1", "cd /tmp"),
                                        ("\nexit\nStudent-Name@ubuntu:~$", "\nexit\nroot@172ab3d49ffe:/#")],
    "task1_volume_inspect.png": [('"Type":"volume"', '"Type":"bind"'),
                                  ('"Destination":"/myvolume1"', '"Destination":"/tmp"'),
                                  ('"Type":"volume","Name"', '"Type":"volume"},{"Name"')],
    "task1_container2_read.png": [("--volumes-from container1", "--volumes-from wrong"),
                                   ("cat myfile\nData", "cat myfile\nmissing")],
    "task2_anonymous_volume.png": [("-v /data", "-v shared-data:/data"),
                                    ("--volumes-from anonymous", "--volumes-from container1"),
                                    ("cat /data/anonymous.txt\nAnonymous", "cat /data/anonymous.txt\nmissing")],
    "task3_bind_mount.png": [("-v ~/host:/data", "-v shared-data:/data"),
                              ("cat ~/host/test.txt\nTest Data", "cat ~/host/test.txt\nempty")],
    "task4_named_volume.png": [("cat /data/message.txt\nhello", "cat /data/message.txt\nempty"),
                                ("-v shared-data:/data", "-v another-data:/data")],
    "task5_mongodb_insert.png": [("acknowledged: true", "acknowledged: false"),
                                  ("db.demo.insertOne", "db.other.insertOne"),
                                  ("mongo-data:/data/db", "mongo-data:/data/other")],
    "task5_mongodb_persistence.png": [("mongo-data:/data/db", "other-data:/data/db"),
                                       ("db.demo.find()", "db.other.find()"),
                                       ("course: 'Docker'", "course: 'Other'"),
                                       ("docker rm -f mongodb", "docker stop mongodb")],
    "task6_shared_data_inspect.png": [("sudo ls /home/student-name", "sudo ls /home/other"),
                                       ("\nmessage.txt", "\nunrelated")],
    "task6_mongo_data_inspect.png": [("WiredTiger  WiredTiger.wt  collection-0-4140140416014516.wt", "unrelated")],
    "task6_volume_remove.png": [("volume=shared-data", "volume=wrong"),
                                 ("docker volume rm shared-data\nshared-data", "docker volume rm shared-data\nError: volume in use")],
    "task6_volume_prune.png": [("[y/N] n", "[y/N]"), ("docker volume prune", "docker volume prune --force")],
}


if __name__ == "__main__":
    unittest.main()
