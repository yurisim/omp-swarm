# Pipeline audit

For the coordinator, after a green integration gate of skill://parallel-fanout: the final stage of the one review pass. If a wave-0 review ran, the last bullet of skill://adversarial-review/wave0-review.md says which files are left for this stage.

- **OUTPUT:** `patch` of the last passing integration gate, with its `untracked` files in SCOPE. After a flake whose rerun passed, use the original full run's `patch` and `untracked`, and list both JSONs in CHECKS.
- **CHECKS** (`local://<topic>-checks.md`): that gate's JSON and trace; `wave0-red.json`, or the line `no spec tests; no wave0-red.json` when every slice has `tests: []` or the plan is inline; every slice's barrier JSON, or its (or the inline plan's) acceptance command and result; `git status --short`; `planDeviations`.
- **SCOPE concerns, in addition:** drift between the diff and each slice spec (signatures, invariants); each `stray:` entry; planned spec tests that already passed in `wave0-red` (`passed_ids`), because they test nothing new.
- **Fixes:** Owner edits (skill://parallel-fanout section 3) with the message `Review findings to fix: read agent://<reviewer id>; fix only: <each accepted finding's CRIT/WARN file:line header>.`, plus one line for each fix that differs from the report's `fix:` line. Then gate as `integrate-audit`.
