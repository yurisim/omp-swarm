"""Behavior tests for tools/session_metrics.py (stdlib unittest)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "session_metrics.py"
START = "2026-11-17T01:10:00Z"


def call(name, **arguments):
    return {"type": "toolCall", "id": f"call-{name}", "name": name, "arguments": arguments}


def assistant(*calls, output=None, cost=None):
    message = {"role": "assistant", "content": list(calls)}
    if output is not None:
        message.setdefault("usage", {})["output"] = output
    if cost is not None:
        message.setdefault("usage", {})["cost"] = {"total": cost}
    return {"type": "message", "message": message}


SYNTH = call("task", tasks=[{"name": "S1", "agent": "synth"}])


class SessionMetricsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, relative, text):
        path = self.root / "project" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def transcript(self, relative, *records):
        self.write(relative, "\n".join(record if isinstance(record, str) else json.dumps(record) for record in records))

    def session(self, name, *records, started=START):
        self.transcript(
            f"{name}.jsonl", {"type": "session", "id": name, "timestamp": started, "cwd": "/work/Project"}, *records,
        )

    def run_script(self, *args, root=None, json_output=True):
        command = [sys.executable, str(SCRIPT), "--sessions-root", str(self.root if root is None else root)]
        if json_output:
            command.append("--json")
        return subprocess.run([*command, *args], capture_output=True, text=True, encoding="utf-8")

    def runs(self, *args):
        result = self.run_script(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_session_without_synth_is_not_reported(self):
        self.session("ordinary", assistant(call("task", tasks=[{"name": "Scout"}])))
        self.assertEqual(self.runs(), [])

    def test_copied_history_before_session_start_is_ignored(self):
        copied = dict(assistant(SYNTH, cost=1.0), timestamp="2026-11-16T00:00:00Z")
        current = dict(assistant(SYNTH, cost=0.5), timestamp="2026-11-17T02:00:00Z")
        self.session("continued", copied, current)
        self.session("copied-only", copied)

        runs = self.runs()
        self.assertEqual([run["session"] for run in runs], ["continued"])
        run = runs[0]
        self.assertEqual(run["synth_slices"], 1)
        self.assertEqual(run["cost"]["main"], 0.5)
        self.assertEqual(run["main_turns"], 1)

    def test_plan_mode_turns_are_reported_separately(self):
        self.session(
            "run",
            {"type": "mode_change", "mode": "plan"},
            assistant(cost=2.0, output=5),
            {"type": "mode_change", "mode": "none"},
            assistant(SYNTH, cost=1.0, output=3),
        )

        run, = self.runs()
        self.assertEqual(run.get("plan"), {"turns": 1, "cost": 2.0, "output_tokens": 5})
        self.assertEqual(run["cost"]["main"], 1.0)
        self.assertEqual(run["main_turns"], 1)
        self.assertEqual(run["output_tokens"]["main"], 3)

    def test_thin_client_fragment_messages_are_not_turns(self):
        response = assistant(SYNTH, output=40, cost=0.03)
        fragment = assistant(output=1, cost=0.0002)
        response["message"]["api"] = fragment["message"]["api"] = "agy-thin-client-acp"
        self.session("run", response, fragment, assistant(output=0, cost=0.01))

        run, = self.runs()
        self.assertEqual(run["main_turns"], 2)
        self.assertAlmostEqual(run["cost"]["main"], 0.03 + 0.0002 + 0.01)

    def test_roles_include_nested_and_top_level_advisors(self):
        self.session(
            "run",
            assistant(SYNTH, output=12, cost=1.0),
            assistant(call("task", tasks=[{"name": "Review", "agent": "adversarial-reviewer"}])),
        )
        self.transcript("run/S1.jsonl", assistant(output=10, cost=0.5))
        self.transcript("run/Review.jsonl", assistant(output=8, cost=0.25))
        self.transcript("run/Review/__advisor.jsonl", assistant(output=6, cost=0.125))
        self.transcript("run/__advisor.jsonl", assistant(output=4, cost=0.0625))
        self.transcript("run/Unlisted.jsonl", assistant(output=2, cost=0.03125))
        self.transcript("run/changes.jsonl", assistant(output=999, cost=999))
        self.write("run/Review.md", "- CRIT: first\n- WARN: second\n- WARN: third\n  - WARN: not a finding\n")

        run, = self.runs()
        self.assertEqual(run["cost"], {"main": 1.0, "synth": 0.5, "reviewer": 0.375, "advisor": 0.0625, "other": 0.03125})
        self.assertEqual(run["output_tokens"], {"main": 12, "synth": 10, "reviewer": 14, "advisor": 4, "other": 2})
        self.assertEqual(run["review"]["slow"], {"runs": 1, "crit": 1, "warn": 2, "cost": 0.375})

    def test_added_lines_by_path_kind(self):
        edit = "\n".join((
            "*** Begin Patch",
            "[src/task.py#AB12]", "PUT 1.=1:", "+one", "+two",
            r"[C:\TMP\result.txt#cD34]", "PUT >1:", "+three",
            "*** End Patch",
        ))
        self.session("run", assistant(
            SYNTH, call("edit", input=edit),
            call("write", path="README.md", content="one\ntwo\nthree"),
            call("write", path="NOTES.md", content="a\nb\n"),
            call("write", path="local://x-plan.md", content="ignored"),
            call("write", path="agent://S1", content="ignored"),
        ))
        run, = self.runs()
        self.assertEqual(run["lines"], {"main_code": 2, "main_docs": 5, "main_scratch": 1, "synth": 0, "other": 0})

    def test_open_block_edit_lines_are_counted(self):
        edit = "\n".join((
            "@@:open src/x.py",
            "@@:find", "old1", "old2",
            "@@:rep", "new1", "new2", "new3",
            "@@:find", "anchor",
            "@@:after", "added",
            "@@:open README.md",
            "@@:find", "a",
            "@@:before", "d1", "d2",
            "@@:open local://p-plan.md",
            "@@:find", "x",
            "@@:repn", "y",
        ))
        self.session("run", assistant(SYNTH, call("edit", input=edit)))

        run, = self.runs()
        self.assertEqual(run["lines"], {"main_code": 4, "main_docs": 2, "main_scratch": 0, "synth": 0, "other": 0})

    def test_shell_write_counts_only_repository_writes(self):
        commands = (
            "cat > src/a.py <<'EOF'\nx\nEOF",
            "cat >> src/b.py <<'EOF'\ny\nEOF",
            "sd 'a' 'b' src/a.ts",
            "sed -i 's/a/b/' src/a.ts",
            "echo hi | tee out.txt",
            "bun test 2>&1 | tee local://x-integrate.txt",
            "x | tee -a local://x.txt",
            "cat >> local://x-checks.md <<'EOF'\nnote\nEOF",
            "python - <<'EOF'\nprint(1)\nEOF",
            "cat > \"$TMPD/check.mjs\" <<'EOF'\nx\nEOF",
            "git commit -F - <<'EOF'\nmsg\nEOF",
            "cat > /tmp/x.sh <<'EOF'\nx\nEOF",
        )
        self.session("run", assistant(SYNTH, *(call("bash", command=command) for command in commands)))

        run, = self.runs()
        self.assertEqual(run["main_shell_file_write_lines"], 9)

    def test_wait_outcomes(self):
        results = [
            {"type": "message", "message": {
                "role": "toolResult", "toolName": "wait", "toolCallId": f"wait-{index}",
                "content": [{"type": "text", "text": text}],
            }}
            for index, text in enumerate(("No job finished", "## Completed\nS1\nNo job finished", "Nothing to wait for"))
        ]
        self.session("run", assistant(SYNTH), *results)
        run, = self.runs()
        self.assertEqual(run["waits"], {"empty": 1, "completed": 1, "other": 1})

    def test_fallback_results_are_counted_by_role(self):
        synth = (
            '<task-result id="S1" agent="synth" status="completed" '
            'model="anthropic/claude-opus-5-5:medium" fallback="true" duration="1s">'
        )
        reviewer = (
            '<task-result id="R1" agent="adversarial-reviewer-alt" status="completed" '
            'model="anthropic/claude-opus-5-5:medium" fallback="true" duration="1s">'
        )
        wait_text = "\n".join((
            synth,
            '<task-result id="S2" agent="synth" status="completed" '
            'model="openai-codex/gpt-6.2-sol:medium" duration="2s">',
            '<task-result id="Scout1" agent="scout" status="completed" model="x/y" fallback="true" duration="1s">',
        ))
        self.session(
            "run",
            assistant(SYNTH),
            {"type": "custom_message", "customType": "async-result", "content": synth},
            {"type": "custom_message", "customType": "async-result", "content": [{
                "type": "text",
                "text": '<task-result id="S3" agent="synth" status="completed" model="x/y" fallback="true">',
            }]},
            {"type": "message", "message": {
                "role": "toolResult", "toolName": "wait", "toolCallId": "wait-1",
                "content": [{"type": "text", "text": wait_text}],
            }},
            {"type": "message", "message": {
                "role": "toolResult", "toolName": "task", "toolCallId": "call-task",
                "content": [{"type": "text", "text": reviewer}],
            }},
        )

        run, = self.runs()
        self.assertEqual(run.get("fallbacks"), {"synth": 2, "reviewer": 1, "other": 1})

    def test_json_string_task_list_is_counted(self):
        tasks = json.dumps([{"name": "S1", "agent": "synth"}, {"name": "S2", "agent": "synth"}])
        self.session(
            "run",
            assistant(call("task", tasks=tasks)),
            assistant(call("task", tasks="not json")),
            assistant(call("task", tasks=["not an object"])),
        )
        self.transcript("run/S2.jsonl", assistant(cost=0.5))

        run, = self.runs()
        self.assertEqual(run["synth_slices"], 2)
        self.assertEqual(run["cost"]["synth"], 0.5)

    def test_parallelism_and_slice_outcomes(self):
        def at(minute, *calls):
            return dict(assistant(*calls), timestamp=f"2026-11-17T02:{minute:02}:00Z")

        names = ("S1", "S2", "S3")
        self.session("run", assistant(call("task", tasks=[
            *({"name": name, "agent": "synth"} for name in names),
            {"name": "Review", "agent": "adversarial-reviewer"},
        ])))
        conflict = {"edits": [], "planDeviations": [], "specConflict": ["SPEC_CONFLICT: a.ts:1 x"]}
        clean = {"edits": ["a.ts"], "planDeviations": [], "specConflict": []}
        deviated = {"edits": ["b.ts"], "planDeviations": ["used a Map"], "specConflict": []}
        self.transcript("run/S1.jsonl", at(0, call("yield", data=conflict)), at(10, call("yield", data=clean)))
        self.transcript("run/S2.jsonl", at(5), at(15, call("yield", data=json.dumps(deviated))))
        self.transcript("run/S3.jsonl", at(30), at(35, call("yield", error="stopped"), call("yield", data="not json")))
        self.transcript("run/Review.jsonl", at(0), at(59))

        run, = self.runs()
        self.assertEqual((run.get("synth_seconds"), run.get("synth_wall_seconds")), (1500, 1200))
        self.assertEqual(run.get("parallelism"), 1.25)
        self.assertEqual(run.get("slice_outcomes"), {"conflict": 1, "deviated": 1})
        lines = self.run_script(json_output=False).stdout.splitlines()
        for line in lines[1:]:
            row = dict(zip(lines[0].split("\t"), line.split("\t")))
            self.assertEqual((row.get("PARALLEL"), row.get("CONFLICTS"), row.get("DEVIATED")), ("1.25", "1", "1"))

    def test_text_table_reports_plan_cost_and_fallback_totals(self):
        later = "2026-11-17T02:00:00Z"
        for name, started, cost, agent in (("first", START, 2.0, "synth"), ("second", later, 3.5, "scout")):
            self.session(
                name,
                {"type": "mode_change", "mode": "plan"},
                assistant(cost=cost),
                {"type": "mode_change", "mode": "none"},
                assistant(SYNTH),
                {"type": "custom_message", "customType": "async-result",
                 "content": f'<task-result id="{name}" agent="{agent}" fallback="true">'},
                started=started,
            )

        result = self.run_script(json_output=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 4)
        self.assertEqual(
            lines[0],
            "STARTED\tMAIN_TURNS\tSYNTH_SLICES\tTURNS/SLICE\tSYNTH_LINES\tEMPTY_WAITS\tCOMPLETED_WAITS\t"
            "MAIN_COST\tPLAN_COST\tSYNTH_COST\tMAIN_COST_SHARE\tSHELL_WRITE_LINES\t"
            "SLOW_FINDINGS\tALT_FINDINGS\tFALLBACKS\tPARALLEL\tCONFLICTS\tDEVIATED\tSMALL",
        )
        columns = lines[0].split("\t")
        rows = [dict(zip(columns, line.split("\t"))) for line in lines[1:]]
        self.assertEqual(
            [(row.get("STARTED"), row.get("PLAN_COST"), row.get("FALLBACKS")) for row in rows],
            [(START, "2.00", "1"), (later, "3.50", "1"), ("TOTAL", "5.50", "2")],
        )

    def test_since_is_inclusive_and_until_is_exclusive(self):
        until = "2026-11-21T15:00:00Z"
        self.session("at-since", assistant(SYNTH))
        self.session("at-until", assistant(SYNTH), started=until)
        self.assertEqual([run["session"] for run in self.runs("--since", START, "--until", until)], ["at-since"])

    def test_corrupt_jsonl_line_is_skipped(self):
        self.session("run", '{"type":', assistant(SYNTH))
        run, = self.runs()
        self.assertEqual((run["session"], run["synth_slices"]), ("run", 1))

    def test_missing_sessions_root_exits_two(self):
        missing = self.root / "missing"
        result = self.run_script(root=missing)
        self.assertEqual(result.returncode, 2)
        self.assertIn(str(missing), result.stderr)


if __name__ == "__main__":
    unittest.main()
