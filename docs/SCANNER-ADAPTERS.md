# Scanner adapters — `app/domains/scanners/` vs the canonical engine

**Status:** canonical · **owner:** Rug Munch Media LLC Engineering
**Last measured:** 2026-12-13 · **Gate:** `tests/test_scanner_adapter_gate.py`

## 1 · The two copies

| | path | role |
|---|---|---|
| **Canonical** | `rugmunch_scanner/detectors/` — pinned dep `rugmunch-scanner==0.2.0`, wheel `vendor/rugmunch_scanner-0.2.0-py3-none-any.whl` | the engine. Private methodology repo. |
| **Backend** | `app/domains/scanners/` | import-path compatibility + SENTINEL registry + backend-only splits |

They share **31 filenames**. Measured byte comparison: **0 identical, 31 divergent**.

## 2 · The rule — an adapter re-exports, it does not implement

A backend module that shadows a canonical detector of the same name must be a
**THIN ADAPTER**: the header literal `THIN ADAPTER`, a `from
rugmunch_scanner.detectors.<mod> import (...)` block, `__all__`, and **no logic**.
Six files already followed this before the gate existed and are the reference
shape: `_sentinel_registry.py`, `bundle_detector.py`, `contract_authority.py`,
`honeypot_detector.py`, `oracle_manipulation.py`, `proxy_detector.py`.

The gate enforces it in both directions:

* a shadowing file with **no** header → fail;
* a file with the header **but defining** a class/function/branch → fail
  (that is logic smuggled behind a comment).

## 3 · Why the remaining 25 are NOT converted yet — the drift is bidirectional

This is the finding that makes a bulk mechanical conversion **wrong**. The
backend copies are not simply behind upstream; each side has fixes the other
never received. Replacing a backend copy with a bare re-export would silently
delete the backend-only behaviour listed under "backend-only" below.

| file | backend-only behaviour that a naive adapter would DELETE | upstream-only behaviour the backend never got |
|---|---|---|
| `wash_trading.py` | — | `WashTradingReport.insufficient_data` (distinguishes "no data" from "clean", Audit Gap #4); `__init__(*, helius_key=, moralis_key=)` key injection |
| `holder_analyzer.py` | `HolderReport.top_holders` — consumed by `wallet_memory/label_growth.py` (docs/LABEL_GROWTH.md §4.1) | — |
| `address_labeler.py` | `rugbrain_search` wiring (TOP-100 #21: the old `search_similar` was an undefined name silently swallowed by `gather(return_exceptions=True)`) | — |
| `liquidity_verifier.py` | **launchpad short-circuit** (`LAUNCHPAD_CHAINS`, `LAUNCHPAD_SPECS`, `detect_launchpad_token` from `app.domains.scanner.modules._core`) + `app.databus.gmgn_provider` | — |
| `gas_trace.py` | backend RPC/free-solscan wiring (427 added lines) | — |
| `dev_reputation.py` | 87 added lines of backend wiring | — |
| `metadata_fingerprint.py` | 159 added lines (pumpfun metadata path) | — |
| `block_zero_sniper.py` | 63 added lines | — |
| remainder (9 files) | differ only by import source + formatting + type annotations | — |

**Correction to the audit.** `DRIFT-AUDIT-SCANNER-BOT.md` records `gas_trace.py`
and `static_analyzer.py` as "0 importers — DEAD". That is **not** correct: both
are imported by *relative* imports that an absolute-path search misses:

```
app/domains/scanners/__init__.py:                     from .gas_trace import GasTraceAnalyzer, GasTraceReport, run_gas_trace_analysis
app/domains/scanners/__init__.py:                     from .static_analyzer import StaticAnalysisReport, StaticAnalyzer
app/domains/scanners/sentinel_pipeline/modules.py:    from ..gas_trace import GasTraceAnalyzer
app/domains/scanners/sentinel_pipeline/modules.py:    from ..static_analyzer import StaticAnalyzer
```

Both are live SENTINEL modules (`_gas_trace`, `_static_analyzer` singletons,
`gas_trace` at risk weight 0.06). **Neither was deleted.** Deleting them would
have broken the sentinel pipeline.

## 4 · How to convert one file (the safe procedure)

1. Diff the backend copy against the canonical module; read **both** directions.
2. If the backend copy has backend-only behaviour, **port it upstream first**
   (to `rugmunch_scanner/detectors/`), rebuild the vendored wheel, bump the pin.
   Only then does the adapter lose nothing.
3. Replace the file with a THIN ADAPTER re-exporting the canonical names
   (copy the shape of `proxy_detector.py`).
4. Delete its line from `tests/scanner_adapter_baseline.txt` — the ratchet must
   tighten in the same commit.
5. Run the affected importer tests (see §5).

## 5 · Verification commands

```bash
# the gate (new drift fails here)
python -m pytest tests/test_scanner_adapter_gate.py tests/test_scanner_adapter_gate_fixture.py -q

# who imports a detector before you touch it - RELATIVE imports included
rg -n '^\s*(from|import).*\b<module>\b' app/ --glob '*.py'
```

## 6 · Current counts (shrink-only)

| measure | 2026-12-13 |
|---|---|
| shared filenames | 31 |
| byte-identical | 0 |
| thin adapters | 6 |
| full copies | 25 |
| deleted as dead | **0** (the two claimed-dead both have importers) |

Converted copies must delete their baseline entry; the gate fails if the entry
outlives the copy.
