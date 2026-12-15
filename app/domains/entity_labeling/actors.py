"""Sanctions and actor-class coverage audit over sanctions_crypto and entity_labels."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ._ch import (
    ACTOR_CLASSES,
    _chain_aliases,
    _classify_actor,
    _infer_chain,
    _norm_address,
    _norm_chain,
    _rows,
)

__all__ = ["audit_actor_classes"]

_SANCTIONS_SQL = (
    "SELECT address, chain, name, program FROM wallet_memory.sanctions_crypto"
)
_LABELED_SQL = (
    "SELECT address, chain_id, label_class, entity_type FROM wallet_memory.entity_labels FINAL "
    "WHERE entity_type = 'sanctioned' OR label_type IN ('sanctioned', 'state_actor', 'sanctions') "
    "OR label_class IN ('dprk_state_actor', 'iran_irgc', 'russia_sanctioned', "
    "'pig_butchering_network', 'criminal_organization')"
)


def _index_labeled_rows(
    rows: list[Any], aliases: dict[str, str]
) -> tuple[set[str], Counter[str]]:
    known: set[str] = set()
    classes: Counter[str] = Counter()
    for address, chain_id, label_class, _entity_type in rows:
        known.add(_norm_address(str(address), str(chain_id), aliases))
        if label_class:
            classes[str(label_class)] += 1
    return known, classes


def _sanction_sample(
    address: Any, canonical: str, name: Any, program: Any, actor: str
) -> dict[str, str]:
    return {
        "address": str(address),
        "chain_id": canonical,
        "name": str(name),
        "program": str(program),
        "inferred_actor": actor,
    }


def _audit_sanctions(
    sanctions_rows: list[Any],
    known_addrs: set[str],
    aliases: dict[str, str],
    limit: int,
) -> tuple[Counter[str], Counter[str], list[dict[str, str]]]:
    classified: Counter[str] = Counter()
    missing_by_chain: Counter[str] = Counter()
    samples: list[dict[str, str]] = []
    for address, chain, name, program in sanctions_rows:
        canonical = _infer_chain(str(address), _norm_chain(str(chain), aliases))
        key = _norm_address(str(address), canonical, aliases)
        actor = _classify_actor(str(name), str(program))
        classified[actor] += 1
        if key in known_addrs:
            continue
        missing_by_chain[canonical] += 1
        if len(samples) < limit:
            samples.append(_sanction_sample(address, canonical, name, program, actor))
    return classified, missing_by_chain, samples


def _summarize(
    sanctions_rows: list[Any],
    classified: Counter[str],
    labeled_classes: Counter[str],
    missing_by_chain: Counter[str],
    samples: list[dict[str, str]],
) -> dict[str, Any]:
    generic = int(classified.get("sanctioned", 0)) + int(
        labeled_classes.get("sanctioned", 0)
    )
    actor_rows = sum(int(v) for k, v in labeled_classes.items() if k in ACTOR_CLASSES)
    return {
        "sanctions_crypto_rows": len(sanctions_rows),
        "classified_actor_counts": dict(classified),
        "entity_labels_by_label_class": dict(labeled_classes),
        "actor_class_label_rows": actor_rows,
        "generic_sanctioned_rows": generic,
        "missing_sanctioned_total": sum(missing_by_chain.values()),
        "missing_sanctioned_by_chain": dict(missing_by_chain),
        "missing_samples": samples,
    }


def audit_actor_classes(ch: Any, limit: int = 10) -> dict[str, Any]:
    """Measure actor-class coverage and missing sanctioned addresses per chain."""
    aliases = _chain_aliases(ch)
    sanctions_rows = _rows(ch, _SANCTIONS_SQL)
    labeled_rows = _rows(ch, _LABELED_SQL)
    known_addrs, labeled_classes = _index_labeled_rows(labeled_rows, aliases)
    classified, missing_by_chain, samples = _audit_sanctions(
        sanctions_rows, known_addrs, aliases, limit
    )
    return _summarize(
        sanctions_rows, classified, labeled_classes, missing_by_chain, samples
    )
