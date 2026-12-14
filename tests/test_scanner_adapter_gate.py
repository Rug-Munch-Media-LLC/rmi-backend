"""Regression gate: ``app/domains/scanners/`` must not drift back into full copies.

WHY THIS EXISTS
---------------
``app/domains/scanners/`` and the pinned, vendored canonical engine
``rugmunch_scanner/detectors/`` (``pyproject.toml`` -> ``rugmunch-scanner==0.2.0``,
wheel in ``vendor/``) share 31 filenames. Measured 2026-12-13: **0 byte-identical,
31 divergent**. Each of those files is a second implementation of a detector the
canonical engine already owns, and the copies drifted in BOTH directions:

* upstream gained behaviour the backend copies never received
  (``WashTradingReport.insufficient_data``, key-injection in ``__init__``);
* the backend copies gained behaviour upstream never received
  (``HolderReport.top_holders``, the ``rugbrain_search`` fix in
  ``address_labeler``, the launchpad short-circuit in ``liquidity_verifier``).

A silent full copy is the defect this gate catches: it re-introduces a detector
whose behaviour nobody reviewed and hides which copy production actually runs.

WHAT IS ASSERTED
----------------
Every module under ``app/domains/scanners/`` that shadows a canonical detector
module of the same name must be a THIN ADAPTER: it carries the adapter header AND
defines no detector logic of its own.

Modules that legitimately are NOT adapters are pinned in ``_DELIBERATE_COPIES``
with the reason and the behavioural delta. That list is a RATCHET: it may only
shrink. Adding an entry to silence a failure is the violation — convert the file
to an adapter, or prove the canonical engine cannot serve the caller.

A deliberate fixture copy must FAIL this gate;
``tests/test_scanner_adapter_gate_fixture.py`` proves exactly that.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
from pathlib import Path

SCANNERS_DIR = Path(__file__).resolve().parents[1] / "app" / "domains" / "scanners"

ADAPTER_HEADER = "THIN ADAPTER"

#: ``honeypot_detector`` imports ``rugmunch_scanner.detectors.honeypot`` — a
#: package, not a same-named module. Explicit map beats a path join.
CANONICAL_MODULE_NAMES: dict[str, str] = {
    "honeypot_detector": "rugmunch_scanner.detectors.honeypot",
}

#: Modules that are NOT adapters, and why. SHRINK-ONLY.
_DELIBERATE_COPIES: dict[str, str] = {
    "app/domains/scanners/__init__.py": "package facade: re-exports sibling modules with backend aliases",
    "app/domains/scanners/_config.py": "backend-only degodding split (env/API-key constants); no canonical peer",
    "app/domains/scanners/_models.py": "backend-only degodding split (LockStatus/LockDetail); no canonical peer",
}

#: SHRINK-ONLY ratchet: files still awaiting conversion to a thin adapter.
#: Committed so the gate can fail CI on NEW drift today, without pretending the
#: existing 30 divergences are fixed. Entries may only be removed.
BASELINE_PATH = Path(__file__).with_name("scanner_adapter_baseline.txt")


def known_full_copies() -> set[str]:
    """The pinned set of not-yet-converted full copies (shrink-only).

    Plain text, one repo-relative path per line, ``#`` comments ignored - the
    same shape as ``tests/contract/databus_provider_baseline.txt``.
    """
    if not BASELINE_PATH.is_file():
        return set()
    return {
        line.strip()
        for line in BASELINE_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }


#: Statement kinds that constitute detector LOGIC. An adapter may only carry a
#: docstring, ``from __future__``, imports, ``__all__`` and a logger shim.
_LOGIC_NODES: tuple[type, ...] = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Raise,
    ast.Assert,
)


def canonical_module_for(path: Path) -> str | None:
    """Name of the canonical engine module this backend file shadows, if any.

    Public because the fixture proof imports it: a gate that cannot be called
    cannot be proven to fail.
    """
    stem = path.stem
    if stem in CANONICAL_MODULE_NAMES:
        return CANONICAL_MODULE_NAMES[stem]
    from rugmunch_scanner import detectors

    candidate = f"{detectors.__name__}.{stem}"
    return candidate if importlib.util.find_spec(candidate) is not None else None


def shadowing_modules(scanners_dir: Path | None = None) -> list[Path]:
    """Backend modules that re-implement a canonical detector of the same name."""
    directory = scanners_dir or SCANNERS_DIR
    return sorted(
        p for p in directory.glob("*.py") if canonical_module_for(p) is not None
    )


def logic_nodes(source: str) -> list[str]:
    """Descriptions of module-level statements that are detector logic."""
    found: list[str] = []
    for node in ast.parse(source).body:
        if isinstance(node, _LOGIC_NODES):
            label = f"{type(node).__name__} {getattr(node, 'name', '')}".strip()
            found.append(label)
    return found


def is_adapter(source: str) -> bool:
    """True when the source is an adapter: header present and no logic defined."""
    return ADAPTER_HEADER in source and not logic_nodes(source)


def _exempt_names(directory: Path) -> set[str]:
    """File names exempt from the gate in THIS directory.

    The ratchet pins real debt in the REAL package only. A fixture directory
    (used to prove the gate can fail) must never inherit that exemption.
    """
    if directory.resolve() != SCANNERS_DIR.resolve():
        return set()
    pinned = {rel.rsplit("/", 1)[-1] for rel in known_full_copies()}
    deliberate = {rel.rsplit("/", 1)[-1] for rel in _DELIBERATE_COPIES}
    return pinned | deliberate


def _violation(path: Path, source: str) -> str | None:
    """Why ``path`` is not an adapter, or ``None`` when it is one."""
    rel = f"app/domains/scanners/{path.name}"
    if ADAPTER_HEADER not in source:
        return (
            f"{rel}: shadows {canonical_module_for(path)} but has no "
            f"'{ADAPTER_HEADER}' header - convert it to a re-export adapter"
        )
    logic = logic_nodes(source)
    if logic:
        return (
            f"{rel}: claims to be an adapter but DEFINES logic "
            f"({', '.join(logic[:5])}) - an adapter only re-exports"
        )
    return None


def adapter_violations(scanners_dir: Path | None = None) -> list[str]:
    """Every shadowing module that is a full copy rather than an adapter."""
    directory = scanners_dir or SCANNERS_DIR
    exempt = _exempt_names(directory)
    offenders: list[str] = []
    for path in shadowing_modules(directory):
        if path.name in exempt:
            continue
        source = path.read_text(encoding="utf-8", errors="replace")
        reason = _violation(path, source)
        if reason is not None:
            offenders.append(reason)
    return offenders


# ── the gate ──────────────────────────────────────────────────────────


def test_scanners_dir_is_present() -> None:
    assert SCANNERS_DIR.is_dir(), f"missing scanners dir: {SCANNERS_DIR}"


def test_no_new_full_copy_shadows_a_canonical_detector() -> None:
    """NEW drift fails here; the pinned 30 are tracked debt, not permission."""
    offenders = adapter_violations()
    assert not offenders, (
        "app/domains/scanners/ has drifted back to full copies of the canonical "
        "engine. Each entry below is a second implementation nobody reviewed:\n  "
        + "\n  ".join(offenders)
    )


def test_baseline_only_shrinks() -> None:
    """THE RATCHET: no entry may name a file that is now an adapter or is gone."""
    stale: list[str] = []
    for rel in sorted(known_full_copies()):
        path = SCANNERS_DIR / rel.split("/")[-1]
        if not path.is_file():
            stale.append(f"{rel}: file no longer exists - delete the baseline entry")
            continue
        source = path.read_text(encoding="utf-8", errors="replace")
        if is_adapter(source):
            stale.append(f"{rel}: is now a thin adapter - delete the baseline entry")
    assert not stale, (
        "scanner_adapter_baseline.json is a SHRINK-ONLY ratchet but has not been "
        "tightened:\n  " + "\n  ".join(stale)
    )


def test_baseline_entries_are_real_copies() -> None:
    """Every pinned entry must still genuinely be a full copy, not a mislabel."""
    wrong = [
        rel
        for rel in sorted(known_full_copies())
        if (SCANNERS_DIR / rel.split("/")[-1]).is_file()
        and is_adapter(
            (SCANNERS_DIR / rel.split("/")[-1]).read_text(
                encoding="utf-8", errors="replace"
            )
        )
    ]
    assert not wrong, f"baseline pins files that are already adapters: {wrong}"


def test_deliberate_copy_list_only_names_real_files() -> None:
    """A stale exception silently widens the gate - it must name a real file."""
    for rel in _DELIBERATE_COPIES:
        assert (SCANNERS_DIR / rel.split("/")[-1]).is_file(), (
            f"_DELIBERATE_COPIES names {rel}, which no longer exists. "
            "Delete the entry so the ratchet stays tight."
        )


def _exported_gaps(path: Path) -> list[str]:
    """Names an adapter re-exports that its canonical module does not define."""
    rel = f"app/domains/scanners/{path.name}"
    backend = importlib.import_module(f"app.domains.scanners.{path.stem}")
    canon_name = canonical_module_for(path)
    assert canon_name is not None
    canonical = importlib.import_module(canon_name)

    exported = getattr(backend, "__all__", None)
    assert exported, f"{rel}: adapter must declare __all__"
    return [
        f"{rel}: re-exports {name!r} which {canon_name} does not define - "
        "that is a look-alike, not an adapter"
        for name in exported
        if not hasattr(canonical, name) and name != "logger"
    ]


def _adapter_paths() -> list[Path]:
    """The adapters that actually exist under the real scanners package."""
    paths: list[Path] = []
    for path in shadowing_modules():
        if f"app/domains/scanners/{path.name}" in _DELIBERATE_COPIES:
            continue
        if is_adapter(path.read_text(encoding="utf-8", errors="replace")):
            paths.append(path)
    return paths


def test_adapters_export_the_canonical_object() -> None:
    """An adapter must re-export canonical names, not invent look-alikes."""
    adapters = _adapter_paths()
    assert adapters, "no adapters detected - the gate is exercising nothing"

    gaps = [gap for path in adapters for gap in _exported_gaps(path)]
    assert not gaps, "\n".join(gaps)


def test_declared_exceptions_carry_a_reason() -> None:
    """Every exception states why, so it is a decision and not a leak."""
    for name, reason in _DELIBERATE_COPIES.items():
        assert reason.strip(), f"{name} has no documented reason"
