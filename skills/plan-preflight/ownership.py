"""Report working-tree changes outside the owns of the checked plan waves."""

import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import Iterable

sys.dont_write_bytecode = True
from preflight import extract_slices, find_root, normalize_path, resolve_path, validate_slices


class OwnershipError(Exception):
    """An invocation error that prevents reporting a verdict."""


def git(root: Path, *args: str, allow_missing_head: bool = False) -> bytes:
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(root), *args],
        stdin=subprocess.DEVNULL, capture_output=True,
    )
    if result.returncode:
        if allow_missing_head and result.returncode == 1 and not result.stderr:
            return b""
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise OwnershipError(detail or f"git {args[0]} exited with code {result.returncode}")
    return result.stdout


def git_paths(output: bytes) -> list[str]:
    return os.fsdecode(output[:-1]).split("\0") if output else []


def status_paths(root: Path) -> set[str]:
    output = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    return {entry[3:] for entry in git_paths(output)}


def digest(path: Path) -> str:
    try:
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            return f"link:{os.readlink(path)}"
        if stat.S_ISDIR(mode):
            return "directory"
        if stat.S_ISREG(mode):
            checksum = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(64 * 1024), b""):
                    checksum.update(block)
            return checksum.hexdigest()
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    raise OwnershipError(f"cannot digest non-regular file: {path}")


def wave_owns(plan: str, wave: int) -> Iterable[str]:
    try:
        data = sys.stdin.buffer.read() if plan == "-" else Path(plan).read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeError) as error:
        raise OwnershipError(f"cannot read plan {plan!r}: {error}") from error
    extracted, diagnostics = extract_slices(text)
    slices, validation = validate_slices(extracted)
    for diagnostic in (*diagnostics, *validation):
        if diagnostic["code"] == "BAD_SPEC":
            line = diagnostic["line"]
            location = f"{plan}:{line}" if line is not None else plan
            raise OwnershipError(f"{location}: BAD_SPEC: {diagnostic['detail']}")
    waves = list(dict.fromkeys(line for _, line in slices))
    if not 1 <= wave <= len(waves):
        raise OwnershipError(f"--wave {wave} is outside the plan's range ({len(waves)} waves)")
    last_line = waves[wave - 1]
    return (path for spec, line in slices if line <= last_line for path in spec["owns"])


def stray_paths(root: Path, changed: list[str], allowed: Iterable[str]) -> list[str]:
    roots: set[Path] = set()
    globs: set[str] = set()
    for entry in allowed:
        _, path = normalize_path(entry)
        if "*" in path or "?" in path:
            globs.add(path.replace("[", "[[]"))
        else:
            roots.add(resolve_path(root, path))

    stray = []
    for path in changed:
        if any(fnmatch.fnmatchcase(path, pattern) for pattern in globs):
            continue
        target = (root / path).resolve()
        if not any(target.is_relative_to(owned) for owned in roots):
            stray.append(path)
    return stray


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    snapshot = commands.add_parser("snapshot", help="record the current Git status paths and digests")
    snapshot.add_argument("--label", required=True)
    check = commands.add_parser("check", help="compare changes since a snapshot against the plan")
    check.add_argument("--label", required=True)
    check.add_argument("--wave", required=True, type=int)
    check.add_argument("--also", action="append", default=[])
    check.add_argument("plan", help="plan file, or - to read UTF-8 from stdin")
    args = parser.parse_args(argv)

    try:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.label):
            raise OwnershipError(f"invalid label: {args.label}")
        root = find_root(None)
        git_path = git(root, "rev-parse", "--git-path", "omp-swarm")
        directory = (root / os.fsdecode(git_path.rstrip(b"\r\n"))).resolve()
        state_path = directory / f"{args.label}.ownership.json"
        head = git(root, "rev-parse", "--verify", "--quiet", "HEAD", allow_missing_head=True)
        head = head.strip().decode("ascii") or None

        if args.command == "snapshot":
            files = {path: digest(root / path) for path in sorted(status_paths(root))}
            directory.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps({"head": head, "files": files}) + "\n", encoding="utf-8")
            print(json.dumps({"label": args.label, "head": head, "files": len(files)}))
            return 0

        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise OwnershipError(f"no ownership snapshot for label {args.label!r}") from error
        old_head = state["head"]
        if old_head != head and (old_head is None or head is None):
            raise OwnershipError("cannot compare an ownership snapshot across the creation or loss of HEAD")

        owned = wave_owns(args.plan, args.wave)
        before = state["files"]
        candidates = status_paths(root)
        candidates.update(before)
        if old_head != head:
            output = git(root, "diff", "--name-only", "-z", "--no-renames", old_head, head, "--")
            candidates.update(git_paths(output))
        changed = sorted(path for path in candidates if path not in before or digest(root / path) != before[path])
        stray = stray_paths(root, changed, (*owned, *args.also))
        print(json.dumps({
            "label": args.label, "wave": args.wave, "verdict": "fail" if stray else "pass",
            "changed": changed, "stray": stray, "also": args.also,
        }))
        return 1 if stray else 0
    except (OwnershipError, OSError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
