---
name: plan-preflight
description: Main-session coordinator only; subagents never load this skill. Zero-token deterministic gate for plan files - path/symbol existence and unlisted callers of changed signatures. Run before proposing any plan and before spawning wave 1.
---

# plan-preflight

Run from the repository root (stdlib Python 3.10+). `preflight.py` sits beside this file: `<skill-dir>` is the directory of the `[Skill file: ...]` path shown at the top of this skill.

    python "<skill-dir>/preflight.py" - < local://<slug>-plan.md

`-` reads the plan from stdin; a file path works too. `--root <dir>` overrides the repo root (default `git rev-parse --show-toplevel`, else cwd). `--allow-root <dir>` (repeatable) also permits writes under a folder the user named.

Use `<skill-dir>` even when a project file names another install path ending in `skills/plan-preflight/preflight.py`; keep that project's interpreter prefix, such as `uv run`.

## Checks

| Code | Fails when |
| --- | --- |
| `BAD_SPEC` | no `## Parallel waves` section, no slice arrays under it (unless the section has a `Serial:` line and an `Acceptance:` line, the JSON-free serial form), a JSON-free `Serial:` section with no `Acceptance:` line, invalid JSON in a wave block, a `json` block that is not a non-empty array of objects, a slice missing, mistyping, or leaving blank `id`/`agent`/`owns`/`reads`/`symbols`/`invariants`/`tests`/`acceptance`, an empty `owns` on any agent except `task`, a symbol without a non-empty `path`/`name`/`signature`/`contract`, an invariant that is not a non-empty string, a `coupling` value that is not a string, or a duplicate id |
| `PATH_MISSING` | an untagged `owns`/`reads`/`symbols[].path` entry does not exist (a `reads` entry that is an internal URL such as `local://` or `skill://` is skipped) |
| `OUTSIDE_ROOT` | an `owns` or `symbols[].path` entry resolves outside the repository root and every `--allow-root` folder (`reads` may be outside) |
| `NEW_READ_ORDER` | a slice reads a `[NEW]` path that a different slice in the same or a later wave block creates in its `owns` |
| `OWNS_OVERLAP` | two slices in the same wave block own entries that can match the same file, wildcards and folders included |
| `SYMBOL_MISSING` | a segment of an untagged symbol `name` (split on `.`, `#`, `:`) does not appear as a word in its file |
| `UNLISTED_CALLER` | a symbol's `signature` is not in its file verbatim (whitespace-normalized), so the plan changes it, and a file other than `.md`, `.txt` or `.rst` that references its last name segment (`git grep -w`) is in no slice's `owns`, `reads`, `symbols[].path`, or `tests` file (the path before `::`, or a dotted Python id such as `tests.test_x.Case.test_y` resolved from the root) |
| `WIDE_SLICE` | a slice's `owns` has 4 or more entries (files, directories, and `[NEW]` paths each count as one) and the slice has no non-blank `coupling` string |

Paths are compared after resolving `.`, `..`, separators and symlinks, so different spellings of one file count as the same file.

## Tagging

- Tag what the plan creates with `[NEW] ` as skill://parallel-fanout section 1 shows. A path tagged anywhere counts as new everywhere.

## Output and handling

JSON on stdout: `verdict`, `root`, `slices`, `diagnostics` (`code`, `slice`, `line`, `detail`).

- `pass`: proceed (propose, or spawn wave 1) with zero extra model turns. A pass with `slices: 0` is the JSON-free serial form: no path or symbol was checked.
- `fail`: fix exactly the reported diagnostics in the plan, never the code, and rerun. After 3 failing runs, `ask` the user with the remaining diagnostics.
- Exit 2 or output that is not JSON: fix the invocation. Never treat it as a pass.

## Ownership check

`ownership.py`, beside `preflight.py`, reports files changed outside `owns` since a snapshot; skill://parallel-fanout says when to run it. It prints JSON with `verdict`, `changed` and `stray`, and exits 0, 1 or 2 like `preflight.py`. It cannot see gitignored files, name the slice that wrote a file, or notice a slice editing a file another slice in the checked waves owns.
