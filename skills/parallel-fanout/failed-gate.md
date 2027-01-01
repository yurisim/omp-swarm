# Failed gate

For the coordinator, after a slice gate or an integration gate fails. One retry per pipeline run. "Owner edits" and slice re-gates are in skill://parallel-fanout section 3.

1. Triage from the gate's saved JSON and output only (for a slice acceptance command, the slice's returned result). Run no builds, bisects, or analysis scripts, and never change the gate command (workers, serial mode, retries, test selection).
2. Flake check: when the failing tests' files are unchanged since `$BASE`, rerun only those tests once by id (barrier: `--label flake-check -- <ids>`; no-barrier: the project's single-test command). If they pass, log `flake: <test ids>` in `local://<topic>-checks.md` and repeat that line in the final report; that rerun is the one retry and the gate counts as passed. For an integration flake, the audit uses the original integration run's patch and untracked list alongside the passing flake-check result. Never debug a flake inline.
3. Otherwise route fixes under Owner edits. For a slice acceptance command, cite the slice result's `agent://<id>`. The coordinator fixes only wave-0 contract or spec-test failures in files it wrote, never a slice-owned file.
4. After owner fixes and required slice re-gates, retry the failed gate once with a `-retry` label suffix. A slice acceptance command has no label: rerun it unchanged.
5. A second failure, a failed flake rerun, a failure in a file no slice owns (other than a wave-0 file step 3 authorizes), or a failure no single owner can fix stops the pipeline: `ask` the user with the gate output. No audit.
