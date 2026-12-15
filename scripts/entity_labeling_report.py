#!/usr/bin/env python3
"""Run entity-labeling quality, exclusion, actor, dedupe and feedback audits."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.domains.entity_labeling.actors import audit_actor_classes
from app.domains.entity_labeling.dedupe import audit_dedupe
from app.domains.entity_labeling.exclusion import audit_exclusion_integrity
from app.domains.entity_labeling.feedback import promote_scan_feedback
from app.domains.entity_labeling.metrics import label_quality_metrics
from app.domains.entity_labeling.sources import audit_source_coverage
from app.domains.entity_labeling.whales import promote_whale_labels

__all__ = ["main"]


def _client() -> Any:
    import clickhouse_connect

    password = os.getenv("CLICKHOUSE_PASSWORD", os.getenv("CH_PASSWORD", ""))
    return clickhouse_connect.get_client(
        host=os.getenv("CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        username=os.getenv("CLICKHOUSE_USER", "rmi"),
        password=password,
        database="wallet_memory",
        connect_timeout=10,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply-feedback", action="store_true", help="Insert deduped feedback labels"
    )
    parser.add_argument(
        "--apply-whales",
        action="store_true",
        help="Insert deduped whale/insider/watched entity labels",
    )
    parser.add_argument("--min-confidence", type=float, default=0.7)
    parser.add_argument("--limit", type=int, default=5000)
    parser.add_argument("--json", action="store_true", help="Emit JSON only")
    args = parser.parse_args()

    ch = _client()
    report = {
        "quality": label_quality_metrics(ch),
        "exclusion": audit_exclusion_integrity(ch, limit=5),
        "actors": audit_actor_classes(ch, limit=5),
        "dedupe": audit_dedupe(ch, limit=5),
        "sources": audit_source_coverage(ch),
        "feedback": promote_scan_feedback(
            ch,
            apply=args.apply_feedback,
            min_confidence=args.min_confidence,
            limit=args.limit,
        ),
        "whales": promote_whale_labels(
            ch,
            apply=args.apply_whales,
            min_confidence=args.min_confidence,
            limit=args.limit,
        ),
    }
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
