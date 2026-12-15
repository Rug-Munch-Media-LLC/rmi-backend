"""Private ClickHouse, address and chain helpers shared by entity-labeling audits."""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_PREFIXED_EVM_RE = re.compile(r"^[a-z0-9]+_(0x[0-9a-fA-F]{40})$")
_FALLBACK_CHAINS = {
    "btc": "bitcoin",
    "xbt": "bitcoin",
    "bitcoin": "bitcoin",
    "eth": "ethereum",
    "ethereum": "ethereum",
    "bnb": "bsc",
    "bsc": "bsc",
    "sol": "solana",
    "solana": "solana",
    "hype": "hyperliquid",
    "hyperliquid": "hyperliquid",
    "trx": "tron",
    "tron": "tron",
    "ltc": "litecoin",
    "xmr": "monero",
    "dash": "dash",
    "zec": "zcash",
    "bch": "bitcoin_cash",
    "doge": "dogecoin",
    "btg": "bitcoin_gold",
    "xvg": "verge",
}

INFRA_ENTITY_TYPES = ("exchange", "dex", "bridge")
INFRA_LABEL_TYPES = (
    "cex_deposit",
    "cex_hot_wallet",
    "cex_deposit_wallet",
    "cex_wallet",
    "dex_router",
    "dex_pool",
    "bridge_contract",
)
INFRA_CLASSES = (
    "exchange",
    "cex",
    "cex_hot_wallet",
    "cex_deposit",
    "cex_deposit_wallet",
    "dex",
    "dex_router",
    "dex_pool",
    "amm",
    "router",
    "bridge",
    "bridge_contract",
)
RISK_ENTITY_TYPES = ("malicious", "sanctioned", "scam")
RISK_LABEL_TYPES = (
    "malicious",
    "scam",
    "sanctioned",
    "sanctions",
    "state_actor",
    "phishing",
    "exploiter",
)
RISK_CLASSES = (
    "malicious",
    "sanctioned",
    "scam",
    "phishing",
    "mixer",
    "dprk_state_actor",
    "iran_irgc",
    "russia_sanctioned",
    "pig_butchering_network",
    "criminal_organization",
)
ACTOR_CLASSES = (
    "dprk_state_actor",
    "iran_irgc",
    "russia_sanctioned",
    "pig_butchering_network",
    "criminal_organization",
)
_EVM_CHAINS = (
    "ethereum",
    "bsc",
    "arbitrum",
    "polygon",
    "base",
    "optimism",
    "avalanche",
    "worldchain",
    "celo",
)


def _rows(ch: Any, sql: str) -> list[Any]:
    """Run a SELECT and return rows for both clickhouse-connect and -driver clients."""
    if hasattr(ch, "query"):
        result = ch.query(sql)
        return list(result.result_rows) if result else []
    return list(ch.execute(sql))


def _scalar(ch: Any, sql: str) -> int:
    rows = _rows(ch, sql)
    if not rows or rows[0] is None:
        return 0
    value = rows[0][0] if isinstance(rows[0], (tuple, list)) else rows[0]
    return int(value or 0)


def _sql_literal(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_sql_literal(v) for v in value) + "]"
    return "'" + str(value).replace("'", "''") + "'"


def _sql_row(row: tuple[Any, ...]) -> str:
    return "(" + ", ".join(_sql_literal(v) for v in row) + ")"


def _insert_rows(
    ch: Any, table: str, columns: list[str], rows: list[tuple[Any, ...]]
) -> int:
    """Insert rows into ClickHouse; returns the number of rows sent."""
    if not rows:
        return 0
    if hasattr(ch, "insert"):
        ch.insert(table, rows, column_names=columns)
        return len(rows)
    values = ", ".join(_sql_row(row) for row in rows)
    sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES " + values
    ch.execute(sql)
    return len(rows)


def _chain_aliases(ch: Any) -> dict[str, str]:
    """Load the canonical chain alias map; fall back to the documented set."""
    try:
        rows = _rows(ch, "SELECT alias, canonical FROM wallet_memory.chain_alias")
    except Exception:  # driver errors vary; fallback map is intentional
        logger.warning(
            "chain_alias table unavailable; using fallback map", exc_info=True
        )
        rows = []
    mapping = dict(_FALLBACK_CHAINS)
    for alias, canonical in rows:
        if alias and canonical:
            mapping[str(alias).lower()] = str(canonical).lower()
    return mapping


def _norm_chain(chain: str, aliases: dict[str, str]) -> str:
    key = (chain or "").strip().lower()
    return aliases.get(key, key)


def _evm_or_btc(raw: str) -> str:
    if _EVM_RE.match(raw):
        return "ethereum"
    if raw.startswith(("bc1", "1", "3")):
        return "bitcoin"
    return ""


def _shape_chain(raw: str) -> str:
    if raw.startswith("T") and len(raw) == 34:
        return "tron"
    if len(raw) >= 90:
        return "monero"
    return _evm_or_btc(raw)


def _infer_chain(address: str, chain: str) -> str:
    """Disambiguate token tickers (e.g. USDT) using the address shape when possible."""
    if chain not in ("", "usdt", "usdc"):
        return chain
    return _shape_chain(str(address).strip()) or chain


def _norm_address(address: str, chain: str, aliases: dict[str, str]) -> str:
    """Strip content prefixes and lowercase EVM addresses; preserve other chains."""
    raw = str(address).strip()
    match = _PREFIXED_EVM_RE.match(raw)
    if match:
        raw = match.group(1)
    canonical = _norm_chain(chain, aliases)
    if canonical in _EVM_CHAINS:
        return raw.lower() if _EVM_RE.match(raw) else raw
    if _EVM_RE.match(raw):
        return raw.lower()
    return raw


def _addr_key_sql(column: str) -> str:
    """SQL expression matching _norm_address case folding for EVM rows."""
    return f"if({column} LIKE '0x%', lowerUTF8({column}), {column})"


def _infra_sql(row: str = "") -> str:
    """SQL predicate for infrastructure rows (optional table alias)."""
    p = f"{row}." if row else ""
    et = ", ".join(f"'{v}'" for v in INFRA_ENTITY_TYPES)
    lt = ", ".join(f"'{v}'" for v in INFRA_LABEL_TYPES)
    lc = ", ".join(f"'{v}'" for v in INFRA_CLASSES)
    return f"({p}entity_type IN ({et}) OR {p}label_type IN ({lt}) OR {p}label_class IN ({lc}))"


def _risk_sql(row: str = "") -> str:
    """SQL predicate for risk/sanction rows (optional table alias)."""
    p = f"{row}." if row else ""
    et = ", ".join(f"'{v}'" for v in RISK_ENTITY_TYPES)
    lt = ", ".join(f"'{v}'" for v in RISK_LABEL_TYPES)
    lc = ", ".join(f"'{v}'" for v in RISK_CLASSES)
    return f"({p}entity_type IN ({et}) OR {p}label_type IN ({lt}) OR {p}label_class IN ({lc}))"


def _has_any(text: str, keys: tuple[str, ...]) -> bool:
    return any(key in text for key in keys)


def _is_dprk(name: str, joined: str) -> bool:
    return "DPRK" in joined or _has_any(
        name, ("LAZARUS", "SINBAD", "AMNOKGANG", "CHEIL CREDIT")
    )


def _is_iran(name: str, tokens: list[str]) -> bool:
    return any(
        token.startswith(("IRAN", "IRGC", "IFSR", "HRIT-IR")) for token in tokens
    ) or _has_any(name, ("ISLAMIC REVOLUTIONARY GUARD", "IRGC", "QODS"))


def _is_russia(name: str, tokens: list[str]) -> bool:
    return (
        any(
            token.startswith(("RUSSIA", "UKRAINE-EO13661", "CAATSA"))
            for token in tokens
        )
        or "RUSICH" in name
    )


def _fallback_actor(name: str, tokens: list[str]) -> str:
    if "XINBI" in name or _has_any(
        name, ("PRINCE GROUP", "CHEN, ZHI", "PIG BUTCHERING")
    ):
        return "pig_butchering_network"
    if "TCO" in tokens:
        return "criminal_organization"
    return "sanctioned"


def _classify_actor(name: str, program: str) -> str:
    """Classify an OFAC record into the most specific actor class, else 'sanctioned'."""
    upper_name = str(name).upper()
    upper_program = str(program).upper().replace("]", "")
    tokens = [t.strip() for t in upper_program.replace("[", " ").split() if t.strip()]
    joined = " ".join(tokens)
    if _is_dprk(upper_name, joined):
        return "dprk_state_actor"
    if _is_iran(upper_name, tokens):
        return "iran_irgc"
    if _is_russia(upper_name, tokens):
        return "russia_sanctioned"
    return _fallback_actor(upper_name, tokens)
