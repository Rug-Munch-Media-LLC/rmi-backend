#!/usr/bin/env python3
"""check-code-structure.py — anti-god-module + anti-monkeypatch gate.

Fails the build when:
  1. A Python file exceeds MAX_FILE_LINES and is not grandfathered in the baseline.
  2. A grandfathered file GROWS past its baselined size (ratchet: shrink freely, grow = fail).
  3. Monkeypatch usage grows — per-file counts vs baseline (fleet anti-pattern:
     "NEVER monkeypatch" — the ratchet only goes DOWN).

Warnings (non-blocking): functions longer than MAX_FUNC_LINES.

Baseline: scripts/structure-baseline.json — regenerate deliberately with
`--update-baseline` when a refactor shrinks offenders.

Usage: python3 scripts/check-code-structure.py [--update-baseline] [--quiet]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
BASELINE = Path(__file__).resolve().parent / "structure-baseline.json"


def _canon_thresholds() -> tuple[int, int]:
    """Limits from the ONE canonical manifest. NO GATE HARDCODES A NUMBER.

    This file used to carry its own literal, which is how five repos ended up with
    three different limits. See fleet/MODULE-BOUNDARIES.md R0/R2/R4 and
    fleet/CI-GATE-AUDIT.md. A missing manifest is fatal rather than defaulted:
    falling back to a number recreates the drift this reads canon to prevent.
    """
    import json
    from pathlib import Path as _P

    for base in (_P(__file__).resolve(), Path.cwd().resolve()):
        for parent in [base, *base.parents]:
            candidate = parent / "standards" / "quality-thresholds.json"
            if candidate.is_file():
                limits = json.loads(candidate.read_text(encoding="utf-8"))["thresholds"]
                return int(limits["max_file_lines_hard"]), int(
                    limits["max_func_lines_hard"]
                )
    raise SystemExit(
        "FATAL: cannot find standards/quality-thresholds.json; refusing to guess a limit"
    )


MAX_FILE_LINES, MAX_FUNC_LINES = _canon_thresholds()

EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "crypto-skills",
    "reference",
    "deploy",
    ".forgejo",
    ".github",
    # generated / tool output — never source of truth
    "mutants",
    "dist",
    "build",
    ".eggs",
    ".tox",
    ".nox",
    "htmlcov",
    ".next",
    ".nuxt",
    ".output",
    # vendored/upstream agent skills — not our source of truth
    ".openhands",
}
EXCLUDE_FILES = {"structure-baseline.json"}

MONKEY_RE = re.compile(
    r"monkeypatch\.setattr|mocker\.patch|unittest\.mock\.patch|\bmock\.patch\("
)
DEF_RE = re.compile(r"^(\s*)(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)")


def iter_py():
    for p in sorted(REPO.rglob("*.py")):
        rel = p.relative_to(REPO)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if p.name in EXCLUDE_FILES:
            continue
        yield p, rel


def scan():
    files: dict[str, int] = {}
    monkey: dict[str, int] = {}
    long_funcs: list[str] = []
    for p, rel in iter_py():
        try:
            text = p.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        lines = text.splitlines()
        files[str(rel)] = len(lines)
        # Count patch usage in code only — comment text must not trip the gate.
        code_only = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        n = len(MONKEY_RE.findall(code_only))
        if n:
            monkey[str(rel)] = n
        # function length scan (indent-stack; only def lines affect the stack)
        stack: list[tuple[int, str, int]] = []
        for i, line in enumerate(lines):
            m = DEF_RE.match(line)
            if m is None:
                continue
            indent = len(m.group(1))
            while stack and stack[-1][0] >= indent:
                _d_indent, d_name, d_start = stack.pop()
                length = i - d_start
                if length > MAX_FUNC_LINES:
                    long_funcs.append(f"{rel}:{d_start + 1} {d_name} ({length} lines)")
            if not line.lstrip().startswith("#"):
                stack.append((indent, m.group(2), i))
        for _d_indent, d_name, d_start in stack:
            length = len(lines) - d_start
            if length > MAX_FUNC_LINES:
                long_funcs.append(f"{rel}:{d_start + 1} {d_name} ({length} lines)")
    return files, monkey, long_funcs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    files, monkey, long_funcs = scan()

    if args.update_baseline:
        BASELINE.write_text(
            json.dumps(
                {
                    "comment": "Grandfathered offenders. Files may SHRINK freely; GROWTH or NEW offenders fail the gate. monkeypatch counts only go down.",
                    "max_file_lines": MAX_FILE_LINES,
                    "max_func_lines": MAX_FUNC_LINES,
                    "files": {
                        k: v for k, v in sorted(files.items()) if v > MAX_FILE_LINES
                    },
                    "monkeypatch": dict(sorted(monkey.items())),
                },
                indent=2,
            )
            + "\n"
        )
        print(f"baseline updated: {BASELINE}")
        return 0

    base: dict[str, Any] = (
        json.loads(BASELINE.read_text())
        if BASELINE.exists()
        else {"files": {}, "monkeypatch": {}}
    )
    base_files: dict[str, int] = base.get("files", {})
    base_monkey: dict[str, int] = base.get("monkeypatch", {})

    failures: list[str] = []

    for f, n in sorted(files.items()):
        if n > MAX_FILE_LINES:
            if f not in base_files:
                failures.append(f"NEW god file: {f} ({n} lines > {MAX_FILE_LINES})")
            elif n > base_files[f]:
                failures.append(
                    f"god file GREW: {f} ({base_files[f]} -> {n} lines; shrink it, never grow it)"
                )

    for f, n in sorted(monkey.items()):
        if f not in base_monkey:
            failures.append(
                f"NEW monkeypatch usage: {f} ({n} occurrences) — fleet anti-pattern, use dependency injection"
            )
        elif n > base_monkey[f]:
            failures.append(f"monkeypatch usage GREW: {f} ({base_monkey[f]} -> {n})")

    if not args.quiet:
        gods = {f: n for f, n in files.items() if n > MAX_FILE_LINES}
        print(
            f"structure gate: {len(files)} files scanned | god files (grandfathered): {len(gods)}"
        )
        for f, n in sorted(gods.items(), key=lambda kv: -kv[1]):
            budget: int | None = base_files.get(f)
            print(f"  {f}: {n} lines" + (f" (budget {budget})" if budget else ""))
        if long_funcs:
            print(
                f"  WARN: {len(long_funcs)} function(s) > {MAX_FUNC_LINES} lines (non-blocking):"
            )
            for lf in long_funcs[:6]:
                print(f"    {lf}")
        print(
            f"  monkeypatch total: {sum(monkey.values())} across {len(monkey)} files (ratchet: only down)"
        )

    if failures:
        print("\nFAIL:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("structure gate: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
