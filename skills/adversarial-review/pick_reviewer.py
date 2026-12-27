"""Pick a cross-family reviewer model ranked by remaining provider quota."""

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


def family(selector: str) -> str:
    """Maker line of a model, ignoring the provider; the model id itself when the name shows no known maker."""
    model_id = SELECTOR_SUFFIX.sub("", selector.strip().lower()).split("/", 1)[-1]
    model = model_id.rsplit("/", 1)[-1]
    for name in ("claude", "gemini", "muse"):
        if name in model:
            return name
    if model.startswith("gpt"):
        return "gpt"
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


def rank(
    roles: dict[str, str],
    reports: list[dict[str, Any]],
    authors: list[str],
    exclude: list[str],
    avoid: list[str],
) -> list[dict[str, Any]]:
    """Cross-family candidates, best first."""
    candidates: list[tuple[dict[str, Any], bool]] = []
    seen_families: set[str] = set()

    for role in ROLE_ORDER:
        is_reserve = role in RESERVE_ROLES
        for model in _role_models(roles.get(role)):
            fam = family(model)
            if fam in seen_families:
                continue
            seen_families.add(fam)
            candidates.append(({"family": fam, "model": model, "remaining": None}, is_reserve))

    dropped = {family(author) for author in authors} | {item.strip().lower() for item in exclude}
    avoided = {item.strip().lower() for item in avoid}

    filtered: list[tuple[dict[str, Any], bool]] = []
    for item, is_reserve in candidates:
        if item["family"] in dropped:
            continue
        provider = item["model"].split("/", 1)[0]
        item["remaining"] = _provider_remaining(reports, provider, item["family"], item["model"])
        filtered.append((item, is_reserve))

    filtered.sort(
        key=lambda pair: (
            pair[0]["remaining"] is not None and pair[0]["remaining"] <= 0,
            pair[1],
            pair[0]["family"] in avoided,
            pair[0]["remaining"] is None,
            0.0 if pair[0]["remaining"] is None else -pair[0]["remaining"],
        )
    )
    return [item for item, _ in filtered]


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
    """CLI entrypoint: print ranked cross-family reviewer candidates as JSON."""
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Pick a cross-family reviewer model by remaining quota.")
    parser.add_argument("--author", action="append", required=True, help="Author model selector or @role to exclude by family.")
    parser.add_argument("--exclude", action="append", default=[], help="Model family to exclude.")
    parser.add_argument("--avoid", action="append", default=[], help="Model family to deprioritize.")
    args = parser.parse_args(argv)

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
        authors = _author_models(roles, args.author)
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

    candidates = rank(roles, reports, authors, args.exclude, args.avoid)
    print(json.dumps({"candidates": candidates}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
