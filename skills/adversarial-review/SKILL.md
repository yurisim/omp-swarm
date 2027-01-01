---
name: adversarial-review
description: Main-session coordinator only; subagents never load this skill (reviewer agents read only its reviewer.md and reviewer-recheck.md). One hostile review of finished code, content or answers by a model family that did not write them. Use before merging, for a "second opinion", or when a review felt too agreeable; plans only on explicit user request.
---

# Adversarial Review

One review pass per user request, scoped to that request, by a model family that did not write the reviewed files. A family is the model's maker (Claude, GPT, Gemini, ...), not its provider. Skip typo/format-only changes.

## Pick the reviewer

1. Collect the author models per group. Coordinator: you, for every file you wrote or edited, `sonic` text from the plan, plans and answers. Subagent: `model=` from the task result of each `synth` or `task` agent that wrote files; with `fallback="true"` also `@task` and `@slow`, because the agent may have started on either (leave out `@slow` if `modelRoles` has no model for it).
2. Run `python "<skill-dir>/pick_reviewer.py" --coordinator <model> --subagent <model>`, where `<skill-dir>` is the directory of the `[Skill file: ...]` path above. Repeat a flag per model; omit it for an empty group. Spawn each printed entry's `agent` with its first candidate's `model`, exactly as printed.
   - One entry: that reviewer takes every file.
   - Two entries: spawn both in one batch with the same OUTPUT. The `coordinator` entry takes your files, the `subagent` entry the subagents' files. A file both groups edited goes to both, with the hunks to check: `src/x.py (review synth hunks: lines 40-180)`.
3. A reviewer that fails without a report because of its model (quota, capacity, credentials, not approved): rerun the command with `--exclude <model>` for every failed model, and respawn only the reviews still missing, with the new first candidate. If two entries became one, that reviewer takes only the files and hunks no returned or running review covers. Never respawn a reviewer that reported.
4. An entry without candidates, or a `model` omp rejects because `task.perCallModel` is off: spawn that `agent` once without `model`. If it ran on the family of an author it reviewed, keep the report, add `same-family review: <reviewer> on <model>; <families tried, or "task.perCallModel is off">` to `planDeviations`, and repeat that line in the final report. If the script exits 2, choose a `modelRoles` model of another family yourself.

## Prepare (code changes)

The reviewer has only `read`, `grep` and `glob`, so give it files.

1. **Baseline**, before the first edit: `BASE=$(python "<skill-dir>/gate.py" base)`; it includes uncommitted work. Add `--head` when the task is to commit work already in the tree. If it prints `none`, list every file in SCOPE as untracked. Reproduce any failure you call pre-existing on `$BASE` in a separate checkout, set up as AGENTS.md says, and save the output to `local://<topic>-baseline-checks.md`.
2. **Checks**, before the review: `python "<skill-dir>/gate.py" check --label <topic>-checks --base $BASE -- '<command>'`, in local mode when CI mode changes workers or retries. A pipeline run or inline plan uses its integration gate instead. Inline without a barrier, when acceptance is exactly the integration command, run it only through this gate, once, with `--label integrate`, and reuse that JSON's patch, trace and untracked list here; the conditions and the retry after a failure are under "Inline plans" in skill://parallel-fanout section 1. In `local://<topic>-checks.md` save each gate's JSON path, command and result, and every `planDeviations` entry (commands or flags that differ from the plan). State no causes: attribution is the reviewer's job.
3. **Patch:** the gate JSON's `patch` is OUTPUT; its `untracked` files go in SCOPE to be read whole. For a narrower patch run `python "<skill-dir>/gate.py" patch --label <topic> --base $BASE -- <scoped paths>`; add `--commits` when the deliverable is commits. From a patch, exclude only lockfiles and generated files over 100 KB, and name them in SCOPE. If `patch` is null, pass `OUTPUT: none (all files untracked - read every file in SCOPE whole)`.
4. **KNOWN:** only defects cited as `path:line` in the project's defect docs, behavior cited as `local://<slug>-plan.md:line` in an approved plan, and failures reproduced on `$BASE`. Never a failure in a test this change added or modified.
5. **PLAN:** for an approved plan, one selector such as `local://<slug>-plan.md:117-167,480-482` covering the reviewed slices' JSON, the steps they implement, and every plan line KNOWN or PLAN_DEVIATIONS cites. Otherwise `none`.

## Invoke

```json
{
  "context": "Adversarial second-opinion review. OUTPUT is a patch file; INTENT states what it was for.",
  "tasks": [{
    "agent": "<printed agent>",
    "model": "<printed model>",
    "task": "First read skill://adversarial-review/reviewer.md and follow it. Review OUTPUT against INTENT. SCOPE: artifacts: <files; untracked or outside-repository files to read whole; hunks if split><; concerns: task-specific ones, if any><; exclusions: task-specific ones, if any>.\nBASE: <40-hex sha>\nOUTPUT: <patch path>\nCHECKS: local://<topic>-checks.md\nBASELINE_CHECKS: <local://<topic>-baseline-checks.md or none>\nPLAN: <local://<slug>-plan.md:<ranges> or none>\nPLAN_DEVIATIONS: <verbatim list or none>\nKNOWN: <one per line, or none>\nINTENT: <latest user request verbatim> - <what it must achieve>",
    "solutionSpace": "Defect cause open within SCOPE; reviewer reports in-scope breaks only."
  }]
}
```

The reviewer applies the concern profiles in its own instructions; do not look them up or copy them. Add concerns only for risks specific to this task, such as those wave0-review.md and pipeline-audit.md list.

For a plan or answer, OUTPUT is the plan path or the pasted answer, and PLAN and CHECKS are `none`; a plan that claims pre-existing failures also needs BASE and BASELINE_CHECKS.

## Handle the findings

- Accept (fix) or refute (counter-evidence only) each finding; drop none silently.
- Disputing or downgrading a CRITICAL, or any finding on the report's `Handoff:` line, needs the user: `ask` (fix / dismiss / downgrade) with the finding and your refutation, and leave the disputed code alone until they answer.
- Before fixing an accepted CRITICAL, read skill://adversarial-review/recheck.md: it needs a baseline taken first. That fix gets one re-check by its reviewer. WARN and CHECK fixes get only the checks they touch, never another review.
- **BLOCK** (any CRITICAL, or a check failure the change caused): fix before merge. It clears when the check passes and each CRITICAL is re-checked as fixed or dismissed by the user. **CONCERNS** (accepted warnings): fix them or record why the risk is accepted. **CLEAN**: proceed.
- Report one table row per CRIT, WARN and CHECK `caused by patch`: `reviewer | finding | fixed / refuted / user: fix / user: dismiss | where (path:line) or counter-evidence`.

For a skill://parallel-fanout run, also read skill://adversarial-review/pipeline-audit.md.
