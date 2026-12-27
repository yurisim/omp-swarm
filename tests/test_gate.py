"""Behavior tests for skills/adversarial-review/gate.py (stdlib unittest)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "adversarial-review" / "gate.py"


class GateTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q")
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("core.autocrlf", "false"), ("core.hooksPath", "no-hooks")):
            self.git("config", key, value)

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True, encoding="utf-8",
        ).stdout.strip()

    def write(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8", newline="")

    def commit(self, message="first"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def gate(self, *args):
        proc = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr

    def report(self, *args, code=0):
        actual, out, err = self.gate(*args)
        self.assertEqual(actual, code, err)
        report = json.loads(out)
        self.assertEqual(json.loads(Path(report["json"]).read_text(encoding="utf-8")), report)
        return report

    def test_base_covers_uncommitted_work(self):
        self.assertEqual(self.gate("base")[:2], (0, "none\n"))
        raw = subprocess.run([sys.executable, str(SCRIPT), "base"], cwd=self.root, capture_output=True).stdout
        self.assertEqual(raw, b"none\n")
        self.write("a.txt", "one\n")
        head = self.commit()
        self.assertEqual(self.gate("base")[1].strip(), head)
        self.write("a.txt", "user edit\n")
        self.assertEqual(self.gate("base", "--head")[1].strip(), head)
        base = self.gate("base")[1].strip()
        self.assertNotEqual(base, head)
        self.assertIsNone(self.report("patch", "--label", "p", "--base", base)["patch"])

    def test_passing_check_saves_output_patch_and_new_files(self):
        self.write("a.txt", "one\n")
        base = self.commit()
        self.write("new é.txt", "x\n")
        command = "echo first && echo second >&2 && echo two > a.txt && echo x > made.txt"
        report = self.report("check", "--label", "integrate", "--base", "HEAD", "--", command)
        self.assertEqual((report["verdict"], report["exit_code"], report["base"]), ("pass", 0, base))
        self.assertEqual(report["untracked"], ["made.txt", "new é.txt"])
        self.assertEqual(len(report["status"]), 3)
        trace = Path(report["trace"]).read_text(encoding="utf-8")
        self.assertIn("first", trace)
        self.assertIn("second", trace)
        self.assertIn("+two", Path(report["patch"]).read_text(encoding="utf-8"))
        self.assertEqual(self.git("status", "--short").count("\n"), 2)

    def test_check_removes_earlier_evidence_before_it_runs(self):
        self.write("a.txt", "one\n")
        base = self.commit()
        self.write("a.txt", "two\n")
        command = 'd=$(git rev-parse --git-path omp-swarm); test ! -e "$d/again.json" && test ! -e "$d/again.patch"'
        for _ in range(2):
            self.assertIsNotNone(self.report("check", "--label", "again", "--base", base, "--", command)["patch"])

    def test_failing_check_exits_1_and_shows_the_output(self):
        self.write("a.txt", "one\n")
        self.commit()
        args = ("check", "--label", "bad", "--", "echo broken; exit 3")
        report = self.report(*args, code=1)
        self.assertEqual((report["verdict"], report["exit_code"], report["base"], report["patch"]), ("fail", 3, None, None))
        self.assertIn("broken", self.gate(*args)[2])

    def test_patch_is_limited_to_paths_and_never_stale(self):
        self.write("a.txt", "one\n")
        self.write("b.txt", "one\n")
        base = self.commit()
        self.write("a.txt", "two\n")
        self.write("b.txt", "three\n")
        report = self.report("patch", "--label", "p", "--base", base, "--", "a.txt")
        patch = Path(report["patch"])
        self.assertIn("+two", patch.read_text(encoding="utf-8"))
        self.assertNotIn("+three", patch.read_text(encoding="utf-8"))
        self.write("a.txt", "one\n")
        self.assertIsNone(self.report("patch", "--label", "p", "--base", base, "--", "a.txt")["patch"])
        self.assertFalse(patch.exists())

    def test_commits_mode_keeps_commit_messages(self):
        self.write("a.txt", "one\n")
        base = self.commit()
        self.write("a.txt", "two\n")
        self.commit("second message")
        report = self.report("patch", "--label", "c", "--base", base, "--commits")
        self.assertIn("second message", Path(report["patch"]).read_text(encoding="utf-8"))

    def test_repo_without_commits_lists_every_file(self):
        self.write("a.txt", "one\n")
        self.write("b.txt", "one\n")
        self.git("add", "a.txt")
        report = self.report("patch", "--label", "n", "--base", "none")
        self.assertEqual((report["patch"], sorted(report["untracked"])), (None, ["a.txt", "b.txt"]))

    def test_bad_arguments_exit_2(self):
        self.write("a.txt", "one\n")
        self.commit()
        for args in (
            ("check", "--label", "../x", "--", "true"), ("check", "--label", "x"),
            ("check", "--label", "x", "--", "echo", "two"), ("patch", "--label", "x", "--base", "nope"),
        ):
            with self.subTest(args=args):
                self.assertEqual(self.gate(*args)[:2], (2, ""))


if __name__ == "__main__":
    unittest.main()
