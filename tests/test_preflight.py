"""Behavior tests for skills/plan-preflight/preflight.py (stdlib unittest)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "plan-preflight" / "preflight.py"
FENCE = "`" * 3
ADD_SIG = "add(a: number, b: number): number"


def slice_spec(sid="S1", owns=(), reads=(), symbols=(), tests=()):
    return {
        "id": sid, "agent": "synth", "owns": list(owns), "reads": list(reads),
        "symbols": list(symbols), "invariants": [], "tests": list(tests), "acceptance": "n/a",
    }


def plan_text(slices, body=""):
    waves = f"{FENCE}json\n{json.dumps(slices, indent=2)}\n{FENCE}\n"
    return f"# Plan\n\n## Context\n\n{body}\n\n## Parallel waves\n\n{waves}\n## Verification\n\nnone\n"


def _two_wave_plan(first, second):
    return plan_text([first]).replace(
        "\n## Verification", f"{FENCE}json\n{json.dumps([second])}\n{FENCE}\n\n## Verification",
    )


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self._repo = tempfile.TemporaryDirectory()
        self._plans = tempfile.TemporaryDirectory()
        self.root = Path(self._repo.name)
        self.write("src/a.ts", "export function add(a: number, b: number): number {\n  return a + b;\n}\n")

    def tearDown(self):
        self._repo.cleanup()
        self._plans.cleanup()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")
        return path

    def run_preflight(self, plan, stdin=False, extra=()):
        if stdin:
            target, data = "-", plan
        else:
            plan_path = Path(self._plans.name) / "plan.md"
            plan_path.write_text(plan, encoding="utf-8")
            target, data = str(plan_path), None
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root), *extra, target],
            input=data, capture_output=True, text=True, encoding="utf-8",
        )
        return proc.returncode, json.loads(proc.stdout)

    @staticmethod
    def codes(report):
        return [d["code"] for d in report["diagnostics"]]

    def test_existing_paths_and_unchanged_symbol_pass(self):
        spec = slice_spec(owns=["src/a.ts"], symbols=[{"path": "src/a.ts", "name": "add", "signature": ADD_SIG, "contract": "sum"}])
        code, report = self.run_preflight(plan_text([spec]))
        self.assertEqual((code, report["verdict"], report["diagnostics"], report["slices"]), (0, "pass", [], 1))

    def test_missing_owned_path_fails(self):
        code, report = self.run_preflight(plan_text([slice_spec(owns=["src/missing.ts"])]))
        self.assertEqual((code, report["verdict"]), (1, "fail"))
        diag = report["diagnostics"][0]
        self.assertEqual((diag["code"], diag["slice"]), ("PATH_MISSING", "S1"))
        self.assertIn("src/missing.ts", diag["detail"])

    def test_new_tag_exempts_paths_and_symbols(self):
        owner = slice_spec(
            "S1", owns=["[NEW] src/new.ts"],
            symbols=[{"path": "src/new.ts", "name": "[NEW] make", "signature": "make(): void", "contract": "c"}],
        )
        reader = slice_spec("S2", owns=["src/a.ts"], reads=["src/new.ts"])
        code, report = self.run_preflight(_two_wave_plan(owner, reader))
        self.assertEqual((code, report["diagnostics"]), (0, []))

    def test_internal_url_in_reads_is_skipped(self):
        with self.subTest(field="reads"):
            spec = slice_spec(owns=["src/a.ts"], reads=["local://x-plan.md", "skill://plan-preflight"])
            code, report = self.run_preflight(plan_text([spec]))
            self.assertEqual((code, report["diagnostics"]), (0, []))
        with self.subTest(field="owns"):
            code, report = self.run_preflight(plan_text([slice_spec(owns=["local://x.md"])]))
            self.assertEqual((code, self.codes(report)), (1, ["PATH_MISSING"]))

    def test_new_read_created_by_same_or_later_wave_fails(self):
        owner = slice_spec("S1", owns=["[NEW] src/new.ts"])
        reader = slice_spec("S2", owns=["src/a.ts"], reads=["[NEW] src/new.ts"])
        untagged_reader = slice_spec("S2", owns=["src/a.ts"], reads=["src/new.ts"])
        cases = (
            ("same wave", plan_text([owner, reader])),
            ("same wave, untagged read", plan_text([owner, untagged_reader])),
            ("later wave", _two_wave_plan(reader, owner)),
        )
        for order, plan in cases:
            with self.subTest(order=order):
                code, report = self.run_preflight(plan)
                self.assertEqual((code, self.codes(report)), (1, ["NEW_READ_ORDER"]))
                diag = report["diagnostics"][0]
                self.assertEqual(diag.get("slice"), "S2")
                detail = diag.get("detail", "")
                self.assertIn("S1", detail)
                self.assertIn("src/new.ts", detail)

    def test_new_read_from_earlier_wave_or_wave0_passes(self):
        owner = slice_spec("S1", owns=["[NEW] src/new.ts"])
        reader = slice_spec("S2", owns=["src/a.ts"], reads=["[NEW] src/new.ts"])
        self_reader = slice_spec("S1", owns=["[NEW] src/new.ts"], reads=["src/new.ts"])
        cases = (
            ("earlier wave", _two_wave_plan(owner, reader)),
            ("wave 0", plan_text([reader])),
            ("same slice", plan_text([self_reader])),
        )
        for order, plan in cases:
            with self.subTest(order=order):
                code, report = self.run_preflight(plan)
                self.assertEqual((code, report["diagnostics"]), (0, []))

    def test_symbol_absent_from_file_fails(self):
        spec = slice_spec(owns=["src/a.ts"], symbols=[{"path": "src/a.ts", "name": "Calc.mul", "signature": "mul(a: number): number", "contract": "c"}])
        code, report = self.run_preflight(plan_text([spec]))
        self.assertEqual((code, self.codes(report)), (1, ["SYMBOL_MISSING"]))
        self.assertIn("Calc", report["diagnostics"][0]["detail"])

    def test_signature_change_flags_unlisted_caller_until_listed(self):
        self.write("src/b.ts", "import { add } from './a';\nexport const three = add(1, 2);\n")
        self.write("src/c.ts", "export const unrelated = 1;\n")
        changed = {"path": "src/a.ts", "name": "add", "signature": "add(a: string): string", "contract": "c"}
        for use_git in (False, True):
            with self.subTest(git=use_git):
                if use_git:
                    subprocess.run(["git", "init", "-q", str(self.root)], check=True)
                code, report = self.run_preflight(plan_text([slice_spec(owns=["src/a.ts"], symbols=[changed])]))
                self.assertEqual((code, self.codes(report)), (1, ["UNLISTED_CALLER"]))
                self.assertIn("src/b.ts", report["diagnostics"][0]["detail"])
                listed = slice_spec(owns=["src/a.ts"], reads=["src/b.ts"], symbols=[changed])
                code, report = self.run_preflight(plan_text([listed]))
                self.assertEqual((code, report["diagnostics"]), (0, []))

    def test_new_tagged_caller_counts_as_listed(self):
        self.write("src/b.ts", "import { add } from './a';\nexport const three = add(1, 2);\n")
        changed = {"path": "src/a.ts", "name": "add", "signature": "add(a: string): string", "contract": "c"}
        spec = slice_spec(owns=["src/a.ts"], reads=["[NEW] src/b.ts"], symbols=[changed])
        code, report = self.run_preflight(plan_text([spec]))
        self.assertEqual((code, report["diagnostics"]), (0, []))

    def test_autosaved_plan_copies_are_not_callers(self):
        self.write(".omp/plans/OLD_PLAN.md", "Change `add` to take strings.\n")
        self.write("pkg/.omp/plans/OLD_PLAN.md", "Change `add` to take strings.\n")
        changed = {"path": "src/a.ts", "name": "add", "signature": "add(a: string): string", "contract": "c"}
        for use_git in (False, True):
            with self.subTest(git=use_git):
                if use_git:
                    subprocess.run(["git", "init", "-q", str(self.root)], check=True)
                code, report = self.run_preflight(plan_text([slice_spec(owns=["src/a.ts"], symbols=[changed])]))
                self.assertEqual((code, report["verdict"], report["diagnostics"]), (0, "pass", []))

    def test_documentation_mentions_are_not_callers(self):
        for path in ("docs/PLAN.md", "notes.txt", "docs/api.RST"):
            self.write(path, "Change add to take strings.\n")
        self.write("src/b.ts", "import { add } from './a';\nexport const three = add(1, 2);\n")
        changed = {"path": "src/a.ts", "name": "add", "signature": "add(a: string): string", "contract": "c"}
        for use_git in (False, True):
            with self.subTest(git=use_git):
                if use_git:
                    subprocess.run(["git", "init", "-q", str(self.root)], check=True)
                code, report = self.run_preflight(plan_text([slice_spec(owns=["src/a.ts"], symbols=[changed])]))
                self.assertEqual((code, self.codes(report)), (1, ["UNLISTED_CALLER"]))
                self.assertIn("src/b.ts", report["diagnostics"][0]["detail"])

    def test_missing_waves_section_and_bad_json_fail(self):
        code, report = self.run_preflight("# Plan\n\n## Context\n\nnothing\n")
        self.assertEqual((code, self.codes(report)), (1, ["BAD_SPEC"]))
        bad = f"# Plan\n\n## Parallel waves\n\n{FENCE}json\n[{{\"id\": \"S1\",]\n{FENCE}\n"
        code, report = self.run_preflight(bad)
        self.assertEqual((code, self.codes(report)), (1, ["BAD_SPEC"]))

    def test_serial_plan_without_json_needs_acceptance_line(self):
        waves = "# Plan\n\n## Parallel waves\n\nSerial: one file, nothing to split.\n"
        code, report = self.run_preflight(waves + "\nAcceptance: `python check.py`\n\n## Verification\n\nnone\n")
        self.assertEqual((code, report["verdict"], report["slices"], report["diagnostics"]), (0, "pass", 0, []))
        code, report = self.run_preflight(waves + "\n## Verification\n\nnone\n")
        self.assertEqual((code, self.codes(report)), (1, ["BAD_SPEC"]))
        self.assertIn("Acceptance:", report["diagnostics"][0]["detail"])

    def test_serial_form_rejects_lines_outside_section_in_fences_or_beside_json(self):
        outside = "# Plan\n\n## Context\n\nSerial: x\nAcceptance: y\n\n## Parallel waves\n\nnothing\n"
        fenced = f"# Plan\n\n## Parallel waves\n\n{FENCE}text\nSerial: x\nAcceptance: y\n{FENCE}\n"
        with_json = f"# Plan\n\n## Parallel waves\n\nSerial: x\nAcceptance: y\n\n{FENCE}json\n[]\n{FENCE}\n"
        for name, text in (("outside", outside), ("fenced", fenced), ("with_json", with_json)):
            with self.subTest(name):
                code, report = self.run_preflight(text)
                self.assertEqual((code, self.codes(report)), (1, ["BAD_SPEC"]))

    def test_slice_missing_required_key_fails(self):
        spec = slice_spec(owns=["src/a.ts"])
        del spec["acceptance"]
        code, report = self.run_preflight(plan_text([spec]))
        self.assertEqual((code, self.codes(report)), (1, ["BAD_SPEC"]))

    def test_heading_inside_fence_does_not_end_waves_section(self):
        spec = slice_spec(owns=["src/a.ts"])
        text = (
            "# Plan\n\n## Parallel waves\n\n"
            f"{FENCE}markdown\n## 0. Baseline\n{FENCE}\n\n"
            f"{FENCE}json\n{json.dumps([spec])}\n{FENCE}\n"
        )
        code, report = self.run_preflight(text)
        self.assertEqual((code, report["slices"]), (0, 1))

    def test_plan_from_stdin(self):
        code, report = self.run_preflight(plan_text([slice_spec(owns=["src/a.ts"])]), stdin=True)
        self.assertEqual((code, report["verdict"]), (0, "pass"))

    def test_malformed_slice_in_later_wave_is_reported_not_skipped(self):
        bad = slice_spec("S2", owns=["src/missing.ts"])
        bad["own"] = bad.pop("owns")
        text = plan_text([slice_spec(owns=["src/a.ts"])]).replace(
            "\n## Verification", f"{FENCE}json\n{json.dumps([bad])}\n{FENCE}\n\n## Verification",
        )
        code, report = self.run_preflight(text)
        self.assertEqual((code, self.codes(report), report["diagnostics"][0]["slice"]), (1, ["BAD_SPEC"], "S2"))

    def test_duplicate_slice_id_fails(self):
        specs = [slice_spec("S1", owns=["src/a.ts"]), slice_spec("S1", reads=["src/a.ts"])]
        code, report = self.run_preflight(plan_text(specs))
        self.assertEqual((code, self.codes(report), report["slices"]), (1, ["BAD_SPEC"], 1))

    def test_tests_file_and_directory_entries_account_for_callers(self):
        self.write("src/lib/b.ts", "import { add } from '../a';\nexport const three = add(1, 2);\n")
        changed = {"path": "src/a.ts", "name": "add", "signature": "add(a: string): string", "contract": "c"}
        for extra in ({"tests": ["src/lib/b.ts::uses add"]}, {"reads": ["./src/lib/"]}):
            with self.subTest(**{k: v[0] for k, v in extra.items()}):
                spec = slice_spec(owns=["src/a.ts"], symbols=[changed], **extra)
                code, report = self.run_preflight(plan_text([spec]))
                self.assertEqual((code, report["diagnostics"]), (0, []))

    def test_unlisted_callers_capped_at_25_plus_summary(self):
        for index in range(27):
            self.write(f"src/use{index:02}.ts", "import { add } from './a';\nadd(1, 2);\n")
        changed = {"path": "src/a.ts", "name": "add", "signature": "add(a: string): string", "contract": "c"}
        code, report = self.run_preflight(plan_text([slice_spec(owns=["src/a.ts"], symbols=[changed])]))
        details = [d["detail"] for d in report["diagnostics"]]
        self.assertEqual((code, len(details)), (1, 26))
        self.assertTrue(details[0].startswith("src/use00.ts references `add`"))
        self.assertIn("2 more", details[-1])

    def test_wide_slice_needs_split_or_coupling(self):
        paths = [f"src/w{index}.ts" for index in range(4)]
        for path in paths:
            self.write(path, "export const x = 1;\n")
        code, report = self.run_preflight(plan_text([slice_spec(owns=paths)]))
        self.assertEqual((code, report["verdict"], self.codes(report), report["slices"]), (1, "fail", ["WIDE_SLICE"], 1))
        diag = report["diagnostics"][0]
        self.assertEqual(diag["slice"], "S1")
        self.assertIn('"coupling"', diag["detail"])
        code, report = self.run_preflight(plan_text([slice_spec(owns=paths[:3])]))
        self.assertEqual((code, report["diagnostics"]), (0, []))
        coupled = slice_spec(owns=paths)
        coupled["coupling"] = "one schema and its three generated readers"
        code, report = self.run_preflight(plan_text([coupled]))
        self.assertEqual((code, report["diagnostics"]), (0, []))

    def test_wide_slice_counts_new_paths_and_keeps_other_checks(self):
        owns = ["[NEW] src/n1.ts", "[NEW] src/n2.ts", "[NEW] src/n3.ts", "src/a.ts", "src/missing.ts"]
        code, report = self.run_preflight(plan_text([slice_spec(owns=owns)]))
        self.assertEqual((code, self.codes(report)), (1, ["WIDE_SLICE", "PATH_MISSING"]))

    def test_blank_or_non_string_coupling_does_not_excuse_wide_slice(self):
        paths = [f"src/w{index}.ts" for index in range(4)]
        for path in paths:
            self.write(path, "export const x = 1;\n")
        for value, expected, valid in (("   ", ["WIDE_SLICE"], 1), (7, ["BAD_SPEC"], 0)):
            with self.subTest(coupling=value):
                spec = slice_spec(owns=paths)
                spec["coupling"] = value
                code, report = self.run_preflight(plan_text([spec]))
                self.assertEqual((code, self.codes(report), report["slices"]), (1, expected, valid))
        narrow = slice_spec(owns=paths[:2])
        narrow["coupling"] = 7
        code, report = self.run_preflight(plan_text([narrow]))
        self.assertEqual((code, self.codes(report)), (1, ["BAD_SPEC"]))

    @staticmethod
    def with_second_block(block):
        first = plan_text([slice_spec("S1", owns=["src/a.ts"])])
        return first.replace("\n## Verification", f"{FENCE}json\n{json.dumps(block)}\n{FENCE}\n\n## Verification")

    def test_malformed_wave_beside_a_valid_wave_fails(self):
        self.write("src/b.ts", "export const b = 1;\n")
        good = slice_spec("S2", owns=["src/b.ts"])
        whole_block = (None, "wave block must be a non-empty JSON array of slice objects")
        for name, block, (sid, detail) in (
            ("object", good, whole_block), ("empty", [], whole_block), ("non-object item", [good, "S3"], whole_block),
            ("item without id and owns", [good, {"agent": "synth"}], ("?", "id must be a non-empty string")),
        ):
            with self.subTest(name):
                code, report = self.run_preflight(self.with_second_block(block))
                self.assertEqual((code, self.codes(report)), (1, ["BAD_SPEC"]))
                self.assertEqual(report["diagnostics"][0].get("slice"), sid)
                self.assertIn(detail, report["diagnostics"][0]["detail"])

    def test_same_wave_ownership_overlap_fails(self):
        for name, first, second in (
            ("same file", "src/a.ts", "./src/a.ts"), ("folder first", "src", "src/a.ts"),
            ("folder second", "src/a.ts", "src/"), ("both new", "[NEW] src/n.ts", "[NEW] src/n.ts"),
            ("glob first", "[NEW] art/*.svg", "[NEW] art/fig-1.svg"),
            ("glob second", "[NEW] art/fig-1.svg", "[NEW] art/*.svg"),
            ("two globs", "[NEW] art/a*.svg", "[NEW] art/*b.svg"),
            ("glob crosses folders", "[NEW] art/*.svg", "[NEW] art/sub/x.svg"),
            ("glob inside folder", "[NEW] gen/sub", "[NEW] gen/*.txt"),
            ("glob inside dotted folder", "[NEW] gen/v1.2/", "[NEW] gen/*.txt"),
            ("glob inside existing folder", "src", "[NEW] src/*.txt"),
            ("glob below dotted folder", "[NEW] gen/v1.2", "[NEW] gen/v1.2/*.txt"),
            ("question mark matches one character", "[NEW] art/?.svg", "[NEW] art/1.svg"),
        ):
            with self.subTest(name):
                code, report = self.run_preflight(plan_text([slice_spec("S1", owns=[first]), slice_spec("S2", owns=[second])]))
                self.assertEqual((code, self.codes(report)), (1, ["OWNS_OVERLAP"]))
                self.assertEqual(report["diagnostics"][0]["slice"], "S2")
                self.assertIn("`S1`", report["diagnostics"][0]["detail"])
        self.write("src/b.ts", "export const b = 1;\n")
        both = ["src/a.ts", "src/b.ts"]
        _, report = self.run_preflight(plan_text([slice_spec("S1", owns=both), slice_spec("S2", owns=both)]))
        self.assertEqual(self.codes(report), ["OWNS_OVERLAP", "OWNS_OVERLAP"])

    def test_separate_ownership_passes(self):
        self.write("src/a.tsx", "export const x = 1;\n")
        a, x = slice_spec("S1", owns=["src/a.ts"]), slice_spec("S2", owns=["src/a.tsx"])
        for name, plan in (
            ("shared name prefix", plan_text([a, x])),
            ("later wave", _two_wave_plan(a, slice_spec("S2", owns=["src/a.ts"]))),
            ("reads a sibling's file", plan_text([a, slice_spec("S2", owns=["src/a.tsx"], reads=["src/a.ts"])])),
            ("nested inside one slice", plan_text([slice_spec("S1", owns=["src", "src/a.ts"])])),
            *((name, plan_text([slice_spec("S1", owns=[first]), slice_spec("S2", owns=[second])])) for name, first, second in (
                ("globs with different prefixes", "[NEW] art/ch-02-*.svg", "[NEW] art/ch-05-*.svg"),
                ("question mark is one character", "[NEW] art/?.svg", "[NEW] art/10.svg"),
                ("brackets are literal", "[NEW] app/[id]*.ts", "[NEW] app/i.ts"),
                ("glob does not own below a match", "[NEW] art/*.svg", "[NEW] art/a.svg/x.txt"),
                ("glob beside a new file", "[NEW] art/*.svg", "[NEW] art/readme.md"),
                ("glob beside an existing file", "[NEW] src/*.svg", "src/a.ts"),
            )),
        ):
            with self.subTest(name):
                code, report = self.run_preflight(plan)
                self.assertEqual((code, report["diagnostics"]), (0, []))

    def test_dotted_python_test_id_accounts_for_its_file(self):
        self.write("tests/test_b.py", "# calls add\n")
        changed = {"path": "src/a.ts", "name": "add", "signature": "add(a: string): string", "contract": "c"}
        for test_id, expected in (("tests.test_b.AddTest.test_sum", []), ("tests.test_c.AddTest.test_sum", ["UNLISTED_CALLER"])):
            with self.subTest(test_id):
                _, report = self.run_preflight(plan_text([slice_spec(owns=["src/a.ts"], symbols=[changed], tests=[test_id])]))
                self.assertEqual(self.codes(report), expected)

    def test_blank_or_malformed_fields_fail(self):
        symbol = {"path": "src/a.ts", "name": "add", "signature": ADD_SIG, "contract": "sum"}
        cases = [
            ("agent", ""), ("acceptance", "  "), ("owns", [""]), ("owns", ["[NEW] "]), ("reads", [" "]),
            ("tests", [""]), ("invariants", [7]), ("invariants", [""]), ("invariants", [{"rule": "x"}]),
        ]
        cases += [("symbols", [{**symbol, key: " "}]) for key in symbol]
        cases.append(("symbols", [{key: value for key, value in symbol.items() if key != "contract"}]))
        for field, value in cases:
            with self.subTest(field=field, value=value):
                spec = slice_spec(owns=["src/a.ts"])
                spec[field] = value
                code, report = self.run_preflight(plan_text([spec]))
                self.assertEqual((code, self.codes(report)), (1, ["BAD_SPEC"]))
                self.assertEqual(report["diagnostics"][0]["slice"], "S1")
                self.assertIn(field, report["diagnostics"][0]["detail"])

    def test_empty_owns_is_only_for_task_slices(self):
        for agent, expected in (("synth", ["BAD_SPEC"]), ("sonic", ["BAD_SPEC"]), ("task", [])):
            with self.subTest(agent=agent):
                spec = slice_spec(reads=["src/a.ts"])
                spec["agent"] = agent
                _, report = self.run_preflight(plan_text([spec]))
                self.assertEqual(self.codes(report), expected)

    def test_equivalent_spellings_are_one_path(self):
        owner = slice_spec("S1", owns=["[NEW] src/new.ts"])
        for spelling in ("src/./new.ts", "src//new.ts", "src/x/../new.ts", str(self.root / "src" / "new.ts")):
            for tag in ("", "[NEW] "):
                with self.subTest(spelling=spelling, tag=tag):
                    reader = slice_spec("S2", owns=["src/a.ts"], reads=[tag + spelling])
                    _, report = self.run_preflight(plan_text([owner, reader]))
                    self.assertEqual(self.codes(report), ["NEW_READ_ORDER"])
                    _, report = self.run_preflight(_two_wave_plan(owner, reader))
                    self.assertEqual(self.codes(report), [])

    def test_writes_outside_the_root_fail_and_reads_pass(self):
        outside = Path(self._plans.name) / "shared.ts"
        outside.write_text("export const x = 1;\n", encoding="utf-8")
        symbol = {"path": "[NEW] ../o.ts", "name": "[NEW] f", "signature": "f(): void", "contract": "c"}
        for name, spec, expected in (
            ("new parent path", slice_spec(owns=["[NEW] ../o.ts"]), ["OUTSIDE_ROOT"]),
            ("untagged missing", slice_spec(owns=["../missing-o.ts"]), ["OUTSIDE_ROOT"]),
            ("existing absolute", slice_spec(owns=[str(outside)]), ["OUTSIDE_ROOT"]),
            ("symbol", slice_spec(owns=["src/a.ts"], symbols=[symbol]), ["OUTSIDE_ROOT"]),
            ("read", slice_spec(owns=["src/a.ts"], reads=[str(outside)]), []),
            ("inside via parent", slice_spec(owns=["src/../src/a.ts"]), []),
        ):
            with self.subTest(name):
                _, report = self.run_preflight(plan_text([spec]))
                self.assertEqual(self.codes(report), expected)

    def test_allow_root_permits_only_the_named_folder(self):
        named, other = Path(self._plans.name) / "named", Path(self._plans.name) / "other"
        named.mkdir()
        other.mkdir()

        def run(owned, allowed):
            return subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(self.root), "--allow-root", str(allowed), "-"],
                input=plan_text([slice_spec(owns=[f"[NEW] {owned}"])]), capture_output=True, text=True, encoding="utf-8",
            )

        proc = run(named / "x.ts", named)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = run(other / "x.ts", named)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(self.codes(json.loads(proc.stdout)), ["OUTSIDE_ROOT"])
        proc = run(named / "x.ts", named / "absent")
        self.assertEqual((proc.returncode, proc.stdout), (2, ""))


if __name__ == "__main__":
    unittest.main()
