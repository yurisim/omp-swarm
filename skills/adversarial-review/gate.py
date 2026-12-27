"""Capture a baseline, run a project check, or collect Git review evidence."""

import argparse
from collections import deque
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, BinaryIO


class GateError(Exception):
    """A Git or argument error that prevents producing a report."""


def _git(root: Path, *args: str, output: BinaryIO | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "core.quotepath=off", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if output is None else output,
        stderr=subprocess.PIPE,
    )


def _git_output(result: subprocess.CompletedProcess[bytes]) -> bytes:
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").rstrip("\r\n")
        raise GateError(detail or f"git exited with code {result.returncode}")
    return result.stdout


def _git_line(root: Path, *args: str) -> bytes:
    return _git_output(_git(root, *args)).rstrip(b"\r\n")


def _baseline(root: Path, head_only: bool) -> str:
    head = _git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if head.returncode == 1:
        return "none"
    sha = _git_output(head).strip()
    if not head_only:
        sha = _git_line(root, "stash", "create") or sha
    return sha.decode("ascii")


def _resolve_base(root: Path, base: str | None) -> str | None:
    if base is None or base == "none":
        return base
    result = _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{base}^{{commit}}")
    if result.returncode:
        raise GateError(f"invalid base: {base}")
    return result.stdout.strip().decode("ascii")


def _run_check(root: Path, command: str, trace: Path) -> int:
    if os.name == "nt":
        exec_path = Path(os.fsdecode(_git_line(root, "--exec-path")))
        bash = next((str(p / "bin" / "bash.exe") for p in exec_path.parents if (p / "bin" / "bash.exe").is_file()), None)
    else:
        bash = shutil.which("bash") or "sh"
    with trace.open("wb") as output:
        return subprocess.run(
            [bash, "-c", command] if bash else command,
            shell=bash is None,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        ).returncode


def _evidence(root: Path, base: str | None, patch: Path, paths: list[str], commits: bool) -> dict[str, Any]:
    patch_name = None
    untracked = []
    if base not in (None, "none"):
        args = ["log", "--no-ext-diff", "--no-color", "--stat", "-p", f"{base}..HEAD"] if commits else [
            "diff", "--no-ext-diff", "--no-color", base,
        ]
        with patch.open("wb") as output:
            result = _git(root, *args, "--", *paths, output=output)
        if result.returncode == 0 and patch.stat().st_size:
            patch_name = str(patch)
        else:
            patch.unlink()
            _git_output(result)

    if base is not None:
        args = ["ls-files", "-z", "--others", "--exclude-standard"]
        if base == "none":
            args.append("--cached")
        entries = _git_output(_git(root, *args, "--", *paths))
        if entries:
            untracked = os.fsdecode(entries[:-1]).split("\0")
    status = os.fsdecode(_git_line(root, "status", "--short", "--", *paths)).split("\n")
    return {"patch": patch_name, "untracked": untracked, "status": status if status != [""] else []}


def main(argv: list[str] | None = None) -> int:
    """Print a baseline or a report, treating everything after the first -- as data."""
    argv = sys.argv[1:] if argv is None else argv
    if "--" in argv:
        separator = argv.index("--")
        argv, tail = argv[:separator], argv[separator + 1:]
    else:
        tail = []

    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="action", required=True)
    base_cmd = subcommands.add_parser("base", help="capture a Git baseline")
    base_cmd.add_argument("--head", action="store_true")
    check_cmd = subcommands.add_parser("check", help="run a shell command and write a report")
    check_cmd.add_argument("--label", required=True)
    check_cmd.add_argument("--base")
    patch_cmd = subcommands.add_parser("patch", help="report changes against a baseline")
    patch_cmd.add_argument("--label", required=True)
    patch_cmd.add_argument("--base", required=True)
    patch_cmd.add_argument("--commits", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.action == "check" and len(tail) != 1:
            raise GateError("quote the command as one argument")
        if args.action == "base" and tail:
            raise GateError("base does not accept arguments after --")
        if args.action != "base" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.label):
            raise GateError(f"invalid label: {args.label}")

        location = _git(Path.cwd(), "rev-parse", "--show-toplevel")
        if location.returncode:
            raise GateError("not a Git repository")
        root = Path(os.fsdecode(location.stdout.rstrip(b"\r\n")))
        if args.action == "base":
            print(_baseline(root, args.head))
            return 0

        base = _resolve_base(root, args.base)
        directory = (root / os.fsdecode(_git_line(root, "rev-parse", "--git-path", "omp-swarm"))).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        label = args.label
        report_path = directory / f"{label}.json"
        patch_path = directory / f"{label}.patch"
        trace = directory / f"{label}.txt"
        for artifact in (report_path, patch_path, trace):
            artifact.unlink(missing_ok=True)
        report = {"label": label, "base": base, "json": str(report_path)}
        exit_code = 0
        if args.action == "check":
            command = tail[0]
            exit_code = _run_check(root, command, trace)
            report.update(verdict="fail" if exit_code else "pass", command=command, exit_code=exit_code, trace=str(trace))
            report.update(_evidence(root, base, patch_path, [], False))
        else:
            report.update(_evidence(root, base, patch_path, tail, args.commits))
        text = json.dumps(report, indent=2)
        report_path.write_text(text + "\n", encoding="utf-8")
        print(text)
        if exit_code:
            with trace.open("rb") as output:
                for line in deque(output, maxlen=40):
                    print(line.decode("utf-8", errors="replace").rstrip("\r\n"), file=sys.stderr)
            return 1
        return 0
    except (GateError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(newline="\n")
    raise SystemExit(main())
