---
description: Gated plan pipeline (omp-swarm) - fan-out, deterministic plan preflight, post-implementation adversarial review
alwaysApply: true
agents: main
---

- Plans: every plan-mode plan (local://*-plan.md) MUST include a `## Parallel waves` section in the skill://parallel-fanout format. Before proposing it, run skill://plan-preflight on it. On `pass`, propose it with no LLM review or self-critique of the plan, unless the user explicitly asks for a plan review.
- Planning research: when a plan spans 3 or more areas (modules, packages, features) whose code this session has not read, spawn one read-only `scout` per area in a single `task` batch before drafting. Below that, read the files directly. Write every scout or generic `task` body as Markdown: line 1 a plain summary of at most 80 characters, then one `- ` bullet per scope path, question, or step; never one run-on paragraph.
- Execution: before executing an approved plan or a change touching 2+ files, modules, or features, follow skill://parallel-fanout. Even outside plans, give code, scripts, tests, and build config to `synth` as contracts, not code, except for single-file fixes within the size limit below, wave-0 spec tests, or work the user explicitly asks the coordinator to author. During a pipeline run, slice-owned files change only through "Owner edits", unless the user explicitly orders a coordinator edit ("User-ordered edits"; both in skill://parallel-fanout section 3).
- Review: before reporting done on any change that edits code, scripts, tests, or build config, read skill://adversarial-review and run its one review pass after the repo's tests and checks have run.
- Project specifics: the project's AGENTS.md section `Pipeline - <project> specifics` names the barrier or integration command and the project's pipeline rules. Without that section, use the no-barrier path in skill://parallel-fanout with the project's documented full check command.
- Exempt from fan-out: questions, single-file fixes of about 30 changed lines or fewer, and debugging loops where each step depends on the previous result. A follow-up request after a finished run follows the same limits, including in files a slice owned: a larger follow-up is a new `synth` slice, never a series of inline edits. Exempt from review: questions and investigations with no edits, docs-only edits, and typo/format-only changes.
