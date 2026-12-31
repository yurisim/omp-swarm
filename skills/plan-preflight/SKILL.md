---
name: plan-preflight
description: Main-session coordinator only; subagents never load this skill. Script that checks a plan file's paths, symbols, slice ownership and callers without model tokens. Run before proposing any plan and before spawning wave 1.
---

# plan-preflight

From the repository root:

    python "<skill-dir>/preflight.py" - < local://<slug>-plan.md

`<skill-dir>` is the directory of the `[Skill file: ...]` path above, even when a project file names another install path; keep that project's interpreter prefix, such as `uv run`. `--root <dir>` overrides the repository root. `--allow-root <dir>` (repeatable) also permits writes under a folder the user named.

It prints JSON: `verdict`, `root`, `slices`, `diagnostics` (`code`, `slice`, `line`, `detail`).
- `pass`: propose, or spawn wave 1. `slices: 0` is the JSON-free serial form: no path or symbol was checked.
- `fail`: fix the reported diagnostics in the plan, never in the code, and rerun. After 3 failing runs, `ask` with what remains.
- Exit 2 or output that is not JSON: a wrong invocation, never a pass.

| Code | Cause |
| --- | --- |
| `BAD_SPEC` | no `## Parallel waves` section; neither slice arrays nor both a `Serial:` and an `Acceptance:` line; invalid JSON or a `json` fence that is not an array of slices; a missing, blank or mistyped field; empty `owns` (allowed only for agent `task`); a duplicate id |
| `PATH_MISSING` | an untagged path does not exist (internal URLs in `reads` are skipped) |
| `OUTSIDE_ROOT` | an `owns` or symbol path lies outside the repository and every `--allow-root` folder |
| `NEW_READ_ORDER` | a slice reads a `[NEW]` path that another slice creates in the same or a later wave |
| `OWNS_OVERLAP` | two slices in one wave own the same file, wildcards and folders included |
| `SYMBOL_MISSING` | an untagged symbol name is not in its file |
| `UNLISTED_CALLER` | the plan changes a signature (it is not in the file verbatim) and a file that references the symbol is in no slice's `owns`, `reads`, symbol paths or tests; `.md`, `.txt` and `.rst` files are ignored |
| `WIDE_SLICE` | 4 or more `owns` entries and no `coupling` reason |

Tag what the plan creates with `[NEW] `. A path tagged anywhere counts as new everywhere.

`ownership.py`, beside `preflight.py`, reports files changed outside `owns` since a snapshot (`verdict`, `changed`, `stray`; exit 0, 1 or 2); skill://parallel-fanout says when to run it. It cannot see gitignored files, name the slice that wrote a file, or notice a slice editing another checked slice's file.
