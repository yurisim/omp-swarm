"""Read-only path, symbol, and changed-signature checks for structured plans."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
WAVES_HEADING = re.compile(r"^parallel waves\b", re.IGNORECASE)
SERIAL_LINE = re.compile(r"^\s*Serial:\s*\S")
ACCEPTANCE_LINE = re.compile(r"^\s*Acceptance:\s*\S")
PRUNED_DIRS = {
    ".git", "node_modules", "dist", "build", ".venv", "venv",
    "__pycache__", ".scratch", ".nx", ".angular", "coverage",
}
DOC_SUFFIXES = (".md", ".txt", ".rst")
WIDE_SLICE_MIN = 4


def diagnostic(code: str, sid: str | None, line: int | None, detail: str) -> dict[str, Any]:
    return {"code": code, "slice": sid, "line": line, "detail": detail}


def strip_tag(value: str) -> tuple[bool, str]:
    value = value.strip()
    if value.startswith("[NEW]"):
        return True, value[len("[NEW]"):].strip()
    return False, value


def normalize_path(value: str) -> tuple[bool, str]:
    is_new, value = strip_tag(value)
    value = value.replace("\\", "/")
    if value.startswith("./"):
        value = value[2:]
    return is_new, value


def resolve_path(root: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return (path if path.is_absolute() else root / path).resolve()


def find_root(value: str | None) -> Path:
    if value is not None:
        return Path(value).expanduser().resolve()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if result.returncode == 0:
            return Path(result.stdout.rstrip("\r\n")).resolve()
    except OSError:
        pass
    return Path.cwd().resolve()


def extract_slices(text: str) -> tuple[list[tuple[dict[str, Any], int]], list[dict[str, Any]]]:
    slices: list[tuple[dict[str, Any], int]] = []
    diagnostics: list[dict[str, Any]] = []
    waves_level: int | None = None
    fence_close: re.Pattern[str] | None = None
    fence_line = 0
    capture_json = False
    body: list[str] = []
    serial = False
    acceptance = False

    def parse_block() -> None:
        try:
            block = json.loads("\n".join(body))
        except json.JSONDecodeError as error:
            diagnostics.append(diagnostic(
                "BAD_SPEC", None, fence_line, f"invalid JSON in wave block: {error}",
            ))
            return
        if isinstance(block, list) and block and all(isinstance(item, dict) for item in block):
            slices.extend((item, fence_line) for item in block)
        else:
            diagnostics.append(diagnostic(
                "BAD_SPEC", None, fence_line, "wave block must be a non-empty JSON array of slice objects",
            ))

    for line_number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if fence_close is not None:
            if fence_close.fullmatch(line):
                if capture_json:
                    parse_block()
                fence_close = None
                capture_json = False
                body = []
            elif capture_json:
                body.append(line)
            continue

        opener = FENCE_OPEN.match(line)
        if opener:
            fence, info = opener.groups()
            fence_close = re.compile(r"^ {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*$")
            fence_line = line_number
            words = info.split(maxsplit=1)
            capture_json = waves_level is not None and bool(words) and words[0].lower() == "json"
            continue

        heading = HEADING.match(line)
        if heading:
            level = len(heading[1])
            if waves_level is None:
                if level in (2, 3) and WAVES_HEADING.match(heading[2]):
                    waves_level = level
            elif level <= waves_level:
                break
        elif waves_level is not None:
            if SERIAL_LINE.match(line):
                serial = True
            elif ACCEPTANCE_LINE.match(line):
                acceptance = True

    if fence_close is not None and capture_json:
        parse_block()
    if waves_level is None:
        diagnostics.append(diagnostic("BAD_SPEC", None, None, "no `## Parallel waves` section"))
    elif not slices and not diagnostics:
        if not serial:
            diagnostics.append(diagnostic("BAD_SPEC", None, None, "no slice spec arrays under Parallel waves"))
        elif not acceptance:
            diagnostics.append(diagnostic(
                "BAD_SPEC", None, None,
                "serial plan without slice JSON needs an `Acceptance: <command>` line under Parallel waves",
            ))
    return slices, diagnostics


def validate_slices(
    slices: list[tuple[dict[str, Any], int]],
) -> tuple[list[tuple[dict[str, Any], int]], list[dict[str, Any]]]:
    def non_blank(value: object) -> bool:
        return isinstance(value, str) and bool(strip_tag(value)[1])

    valid: list[tuple[dict[str, Any], int]] = []
    diagnostics: list[dict[str, Any]] = []
    seen: set[str] = set()
    for spec, line in slices:
        errors: list[str] = []
        sid = spec.get("id")
        usable_id = isinstance(sid, str) and bool(sid.strip())
        if not usable_id:
            errors.append("id must be a non-empty string")
        elif sid in seen:
            errors.append(f"duplicate slice id `{sid}`")
        else:
            seen.add(sid)
        for field in ("agent", "acceptance"):
            if not non_blank(spec.get(field)):
                errors.append(f"{field} must be a non-empty string")
        for field in ("owns", "reads", "tests", "invariants"):
            values = spec.get(field)
            if not isinstance(values, list) or not all(non_blank(value) for value in values):
                errors.append(f"{field} must be a list of non-empty strings")
        agent, owns = spec.get("agent"), spec.get("owns")
        if isinstance(owns, list) and not owns and not (isinstance(agent, str) and agent.strip() == "task"):
            errors.append("owns must not be empty unless agent is task")
        symbols = spec.get("symbols")
        if not isinstance(symbols, list) or not all(
            isinstance(symbol, dict)
            and all(non_blank(symbol.get(field)) for field in ("path", "name", "signature", "contract"))
            for symbol in symbols
        ):
            errors.append("symbols must be a list of objects with non-empty path, name, signature, and contract")
        coupling = spec.get("coupling", "")
        if not isinstance(coupling, str):
            errors.append("coupling must be a string")
        if errors:
            diagnostics.append(diagnostic("BAD_SPEC", sid if usable_id else "?", line, "; ".join(errors)))
        else:
            valid.append((spec, line))
            if len(spec["owns"]) >= WIDE_SLICE_MIN and not coupling.strip():
                diagnostics.append(diagnostic(
                    "WIDE_SLICE", sid, line,
                    f'owns {len(spec["owns"])} files; split it into slices of {WIDE_SLICE_MIN - 1} or fewer files, '
                    'or add "coupling": "<why these files must change in one slice>"',
                ))
    return valid, diagnostics


def path_entries(spec: dict[str, Any]):
    for field in ("owns", "reads"):
        for value in spec[field]:
            yield field, *strip_tag(value)
    for symbol in spec["symbols"]:
        yield "symbols", *strip_tag(symbol["path"])


def word_pattern(segment: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w$])" + re.escape(segment) + r"(?![\w$])")


def patterns_meet(first: str, second: str) -> bool:
    """Whether one string can match both patterns: `*` is any run of characters, `?` is one, the rest is literal."""
    seen: set[tuple[int, int]] = set()
    todo = [(0, 0)]
    while todo:
        state = todo.pop()
        if state in seen:
            continue
        seen.add(state)
        i, j = state
        a, b = first[i:i + 1], second[j:j + 1]
        if not a and not b:
            return True
        if a == "*" or b == "*":
            if a:
                todo.append((i + 1, j))
            if b:
                todo.append((i, j + 1))
        elif a and b and (a == b or "?" in (a, b)):
            todo.append((i + 1, j + 1))
    return False


def owns_overlap(path: str, target: Path, other_path: str, other_target: Path) -> bool:
    """Whether two owns entries can cover the same file, with the wildcard meaning of ownership.py."""
    if not re.search(r"[*?]", path + other_path):
        return target.is_relative_to(other_target) or other_target.is_relative_to(target)

    def patterns(entry: str, resolved: Path, other: Path) -> tuple[str, ...]:
        pattern = os.path.normcase(resolved)
        if re.search(r"[*?]", entry):
            return (pattern,)
        # A folder also owns everything below it. A path not on disk is a file when its name has a suffix,
        # no slash follows, and the other entry is not below it.
        is_file = resolved.is_file() or (
            not resolved.exists() and bool(resolved.suffix) and not entry.endswith(("/", "\\"))
            and not other.is_relative_to(resolved)
        )
        return (pattern,) if is_file else (pattern, pattern + os.sep + "*")

    return any(
        patterns_meet(first, second)
        for first in patterns(path, target, other_target)
        for second in patterns(other_path, other_target, target)
    )


def references(root: Path, ident: str) -> set[str]:
    """Find files that mention ident as a whole word."""
    try:
        result = subprocess.run(
            ["git", "-c", "core.quotepath=off", "-C", str(root), "grep", "-l", "-I", "-w", "-F", "--untracked", "-e", ident],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if result.returncode in (0, 1):
            return {normalize_path(path)[1] for path in result.stdout.splitlines()}
    except OSError:
        pass

    found: set[str] = set()
    pattern = word_pattern(ident)
    for directory, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in PRUNED_DIRS]
        for name in files:
            path = Path(directory) / name
            try:
                if path.stat().st_size > 1_000_000:
                    continue
                data = path.read_bytes()
            except OSError:
                continue
            if b"\0" not in data and pattern.search(data.decode("utf-8", errors="ignore")):
                found.add(path.relative_to(root).as_posix())
    return found


def check_slices(slices: list[tuple[dict[str, Any], int]], root: Path, allowed_roots: list[Path]) -> list[dict[str, Any]]:
    internal_url = re.compile(r"^(?:\.[\\/])?[A-Za-z][A-Za-z0-9+.-]*:[\\/]{2}")
    dotted_test_id = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)+")
    write_roots = (root, *allowed_roots)
    outside: set[Path] = set()
    new_paths: set[Path] = set()
    owners: dict[Path, dict[str, int]] = {}
    wave_owners: dict[int, list[tuple[str, Path, str]]] = {}
    accounted: set[Path] = set()
    resolved: dict[str, Path] = {}
    file_text: dict[Path, str] = {}
    normalized_text: dict[Path, str] = {}
    refs: dict[str, set[str]] = {}
    diagnostics: list[dict[str, Any]] = []

    def resolve(value: str) -> Path:
        if value not in resolved:
            resolved[value] = resolve_path(root, value.replace("\\", "/"))
        return resolved[value]

    for spec, line in slices:
        sid = spec["id"]
        earlier_owners = wave_owners.setdefault(line, [])
        owned: list[tuple[str, Path, str]] = []
        for field, is_new, path in path_entries(spec):
            if field == "reads" and internal_url.match(path):
                continue
            target = resolve(path)
            if field != "reads" and not any(target.is_relative_to(folder) for folder in write_roots):
                outside.add(target)
                continue
            if is_new:
                new_paths.add(target)
            accounted.add(target)
            if field == "owns":
                if target not in owners:
                    owners[target] = {}
                owners[target][sid] = line
                for other_path, other_target, other_id in earlier_owners:
                    if owns_overlap(path, target, other_path, other_target):
                        diagnostics.append(diagnostic(
                            "OWNS_OVERLAP", sid, line,
                            f"owns `{path}`, which overlaps `{other_path}` owned by slice `{other_id}` "
                            "in the same wave; give it one owner or move a slice to a later wave",
                        ))
                owned.append((path, target, sid))
        earlier_owners.extend(owned)
        for test in spec["tests"]:
            test_path = resolve(normalize_path(test.split("::", 1)[0])[1])
            if dotted_test_id.fullmatch(test) and not test_path.exists():
                parts = test.split(".")
                for length in range(len(parts), 0, -1):
                    candidate = "/".join(parts[:length]) + ".py"
                    if (root / candidate).is_file():
                        test_path = resolve(candidate)
                        break
            accounted.add(test_path)

    for spec, line in slices:
        sid = spec["id"]
        symbol_diagnostics: list[dict[str, Any]] = []
        caller_diagnostics: list[dict[str, Any]] = []
        checked_new_reads: set[Path] = set()
        for field, is_new, path in path_entries(spec):
            if field == "reads" and internal_url.match(path):
                continue
            target = resolve(path)
            if field != "reads" and target in outside:
                diagnostics.append(diagnostic(
                    "OUTSIDE_ROOT", sid, line,
                    f"{field} path `{path}` is outside the repository; plan that work in its own repository, "
                    "or pass --allow-root for a folder the user named",
                ))
                continue
            if not is_new and target not in new_paths and not target.exists():
                diagnostics.append(diagnostic(
                    "PATH_MISSING", sid, line,
                    f"{field} path `{path}` does not exist (tag it [NEW] if the plan creates it)",
                ))
            if field == "reads" and target in new_paths and target in owners and target not in checked_new_reads:
                checked_new_reads.add(target)
                for owner_id, owner_line in owners[target].items():
                    if owner_id != sid and owner_line >= line:
                        diagnostics.append(diagnostic(
                            "NEW_READ_ORDER", sid, line,
                            f"reads `{path}`, which slice `{owner_id}` creates in the same or a later wave; "
                            f"move `{sid}` to a later wave or create the file in wave 0",
                        ))
        for symbol in spec["symbols"]:
            path_is_new, path = strip_tag(symbol["path"])
            name_is_new, name = strip_tag(symbol["name"])
            target = resolve(path)
            if name_is_new or path_is_new or target in new_paths or target in outside:
                continue
            if not target.exists():
                continue
            segments = [piece.split("(", 1)[0] for piece in re.split(r"[.#:]+", name)]
            segments = [segment for segment in segments if segment]
            if target not in file_text:
                try:
                    file_text[target] = target.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    file_text[target] = ""
            text = file_text[target]
            missing = [segment for segment in segments if not word_pattern(segment).search(text)]
            if missing:
                symbol_diagnostics.append(diagnostic(
                    "SYMBOL_MISSING", sid, line,
                    f"`{name}` not found in {path} (missing: {', '.join(missing)})",
                ))
                continue
            signature = re.sub(r"\s+", " ", symbol["signature"]).strip()
            if not signature or not segments:
                continue
            if target not in normalized_text:
                normalized_text[target] = re.sub(r"\s+", " ", text).strip()
            if signature in normalized_text[target]:
                continue
            ident = segments[-1]
            if ident not in refs:
                refs[ident] = references(root, ident)
            unlisted: list[str] = []
            for ref in refs[ident]:
                if ref.lower().endswith(DOC_SUFFIXES):
                    continue
                ref_path = resolve(ref)
                if ref_path == target:
                    continue
                if not any(ref_path.is_relative_to(entry) for entry in accounted):
                    unlisted.append(ref)
            unlisted.sort()
            for ref in unlisted[:25]:
                caller_diagnostics.append(diagnostic(
                    "UNLISTED_CALLER", sid, line,
                    f"{ref} references `{ident}`, whose signature changes in {path}; list it in some slice's owns or reads",
                ))
            if len(unlisted) > 25:
                caller_diagnostics.append(diagnostic(
                    "UNLISTED_CALLER", sid, line,
                    f"... and {len(unlisted) - 25} more files reference {ident}",
                ))
        diagnostics.extend(symbol_diagnostics)
        diagnostics.extend(caller_diagnostics)
    return diagnostics


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", help="repository root (defaults to the current git root or cwd)")
    parser.add_argument("--allow-root", action="append", default=[], metavar="DIR", help="also allow writes under DIR")
    parser.add_argument("plan", help="plan file, or - to read UTF-8 from stdin")
    args = parser.parse_args(argv)
    try:
        data = sys.stdin.buffer.read() if args.plan == "-" else Path(args.plan).read_bytes()
    except OSError as error:
        parser.error(f"cannot read plan {args.plan!r}: {error}")
    root = find_root(args.root)
    allowed_roots: list[Path] = []
    for value in args.allow_root:
        try:
            folder = resolve_path(root, value)
            is_directory = folder.is_dir()
        except (OSError, RuntimeError) as error:
            parser.error(f"cannot resolve --allow-root {value!r}: {error}")
        if not is_directory:
            parser.error(f"--allow-root {value!r} is not an existing directory")
        allowed_roots.append(folder)
    extracted, diagnostics = extract_slices(data.decode("utf-8", errors="replace"))
    slices, validation_diagnostics = validate_slices(extracted)
    diagnostics.extend(validation_diagnostics)
    diagnostics.extend(check_slices(slices, root, allowed_roots))
    report = {
        "verdict": "fail" if diagnostics else "pass",
        "root": root.as_posix(),
        "slices": len(slices),
        "diagnostics": diagnostics,
    }
    print(json.dumps(report, indent=2))
    return 1 if diagnostics else 0


if __name__ == "__main__":
    raise SystemExit(main())
