---
name: parallel-fanout
description: "Main-session coordinator only; subagents never load this skill. Auto-fan independent work into one parallel task batch without being asked."
---

# parallel-fanout - parallel execution skill

Replan apparently serial work before running it serially. Fan out when 2+ slices have disjoint writes, need no sibling output within a wave, and can agree up front on interfaces, schemas, ownership, and no-touch zones.

## 0. Baseline

Before the first edit, read skill://adversarial-review Prepare step 1 and record `BASE` as it says. Follow the same step before calling any check failure pre-existing.

## 1. Plan for maximum parallelism

Define shared contracts and each slice's inputs, outputs, and acceptance up front. Run contracts → one `tasks[]` batch per dependency-ready wave → integration; sequence only true dependencies.

Write the waves into the plan's `## Parallel waves` section:
- Wave 0: shared contracts plus every spec test, given verbatim in the plan; the coordinator writes them before spawning. Optional Wave-0 spec test fan-out: when a plan has 2+ disjoint wave-0 spec test files, the coordinator may instead list concise test specs in the plan and fan them out in one parallel batch (one task-model agent per test file).
- Each later wave: one fenced `json` array of slice specs, one object per slice:
  `{"id": "IdleStopServer", "agent": "synth", "owns": ["path"], "reads": ["path"], "symbols": [{"path": "...", "name": "Class.method", "signature": "method(n: number): string", "contract": "one line"}], "invariants": ["..."], "tests": ["<test id in the project's format>"], "acceptance": "barrier label IdleStopServer green"}`
- Use a succinct, descriptive CamelCase slice id (≤32 chars, e.g. IdleStopServer, CompactUi) instead of opaque S1/S2 placeholders; it becomes the task name shown in Swarm UI and transcripts.
- Tag every path in `owns`, `reads`, or `symbols[].path`, and every symbol `name`, that the plan creates with a leading `[NEW] ` (for example `"[NEW] src/app/x.ts"` or `"name": "[NEW] parseWave"`). Untagged paths and symbols must already exist. List every file that references a symbol whose `signature` the plan changes in some slice's `owns` or `reads`. skill://plan-preflight enforces both.
- `tests` lists barrier test ids, in the format the project's AGENTS.md pipeline section defines, that the architect wrote in wave 0. Each id names one concrete test (a parametrized or loop case by its generated title), never a bare file. Only the architect writes tests: behavior, boundaries, invariants, errors; never wiring or mocks of internals. A slice with nothing testable (docs, config, content), or any slice in a project without a barrier, lists `[]` and gives an exact acceptance command instead (AGENTS.md may name one per artifact type).
- `agent` is `synth` for every slice that edits code, scripts, tests, or build config: the plan gives it contracts (`symbols`, `invariants`, `tests`), never implementation code. Use `sonic` only for non-code edits (docs, instructions, content) whose exact text the plan gives. Use `task` for a slice that only runs commands the plan gives in full and collects their output (live run, capture, recording); it edits no code, and the coordinator gates it on its returned commands, exit codes, and owned outputs, never rerunning them.
- Size each slice so `owns` + `reads` stays under ~200K tokens (bytes / 4); split larger slices so the slice's context stays small.
- Last wave: work that needs integrated output, such as docs citing final line numbers.
- Serial plans ("Serial: <reason>") still give the slice JSON and wave-0 tests and run in order through the same barrier gates. Exception: a serial plan that is one slice with no spec tests and either no code, script, test, or build-config edits, or such edits totalling about 30 changed lines or fewer, writes only `Serial: <reason>` and `Acceptance: <exact command>`, each on its own line outside any fence, and no JSON. The coordinator executes it inline (no `task` batch, no `synth`/`sonic`), runs that acceptance command, then the integration gate (`<full-gate> integrate`). When every file changed since `$BASE` (`git diff --name-only $BASE` plus `git ls-files --others --exclude-standard`) is documentation that no code, test or build reads, the coordinator skips the integration gate and records `docs-only; no integration gate` with that file list in CHECKS; the plan's own docs-only claim is not enough. On a failed gate the coordinator fixes it and reruns that gate once; a second failure stops the pipeline and is reported.
- Before proposing the plan, and again before spawning wave 1, run skill://plan-preflight on the plan file; spawn only on `pass`. Pass `--allow-root <dir>` only for a folder the user named, and record it in the plan as `Allow-root: <dir>`; list its files in the review SCOPE to be read whole, because no patch or ownership check covers them. Preflight rejects overlapping `owns` within a wave: give each shared file one owner or a later wave. It reads every `json` fence in this section as a wave, so use another fence type for other JSON.

Balance waves by splitting oversized slices once their contracts are fixed: the slowest slice sets wall time. Split any slice owning 4+ files into slices of 3 or fewer, even in a single-slice plan. If its files cannot change apart (signature and callers, rename, generated set), keep it whole and add `"coupling": "<one-line reason>"` to its JSON. Give a step expected to run 5 minutes or longer (live run, capture, recording, baseline update, full e2e) its own slice that owns only that step's outputs; keep edits that do not read those outputs in sibling slices.

Merge waves whenever dependencies allow: avoid 1-slice waves unless strictly serialized by a hard data or type dependency.

## 2. Fan out

Barrier: the project's AGENTS.md pipeline section names the command (`<barrier>` below) and any project rules for ports, environment, and wave-0 selection. Every barrier honors this contract:
- `<barrier> --label <label> [--expect red] [--base $BASE] (--full | -- <quoted test ids>)`; exit 0 exactly when the verdict is `pass`.
- It writes `.scratch/barrier/<label>.json` (at least `verdict`, `passed`, `passed_ids`, `failed`, `base`, `patch`, `untracked`, `trace`) and the `<label>.txt` trace. `--base` adds the `git diff $BASE` patch and the untracked list.
- With test ids it judges only the listed ids; `--full` runs the project's full build and every test suite.
- `<full-gate> <label>` below means `<barrier> --label <label> --base $BASE --full`. In a project whose AGENTS.md names no barrier command it means `python "<review-dir>/gate.py" check --label <label> --base $BASE -- '<the project's integration command>'`, where `<review-dir>` is the directory of skill://adversarial-review. That prints the same `verdict`, `base`, `patch`, `untracked` and `trace` fields but no per-test ids; slice gates there are the slices' acceptance commands.

1. Wave 0: write contracts and spec tests verbatim, or fan out the spec test files as section 1 allows.
   - If any slice has spec tests, run `<barrier> --label wave0-red --expect red -- <every planned test id>`, unless the project's AGENTS.md prescribes a different wave-0 selection.
   - `wave0-red` must return `pass`. A `fail` caused only by planned spec tests that already pass (`passed_ids`) follows the already-green policy: record those planned spec tests in `planDeviations` (the audit judges them), then continue. Any other `fail` (per the project's AGENTS.md: ids matching no test, a runner without a report, a collection error) is a broken wave 0: fix it before spawning.
   - If every slice has `tests: []`, skip `wave0-red` entirely, record `no spec tests; no wave0-red.json` in CHECKS, and proceed with the slices' exact acceptance commands.
   - When the plan has slice JSON, take the ownership snapshot after wave 0 is written and in the same command as the pre-spawn preflight: `python "<preflight-dir>/ownership.py" snapshot --label <topic>`, where `<preflight-dir>` is the directory of skill://plan-preflight. Take it once per run.
2. Each later wave: one `tasks[]` batch, one item per slice.
   - Keep batch `context` slim: cite the `local://` plan and contract paths (plus `BASE` sha and the project's barrier command or no-barrier acceptance rules) instead of pasting full shared contracts into every wave's batch context. Keep # Goal to one short, wave-specific line (≤48 chars) rather than repeating a long paragraph across waves.
   - Each item's `task` is the slice JSON verbatim, `agent` comes from the spec, and `name` is the slice id.
   - When the batch has 2+ `synth` items, add one line to `context` under `# Contract`: `- Peers: <slice id> (<its owns, comma-separated>); <slice id> (<its owns>)`, naming every `synth` item of the batch.
   - Never use the generic `task` agent for an implementation slice: it lacks `synth`'s output schema and Turn 1 gate. When the user orders a coordinator edit in a slice-owned file, follow section 3 "User-ordered edits".
   - When `wave0-red` ran, spawn the wave-0 review (skill://adversarial-review, "Wave-0 review") in the same response as the wave 1 batch.
   - Early spawn: when a slice result arrives while siblings are still running, spawn in one batch every next-wave slice whose `owns`, `reads`, and `symbols[].path` lie outside every still-running slice's `owns` and whose other dependencies have passed their gates; spawn the rest when the wave returns.
3. `synth` runs its Turn 1 Protocol (feasibility gate) and its own slice barrier or acceptance command.
   - The coordinator gates `sonic` slices (§3).
   - Never pad batches.

## 3. Collect and gate

While slices run, do only coordinator-owned work already due. When none is left, end the turn; slice results and messages wake it. Never call `wait` or read `proc://` or `agent://` to poll. Update `todo` in the same response as the next action, never in a response of its own. Apply every `planDeviations` entry to dependent artifacts before gating. For a result arriving before the wave finishes, run its `sonic` gate if applicable, then end with one line naming what is still running, not a result summary.

**Owner edits:** Keep `OWNERS` (slice id → current implementation agent id) from wave 1 spawn through the final audit gate. Route all changes within `synth` ownership to that owner, never inline unless the user orders it, to preserve review routing by author family. The coordinator edits wave-0 artifacts, its own docs, and `sonic` text except when routing an advisory, gate failure, or audit finding to the `sonic` owner.

- Send one `write agent://<id>` per owner with all their fixes, in the same response, then end the turn; the replies wake it. Run the next integration gate only after every messaged owner has returned and its slice re-gate has passed. Specify only work within `owns`, quote user requests or cite evidence, and include `No new tests; do not edit tests.` Never delete, skip, or loosen spec tests. If an owner is gone, `ask` the user.
- **Cite, never retype:** Give the source path or id (the gate's JSON and trace, `local://<topic>-checks.md`, `agent://<reviewer id>`) and the exact items to act on (test ids, `ADV<n>` ids, or `CRIT`/`WARN` `file:line` headers). Add only instructions not already in the source's `fix:`. Never paste or paraphrase reports, traces, or findings. Agents can read `local://` files and `agent://<id>` reports.
- **Slice re-gates:** `synth` reruns its gate (synth rule 7). On initial return or after an owner fix, the coordinator gates `sonic` with `<barrier> --label <id> -- <its tests>` or its acceptance command. If retrying that slice's own gate, count the retry as its re-gate.

**User-ordered edits:** when the user explicitly tells the coordinator to change a slice-owned file itself, do it. Wait until the owning agent has returned, make the edit, rerun that slice's gate, and add `user-ordered edit: <file>:<lines>` to `planDeviations`. The file now has two author groups, so it goes to both reviewers (skill://adversarial-review). The slice's agent still owns it: start your next message to that agent with `Reread <file>: the coordinator edited it.` The extension blocks `edit` and `write` on a file whose owner is still running; if that owner hangs, stop it first.

Advisories (`<advisory ...>`), from wave 1 spawn to the integration gate: log valid items in `local://<topic>-checks.md` as `ADV<n>: <owner slice id> - <what to change>`. After the whole wave returns and before integration, route them under Owner edits (e.g. `Apply ADV2 and ADV5 from local://<topic>-checks.md`). If an advisory shows a running slice's spec would fail its gate or require edits outside `owns`, handle it immediately as a spec conflict.

Spec conflicts: a `synth` that returns a non-empty `specConflict` made no edits. Read each cited `file:line`. When every cited line is in a wave-0 artifact the coordinator wrote (contract, spec test, helper script) and the plan's intent is unambiguous, fix that artifact, rerun the check that covers it (`wave0-red` for a spec test), record the change in `planDeviations`, and send `Wave-0 fix: <what changed>. Rerun Turn 1.` to the synth with `write agent://<id>`. Otherwise `ask` the user with the `SPEC_CONFLICT` lines and what you found; after the user decides, patch the plan, rerun skill://plan-preflight, and send the corrected slice JSON to the same synth with `write agent://<id>`.

No-op returns: a `synth` that returns `edits: []`, an empty `specConflict`, and no passing acceptance in `checks` (a refusal, or work it declined) did not do its slice. Never do the slice inline and never edit a file in its `owns`, even when you already hold the inputs, unless the user orders that edit ("User-ordered edits"). Your next action is the respawn: once via `task` as a fresh `synth` with the verbatim slice JSON followed by `RETRY: <the returned reason and the plan step that answers it>`, update `OWNERS`, and record it in `planDeviations`. On a second no-op, `ask` the user with both returned reasons.

Slice gate, after the whole wave has returned: a slice is accepted when its last barrier verdict (or acceptance command) passed.

Ownership check, after each wave's slice gates and before the next wave or the integration gate: `python "<preflight-dir>/ownership.py" check --label <topic> --wave <highest wave whose slices have all spawned> [--also <path>]... - < local://<slug>-plan.md`. Pass `--also` for each file the coordinator changed itself since the snapshot, each `owns` path of a slice spawned early from a later wave, and each stray already accepted. On `fail`, never revert a file yourself: it may be the user's edit. Ask the wave's slices which one wrote each `stray` file. That slice undoes only its own edit (if it cannot separate that from other changes, `ask` the user), or, when the work needs the file, you accept it, record `stray: <file> - <slice id> - <reason>` in `planDeviations`, and pass it as `--also`. If no slice claims it, `ask` the user. Rerun the check until it passes; an early-spawned wave does not wait for it. Rerun it also after any owner fixes and before the next integration gate, including `integrate-audit`. Exit 2 is an invocation error, never a pass.

Integration gate, after the last wave and after any wave-0 review still running has returned and its fixes are applied: `<full-gate> integrate`. `pass` goes to the audit (skill://adversarial-review, section "Barrier-gated changes").

Plan verification, after a green integration gate and before the review: run every step of the plan's `## Verification` section that no gate already ran (live runs, browser or UI checks, rendered output). A step whose commands the plan gives in full, needing no login or already-running process that only the coordinator session holds and writing nothing in the repository as written, goes to a generic `task` agent, including a step that starts and stops its own server or captures a browser page or screenshot of repository fixtures: spawn all such steps in one `task` batch, one agent per step (steps that start a server share one agent, in plan order, unless the plan gives each a distinct port), each told to run the commands as written, write nothing in the repository (throwaway scripts go in a `mktemp -d` directory), and return the exact commands, each exit code, and the part of the output that shows the result (the full output on a non-zero exit). The coordinator runs the remaining steps itself. Record each step in `local://<topic>-checks.md` with its command or action and the observed result, or as `not run - <reason>`, and repeat every `not run` line in the final report. A failing step is fixed through Owner edits, then the integration gate reruns as `integrate-verify` and the review uses that gate's patch.

Failed gate (one retry per pipeline run):
1. Triage from the gate's saved JSON and output only (for a slice acceptance command, the slice's returned result). Run no builds, bisects, or analysis scripts, and never change the gate command (workers, serial mode, retries, test selection).
2. Flake check: when the failing tests' files are unchanged since `$BASE`, rerun only those tests once by id (barrier: `--label flake-check -- <ids>`; no-barrier: the project's single-test command). If they pass, log `flake: <test ids>` in `local://<topic>-checks.md`; that rerun is the one retry and the gate counts as passed. For an integration flake, the audit uses the original integration run's patch and untracked list alongside the passing flake-check result. Never debug a flake inline.
3. Otherwise route fixes under Owner edits. For a slice acceptance command, cite the slice result's `agent://<id>`. The coordinator fixes only wave-0 contract or spec-test failures in files it wrote, never a slice-owned file.
4. After owner fixes and required slice re-gates, retry the failed gate once with a `-retry` label suffix. A slice acceptance command has no label: rerun it unchanged.
5. A second failure, a failed flake rerun, a failure in a file no slice owns (other than a wave-0 file step 3 authorizes), or a failure no single owner can fix stops the pipeline: `ask` the user with the gate output. No audit.

Audit fixes follow Owner edits, then run `<full-gate> integrate-audit`. On `fail`, stop and `ask` the user with its output.

When the user says `parallel`/`parallelize`, MUST use `task` subagents - parallel tool calls alone are insufficient.
