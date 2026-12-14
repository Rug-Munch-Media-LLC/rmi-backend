"""Proof that the adapter gate can FAIL.

A gate nobody has seen fail is a gate nobody knows works. This module builds a
throwaway package containing a deliberate full copy of a canonical detector and
asserts the gate's own predicate rejects it.

It also guards the other direction: an adapter (header + re-exports only) must
PASS, so the gate cannot be satisfied by simply deleting everything.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from tests.test_scanner_adapter_gate import (
    ADAPTER_HEADER,
    adapter_violations,
    is_adapter,
    shadowing_modules,
)

FULL_COPY = '''
"""SENTINEL - Wash Trading.\n\nA deliberate fixture: a full copy of a canonical detector.\n"""

from __future__ import annotations


def analyze_cycles(trades: list) -> dict:
    """Real logic, duplicated - exactly what the gate must reject."""
    cycles = {}
    for trade in trades:
        cycles.setdefault(trade.get("token"), []).append(trade)
    return {"cycles": cycles}
'''

THIN_ADAPTER = f'''
"""SENTINEL - Wash Trading.\n\n{ADAPTER_HEADER}. Canonical source: ``rugmunch_scanner.detectors.wash_trading``.\n"""

from __future__ import annotations

from rugmunch_scanner.detectors.wash_trading import (
    WashTradingDetector,
    WashTradingReport,
)

__all__ = [
    "WashTradingDetector",
    "WashTradingReport",
]
'''

HEADER_BUT_LOGIC = f'''
"""SENTINEL - Wash Trading.\n\n{ADAPTER_HEADER}. Canonical source: ``rugmunch_scanner.detectors.wash_trading``.\n"""

from __future__ import annotations

from rugmunch_scanner.detectors.wash_trading import WashTradingReport

__all__ = ["WashTradingReport"]


class LocalOverride(WashTradingReport):
    """Smuggled local behaviour behind an adapter header."""

    def extra(self) -> str:
        return "drifted"
'''


def _build(tmp_path: Path, filename: str, source: str) -> Path:
    """Write a package exposing the canonical module name the gate looks for."""
    pkg = tmp_path / "scanners_fixture"
    pkg.mkdir(exist_ok=True)
    (pkg / filename).write_text(textwrap.dedent(source).lstrip(), encoding="utf-8")
    return pkg


def test_gate_rejects_a_deliberate_full_copy(tmp_path: Path) -> None:
    """THE fixture: a real copy of wash_trading.py must fail the gate."""
    pkg = _build(tmp_path, "wash_trading.py", FULL_COPY)
    modules = shadowing_modules(pkg)
    assert modules, "fixture must shadow a canonical module or the proof is void"

    offenders = adapter_violations(pkg)
    assert offenders, "the gate did NOT reject a deliberate full copy - it is broken"
    assert "THIN ADAPTER" in offenders[0]
    assert "wash_trading" in offenders[0]


def test_gate_accepts_a_thin_adapter(tmp_path: Path) -> None:
    """The other direction: a pure re-export adapter must pass."""
    pkg = _build(tmp_path, "wash_trading.py", THIN_ADAPTER)
    assert adapter_violations(pkg) == []


def test_gate_rejects_logic_smuggled_behind_the_adapter_header(tmp_path: Path) -> None:
    """The header alone is not enough - defining logic must still fail."""
    pkg = _build(tmp_path, "wash_trading.py", HEADER_BUT_LOGIC)
    offenders = adapter_violations(pkg)
    assert offenders, "gate accepted logic hidden behind an adapter header"
    assert "DEFINES logic" in offenders[0]


@pytest.mark.parametrize("source", [FULL_COPY, THIN_ADAPTER, HEADER_BUT_LOGIC])
def test_predicate_is_total(source: str) -> None:
    """``is_adapter`` must answer for every shape without raising."""
    assert isinstance(is_adapter(textwrap.dedent(source)), bool)
