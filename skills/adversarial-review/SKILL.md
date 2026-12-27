---
name: adversarial-review
description: Main-session coordinator only; subagents never load this skill (reviewer agents read only skill://adversarial-review/reviewer.md). Hostile second-opinion review, scoped to the requested change, by a reviewer from the model family that did not write the work. Use after drafting code, content, or answers (plans only on explicit user request), before merging, or when a review felt too agreeable.
---

# Adversarial Review

Run one review pass, scoped to what the user asked for, with reviewers whose model family did not write the work they review. A family is the model's maker line (Claude, GPT, Gemini, Muse), not its provider: `antigravity/claude-opus-5-5` is Claude. A model whose name shows none of these makers (local or renamed models) is its own family, named by its model id: `vllm/prod-a` is `prod-a`.

Group the files by who wrote them:
- `adversarial-reviewer-alt` takes every file the coordinator wrote or edited: wave-0 files (spec tests, contracts, helpers), inline edits (exempt single-file fixes, JSON-free serial plans, coordinator-owned or audit fixes), and text the plan gave `sonic` verbatim. Plans and answers are written by the coordinator, so they also take this agent.
- `adversarial-reviewer` takes the files that only subagents wrote (`synth`, including wave-0 spec tests and fixes it applied on coordinator request, or a generic `task` agent).
- When both groups are non-empty, spawn both in one `task` batch, each with only its own files under SCOPE `artifacts:` and the same OUTPUT patch; that batch is the one review pass. Handle their findings together.
- A file both groups edited before the review goes in both reviewers' `artifacts:`, each annotated with the hunks its author group wrote (for example `src/x.py (synth hunks: lines 40-180)`).

Pick the reviewer model for each group and pass it as `model` on the task item. omp never switches a run that names its model to another one, so a reviewer that runs out of quota fails instead of silently moving to the author's family.
1. Collect the group's author models: your own model for the coordinator group; `model=` in each author's task result for the subagent group. When a result has `fallback="true"`, also add the model that agent was configured with, because both may have written lines; a role such as `@task` can be passed as is, and the script resolves it. When a file is in both reviewers' `artifacts:`, add the other group's author models too, so neither reviewer's family wrote any of it.
2. Run `python "<skill-dir>/pick_reviewer.py" --author <model> [--author <model> ...]`, where `<skill-dir>` is the directory of the `[Skill file: ...]` path shown at the top of this skill. It drops the authors' families and ranks the rest by remaining quota. Use the first candidate's `model` exactly as printed. When both groups are non-empty, pick for the coordinator group first, then add `--avoid <that family>` for the subagent group.
3. When a reviewer fails without a report because of its model (usage limit, capacity, credentials, model not approved), spawn the same task again with a fresh pick, adding `--exclude <family>` for every family that already failed for this group. This continues the same review pass. Never respawn a reviewer that returned a report.
4. When no candidate is left, or omp rejects `model` because `task.perCallModel` is off, spawn once without `model`. If that result reports the family of an author it reviewed, keep the report, add `same-family review: <reviewer> on <model>; <families tried, or "task.perCallModel is off">` to `planDeviations`, and repeat that line in the final report. If the script exits 2, choose by hand from the `modelRoles` models of other families and continue with step 3.

## Use / Skip

Use: post-draft code or answer before merge; a plan only when the user explicitly asks for a plan review; self-review said "looks good"; auth/payments/data/migrations/irreversible. Triggers: "second opinion", "adversarial review", "poke holes", "red-team this".
Skip: typo/format-only; open-ended brainstorming (review the converged proposal).

## Scope the review

Always pass:
- **INTENT**: the user's latest request quoted verbatim, then one sentence on what the output must achieve.
- **SCOPE**: three parts — `artifacts:` files/plan under review (plus untracked files to read whole); `concerns:` what to check, taken from the matching concern profile in skill://adversarial-review/reviewer.md (Scope gate); `exclusions:` surfaces the change does not touch.

## Prepare (code changes)

The reviewer has only `read`, `grep`, `glob`: no shell, no git, no tests. Hand it files it can read.

1. Baseline, before the first edit: when committing or splitting already-uncommitted work in the tree, record `BASE=$(git rev-parse HEAD)` (the commit before the series); otherwise record `BASE=$(git stash create)` and fall back to `BASE=$(git rev-parse HEAD)` if empty. In a repo with no commits both fail: state `BASE: none (no commits)` and list every in-scope file in SCOPE as untracked (read whole). Any check failure claimed as pre-existing MUST be reproduced on `$BASE` itself in a detached worktree (set up as the project's AGENTS.md pipeline section says) and saved to `local://<topic>-baseline-checks.md`; never run a "baseline" check on the modified working tree.
2. Timing: run the review after the repo's test suite and checks have run, not alongside them, so the reviewer can judge their failures. The wave-0 stage is the exception: it runs after `wave0-red` only.
3. Patch: save `git diff $BASE -- <scoped paths>` to `local://<topic>.patch`. New untracked files are not in that diff; list them (`git ls-files --others --exclude-standard -- <scoped paths>`) in SCOPE for whole-file reading. Never hand a reviewer an empty patch: when every scoped file is untracked, pass `OUTPUT: none (all files untracked — read every file in SCOPE whole)`. When the deliverable is a commit or commit series, save `git log --stat -p $BASE..HEAD -- <scoped paths>` (excluding only lockfiles and generated artifacts >100 KB, e.g. `:!yarn.lock` `:!package-lock.json`, listed by path in SCOPE — never exclude source, test, or config files) to `local://<topic>.patch` so commit boundaries, messages, and hunk splits are reviewed.
4. Checks: save exact commands run, exit codes, verbatim failure output, `git status --short` output, and any commands/flags that differed from the approved plan (`planDeviations`) to `local://<topic>-checks.md`. When pre-existing check failures are claimed, also save the `$BASE` reproduction output to `local://<topic>-baseline-checks.md`. Do not write causal explanations or "predates change" claims in CHECKS — attribution is the reviewer's job. Run local test suites in local mode, not CI mode, when CI mode changes workers/retries (the project's AGENTS.md names such flags).
5. KNOWN: list only (a) tracked defects cited as `path:line` in the repo's requirements/defect docs (the project's AGENTS.md pipeline section names them), (b) behavior cited as `local://<slug>-plan.md:line` in an approved plan, and (c) check failures that reproduced verbatim on `$BASE` in `local://<topic>-baseline-checks.md`. Never list a failure in a newly added/modified test or a failure without `$BASE` reproduction in KNOWN.
6. PLAN: when the change executes an approved plan, list the plan line ranges the reviewer needs as one comma-joined selector, for example `local://<slug>-plan.md:117-167,480-482`: the `## Parallel waves` JSON of every slice whose files are under review, the Approach steps those slices implement, and every plan line KNOWN or PLAN_DEVIATIONS cites. Otherwise `none`. Keep the Invoke template's read-override sentence after a selector.

## Invoke

```json
{
  "context": "Adversarial second-opinion review. OUTPUT is a patch file; INTENT states what it was for.",
  "tasks": [{
    "agent": "<adversarial-reviewer or adversarial-reviewer-alt, chosen as above>",
    "model": "<first candidate's model from pick_reviewer.py; omit only as step 4 above allows>",
    "task": "Review OUTPUT against INTENT. SCOPE: artifacts: <files; untracked files to read whole>; concerns: <from the concern profile>; exclusions: <untouched surfaces>.\nBASE: <resolved 40-hex sha>\nOUTPUT: local://<topic>.patch\nCHECKS: local://<topic>-checks.md\nBASELINE_CHECKS: local://<topic>-baseline-checks.md (or none)\nPLAN: <none, or: local://<slug>-plan.md:<ranges> (read this exact selector with one `read` even though the plan is inlined in your system prompt)>\nPLAN_DEVIATIONS: <verbatim list or none>\nKNOWN: <tracked defects and plan-mandated behavior, one per line>\nINTENT: <user request verbatim> — <what it was supposed to achieve>",
    "solutionSpace": "Defect cause open within SCOPE; reviewer reports in-scope breaks only."
  }]
}
```

Plans (only on explicit user request) and answers: OUTPUT is the plan path or the pasted answer; the patch does not apply, PLAN is `none`, and CHECKS is `none` unless the plan claims pre-existing check failures, in which case `BASE: <resolved 40-hex sha>` and `BASELINE_CHECKS: local://<topic>-baseline-checks.md` are required.

The returned report already includes the advisor's review (package README, "Required omp settings").

## Verdict (skeptical by default, never auto-fix)

- **Evidence bar:** CRITICAL proposes BLOCK only with `file:line` + repro / attack path / broken invariant. Any downgrade/dispute of a CRITICAL = Refute, stays BLOCK until user rules via `ask`.
- **Defender step:** per finding Accept (fix it) or Refute (counter-evidence only). No silent drops, no self-granted "risk accepted". The report after handling the review has one table row per CRIT, WARN, and CHECK `caused by patch`: `reviewer | finding | fixed / refuted / user: fix / user: dismiss | where (path:line) or counter-evidence`.
- **Cooldown:** one review pass per user request. Never re-run the review on fixes for its own (or the advisor's) findings; re-run the checks those fixes touch instead. A BLOCK clears when its patch-caused check passes or its CRITICAL is fixed.
- **BLOCK** (1+ CRITICAL or 1+ CHECK caused by patch, accepted or pending): fix before merge/use; never self-grant "risk accepted" on a failing check.
- **CONCERNS** (0 CRITICAL, 0 CHECK caused by patch, 1+ accepted warnings): fix or record risk acceptance.
- **CLEAN** (notes only, zero CRITICALs, every CHECK predates change): proceed.

## Contested → `ask`

Disagreement never self-clears. Present finding + refutation, call `ask` (fix / dismiss / downgrade), wait. No further work on disputed code until user answers.

## Barrier-gated changes

When skill://parallel-fanout ran the pipeline, the final review stage is the diff audit after a green integration barrier, by the agent chosen as above:
- OUTPUT: the `patch` path from the last passing integration barrier JSON. Untracked files from its `untracked` list go in SCOPE to be read whole.
- CHECKS: that barrier's `.json` and `.txt`, `wave0-red.json` when any slice has spec tests, every slice barrier JSON (or the exact acceptance command and result for `tests: []` or a JSON-free serial plan), plus `git status --short` and `planDeviations` in `local://<topic>-checks.md`. An explicitly recorded `no spec tests; no wave0-red.json` is valid only when every slice has `tests: []` or the plan is JSON-free serial; otherwise missing wave-0 evidence is not valid.
- SCOPE concerns add: drift between the diff and each slice spec (signatures, invariants, files outside `owns`); tests added or edited by a slice outside its `owns`; passing planned spec tests (including parametrized cases) from `wave0-red.json` `passed_ids`, recorded in `planDeviations` (they test nothing new; ignore unrelated existing tests from those files).
- Fix accepted findings under skill://parallel-fanout section 3 "Owner edits". The message to each owner is `Review findings to fix: read agent://<reviewer id>; fix only: <each accepted finding's CRIT/WARN file:line header>.`, plus one line for each finding whose accepted fix differs from the report's `fix:` line. Then re-gate as `integrate-audit` (cooldown rules above still apply).
- No-barrier projects: OUTPUT is `local://<topic>.patch`; CHECKS are every slice's acceptance command and result plus `local://<topic>-integrate.txt`, `git status --short`, and `planDeviations`.

## Wave-0 review

When skill://parallel-fanout ran `wave0-red`, the wave-0 files (spec tests, contracts, helpers) are reviewed while wave 1 runs, as the first stage of the one review pass, routing each file to the reviewer whose model family did not write it:
- Route **subagent-authored** wave-0 spec test files to `adversarial-reviewer` and **coordinator-written** wave-0 files (spec tests, contracts, helpers) to `adversarial-reviewer-alt`, each with a `model` picked as above. When both exist, spawn both reviewers in one `task` batch, each with only its own files under SCOPE `artifacts:` and the same OUTPUT `local://<topic>-wave0.patch` (`git diff $BASE -- <wave-0 files>`; untracked wave-0 files in SCOPE to read whole). Pass CHECKS `.scratch/barrier/wave0-red.json`, PLAN as in Prepare step 6, and SCOPE concerns: each spec test against its slice's `symbols` and `invariants`; a wrong implementation the tests would pass; tests that contradict each other or the plan.
- Fix accepted findings in the wave-0 files at once (directly by the coordinator for coordinator-written files, or via `write agent://<wave0-author id>` / coordinator for subagent-authored files), rerun the changed ids as `<barrier> --label wave0-red-fix --expect red -- <ids>`, record the change in `planDeviations`, and send `Wave-0 fix: <what changed>. Rerun Turn 1.` with `write agent://<id>` to every synth whose `tests` include a changed id.
- The final stage gives `adversarial-reviewer-alt` only the coordinator-written files (or hunks) created or edited after `local://<topic>-wave0.patch` was saved, and gives `adversarial-reviewer` the wave-1 subagent files plus any subagent wave-0 edits made after `local://<topic>-wave0.patch`; with no coordinator-written changes after `local://<topic>-wave0.patch`, only `adversarial-reviewer` runs, with a fresh model pick for each spawn.
