"""Behavior tests for skills/adversarial-review/pick_reviewer.py (stdlib unittest)."""

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "adversarial-review" / "pick_reviewer.py"
CLAUDE = "anthropic/claude-opus-5-6:medium"
GPT = "openai-codex/gpt-6.2-sol:medium"
GEMINI = "antigravity/gemini-4-neon:medium"
MUSE = "muse-code/muse-ember-1.1:max"
ROLES = {"Free": "unsloth/x/Qwen3", "tiny": MUSE, "default": CLAUDE, "slow": GPT, "task": GEMINI, "web": "web/parallel"}
FAKE_OMP = "import sys; sys.stdout.buffer.write(bytes.fromhex(sys.argv[1])); sys.exit(int(sys.argv[2]))"


def report(provider, *limits):
    return {
        "provider": provider,
        "limits": [
            {"scope": {"provider": provider, **({"tier": tier} if tier else {})}, "amount": {"remainingFraction": left}}
            for left, tier in limits
        ],
    }


def usage(claude=0.9, gpt=0.7, gemini=0.8, muse=1.0):
    return [
        report("anthropic", (claude, None), (0.0, "fable")),
        report("openai-codex", (1.0, None), (gpt, None)),
        report("antigravity", (gemini, "Gemini Models"), (0.0, "Claude and GPT models")),
        report("muse-code", (muse, "Muse Code High Usage")),
    ]


class PickReviewerTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        spec = importlib.util.spec_from_file_location("pick_reviewer", SCRIPT)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def families(self, reports, authors, exclude=(), avoid=()):
        ranked = self.mod.rank(ROLES, reports, list(authors), list(exclude), list(avoid))
        return [item["family"] for item in ranked]

    def run_main(self, roles=None, usage_output=None, usage_exit=0, args=("--coordinator", CLAUDE)):
        """Run main() against a real child process standing in for omp; return (exit code, stdout, stderr)."""
        outputs = {
            "config": (json.dumps({"value": ROLES}).encode() if roles is None else roles, 0),
            "usage": (json.dumps({"reports": usage()}).encode() if usage_output is None else usage_output, usage_exit),
        }
        real_run = subprocess.run

        def fake_run(cmd, **kwargs):
            data, code = outputs[cmd[1]]
            return real_run([sys.executable, "-c", FAKE_OMP, data.hex(), str(code)], **kwargs)

        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.StringIO()
        with (
            mock.patch.object(self.mod.shutil, "which", return_value="omp"),
            mock.patch.object(self.mod.subprocess, "run", fake_run),
            mock.patch.object(sys, "argv", ["pick_reviewer.py", *args]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            try:
                code = self.mod.main()
            except SystemExit as exc:
                code = exc.code
        out.flush()
        return code, out.buffer.getvalue().decode("utf-8"), err.getvalue()

    def test_family_follows_the_model_not_the_provider(self):
        self.assertEqual(self.mod.family("antigravity/claude-opus-5-5"), "claude")
        self.assertEqual(self.mod.family(GPT), "gpt")
        self.assertEqual(self.mod.family(GEMINI), "gemini")
        self.assertEqual(self.mod.family(MUSE), "muse")

    def test_unrecognized_names_are_told_apart_by_role_model(self):
        roles = {"default": "vllm/prod-a:high", "smol": "vllm/prod-b", "slow": "ollama/prod:70b", "task": "ollama/prod:8b"}
        for author, expected in (
            ("vllm/prod-a:high", ["ollama/prod:70b", "ollama/prod:8b", "vllm/prod-b"]),
            ("vllm/prod-a:inherit", ["ollama/prod:70b", "ollama/prod:8b", "vllm/prod-b"]),
            ("other/Prod-A@host/x:low", ["ollama/prod:70b", "ollama/prod:8b", "vllm/prod-b"]),
            ("ollama/prod:8b", ["ollama/prod:70b", "vllm/prod-a:high", "vllm/prod-b"]),
        ):
            with self.subTest(author):
                self.assertEqual([item["model"] for item in self.mod.rank(roles, [], [author], [], [])], expected)
        ranked = self.mod.rank(roles, [], ["vllm/prod-a"], ["ollama/prod:70b"], ["prod:8b"])
        self.assertEqual([item["family"] for item in ranked], ["prod-b", "prod:8b"])
        nested = {"default": "vllm/team-a/custom", "slow": "vllm/team-b/custom:high"}
        ranked = self.mod.rank(nested, [], ["vllm/team-a/custom:low"], [], [])
        self.assertEqual([item["family"] for item in ranked], ["team-b/custom"])

    def test_author_family_is_dropped_and_rest_ranked_by_tightest_window(self):
        self.assertEqual(self.families(usage(), [CLAUDE]), ["gemini", "gpt", "muse"])
        self.assertEqual(self.families(usage(gpt=0.95), [CLAUDE]), ["gpt", "gemini", "muse"])

    def test_every_author_family_is_dropped(self):
        self.assertEqual(self.families(usage(), [GEMINI, "openai/gpt-6-sol"]), ["claude", "muse"])

    def test_candidate_carries_configured_model_and_remaining_quota(self):
        first = self.mod.rank(ROLES, usage(), [CLAUDE], [], [])[0]
        self.assertEqual(first, {"family": "gemini", "model": GEMINI, "remaining": 0.8})

    def test_background_only_family_beats_only_exhausted_ones(self):
        self.assertEqual(self.families(usage(gpt=0.0, gemini=0.0), [CLAUDE])[0], "muse")
        self.assertEqual(self.families(usage(gpt=0.01, gemini=0.0), [CLAUDE])[:2], ["gpt", "muse"])

    def test_failed_model_is_excluded(self):
        self.assertEqual(self.families(usage(), [CLAUDE], exclude=[GEMINI]), ["gpt", "muse"])

    def test_avoided_family_yields_to_a_peer_but_not_to_a_background_family(self):
        self.assertEqual(self.families(usage(), [CLAUDE], avoid=["gemini"]), ["gpt", "gemini", "muse"])

    def test_unknown_quota_ranks_after_known_quota(self):
        self.assertEqual(self.families([report("openai-codex", (0.1, None))], [CLAUDE]), ["gpt", "gemini", "muse"])

    def test_no_usage_data_falls_back_to_role_order(self):
        self.assertEqual(self.families([], [CLAUDE]), ["gpt", "gemini", "muse"])

    def test_best_account_of_a_provider_counts(self):
        reports = [*usage(gpt=0.1), report("openai-codex", (0.99, None))]
        self.assertEqual(self.families(reports, [CLAUDE])[0], "gpt")

    def test_role_lists_are_split_and_non_models_skipped(self):
        roles = {"slow": f"@openai-codex/gpt-old, glm-5, {GPT}", "task": f"{GEMINI}, {CLAUDE}"}
        self.assertEqual([item["model"] for item in self.mod.rank(roles, [], [MUSE], [], [])], [GPT, GEMINI, CLAUDE])

    def test_used_fraction_counts_and_overuse_is_exhausted(self):
        def used(fraction):
            return [{"provider": "openai-codex", "limits": [{"scope": {}, "amount": {"usedFraction": fraction}}]}]

        self.assertEqual(self.mod.rank(ROLES, used(0.75), [CLAUDE], [], [])[0]["remaining"], 0.25)
        self.assertEqual(self.families(used(1.5), [CLAUDE]), ["gemini", "muse", "gpt"])

    def test_spent_extra_usage_budget_does_not_exhaust_claude(self):
        reports = usage()
        reports[0]["limits"].append(
            {"scope": {"provider": "anthropic", "windowId": "extra"}, "amount": {"remainingFraction": 0.0}}
        )
        self.assertEqual(self.mod.rank(ROLES, reports, [GEMINI], [], [])[0]["remaining"], 0.9)

    def test_cli_prints_ranked_candidates(self):
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual([item["family"] for item in json.loads(out)["reviewers"][0]["candidates"]], ["gemini", "gpt", "muse"])

    def test_cli_resolves_author_roles(self):
        roles = json.dumps({"value": {"default": "vllm/prod-a", "task": "vllm/prod-b:high", "slow": "vllm/prod-c"}}).encode()
        for author in ("@task", "@task:low"):
            with self.subTest(author):
                code, out, _ = self.run_main(roles=roles, args=("--coordinator", "vllm/prod-a", "--coordinator", author))
                self.assertEqual(code, 0)
                self.assertEqual([item["family"] for item in json.loads(out)["reviewers"][0]["candidates"]], ["prod-c"])
        code, out, err = self.run_main(roles=roles, args=("--coordinator", "vllm/prod-a", "--coordinator", "@smol"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("@smol", err)

    def test_cli_falls_back_to_role_order_when_usage_is_unreadable(self):
        for label, output, exit_code in [("exit", b"{}", 1), ("json", b"nope", 0), ("utf-8", b'{"reports": ["\xff"]}', 0)]:
            with self.subTest(label):
                code, out, err = self.run_main(usage_output=output, usage_exit=exit_code)
                self.assertEqual(code, 0)
                self.assertEqual([item["family"] for item in json.loads(out)["reviewers"][0]["candidates"]], ["gpt", "gemini", "muse"])
                self.assertEqual(len(err.splitlines()), 1)

    def test_cli_exits_2_when_roles_are_unreadable(self):
        for label, output in [("json", b"nope"), ("utf-8", b'{"value": {"slow": "\xff"}}')]:
            with self.subTest(label):
                code, out, err = self.run_main(roles=output)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(len(err.splitlines()), 1)

    def test_one_maker_is_one_family(self):
        for fam, models in {
            "gpt": ("openai/o3", "openai/o4-mini:high", "openai/chatgpt-4o-latest", "openai/codex-mini-latest", "openai/gpt-oss-120b"),
            "grok": ("xai/grok-4", "xai/grok-code-fast-1"),
            "deepseek": ("deepseek/deepseek-chat", "openrouter/deepseek/deepseek-v3.2", "x/deepseek-r1-distill-qwen"),
            "qwen": ("x/Qwen3-32B", "x/qwq-32b"),
            "mistral": ("mistral/mistral-large", "mistral/devstral-2"),
            "llama": ("meta/llama-4", "x/codellama-70b"),
            "gemini": ("google/gemma-3",),
            "kimi": ("moonshot/kimi-k2",), "glm": ("zai/glm-5",), "minimax": ("x/minimax-m2",),
            "prod-o3": ("vllm/prod-o3",), "o3x": ("vllm/o3x",),
        }.items():
            for model in models:
                with self.subTest(model):
                    self.assertEqual(self.mod.family(model), fam)

    def test_family_uses_its_provider_with_the_most_quota(self):
        first, backup = "anthropic/claude-x", "antigravity/claude-x"
        roles = {"slow": f"{first}, {backup}", "smol": "anthropic/claude-small", "task": GPT}

        def pick(reports, exclude=()):
            return self.mod.rank(roles, reports, [GPT], list(exclude), [])

        def quota(a, b):
            return [report("anthropic", (a, None)), report("antigravity", (b, "Claude and GPT models"))]

        self.assertEqual(pick(quota(0.0, 0.6)), [{"family": "claude", "model": backup, "remaining": 0.6}])
        self.assertEqual([item["model"] for item in pick(quota(0.9, 0.6))], [first])
        self.assertEqual([item["model"] for item in pick([])], [first])
        self.assertEqual([item["model"] for item in pick([], [first])], [backup])
        self.assertEqual(pick([], [first, backup]), [])

    def groups(self, *args, **quota):
        code, out, _ = self.run_main(args=args, usage_output=json.dumps({"reports": usage(**quota)}).encode())
        self.assertEqual(code, 0)
        return [(g["group"], g["agent"], [c["family"] for c in g["candidates"]]) for g in json.loads(out)["reviewers"]]

    def test_cli_picks_one_reviewer_when_a_family_wrote_nothing(self):
        for subagent, expected in ((MUSE, ["gemini", "gpt"]), (GEMINI, ["gpt", "muse"])):
            with self.subTest(subagent):
                self.assertEqual(
                    self.groups("--coordinator", CLAUDE, "--subagent", subagent),
                    [("all", "adversarial-reviewer", expected)],
                )

    def test_cli_splits_the_review_when_every_family_wrote_something(self):
        self.assertEqual(
            self.groups("--coordinator", CLAUDE, "--subagent", GEMINI, "--exclude", GPT, "--exclude", MUSE),
            [("coordinator", "adversarial-reviewer-alt", ["gemini"]), ("subagent", "adversarial-reviewer", ["claude"])],
        )

    def test_cli_splits_the_review_when_the_uninvolved_family_has_no_quota(self):
        self.assertEqual(
            self.groups("--coordinator", CLAUDE, "--subagent", GEMINI, "--exclude", MUSE, gpt=0.0),
            [
                ("coordinator", "adversarial-reviewer-alt", ["gemini", "gpt"]),
                ("subagent", "adversarial-reviewer", ["claude", "gpt"]),
            ],
        )

    def test_cli_keeps_one_reviewer_when_splitting_would_not_help(self):
        both = ("--coordinator", CLAUDE, "--subagent", GEMINI)
        for label, args, quota, expected in (
            ("unknown quota", (*both, "--exclude", GPT), {"muse": None}, ["muse"]),
            ("all exhausted", (*both, "--exclude", MUSE), {"claude": 0.0, "gpt": 0.0, "gemini": 0.0}, ["gpt"]),
            ("one author exhausted", (*both, "--exclude", MUSE), {"gpt": 0.0, "gemini": 0.0}, ["gpt"]),
        ):
            with self.subTest(label):
                self.assertEqual(self.groups(*args, **quota), [("all", "adversarial-reviewer", expected)])

    def test_cli_prints_one_empty_entry_when_no_family_is_left(self):
        self.assertEqual(
            self.groups("--coordinator", CLAUDE, "--subagent", CLAUDE, "--exclude", GPT, "--exclude", GEMINI, "--exclude", MUSE),
            [("all", "adversarial-reviewer", [])],
        )

    def test_cli_keeps_both_entries_when_only_one_group_has_a_candidate(self):
        for coordinator, subagent, expected in (((CLAUDE, GEMINI), (GEMINI,), ([], ["claude"])), ((GEMINI,), (CLAUDE, GEMINI), (["claude"], []))):
            with self.subTest(expected):
                authors = [arg for flag, models in (("--coordinator", coordinator), ("--subagent", subagent)) for m in models for arg in (flag, m)]
                self.assertEqual(
                    self.groups(*authors, "--exclude", GPT, "--exclude", MUSE),
                    [("coordinator", "adversarial-reviewer-alt", expected[0]), ("subagent", "adversarial-reviewer", expected[1])],
                )

    def test_cli_keeps_the_agent_of_a_single_author_group(self):
        self.assertEqual(self.groups("--subagent", GEMINI), [("subagent", "adversarial-reviewer", ["claude", "gpt", "muse"])])
        self.assertEqual(
            self.groups("--coordinator", CLAUDE, "--exclude", GEMINI),
            [("coordinator", "adversarial-reviewer-alt", ["gpt", "muse"])],
        )

    def test_cli_rejects_incomplete_arguments(self):
        for args in ((), ("--coordinator", CLAUDE, "--exclude", "gemini")):
            with self.subTest(args=args):
                code, out, _ = self.run_main(args=args)
                self.assertEqual((code, out), (2, ""))

    def worker(self, reports, roles=None, usage_exit=0):
        code, out, _ = self.run_main(
            args=("--worker",),
            roles=None if roles is None else json.dumps({"value": roles}).encode(),
            usage_output=json.dumps({"reports": reports}).encode(),
            usage_exit=usage_exit,
        )
        self.assertEqual(code, 0)
        return json.loads(out)

    def test_cli_worker_uses_slow_only_with_more_quota(self):
        picked = self.worker(usage(gpt=0.9, gemini=0.4))
        self.assertEqual((picked["role"], picked["model"]), ("slow", GPT))
        self.assertIn("90%", picked["note"])
        self.assertIn("40%", picked["note"])
        for gpt, gemini in ((0.4, 0.9), (0.5, 0.5)):
            with self.subTest(gpt=gpt, gemini=gemini):
                self.assertEqual(self.worker(usage(gpt=gpt, gemini=gemini)), {"role": "task"})

    def test_cli_worker_uses_task_without_quota_data(self):
        reports = usage(gpt=0.9, gemini=0.4)
        without = {name: [r for r in reports if r["provider"] != name] for name in ("openai-codex", "antigravity")}
        for label, kwargs in (
            ("usage exit", {"reports": reports, "usage_exit": 1}),
            ("no slow report", {"reports": without["openai-codex"]}),
            ("no task report", {"reports": without["antigravity"]}),
            ("no slow role", {"reports": reports, "roles": {k: v for k, v in ROLES.items() if k != "slow"}}),
        ):
            with self.subTest(label):
                self.assertEqual(self.worker(**kwargs), {"role": "task"})

    def test_cli_worker_rejects_other_options(self):
        code, out, _ = self.run_main(args=("--worker", "--coordinator", CLAUDE))
        self.assertEqual((code, out), (2, ""))


if __name__ == "__main__":
    unittest.main()
