# omp-swarm

omp plugin package: plan → deterministic preflight (0 model tokens) → task-model slices with a Turn 1 feasibility gate → barrier → one adversarial diff audit.

- `rules/omp-swarm.md`: always-apply main-session rule: when to plan, fan out, and review.
- `skills/plan-preflight/`: `preflight.py` checks plan paths/symbols (`[NEW]` exempt) and unlisted callers of changed signatures, malformed waves, and overlapping ownership within a wave.
- `skills/parallel-fanout/`, `skills/adversarial-review/`: pipeline procedure. The coordinator makes changes of about 100 lines or fewer inline; changes of about 101-300 lines follow the shorter `skills/parallel-fanout/small-run.md`.
- `agents/synth.md` (task model; `SPEC_CONFLICT` gate), `agents/adversarial-reviewer.md` and `agents/adversarial-reviewer-alt.md`, both loading `skills/adversarial-review/reviewer.md`.

**Known limit:** the coordinator guesses a change's size before it starts. If the guess is too low, a "small" change can grow big and still finish with the small-change steps. This is accepted on purpose: switching steps halfway through is messier than finishing. The tests and the review still run.

## Goals

- **Secure:** code, script, test and build-config changes are reviewed by a model from a different family than the one that wrote them, as long as one is available (docs-only and typo edits skip review). Each file has one author per run unless you order the coordinator to edit it; that file then has two authors. One reviewer from a family that wrote none of the files covers them all. When no such family has quota left, the review may be split in two, so that each part can still be checked by a family that did not write it. If no other family can review some work, a model from the author's family may do it, and the final report says so. Fixes for critical findings get one re-check by the reviewer that found them.
- **Fast:** checks that need no model run as scripts (plan preflight, barrier). The expensive coordinator model plans, gates and reviews; the task model, or the slow model when it has more quota left, writes most of the code.
- **Parallel:** plans are split into slices with disjoint files and fixed contracts, and each wave of slices runs at once.
- **Measured:** `tools/session_metrics.py` reads omp session transcripts and reports, for each run that spawns `synth`, cost per role, coordinator turns per slice, lines written by role, empty waits and review findings, so each change to the procedure can be compared with earlier runs. JSON-free serial runs spawn no `synth` and are not counted.

## Install

Requires omp, git and Python 3.10+ on `PATH` (the scripts use only the standard library).

1. Clone and link the package:

       git clone https://github.com/yurisim/omp-swarm.git
       omp plugin link /path/to/omp-swarm

2. Check that it loaded:

       omp plugin list      # shows omp-swarm@<version>
       omp plugin doctor    # 0 warnings, 0 errors

3. Apply the omp settings in [Required omp settings](#required-omp-settings) and [Model roles](#model-roles).
4. In each project that uses the pipeline, add the `AGENTS.md` section described in [Project contract](#project-contract).

Project `.omp/agents`, `.omp/skills`, and user `~/.omp/agent/agents` files with the same names shadow this package; delete them.

To work on the package itself, enable the version-bump hook: `git config core.hooksPath .githooks`. It bumps the patch version in `package.json` on every commit that touches `skills/`, `agents/`, `rules/` or `extensions/`.

Measure pipeline runs:

    python tools/session_metrics.py --since 2026-11-21 [--project <text>] [--json]

## Measured results

From the author's own sessions, 2026-11-21 to 2026-12-27, before the gate script and the critical re-check existed:

| Measure | Value |
|---|---|
| Runs that spawned `synth` | 133 |
| Slices | 555 |
| Parallelism (slice time / wall time) | 2.59 |
| Coordinator share of cost | 27.1% |
| Slices that reported a spec conflict | 36 |
| Slices that deviated from their spec | 219 |
| Critical and warning findings reported in review | 388 |

These numbers describe the pipeline; they do not prove that it saves time or money. No comparable runs without it were measured.

## Required omp settings

The reviewer agents' advisor must finish its review before the reviewer returns. Set in `~/.omp/agent/config.yml`:

    advisor:
      enabled: true
      reviewMode: agent-end
      syncBacklog: strict

These also apply to the main session's advisor. Do not add a `WATCHDOG.yml` advisor roster; any entry replaces the default advisor these settings configure.

Reviewers are spawned with an exact model, which omp allows only when per-call models are on:

    omp config set task.perCallModel on

Such a run never uses `retry.fallbackChains`: when its model is out of quota it fails, and the coordinator respawns it on the next candidate. With the setting off, reviews still run on the agents' configured models but can fall back to the author's family; the report then says so.

## Model roles

The package names no model, only omp model roles (`modelRoles` in `~/.omp/agent/config.yml`). It needs models from at least two families; three or more keep reviews cross-family when one runs out of quota:

| Role | Where it appears | Expected model |
|---|---|---|
| `modelRoles.default` | main session: coordinates, writes wave-0 spec tests and inline edits | coordinator model |
| `modelRoles.plan` | plan-mode session that writes the plan | coordinator model |
| `modelRoles.slow` | `adversarial-reviewer` (`model: "@slow"`); advisor of `adversarial-reviewer-alt` (`advisor: "@slow"`); also `synth` and generic `task` agents when this role has more quota left than `task` | strong model from another family than default |
| `modelRoles.task` | `synth` and `adversarial-reviewer-alt` (`model: "@task"`); generic `task` agents; advisor of `adversarial-reviewer` (`advisor: "@task"`) | task model |
| `modelRoles.advisor` | main-session advisor | any family other than default |

`skills/adversarial-review/pick_reviewer.py` takes the models in these roles, drops the families that wrote the files, and ranks the rest by the quota left in their tightest window (`omp usage`). When a family is assigned from several providers, it uses one of them. Providers and families are both compared in this order: quota not used up, then a role other than `commit`, `memory` or `tiny`, then the most quota left.

The extension uses the same quota data to start `synth` and generic `task` agents. It picks the `slow` role when its tightest window has more quota left than the `task` role's, and the `task` role on a tie or when either number is missing. One choice holds until the main session stops. Spawns with an explicit model, reviewers, `sonic` and `scout` are not changed. To turn this off, give both roles the same model.

The script knows the common makers (Claude, GPT and OpenAI's o-series, Gemini and Gemma, Muse, Grok, DeepSeek, Qwen, Mistral, Llama, Kimi, GLM, MiniMax). Any other name, such as one from a local or air-gapped server, counts as its own family, so assigning different models to `default`, `task`, `smol` and `slow` is enough. It cannot tell that two such names come from the same maker; assign models that differ.

No particular vendor is required. Claude, OpenAI or Gemini models may all be missing from your setup: the pipeline uses whatever models you put in the roles (`@slow`, `@task`, `default` and the others). If every role uses one family, reviews still run on the reviewer agent's own role, and the final report marks them as same-family. The vendor and model names in `tests/` (for example `tests/test_pick_reviewer.py`) are sample data. Those tests replace `omp` with a stub that supplies the roles and quota, so they pass without an account at any of these vendors. When you add instructions, scripts or live checks, name a role, never a model.

## Project contract

Each project's `AGENTS.md` carries a `Pipeline - <project> specifics` section: a barrier command (`--label`, `--expect red`, `--base`, `--full`, `-- <ids>`; writes `.scratch/barrier/<label>.json`) or an integration command, which `skills/adversarial-review/gate.py` runs (its report has the same verdict, patch and untracked fields but no test ids, and is saved in the repository's git directory), test-id format, skip markers, wave-0 red rules, slice-forbidden commands, baseline-worktree setup, KNOWN sources, and review conventions.

## Test

    bun test tests/                        # extension unit tests (Bun's Jest-compatible runner)
    python -m unittest discover -s tests   # manifests, skills, preflight, tools
    bun install && bunx playwright install chromium firefox   # one-time e2e setup
    bunx playwright test                   # browser tests in e2e/*.e2e.ts against a seeded Swarm server

`@playwright/test` is a dev-only dependency. The extension never imports from `node_modules`, so it adds nothing at runtime.

## License

MIT. See [LICENSE](LICENSE).
