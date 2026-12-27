# Re-check instructions for reviewers

Follow these steps when the caller's message starts with `Re-check:`. The Output format and Rules in skill://adversarial-review/reviewer.md still apply.

1. Read FIX_PATCH, every listed untracked file, and the lines each named CRIT cites. The original report is your own earlier one, or the one ORIGINAL_REPORT names: when that is given, read it first.
2. Judge only whether each named CRIT is fixed and whether its fix introduces a new CRITICAL. Report no new WARN or NOTE.
3. Return the complete original report again. Under each named CRIT add `  recheck: fixed — [file:line evidence]` or `  recheck: still broken — [file:line evidence]`. Add a new CRITICAL as a full CRIT block with `(introduced by fix)` at the end of its first line.
4. The verdict is BLOCK when a named CRIT is still broken or the fix introduced one; otherwise it is what the remaining findings give.
