# Pipeline exceptions

For the coordinator. "Owner edits", `<checks>` and `OWNERS` are defined in skill://parallel-fanout.

**Spec conflict** (non-empty `specConflict`, no edits made). Read each cited `file:line`.
- Every cited line is in a wave-0 file you wrote and the plan's intent is clear: fix it, rerun its check (`wave0-red` for a spec test), record it in `planDeviations`, and send `Wave-0 fix: <what changed>. Rerun Turn 1.` to the synth.
- Otherwise `ask` with the `SPEC_CONFLICT` lines and your findings. Then patch the plan, rerun preflight, and send the corrected slice JSON to the same synth.

**No-op return** (`edits: []`, no `specConflict`, no passing acceptance in `checks`). Do not do the slice yourself. Respawn once as a fresh `synth` with the slice JSON verbatim plus `RETRY: <the returned reason and the plan step that answers it>`, update `OWNERS`, and record it in `planDeviations`. After a second no-op, `ask` with both reasons.

**Advisory** (`<advisory ...>`, from wave 1 to the integration gate). Log each valid item in `<checks>` as `ADV<n>: <owner slice id> - <what to change>`. After the whole wave returned and before integration, send them as Owner edits (`Apply ADV2 and ADV5 from local://<topic>-checks.md`). If one shows that a running slice's spec would fail its gate or needs edits outside `owns`, treat it as a spec conflict at once.

**Stray files** (ownership check fails). Never revert a file yourself; it may be the user's edit. Ask the wave's slices who wrote each `stray` file.
- Its slice undoes only its own edit; if it cannot separate that from other changes, `ask`.
- If the work needs the file, accept it: record `stray: <file> - <slice id> - <reason>` in `planDeviations` and pass it as `--also`.
- No slice claims it: `ask`.
Rerun the check until it passes. An early-spawned wave does not wait for it.

**User-ordered edits** (the user tells you to change a slice-owned file). Wait until its agent has returned, or stop it if it hangs: the extension blocks edits to a running owner's files. Make the edit, rerun that slice's gate, and add `user-ordered edit: <file>:<lines>` to `planDeviations`. The file now has two authors: pass both to the reviewer picker. The slice's agent still owns it; start your next message to it with `Reread <file>: the coordinator edited it.`
