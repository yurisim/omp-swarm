---
name: parallel-fanout
description: "Main-session coordinator only; subagents never load this skill. Run large or explicitly parallel work as waves of parallel slices."
---

# parallel-fanout

For changes over about 300 lines, or any size when the user asks for parallel work; for about 101-300 lines use skill://parallel-fanout/small-run.md. "Parallel" means `task` subagents, not parallel tool calls.

`<preflight-dir>` and `<review-dir>` are the directories of skill://plan-preflight and skill://adversarial-review. `<checks>` is `local://<topic>-checks.md`.

## 0. Baseline

Before the first edit: `BASE=$(python "<review-dir>/gate.py" base)`. skill://adversarial-review Prepare step 1 covers special cases and pre-existing check failures.

## 1. Plan

Fan out when 2+ slices have disjoint writes, need no sibling output within a wave, and can fix interfaces and ownership up front. Try to replan work that looks serial. Sequence only true dependencies and merge waves where they allow.

The plan's `## Parallel waves` section holds:
- **Wave 0:** shared contracts and every spec test, verbatim; you write them before spawning. With 2+ disjoint spec test files you may list concise test specs instead and spawn one task-model agent per file in one batch.
- **Later waves:** one fenced `json` array each, one object per slice. Every `json` fence here is read as a wave; use another fence type for other JSON.
  `{"id": "IdleStopServer", "agent": "synth", "owns": ["path"], "reads": ["path"], "symbols": [{"path": "...", "name": "Class.method", "signature": "method(n: number): string", "contract": "one line"}], "invariants": ["..."], "tests": ["<test id in the project's format>"], "acceptance": "barrier label IdleStopServer green"}`
- **Last wave:** work that needs integrated output, such as docs citing final line numbers.

Slice fields:
- `id`: descriptive CamelCase, at most 32 characters.
- `agent`: `synth` for code, scripts, tests or build config; give it contracts, never implementation code. `sonic` for docs, instructions or content whose exact text the plan gives. `task` only for running commands the plan gives in full; you gate it on its returned commands, exit codes and outputs without rerunning them.
- `[NEW] ` prefix: on every path and symbol name the plan creates (`"[NEW] src/x.ts"`). Everything untagged must exist.
- `owns`: no overlap within a wave. List every file that references a changed signature in some slice's `owns` or `reads`.
- `tests`: ids of single tests from wave 0, in the project's format, never a bare file. Only you write tests: behavior, boundaries, invariants and errors, never wiring or mocks of internals. With nothing testable, or in a project without a barrier, use `[]` and give an exact acceptance command.

Slice size: at most 3 owned files, and `owns` + `reads` under about 200K tokens (bytes / 4). The slowest slice sets wall time, so split large ones. Keep files that cannot change apart (signature and callers, rename, generated set) together and add `"coupling": "<reason>"`. A step of 5 minutes or more (live run, recording, full e2e) gets its own slice owning only its outputs.

**Serial plans** (`Serial: <reason>`) still use slice JSON, wave-0 tests and the same gates, one slice after another.

**Inline plans** (about 100 lines or fewer, or exempt work, and no request for parallel work) hold only `Serial: <reason>` and `Acceptance: <exact command>`, each on its own line outside any fence. Write any spec tests first and see them fail, then edit inline without subagents and check:
- **Same command:** without a barrier, when the acceptance text is exactly the integration command and neither the plan nor AGENTS.md asks for another shell, working directory (the gate uses the Git root), stdin (the gate closes it), environment, baseline or inputs, run only `<full-gate> integrate`. Record its command, result and JSON path in `<checks>` as both acceptance and integration, and review that gate's patch.
- **Anything else, or in doubt:** run the acceptance command, then `<full-gate> integrate`. A command that only contains the other, or a barrier whose contents you cannot see, is not the same command.
- **Failed gate:** keep its files, fix, and rerun once as `integrate-retry`. List both runs in `<checks>` and review the passing one's patch. After a second failure, stop and report. An edit made after a green run makes that result stale.
- **Docs-only:** skip the gate only when every file changed since `$BASE` (`git diff --name-only $BASE` plus `git ls-files --others --exclude-standard`) is documentation no code, test or build reads; record `docs-only; no integration gate` and the file list in `<checks>`.

Run skill://plan-preflight before proposing the plan and again before spawning wave 1; spawn only on `pass`. Use `--allow-root <dir>` only for a folder the user named, record `Allow-root: <dir>` in the plan, and list its files in the review SCOPE to be read whole, because no patch or ownership check covers them.

## 2. Fan out

`<barrier>` is the command in the project's AGENTS.md pipeline section:
- `<barrier> --label <label> [--expect red] [--base $BASE] (--full | -- <quoted test ids>)` exits 0 only on verdict `pass`. With ids it judges only those; `--full` runs the full build and every suite.
- It writes `.scratch/barrier/<label>.json` (`verdict`, `passed`, `passed_ids`, `failed`, `base`, `patch`, `untracked`, `trace`) and `<label>.txt`.
- `<full-gate> <label>` means `<barrier> --label <label> --base $BASE --full`. Without a barrier it means `python "<review-dir>/gate.py" check --label <label> --base $BASE -- '<integration command>'`, whose JSON has no test ids; slice gates are then the acceptance commands.

1. **Wave 0.** Write the contracts and spec tests.
   - With spec tests, run `<barrier> --label wave0-red --expect red -- <every planned test id>`, unless AGENTS.md says otherwise. If it fails only because planned tests already pass (`passed_ids`), record them in `planDeviations` and continue. Any other failure is a broken wave 0: fix it before spawning.
   - With `tests: []` everywhere, record `no spec tests; no wave0-red.json` in `<checks>`.
   - Together with the pre-spawn preflight, take one ownership snapshot per run: `python "<preflight-dir>/ownership.py" snapshot --label <topic>`.
2. **Each later wave:** one `task` batch.
   - Item: `task` is the slice JSON verbatim, `name` its id, `agent` from the spec. Never use the generic `task` agent for implementation.
   - `context`: `# Goal` with one line of at most 48 characters, then plan and contract paths, `BASE`, and the barrier or acceptance rules. Cite, do not paste. With 2+ `synth` items add under `# Contract`: `- Peers: <slice id> (<its owns, comma-separated>); <slice id> (<its owns>)`, naming all of them.
   - If `wave0-red` ran, read skill://adversarial-review/wave0-review.md first and spawn that review in the same response as wave 1.
   - Early spawn: when a result arrives, spawn in one batch every next-wave slice whose `owns`, `reads` and `symbols[].path` lie outside all running slices' `owns` and whose dependencies passed their gates.

## 3. Collect and gate

While slices run, do only coordinator work already due, then end the turn; results wake you. Never poll with `wait`, `proc://` or `agent://`. Update `todo` in the same response as the next action. When a result arrives mid-wave, apply its `planDeviations` to dependent files, gate it if it is a `sonic` slice, and say in one line what is still running.

**Owner edits.** Track `OWNERS` (slice id → current agent id) until the final audit gate. Changes to a `synth`-owned file go to its owner, so the author stays known for review. You edit wave-0 files, your own docs and `sonic` text, except that fixes from an advisory, gate failure or review go to the `sonic` owner.
- Send one `write agent://<id>` per owner with all its fixes, all in one response, then end the turn. Include `No new tests; do not edit tests.` Never delete, skip or loosen spec tests. If an owner is gone, `ask`.
- Cite, never retype: name the source (gate JSON, `<checks>`, `agent://<reviewer id>`) and the items to fix (test ids, `ADV<n>`, `CRIT`/`WARN` `file:line` headers). Add only what the source does not say.
- `synth` reruns its own gate. You gate `sonic` with `<barrier> --label <id> -- <its tests>` or its acceptance command. Run the next integration gate only after every messaged owner returned and passed.

**Exceptions.** Read skill://parallel-fanout/exceptions.md first when: a `synth` returns `specConflict`; it returns no edits and no passing acceptance; an `<advisory ...>` arrives; the ownership check fails; or the user orders you to edit a slice-owned file. Never do or fix a slice inline unless the user orders it.

After a whole wave has returned:
1. **Slice gates:** each slice's last barrier verdict or acceptance command passed. Apply `planDeviations` to dependent files.
2. **Ownership check:** `python "<preflight-dir>/ownership.py" check --label <topic> --wave <highest wave whose slices have all spawned> [--also <path>]... - < local://<slug>-plan.md`. Pass `--also` for files you changed since the snapshot, `owns` of early-spawned later slices, and accepted strays. It must pass before the next wave (early spawns excepted) and before each integration gate; rerun it after owner fixes. Exit 2 is an invocation error.

After the last wave and the wave-0 review with its fixes:
1. **Integration gate:** `<full-gate> integrate`.
2. **Plan verification:** run each `## Verification` step no gate ran. Run command steps yourself with shell tools, as written: independent ones in one batch, one after another when they depend on each other or share a port, file or service. Never spawn an agent only to run commands, unless the user asked for it or the plan made the step a slice; then its returned commands, exit codes and outputs count once for the same inputs, without a rerun. Keep throwaway files in a `mktemp -d` directory. Record each step in `<checks>` with its command, exit code and relevant output (on failure all of it, or the path of its trace), or `not run - <reason>`, and repeat `not run` lines in the final report. Fix a failing step through Owner edits, then rerun the gate as `integrate-verify` and review that patch.
3. **Review:** skill://adversarial-review with skill://adversarial-review/pipeline-audit.md. Fixes go through Owner edits, then `<full-gate> integrate-audit`; if that fails, stop and `ask` with its output.

**Failed gate** (not for inline plans or `integrate-audit`): when a slice gate, `integrate` or `integrate-verify` fails, read skill://parallel-fanout/failed-gate.md before anything else, even a rerun. Never debug it inline or change the gate command.
