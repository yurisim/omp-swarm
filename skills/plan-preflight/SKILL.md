---
name: plan-preflight
description: Main-session coordinator only; subagents never load this skill. Zero-token deterministic gate for plan files - path/symbol existence and unlisted callers of changed signatures. Run before proposing any plan and before spawning wave 1.
---

# plan-preflight

Run from the repository root (stdlib Python 3.10+). `preflight.py` sits beside this file: `<skill-dir>` is the directory of the `[Skill file: ...]` path shown at the top of this skill.

    python "<skill-dir>/preflight.py" - < local://<slug>-plan.md

`-` reads the plan from stdin; a file path works too. `--root <dir>` overrides the repo root (default `git rev-parse --show-toplevel`, else cwd).

Use `<skill-dir>` even when a project file names another install path ending in `skills/plan-preflight/preflight.py`; keep that project's interpreter prefix, such as `uv run`.

## Checks

| Code | Fails when |
| --- | --- |
| `BAD_SPEC` | no `## Parallel waves` section, no slice arrays under it (unless the section has a `Serial:` line and an `Acceptance:` line, the JSON-free serial form), a JSON-free `Serial:` section with no `Acceptance:` line, invalid JSON in a wave block, a `json` block that is not a non-empty array of objects, a slice missing or mistyping `id`/`agent`/`owns`/`reads`/`symbols`/`invariants`/`tests`/`acceptance`, a `coupling` value that is not a string, or a duplicate id |
| `PATH_MISSING` | an untagged `owns`/`reads`/`symbols[].path` entry does not exist (a `reads` entry that is an internal URL such as `local://` or `skill://` is skipped) |
| `NEW_READ_ORDER` | a slice reads a `[NEW]` path that a different slice in the same or a later wave block creates in its `owns` |
| `OWNS_OVERLAP` | two slices in the same wave block own the same path, or one owns a folder that contains the other's path |
| `SYMBOL_MISSING` | a segment of an untagged symbol `name` (split on `.`, `#`, `:`) does not appear as a word in its file |
| `UNLISTED_CALLER` | a symbol's `signature` is not in its file verbatim (whitespace-normalized), so the plan changes it, and a file other than `.md`, `.txt` or `.rst` that references its last name segment (`git grep -w`) is in no slice's `owns`, `reads`, `symbols[].path`, or `tests` file (the path before `::`, or a dotted Python id such as `tests.test_x.Case.test_y` resolved from the root) |
| `WIDE_SLICE` | a slice's `owns` has 4 or more entries (files, directories, and `[NEW]` paths each count as one) and the slice has no non-blank `coupling` string |

## Tagging

- Tag what the plan creates with `[NEW] ` as skill://parallel-fanout section 1 shows. A path tagged anywhere counts as new everywhere.

## Output and handling

JSON on stdout: `verdict`, `root`, `slices`, `diagnostics` (`code`, `slice`, `line`, `detail`).

- `pass`: proceed (propose, or spawn wave 1) with zero extra model turns. A pass with `slices: 0` is the JSON-free serial form: no path or symbol was checked.
- `fail`: fix exactly the reported diagnostics in the plan, never the code, and rerun. After 3 failing runs, `ask` the user with the remaining diagnostics.
- Exit 2 or output that is not JSON: fix the invocation. Never treat it as a pass.
