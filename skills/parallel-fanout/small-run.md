# Small run

For the coordinator: a change estimated at about 101-300 lines that is not exempt and that the user did not ask to run in parallel. Read other pipeline skill files only where a step names them.

`<skills>` is the parent of the directory in the `[Skill file: ...]` path above. `<checks>` is `local://<topic>-checks.md`.

1. **Baseline**, before the first edit: `BASE=$(python "<skills>/adversarial-review/gate.py" base)`.
2. **Slice.** Put one slice in the plan (`local://<topic>-plan.md`; create it if there is none), covering the code and its docs:

   ## Parallel waves
   Small run: about <n> lines
   (one `json` fence holding an array with this one object)
   {"id": "CamelCaseName", "agent": "synth", "owns": ["path"], "reads": ["path"], "symbols": [{"path": "...", "name": "...", "signature": "...", "contract": "one line"}], "invariants": ["..."], "tests": ["<test id>"], "acceptance": "<exact command>"}

   Give contracts, not implementation code. Prefix new paths and symbol names with `[NEW] `. List every file that references a changed signature in `owns` or `reads`. With 4+ `owns` entries add `"coupling": "small run"`. With nothing testable use `"tests": []`.
3. **Preflight:** `python "<skills>/plan-preflight/preflight.py" - < local://<topic>-plan.md`. Fix the plan until `pass`; after 3 failures `ask`. Rerun only if the slice JSON changes. In plan mode, propose now and continue after approval.
4. **Spec tests** (skip when `tests` is `[]`). Write them, then see them fail on an assertion, not an import or harness error: `<barrier> --label wave0-red --expect red -- <ids>`, or without a barrier each id as AGENTS.md says. Record tests that already pass in `<checks>`.
5. **Implement.** Spawn one `synth`: `task` is the slice JSON verbatim, `name` its id, `context` the plan path, `BASE`, and the barrier or acceptance command. End the turn. Do not edit its `owns` files; if the user orders it, read "User-ordered edits" in skill://parallel-fanout/exceptions.md first.
   - `specConflict`: when the plan's intent is clear, fix the test or slice and message the same agent `Rerun Turn 1: <what changed>`; otherwise `ask`.
   - Nothing done and no conflict: respawn once with `RETRY: <reason and answer>`; after a second time, `ask`.
6. **Full check:** `<barrier> --label integrate --base $BASE --full`, or without a barrier `python "<skills>/adversarial-review/gate.py" check --label integrate --base $BASE -- '<integration command>'`. On failure read skill://parallel-fanout/failed-gate.md first. Then run the plan verification steps it did not cover. Save the gate JSON path, results and plan deviations in `<checks>`.
7. **Review**, once, all changed files including spec tests:
   - `python "<skills>/adversarial-review/pick_reviewer.py" --coordinator <your model> --subagent <synth's model from its result>`. Leave out `--coordinator` if you wrote no file; add `--subagent @task --subagent @slow` if the result has `fallback="true"` (leave out `@slow` if `modelRoles` has no model for it). Spawn each printed `agent` with its first candidate as `model`.
   - `task` text: `First read skill://adversarial-review/reviewer.md and follow it. Review OUTPUT against INTENT. SCOPE: artifacts: <files; untracked files to read whole><; concerns or exclusions specific to this task, if any>. BASE: <sha>. OUTPUT: <patch from the gate JSON, or: none (all files untracked - read every file in SCOPE whole)>. CHECKS: <checks>. BASELINE_CHECKS: none. PLAN: local://<topic>-plan.md:<line ranges of the slice and its steps>. PLAN_DEVIATIONS: <list or none>. KNOWN: none. INTENT: <user request verbatim>`. The reviewer knows the general concerns; do not look them up or copy them.
   - Two printed entries, an entry without candidates, a reviewer that failed because of its model, a rejected `model`, or a check failure that also exists on `$BASE`: read skill://adversarial-review first.
8. **Findings.** Fix or refute each with evidence; drop none silently. Send fixes to `synth`'s files with `write agent://<id>`: `Review findings to fix: read agent://<reviewer id>; fix only: <file:line headers>. No new tests; do not edit tests.` Before fixing a CRIT read skill://adversarial-review/recheck.md; only CRIT fixes get a re-check. `ask` before dismissing a CRIT. After any fix, rerun step 6 once as `integrate-audit`; if it fails, `ask`.
9. **Report** the checks with results, and one line per finding: fixed, refuted with evidence, or the user's decision.
