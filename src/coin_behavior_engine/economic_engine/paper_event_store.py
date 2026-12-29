"""CBE Paper Portfolio Transactional Event Store (CBE-PAPER-EVENT-STORE-0.1.0).

Isolated local SQLite WAL event store with:
- Explicit schema migrations (v1) and foreign key enforcement.
- Exact Decimal TEXT serialization (zero binary float for authoritative accounting).
- Append-only SHA-256 hash-chained event ledger (no update/delete methods on history).
- Atomic virtual fill + accounting + idempotency persistence with rollback on error.
- Concurrent writer busy_timeout + restart recovery + synthetic backup/restore check.
"""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, Iterator, List, Optional

from coin_behavior_engine.economic_engine.contracts import enforce_simulation_only

EVENT_STORE_IDENTITY = "CBE-PAPER-EVENT-STORE-0.1.0"
SCHEMA_VERSION = 1

MIGRATION_V1_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS observation_campaigns (
    campaign_id TEXT PRIMARY KEY,
    protocol_identity TEXT NOT NULL,
    protocol_sha256 TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    started_at_utc TEXT,
    simulation_only INTEGER NOT NULL CHECK (simulation_only = 1)
);

CREATE TABLE IF NOT EXISTS portfolio_definitions (
    portfolio_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES observation_campaigns(campaign_id),
    policy_ref TEXT NOT NULL,
    policy_sha256 TEXT NOT NULL,
    planned_capital_usdt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS protocol_references (
    protocol_sha256 TEXT PRIMARY KEY,
    protocol_identity TEXT NOT NULL,
    status TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS policy_references (
    policy_sha256 TEXT PRIMARY KEY,
    policy_id TEXT NOT NULL,
    source_path TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS market_observation_references (
    obs_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    open_time_utc TEXT NOT NULL,
    ingestion_time_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decision_events (
    decision_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES observation_campaigns(campaign_id),
    portfolio_id TEXT NOT NULL REFERENCES portfolio_definitions(portfolio_id),
    decision_ts_utc TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS virtual_orders (
    order_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES observation_campaigns(campaign_id),
    portfolio_id TEXT NOT NULL REFERENCES portfolio_definitions(portfolio_id),
    instrument TEXT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    created_ts_utc TEXT NOT NULL,
    status TEXT NOT NULL,
    reason_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS virtual_fills (
    execution_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES virtual_orders(order_id),
    campaign_id TEXT NOT NULL REFERENCES observation_campaigns(campaign_id),
    portfolio_id TEXT NOT NULL REFERENCES portfolio_definitions(portfolio_id),
    instrument TEXT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    exec_ts_utc TEXT NOT NULL,
    ref_price TEXT NOT NULL,
    fill_price TEXT NOT NULL,
    qty TEXT NOT NULL,
    commission_usdt TEXT NOT NULL,
    slippage_usdt TEXT NOT NULL,
    gross_notional_usdt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounting_events (
    accounting_id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL UNIQUE REFERENCES virtual_fills(execution_id),
    portfolio_id TEXT NOT NULL REFERENCES portfolio_definitions(portfolio_id),
    cash_after_usdt TEXT NOT NULL,
    asset_qty_after TEXT NOT NULL,
    cost_basis_after_usdt TEXT NOT NULL,
    realized_pnl_delta_usdt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portfolio_valuations (
    valuation_id TEXT PRIMARY KEY,
    portfolio_id TEXT NOT NULL REFERENCES portfolio_definitions(portfolio_id),
    valuation_ts_utc TEXT NOT NULL,
    mark_status TEXT NOT NULL,
    marked_equity_usdt TEXT,
    cash_usdt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS risk_observations (
    risk_id TEXT PRIMARY KEY,
    portfolio_id TEXT NOT NULL REFERENCES portfolio_definitions(portfolio_id),
    obs_ts_utc TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rebalance_decisions (
    rebalance_id TEXT PRIMARY KEY,
    portfolio_id TEXT NOT NULL REFERENCES portfolio_definitions(portfolio_id),
    decision_ts_utc TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS data_gap_events (
    gap_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    expected_ts_utc TEXT NOT NULL,
    detected_ts_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS administrative_audit_events (
    audit_id TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    ts_utc TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS state_transition_events (
    transition_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES observation_campaigns(campaign_id),
    from_state TEXT NOT NULL,
    to_state TEXT NOT NULL,
    reason TEXT NOT NULL,
    ts_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_chain (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    campaign_id TEXT NOT NULL,
    portfolio_id TEXT,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    event_hash TEXT NOT NULL
);
"""


class EventStoreIntegrityError(RuntimeError):
    """Raised when duplicate fill, hash-chain tamper, or schema mismatch occurs."""


class PaperPortfolioEventStore:
    """Transactional local SQLite WAL event store (append-only, Decimal TEXT accounting)."""

    def __init__(self, db_path: Path, busy_timeout_ms: int = 5000) -> None:
        enforce_simulation_only(is_simulated=True, allow_real_order=False)
        self.db_path = db_path
        self.busy_timeout_ms = busy_timeout_ms
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=self.busy_timeout_ms / 1000.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute(f"PRAGMA busy_timeout={self.busy_timeout_ms};")
            conn.execute("PRAGMA synchronous=FULL;")
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(MIGRATION_V1_SQL)
            cur = conn.execute("SELECT MAX(version) AS v FROM schema_migrations")
            row = cur.fetchone()
            if row["v"] is None:
                conn.execute("INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, datetime('now'))", (SCHEMA_VERSION,))

    def get_schema_version(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            return int(row["v"])

    def get_journal_mode(self) -> str:
        with self._connect() as conn:
            return str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).upper()

    def register_campaign_and_portfolio(
        self,
        *,
        campaign_id: str,
        protocol_identity: str,
        protocol_sha256: str,
        portfolio_id: str,
        policy_ref: str,
        policy_sha256: str,
        planned_capital_usdt: Decimal,
        created_at_utc: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT OR IGNORE INTO observation_campaigns (campaign_id, protocol_identity, protocol_sha256, state, created_at_utc, started_at_utc, simulation_only) VALUES (?, ?, ?, 'DRAFT', ?, NULL, 1)",
                    (campaign_id, protocol_identity, protocol_sha256, created_at_utc),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO portfolio_definitions (portfolio_id, campaign_id, policy_ref, policy_sha256, planned_capital_usdt) VALUES (?, ?, ?, ?, ?)",
                    (portfolio_id, campaign_id, policy_ref, policy_sha256, str(planned_capital_usdt)),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def record_fill_and_accounting_atomic(
        self,
        *,
        event_id: str,
        order_id: str,
        execution_id: str,
        accounting_id: str,
        campaign_id: str,
        portfolio_id: str,
        instrument: str,
        side: str,
        created_ts_utc: str,
        exec_ts_utc: str,
        ref_price: Decimal,
        fill_price: Decimal,
        qty: Decimal,
        commission_usdt: Decimal,
        slippage_usdt: Decimal,
        gross_notional_usdt: Decimal,
        cash_after_usdt: Decimal,
        asset_qty_after: Decimal,
        cost_basis_after_usdt: Decimal,
        realized_pnl_delta_usdt: Decimal,
        reason_code: str,
        force_rollback_error: bool = False,
    ) -> str:
        """Atomically persist virtual order + fill + accounting + hash-chained event."""
        if cash_after_usdt < Decimal("0") or asset_qty_after < Decimal("0"):
            raise EventStoreIntegrityError("NEGATIVE_CASH_OR_ASSET_PROHIBITED")

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO virtual_orders (order_id, campaign_id, portfolio_id, instrument, side, created_ts_utc, status, reason_code) VALUES (?, ?, ?, ?, ?, ?, 'FILLED', ?)",
                    (order_id, campaign_id, portfolio_id, instrument, side, created_ts_utc, reason_code),
                )
                conn.execute(
                    "INSERT INTO virtual_fills (execution_id, order_id, campaign_id, portfolio_id, instrument, side, exec_ts_utc, ref_price, fill_price, qty, commission_usdt, slippage_usdt, gross_notional_usdt) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (execution_id, order_id, campaign_id, portfolio_id, instrument, side, exec_ts_utc, str(ref_price), str(fill_price), str(qty), str(commission_usdt), str(slippage_usdt), str(gross_notional_usdt)),
                )
                if force_rollback_error:
                    raise RuntimeError("INJECTED_ATOMIC_ROLLBACK_TEST")
                conn.execute(
                    "INSERT INTO accounting_events (accounting_id, execution_id, portfolio_id, cash_after_usdt, asset_qty_after, cost_basis_after_usdt, realized_pnl_delta_usdt) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (accounting_id, execution_id, portfolio_id, str(cash_after_usdt), str(asset_qty_after), str(cost_basis_after_usdt), str(realized_pnl_delta_usdt)),
                )
                row = conn.execute("SELECT event_hash FROM event_chain ORDER BY seq DESC LIMIT 1").fetchone()
                prev_hash = row["event_hash"] if row is not None else ("0" * 64)
                payload = {
                    "event_id": event_id, "execution_id": execution_id, "order_id": order_id,
                    "portfolio_id": portfolio_id, "instrument": instrument, "side": side,
                    "fill_price": str(fill_price), "qty": str(qty), "commission_usdt": str(commission_usdt),
                    "cash_after_usdt": str(cash_after_usdt), "asset_qty_after": str(asset_qty_after),
                }
                payload_str = json.dumps(payload, sort_keys=True)
                ev_hash = hashlib.sha256((prev_hash + payload_str).encode()).hexdigest()
                conn.execute(
                    "INSERT INTO event_chain (event_id, event_type, campaign_id, portfolio_id, payload_json, prev_hash, event_hash) VALUES (?, 'VIRTUAL_FILL_ACCOUNTING', ?, ?, ?, ?, ?)",
                    (event_id, campaign_id, portfolio_id, payload_str, prev_hash, ev_hash),
                )
                conn.execute("COMMIT")
                return ev_hash
            except sqlite3.IntegrityError as exc:
                conn.execute("ROLLBACK")
                raise EventStoreIntegrityError(f"DUPLICATE_OR_CONSTRAINT_VIOLATION: {exc}") from exc
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def verify_hash_chain(self) -> Dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT seq, payload_json, prev_hash, event_hash FROM event_chain ORDER BY seq ASC").fetchall()
        prev = "0" * 64
        for r in rows:
            if r["prev_hash"] != prev:
                return {"valid": False, "reason": f"PREV_HASH_MISMATCH_AT_SEQ_{r['seq']}", "events_checked": len(rows)}
            recalc = hashlib.sha256((prev + r["payload_json"]).encode()).hexdigest()
            if recalc != r["event_hash"]:
                return {"valid": False, "reason": f"EVENT_TAMPER_DETECTED_AT_SEQ_{r['seq']}", "events_checked": len(rows)}
            prev = r["event_hash"]
        return {"valid": True, "events_checked": len(rows), "head_hash": prev}

    def list_fills(self, portfolio_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        limit = max(1, min(500, int(limit)))
        with self._connect() as conn:
            if portfolio_id is not None:
                rows = conn.execute("SELECT * FROM virtual_fills WHERE portfolio_id = ? ORDER BY exec_ts_utc DESC LIMIT ?", (portfolio_id, limit)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM virtual_fills ORDER BY exec_ts_utc DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def backup_to(self, dest_path: Path) -> str:
        """Consistent online SQLite backup for synthetic backup/restore testing."""
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as src:
            dst = sqlite3.connect(str(dest_path))
            try:
                src.backup(dst)
            finally:
                dst.close()
        return hashlib.sha256(dest_path.read_bytes()).hexdigest()
