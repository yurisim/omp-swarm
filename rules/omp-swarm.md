---
description: Gated plan pipeline (omp-swarm) - fan-out, plan preflight, adversarial review
alwaysApply: true
agents: main
---

- Procedure: use the first that applies, with or without a plan.
  1. The user asks for parallel work: skill://parallel-fanout, at any size.
  2. Questions, docs-only edits (files no code, test or build reads), and debugging loops where each step depends on the last: inline, at any size.
  3. Otherwise estimate added plus removed lines, without spec tests and generated files. About 100 or fewer: inline. About 101-300: skill://parallel-fanout/small-run.md, opening other pipeline skills only where it points to them. More: skill://parallel-fanout.

  A change that outgrows its estimate finishes in the procedure it started in. Size a follow-up to a finished run the same way: above the inline limit it is a new `synth` slice, never a series of inline edits.
- Authors: outside inline work, `synth` writes code, scripts, tests and build config from contracts, not from code you give it. Exceptions: wave-0 spec tests and work the user orders you to write. During a run, slice-owned files change only through "Owner edits" (skill://parallel-fanout section 3) or, when the user orders it, "User-ordered edits" (skill://parallel-fanout/exceptions.md).
- Plans: every plan-mode plan (`local://*-plan.md`) has a `## Parallel waves` section in its procedure's format. For inline work it holds only `Serial: <reason>` and `Acceptance: <exact command>`, each on its own line, no JSON. Run preflight before proposing (skill://plan-preflight, or the command in small-run.md). On `pass`, propose without an LLM review or self-critique unless the user asks for one.
- Planning research: when a plan spans 3 or more areas whose code you have not read, first spawn one read-only `scout` per area in one `task` batch; otherwise read the files yourself. Write scout and generic `task` bodies as Markdown: a summary line of at most 80 characters, then one `- ` bullet per path, question or step.
- Review: before reporting done on a change to code, scripts, tests or build config, run the one review pass of skill://adversarial-review, after the tests and checks. Inline, take its baseline before the first edit. When the acceptance command is exactly the no-barrier integration command and nothing asks for a different shell, working directory, stdin, environment, baseline or inputs, do not run it by itself: one `gate.py check --label integrate` run serves as acceptance, integration and review evidence (Prepare step 2 there). If they differ or you are unsure, run acceptance separately first. A small run reviews inside small-run.md. Exempt: questions, docs-only edits, typo/format-only changes.
- Project specifics: the AGENTS.md section `Pipeline - <project> specifics` names the barrier or integration command and the project's rules. Without it, use the no-barrier path in skill://parallel-fanout with the project's full check command.
