"""Behavior tests for skills/plan-preflight/ownership.py (stdlib unittest)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "plan-preflight" / "ownership.py"
FENCE = "`" * 3


def plan(*waves):
    """One JSON fence per wave; each wave is a list of owns lists."""
    blocks = []
    for number, wave in enumerate(waves, 1):
        specs = [
            {
                "id": f"W{number}S{index}", "agent": "synth", "owns": owns, "reads": [], "symbols": [],
                "invariants": [], "tests": [], "acceptance": "n/a",
            }
            for index, owns in enumerate(wave)
        ]
        blocks.append(f"{FENCE}json\n{json.dumps(specs)}\n{FENCE}\n")
    return "# Plan\n\n## Parallel waves\n\n" + "\n".join(blocks)


class OwnershipTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q")
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("core.autocrlf", "false"), ("core.hooksPath", "no-hooks")):
            self.git("config", key, value)
        for name in ("a.txt", "b.txt", "c.txt", "d.txt"):
            self.write(name, "one\n")
        self.commit()

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")

    def run_script(self, *args, text=""):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=self.root, input=text, capture_output=True, text=True, encoding="utf-8",
        )

    def snapshot(self):
        proc = self.run_script("snapshot", "--label", "t")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def check(self, text, *args, wave=1):
        proc = self.run_script("check", "--label", "t", "--wave", str(wave), *args, "-", text=text)
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["verdict"], "fail" if proc.returncode else "pass")
        self.assertEqual(bool(report["stray"]), proc.returncode == 1)
        return report

    def test_owned_changes_pass(self):
        self.snapshot()
        self.write("a.txt", "two\n")
        self.write("new é.txt", "x\n")
        report = self.check(plan([["./a.txt"], ["[NEW] new é.txt"]]))
        self.assertEqual((report["changed"], report["stray"]), (["a.txt", "new é.txt"], []))

    def test_edited_deleted_and_new_files_outside_owns_are_stray(self):
        self.snapshot()
        self.write("a.txt", "two\n")
        self.write("b.txt", "two\n")
        (self.root / "c.txt").unlink()
        self.write("deep/new.txt", "x\n")
        self.assertEqual(self.check(plan([["a.txt"]]))["stray"], ["b.txt", "c.txt", "deep/new.txt"])

    def test_only_changes_after_the_snapshot_count(self):
        self.write("b.txt", "user edit\n")
        self.write("c.txt", "user edit\n")
        self.write("d.txt", "user edit\n")
        self.write("notes.txt", "mine\n")
        self.snapshot()
        self.git("add", "b.txt")
        self.write("c.txt", "slice edit\n")
        self.write("d.txt", "one\n")
        self.assertEqual(self.check(plan([["a.txt"]]))["stray"], ["c.txt", "d.txt"])

    def test_later_wave_files_are_stray_until_that_wave(self):
        self.snapshot()
        self.write("b.txt", "two\n")
        text = plan([["a.txt"]], [["b.txt"]])
        self.assertEqual(self.check(text)["stray"], ["b.txt"])
        self.assertEqual(self.check(text, wave=2)["stray"], [])

    def test_folders_globs_and_also_are_allowed(self):
        self.snapshot()
        for name in ("lib/x/y.txt", "art/fig-1.svg", "art/note.txt", "b.txt", "app/[id]-1.ts", "app/i-1.ts"):
            self.write(name, "x\n")
        text = plan([["lib/", "[NEW] art/fig-*.svg", "[NEW] app/[id]-*.ts"]])
        report = self.check(text, "--also", "b.txt")
        self.assertEqual((report["stray"], report["also"]), (["app/i-1.ts", "art/note.txt"], ["b.txt"]))

    def test_committed_changes_still_count(self):
        self.write("c.txt", "user edit\n")
        self.snapshot()
        self.write("b.txt", "two\n")
        self.commit()
        self.assertEqual(self.check(plan([["a.txt"]]))["stray"], ["b.txt"])

    def test_invalid_invocations_exit_2(self):
        good = plan([["a.txt"]])
        self.assertEqual(self.run_script("check", "--label", "t", "--wave", "1", "-", text=good).returncode, 2)
        self.snapshot()
        for args, text in (
            (("check", "--label", "t", "--wave", "2", "-"), good),
            (("check", "--label", "t", "--wave", "0", "-"), good),
            (("check", "--label", "t", "--wave", "1", "-"), "# no waves\n"),
            (("check", "--label", "t", "--wave", "1", "missing.md"), ""),
            (("snapshot", "--label", "../x"), ""),
        ):
            with self.subTest(args=args):
                proc = self.run_script(*args, text=text)
                self.assertEqual((proc.returncode, proc.stdout), (2, ""))


if __name__ == "__main__":
    unittest.main()
