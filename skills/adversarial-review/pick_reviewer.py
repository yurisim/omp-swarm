"""Pick a reviewer model or the task agents' role, ranked by remaining provider quota."""

import argparse
import json
import re
import shutil
import subprocess
import sys
from typing import Any

ROLE_ORDER = (
    "slow",
    "task",
    "default",
    "plan",
    "advisor",
    "smol",
    "widget",
    "commit",
    "memory",
    "tiny",
)
RESERVE_ROLES = frozenset({"commit", "memory", "tiny"})
SELECTOR_SUFFIX = re.compile(r"(@[^:]*)?(:(inherit|off|minimal|low|medium|high|xhigh|max|persistent|auto))?$")
CMD_TIMEOUT = 60
O_SERIES = re.compile(r"o[0-9]+(?:-|$)")
FAMILY_MARKERS = (
    ("gemini", re.compile("gemma")),
    ("deepseek", re.compile("deepseek")),
    ("grok", re.compile("grok")),
    ("kimi", re.compile("kimi")),
    ("glm", re.compile("glm")),
    ("minimax", re.compile("minimax")),
    ("qwen", re.compile("qwen|qwq")),
    ("mistral", re.compile("mistral|mixtral|ministral|magistral|codestral|devstral|pixtral")),
    ("llama", re.compile("llama|codellama")),
)


def family(selector: str) -> str:
    """Maker line of a model, ignoring the provider; the model id itself when the name shows no known maker."""
    model_id = SELECTOR_SUFFIX.sub("", selector.strip().lower()).split("/", 1)[-1]
    model = model_id.rsplit("/", 1)[-1]
    for name in ("claude", "gemini", "muse"):
        if name in model:
            return name
    if model.startswith("gpt"):
        return "gpt"
    if model.startswith(("chatgpt", "codex")) or O_SERIES.match(model):
        return "gpt"
    for name, markers in FAMILY_MARKERS:
        if any(match.start() == 0 or not model[match.start() - 1].isalpha() for match in markers.finditer(model)):
            return name
    return model_id


def _limit_applies(limit: dict[str, Any], fam: str, model_id: str) -> bool:
    scope = limit.get("scope")
    if isinstance(scope, dict) and scope.get("windowId") == "extra":
        # Paid extra-usage dollar cap, not a quota window.
        return False
    tier = scope.get("tier") if isinstance(scope, dict) else None
    if not tier or not isinstance(tier, str):
        return True
    tier_lower = tier.lower()
    if fam in tier_lower:
        return True
    return any(word in model_id for word in tier_lower.split())


def _remaining_fraction(limit: dict[str, Any]) -> float | None:
    amount = limit.get("amount")
    if not isinstance(amount, dict):
        return None
    rem = amount.get("remainingFraction")
    if isinstance(rem, (int, float)) and not isinstance(rem, bool):
        return float(rem)
    used = amount.get("usedFraction")
    if isinstance(used, (int, float)) and not isinstance(used, bool):
        return float(1.0 - used)
    return None


def _provider_remaining(reports: list[dict[str, Any]], provider: str, fam: str, model: str) -> float | None:
    model_id = model.split("/", 1)[1].split(":", 1)[0].lower()
    account_scores: list[float] = []
    for report in reports:
        if not isinstance(report, dict) or report.get("provider") != provider:
            continue
        limits = report.get("limits")
        if not isinstance(limits, list):
            continue
        applicable: list[float] = []
        for limit in limits:
            if not isinstance(limit, dict):
                continue
            if not _limit_applies(limit, fam, model_id):
                continue
            frac = _remaining_fraction(limit)
            if frac is not None:
                applicable.append(frac)
        if applicable:
            account_scores.append(min(applicable))
    return max(account_scores) if account_scores else None


def _role_models(raw: Any) -> list[str]:
    """Model selectors assigned to a role; aliases and entries without a provider are skipped."""
    entries = [entry.strip() for entry in raw.split(",")] if isinstance(raw, str) else []
    return [entry for entry in entries if "/" in entry and not entry.startswith("@")]


def _author_models(roles: dict[str, str], authors: list[str]) -> list[str]:
    """Replace each @role author with the models assigned to that role."""
    models: list[str] = []
    for author in authors:
        if not author.startswith("@"):
            models.append(author)
            continue
        assigned = _role_models(roles.get(author[1:].split(":", 1)[0]))
        if not assigned:
            raise ValueError(f"no model assigned to author role {author}")
        models.extend(assigned)
    return models


def _candidate_order(remaining: float | None, reserve: bool, avoided: bool = False) -> tuple[bool, bool, bool, bool, float]:
    return (
        remaining is not None and remaining <= 0,
        reserve,
        avoided,
        remaining is None,
        0.0 if remaining is None else -remaining,
    )


def rank(
    roles: dict[str, str],
    reports: list[dict[str, Any]],
    authors: list[str],
    exclude: list[str],
    avoid: list[str],
) -> list[dict[str, Any]]:
    """Cross-family candidates, best first."""
    dropped = {family(author) for author in authors}
    avoided = {item.strip().lower() for item in avoid}
    seen = {(family(model), model.strip().split("/", 1)[0]) for model in exclude}
    candidates: dict[str, tuple[dict[str, Any], bool]] = {}

    for role in ROLE_ORDER:
        is_reserve = role in RESERVE_ROLES
        for model in _role_models(roles.get(role)):
            fam = family(model)
            provider = model.split("/", 1)[0]
            entry = (fam, provider)
            if fam in dropped or entry in seen:
                continue
            seen.add(entry)
            remaining = _provider_remaining(reports, provider, fam, model)
            current = candidates.get(fam)
            if current is None or _candidate_order(remaining, is_reserve) < _candidate_order(current[0]["remaining"], current[1]):
                candidates[fam] = ({"family": fam, "model": model, "remaining": remaining}, is_reserve)

    ranked = sorted(
        candidates.values(),
        key=lambda pair: _candidate_order(pair[0]["remaining"], pair[1], pair[0]["family"] in avoided),
    )
    return [item for item, _ in ranked]


def _usable(candidates: list[dict[str, Any]]) -> bool:
    """Whether the best candidate may still have quota; unknown quota counts as available."""
    return bool(candidates) and (candidates[0]["remaining"] is None or candidates[0]["remaining"] > 0)


def reviewers(roles: dict[str, str], reports: list[dict[str, Any]], coordinator: list[str], subagent: list[str], exclude: list[str]) -> list[dict[str, Any]]:
    """One reviewer for all authors when an uninvolved family has quota or splitting would not help, else one per author group."""
    both = bool(coordinator and subagent)
    combined = rank(roles, reports, coordinator + subagent, exclude, []) if both else []
    single = [{"group": "all", "agent": "adversarial-reviewer", "candidates": combined}]
    if _usable(combined):
        return single
    groups: list[dict[str, Any]] = []
    avoid: list[str] = []
    if coordinator:
        candidates = rank(roles, reports, coordinator, exclude, [])
        groups.append({"group": "coordinator", "agent": "adversarial-reviewer-alt", "candidates": candidates})
        if candidates:
            avoid.append(candidates[0]["family"])
    if subagent:
        candidates = rank(roles, reports, subagent, exclude, avoid)
        groups.append({"group": "subagent", "agent": "adversarial-reviewer", "candidates": candidates})
    if both:
        split_works = all(_usable(group["candidates"]) for group in groups)
        nobody_left = not any(group["candidates"] for group in groups)
        if nobody_left or (combined and not split_works):
            return single
    return groups


def pick_worker(roles: dict[str, str], reports: list[dict[str, Any]]) -> dict[str, str]:
    """The slow role when it has more quota left than the task role, else the task role."""
    scores: list[tuple[str, float]] = []
    for role in ("slow", "task"):
        model = next(iter(_role_models(roles.get(role))), None)
        score = None if model is None else _provider_remaining(reports, model.split("/", 1)[0], family(model), model)
        if model is None or score is None:
            return {"role": "task"}
        scores.append((model, score))
    (slow_model, slow), (_, task) = scores
    if slow <= task:
        return {"role": "task"}
    return {
        "role": "slow",
        "model": slow_model,
        "note": f"slow role: {round(slow * 100)}% quota left, task role: {round(task * 100)}%",
    }


def _run_json(cmd: list[str]) -> tuple[Any, str | None]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=CMD_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)
    if proc.returncode != 0:
        output = (proc.stderr or proc.stdout).decode("utf-8", errors="replace").strip()
        detail = output.splitlines()[0] if output else f"exit {proc.returncode}"
        return None, detail
    try:
        return json.loads(proc.stdout.decode("utf-8")), None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"invalid JSON: {exc}"


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint: print ranked reviewer candidates, or with --worker the task agents' role, as JSON."""
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Pick a cross-family reviewer model or the task agents' role by remaining quota.")
    parser.add_argument("--coordinator", action="append", default=[], help="Coordinator author model selector or @role.")
    parser.add_argument("--subagent", action="append", default=[], help="Subagent author model selector or @role.")
    parser.add_argument("--exclude", action="append", default=[], help="Provider/model selector to exclude.")
    parser.add_argument("--worker", action="store_true", help="Print the role (slow or task) that task agents should start on.")
    args = parser.parse_args(argv)
    if args.worker:
        if args.coordinator or args.subagent or args.exclude:
            parser.error("--worker takes no other options")
    elif not (args.coordinator or args.subagent):
        parser.error("at least one --coordinator or --subagent is required")
    if any("/" not in model for model in args.exclude):
        parser.error("--exclude requires a provider/model selector")

    omp = shutil.which("omp")
    if omp is None:
        print("pick_reviewer: omp executable not found on PATH", file=sys.stderr)
        return 2

    roles_data, roles_err = _run_json([omp, "config", "get", "modelRoles", "--json"])
    if roles_err is not None or not isinstance(roles_data, dict) or not isinstance(roles_data.get("value"), dict):
        reason = roles_err or "unexpected modelRoles JSON payload"
        print(f"pick_reviewer: failed to read modelRoles: {reason}", file=sys.stderr)
        return 2
    roles: dict[str, str] = roles_data["value"]
    try:
        coordinator = _author_models(roles, args.coordinator)
        subagent = _author_models(roles, args.subagent)
    except ValueError as exc:
        print(f"pick_reviewer: {exc}", file=sys.stderr)
        return 2

    usage_data, usage_err = _run_json([omp, "usage", "--json"])
    if usage_err is not None or not isinstance(usage_data, dict) or not isinstance(usage_data.get("reports"), list):
        reason = usage_err or "unexpected usage JSON payload"
        print(f"pick_reviewer: warning: failed to read usage ({reason}); falling back to role order", file=sys.stderr)
        reports: list[dict[str, Any]] = []
    else:
        reports = usage_data["reports"]

    if args.worker:
        print(json.dumps(pick_worker(roles, reports)))
        return 0

    groups = reviewers(roles, reports, coordinator, subagent, args.exclude)
    print(json.dumps({"reviewers": groups}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
