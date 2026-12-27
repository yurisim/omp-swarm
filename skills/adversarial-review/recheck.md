# Re-check of accepted CRITICALs

For the coordinator. One re-check per review pass, by the reviewer that reported the CRITICAL. `<skill-dir>` is the directory of skill://adversarial-review.

1. Before the first such fix, record `FIX_BASE=$(python "<skill-dir>/gate.py" base)`.
2. When the fixes are in and their checks pass, run `python "<skill-dir>/gate.py" patch --label <topic>-recheck --base $FIX_BASE -- <fixed files>`.
3. Send each of those reviewers one `write agent://<reviewer id>`: `Re-check: <its accepted CRIT file:line headers>. FIX_PATCH: <patch path or none>. Untracked files to read whole: <list or none>. CHECKS: local://<topic>-checks.md`. Then end the turn.
4. If a CRITICAL is still broken, or the fix introduced a new one, stop and `ask` the user. Never run a second re-check.

If the reviewer cannot be reached, or its family wrote the fix, spawn one fresh reviewer of the same agent type with a model from `pick_reviewer.py`, and add `ORIGINAL_REPORT: agent://<reviewer id>` to the message.
