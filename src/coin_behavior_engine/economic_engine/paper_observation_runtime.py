"""CBE Production Paper Observation Runtime Engine (CBE-PAPER-OBSERVATION-RUNTIME-1.0.0).

Resolves P0-S72-01 by connecting existing verified components:
  - paper_event_store.py (SQLite WAL + hash-chained atomic accounting)
  - timestamped_quote_adapter.py (17 approved execution params + bounded public quote contract)
  - local_persistence_governance.py (5 finalized protocol rules: ROUND_DOWN, failed init, valuation, etc.)
  - paper_engine_v2.py (scientific isolation path guard + 169h Portfolio F warmup validation)

Default state is strictly INACTIVE. Activation is conditional and fail-closed.
REAL_TRADING_ENABLED is permanently False. Never holds SQLite write locks during network quote acquisition.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from coin_behavior_engine.economic_engine.contracts import (
    REAL_TRADING_ENABLED,
    SIMULATION_ONLY,
    enforce_simulation_only,
)
from coin_behavior_engine.economic_engine.local_persistence_governance import (
    VERIFIED_INSTRUMENT_SPECS,
    evaluate_initial_allocation_v5,
    evaluate_portfolio_valuation_v5,
    quantize_order_quantity_v5,
)
from coin_behavior_engine.economic_engine.paper_engine_v2 import (
    PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES,
    REAL_EXECUTION_ALLOWED,
    enforce_scientific_isolation_path,
    validate_portfolio_f_warmup,
)
from coin_behavior_engine.economic_engine.paper_event_store import (
    EventStoreIntegrityError,
    PaperPortfolioEventStore,
)
from coin_behavior_engine.economic_engine.prospective_statistical_evaluator import (
    evaluate_portfolio_b_failed_initial_acquisition,
)
from coin_behavior_engine.economic_engine.timestamped_quote_adapter import (
    APPROVED_EXECUTION_PARAMETERS_17,
)

PAPER_RUNTIME_IDENTITY = "CBE-PAPER-OBSERVATION-RUNTIME-1.0.0"
OBSERVATION_DURATION_HOURS = 4320
REVIEW_INTERVAL_HOURS = 168
DEADBAND_ABSOLUTE = Decimal("0.05")
INITIAL_CAPITAL_PER_PORTFOLIO = Decimal("10000")
TOTAL_INITIAL_CAPITAL = Decimal("60000")
COMMISSION_RATE = Decimal("0.001")  # 10 bps
SLIPPAGE_RATE = Decimal("0.0005")  # 5 bps additional modeled adverse slippage
MIN_NOTIONAL_USDT = Decimal("10")
MAX_SPREAD_BPS = Decimal("50")
MAX_QUOTE_AGE_MS = 5000
MAX_DECISION_TO_ACQUISITION_DELAY_MS = 30000
MAX_EXECUTION_ELIGIBILITY_WINDOW_MS = 60000
MAX_CLOCK_UNCERTAINTY_MS = 2000
PORTFOLIO_F_MAX_SINGLE_RISKY_WEIGHT = Decimal("0.25")
PORTFOLIO_F_RESERVE_WEIGHT = Decimal("0.50")

SIX_PORTFOLIOS: Tuple[Dict[str, Any], ...] = (
    {"id": "PORTFOLIO_A_CASH_CONTROL", "policy_ref": "B0_CASH", "rebalance": False, "static_weights": {"USDT": Decimal("1.0")}},
    {"id": "PORTFOLIO_B_BTC_CONTROL", "policy_ref": "B1_BUY_AND_HOLD", "rebalance": False, "static_weights": {"BTCUSDT": Decimal("1.0")}},
    {"id": "PORTFOLIO_C_BALANCED_BTC", "policy_ref": "P0_BTC_CASH_REFERENCE", "rebalance": True, "static_weights": {"BTCUSDT": Decimal("0.50"), "USDT": Decimal("0.50")}},
    {"id": "PORTFOLIO_D_HIGHER_BTC_EXPOSURE", "policy_ref": "R20_BTC_80_RESERVE_20", "rebalance": True, "static_weights": {"BTCUSDT": Decimal("0.80"), "USDT": Decimal("0.20")}},
    {"id": "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET", "policy_ref": "P1_MULTI_ASSET_EQUAL_WEIGHT", "rebalance": True, "static_weights": {"BTCUSDT": Decimal("0.20"), "ETHUSDT": Decimal("0.20"), "SOLUSDT": Decimal("0.20"), "BNBUSDT": Decimal("0.20"), "USDT": Decimal("0.20")}},
    {"id": "PORTFOLIO_F_CONSERVATIVE_MULTI_ASSET", "policy_ref": "P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "rebalance": True, "static_weights": None},
)

RISKY_ASSETS: Tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")


class PaperRuntimeError(RuntimeError):
    """Raised fail-closed on governance, activation, binding, or integrity violations."""


@dataclass(frozen=True)
class BoundedPublicQuote:
    symbol: str
    bid: Decimal
    ask: Decimal
    bid_qty: Decimal
    ask_qty: Decimal
    exchange_event_ms: int
    local_receipt_ms: int
    book_sync_age_ms: int = 100
    clock_uncertainty_ms: int = 50


RUNTIME_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runtime_campaigns (
    campaign_id TEXT PRIMARY KEY,
    lifecycle_state TEXT NOT NULL,
    protocol_identity TEXT NOT NULL,
    protocol_sha256 TEXT NOT NULL,
    formal_lock_id TEXT NOT NULL,
    binding_manifest_sha256 TEXT NOT NULL,
    operator_authorization_id TEXT NOT NULL,
    observation_start_utc TEXT NOT NULL,
    observation_end_utc TEXT NOT NULL,
    next_scheduled_review_utc TEXT NOT NULL,
    initial_allocation_status TEXT NOT NULL DEFAULT 'PENDING',
    portfolio_b_init_failed INTEGER NOT NULL DEFAULT 0,
    integrity_status TEXT NOT NULL DEFAULT 'OK',
    created_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runtime_ledgers (
    campaign_id TEXT NOT NULL,
    portfolio_id TEXT NOT NULL,
    cash_usdt TEXT NOT NULL,
    holdings_json TEXT NOT NULL,
    cost_basis_json TEXT NOT NULL,
    realized_pnl_usdt TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL,
    PRIMARY KEY (campaign_id, portfolio_id)
);

CREATE TABLE IF NOT EXISTS runtime_reviews (
    review_key TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL,
    portfolio_id TEXT NOT NULL,
    review_ts_utc TEXT NOT NULL,
    review_index INTEGER NOT NULL,
    status TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runtime_valuations (
    valuation_key TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL,
    portfolio_id TEXT NOT NULL,
    valuation_date_utc TEXT NOT NULL,
    valuation_ts_utc TEXT NOT NULL,
    valuation_status TEXT NOT NULL,
    nav_usdt TEXT,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runtime_incidents (
    incident_id TEXT PRIMARY KEY,
    campaign_id TEXT,
    severity TEXT NOT NULL,
    code TEXT NOT NULL,
    message TEXT NOT NULL,
    occurred_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runtime_scheduler_state (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    scheduler_identity TEXT NOT NULL,
    owner_pid INTEGER NOT NULL,
    status TEXT NOT NULL,
    last_heartbeat_utc TEXT NOT NULL,
    last_cycle_status TEXT NOT NULL,
    cycle_count INTEGER NOT NULL DEFAULT 0,
    next_scheduled_review_utc TEXT,
    last_valuation_date_utc TEXT,
    updated_at_utc TEXT NOT NULL
);
"""


def _parse_utc(ts: str) -> datetime:
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def _fmt_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_ms(dt: datetime) -> int:
    return int(dt.astimezone(timezone.utc).timestamp() * 1000)


def compute_p4_causal_weights(candles_by_asset: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Decimal]:
    """Compute exact P4 conservative inverse-volatility weights (50% USDT reserve, 50% risky, 25% cap)."""
    warmup = validate_portfolio_f_warmup(candles_by_asset)
    if not warmup.get("ready"):
        raise PaperRuntimeError(f"PORTFOLIO_F_WARMUP_NOT_READY:{warmup.get('reason')}")
    inv_vols: Dict[str, float] = {}
    for sym in RISKY_ASSETS:
        tail = sorted(candles_by_asset[sym], key=lambda r: r["open_time_ms"])[-PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES:]
        closes = [float(r["close"]) for r in tail]
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
        mean_r = sum(rets) / len(rets)
        var_r = sum((r - mean_r) ** 2 for r in rets) / max(len(rets) - 1, 1)
        vol = math.sqrt(max(var_r, 1e-18))
        inv_vols[sym] = 1.0 / vol

    # Normalize to 0.50 risky budget with iterative 0.25 cap redistribution
    budget = Decimal("0.50")
    cap = PORTFOLIO_F_MAX_SINGLE_RISKY_WEIGHT
    weights: Dict[str, Decimal] = {}
    remaining_syms = list(RISKY_ASSETS)
    remaining_budget = budget
    while remaining_syms:
        total_iv = sum(inv_vols[s] for s in remaining_syms)
        capped_any = False
        next_rem: List[str] = []
        for s in remaining_syms:
            raw_w = remaining_budget * Decimal(str(inv_vols[s] / total_iv))
            if raw_w > cap:
                weights[s] = cap
                remaining_budget -= cap
                capped_any = True
            else:
                next_rem.append(s)
        if not capped_any:
            for s in next_rem:
                weights[s] = (remaining_budget * Decimal(str(inv_vols[s] / total_iv))).quantize(Decimal("0.000001"))
            break
        remaining_syms = next_rem
    weights["USDT"] = PORTFOLIO_F_RESERVE_WEIGHT
    return weights


def validate_bounded_quote(
    *,
    quote: Optional[BoundedPublicQuote],
    symbol: str,
    side: str,
    requested_qty: Decimal,
    decision_ms: int,
    now_ms: int,
) -> Dict[str, Any]:
    """Enforce all 17 approved execution parameters fail-closed on a post-decision quote."""
    enforce_simulation_only(is_simulated=True, allow_real_order=False)
    if quote is None:
        return {"eligible": False, "reason": "MISSING_EXECUTION_QUOTE"}
    if quote.symbol != symbol:
        return {"eligible": False, "reason": "QUOTE_SYMBOL_MISMATCH"}
    if quote.bid <= Decimal("0") or quote.ask <= Decimal("0") or quote.bid >= quote.ask:
        return {"eligible": False, "reason": "INVALID_OR_CROSSED_QUOTE"}
    if quote.clock_uncertainty_ms > MAX_CLOCK_UNCERTAINTY_MS:
        return {"eligible": False, "reason": "CLOCK_UNCERTAINTY_EXCEEDED"}
    if quote.book_sync_age_ms > int(APPROVED_EXECUTION_PARAMETERS_17["max_book_sync_age_ms"]):
        return {"eligible": False, "reason": "BOOK_SYNC_AGE_EXCEEDED"}
    # Post-decision causality
    if quote.local_receipt_ms < decision_ms - MAX_CLOCK_UNCERTAINTY_MS:
        return {"eligible": False, "reason": "PRE_DECISION_QUOTE_REJECTED"}
    if (quote.local_receipt_ms - decision_ms) > MAX_DECISION_TO_ACQUISITION_DELAY_MS:
        return {"eligible": False, "reason": "DECISION_TO_ACQUISITION_DELAY_EXCEEDED"}
    if (now_ms - decision_ms) > MAX_EXECUTION_ELIGIBILITY_WINDOW_MS:
        return {"eligible": False, "reason": "EXECUTION_WINDOW_EXCEEDED"}
    if (now_ms - quote.local_receipt_ms) > MAX_QUOTE_AGE_MS:
        return {"eligible": False, "reason": "STALE_QUOTE_REJECTED"}

    mid = (quote.bid + quote.ask) / Decimal("2")
    spread_bps = ((quote.ask - quote.bid) / mid) * Decimal("10000")
    if spread_bps > MAX_SPREAD_BPS:
        return {"eligible": False, "reason": "SPREAD_EXCEEDED_50_BPS", "spread_bps": str(spread_bps)}

    displayed_qty = quote.ask_qty if side == "BUY" else quote.bid_qty
    if requested_qty > displayed_qty:
        return {"eligible": False, "reason": "INSUFFICIENT_DISPLAYED_LIQUIDITY"}

    ref_price = quote.ask if side == "BUY" else quote.bid
    fill_price = ref_price * (Decimal("1") + SLIPPAGE_RATE) if side == "BUY" else ref_price * (Decimal("1") - SLIPPAGE_RATE)
    return {
        "eligible": True,
        "symbol": symbol,
        "side": side,
        "ref_price": ref_price,
        "fill_price": fill_price,
        "spread_bps": spread_bps,
        "slippage_rate": SLIPPAGE_RATE,
        "commission_rate": COMMISSION_RATE,
    }


class PaperObservationRuntime:
    """Production-capable, fail-closed, restart-safe paper observation orchestrator."""

    identity = PAPER_RUNTIME_IDENTITY

    def __init__(self, db_path: Path) -> None:
        enforce_scientific_isolation_path(str(db_path))
        self.db_path = Path(db_path)
        self.store = PaperPortfolioEventStore(self.db_path)
        self._init_runtime_tables()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA synchronous=FULL;")
        return conn

    def _init_runtime_tables(self) -> None:
        with self._connect() as conn:
            conn.executescript(RUNTIME_SCHEMA_SQL)

    # --- Governance & Lock Validators (Fail-Closed) ---

    @staticmethod
    def validate_activation_prerequisites(
        *,
        protocol_path: Path,
        expected_protocol_sha256: str,
        formal_lock: Dict[str, Any],
        binding_manifest: Dict[str, Any],
        operator_auth: Dict[str, Any],
        verify_binding_files_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Validate formal lock, protocol bytes, implementation bindings, and operator authorization."""
        if REAL_TRADING_ENABLED or REAL_EXECUTION_ALLOWED or not SIMULATION_ONLY:
            raise PaperRuntimeError("SIMULATION_ONLY_INVARIANT_VIOLATED")
        if not operator_auth.get("activation_authorized") is True or not operator_auth.get("authorization_id"):
            raise PaperRuntimeError("OPERATOR_ACTIVATION_AUTHORIZATION_MISSING_OR_DENIED")
        if formal_lock.get("protocol_locked") is not True or not formal_lock.get("formal_protocol_lock_id"):
            raise PaperRuntimeError("FORMAL_PROTOCOL_LOCK_INVALID_OR_MISSING")
        if not protocol_path.exists():
            raise PaperRuntimeError("PROTOCOL_FILE_NOT_FOUND")
        actual_sha = hashlib.sha256(protocol_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if actual_sha != expected_protocol_sha256 or formal_lock.get("protocol_sha256") != actual_sha:
            raise PaperRuntimeError(f"PROTOCOL_SHA256_MISMATCH:{actual_sha}")
        if binding_manifest.get("self_referential") is not False or not binding_manifest.get("files"):
            raise PaperRuntimeError("IMPLEMENTATION_BINDING_MANIFEST_INVALID")
        if verify_binding_files_root is not None:
            for entry in binding_manifest["files"]:
                fp = verify_binding_files_root / entry["path"]
                if not fp.exists():
                    raise PaperRuntimeError(f"BOUND_FILE_MISSING:{entry['path']}")
                fh = hashlib.sha256(fp.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                if fh != entry["file_content_lf_sha256"]:
                    raise PaperRuntimeError(f"BOUND_FILE_HASH_MISMATCH:{entry['path']}")
        return {
            "valid": True,
            "protocol_sha256": actual_sha,
            "formal_lock_id": formal_lock["formal_protocol_lock_id"],
            "authorization_id": operator_auth["authorization_id"],
            "binding_manifest_sha256": hashlib.sha256(
                json.dumps(binding_manifest, sort_keys=True).encode("utf-8")
            ).hexdigest(),
        }

    # --- Campaign Activation (Single-Campaign, Atomic, Fail-Closed) ---

    def activate_campaign(
        self,
        *,
        campaign_id: str,
        now_utc: datetime,
        protocol_identity: str,
        protocol_path: Path,
        expected_protocol_sha256: str,
        formal_lock: Dict[str, Any],
        binding_manifest: Dict[str, Any],
        operator_auth: Dict[str, Any],
        verify_binding_files_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Atomically create ONE active campaign and initialize six isolated 10,000 USDT ledgers."""
        prereq = self.validate_activation_prerequisites(
            protocol_path=protocol_path,
            expected_protocol_sha256=expected_protocol_sha256,
            formal_lock=formal_lock,
            binding_manifest=binding_manifest,
            operator_auth=operator_auth,
            verify_binding_files_root=verify_binding_files_root,
        )
        start_str = _fmt_utc(now_utc)
        end_str = _fmt_utc(now_utc + timedelta(hours=OBSERVATION_DURATION_HOURS))
        next_review_str = _fmt_utc(now_utc + timedelta(hours=REVIEW_INTERVAL_HOURS))

        lock_file = self.db_path.parent / f".{self.db_path.name}.activate.lock"
        try:
            fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
            os.close(fd)
        except FileExistsError as exc:
            raise PaperRuntimeError("CONCURRENT_ACTIVATION_LOCK_ACTIVE") from exc

        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    existing = conn.execute("SELECT campaign_id FROM runtime_campaigns LIMIT 1").fetchone()
                    if existing is not None:
                        raise PaperRuntimeError(f"DUPLICATE_CAMPAIGN_REJECTED:{existing['campaign_id']}")

                    conn.execute(
                        """INSERT INTO runtime_campaigns (
                            campaign_id, lifecycle_state, protocol_identity, protocol_sha256,
                            formal_lock_id, binding_manifest_sha256, operator_authorization_id,
                            observation_start_utc, observation_end_utc, next_scheduled_review_utc,
                            initial_allocation_status, portfolio_b_init_failed, integrity_status,
                            created_at_utc, updated_at_utc
                        ) VALUES (?, 'ACTIVE', ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 0, 'OK', ?, ?)""",
                        (
                            campaign_id, protocol_identity, prereq["protocol_sha256"],
                            prereq["formal_lock_id"], prereq["binding_manifest_sha256"],
                            prereq["authorization_id"], start_str, end_str, next_review_str,
                            start_str, start_str,
                        ),
                    )
                    conn.execute(
                        "INSERT INTO observation_campaigns (campaign_id, protocol_identity, protocol_sha256, state, created_at_utc, started_at_utc, simulation_only) VALUES (?, ?, ?, 'ACTIVE', ?, ?, 1)",
                        (campaign_id, protocol_identity, prereq["protocol_sha256"], start_str, start_str),
                    )
                    for p in SIX_PORTFOLIOS:
                        conn.execute(
                            "INSERT INTO portfolio_definitions (portfolio_id, campaign_id, policy_ref, policy_sha256, planned_capital_usdt) VALUES (?, ?, ?, ?, ?)",
                            (p["id"], campaign_id, p["policy_ref"], prereq["binding_manifest_sha256"], str(INITIAL_CAPITAL_PER_PORTFOLIO)),
                        )
                        conn.execute(
                            "INSERT INTO runtime_ledgers (campaign_id, portfolio_id, cash_usdt, holdings_json, cost_basis_json, realized_pnl_usdt, updated_at_utc) VALUES (?, ?, ?, ?, ?, '0', ?)",
                            (campaign_id, p["id"], str(INITIAL_CAPITAL_PER_PORTFOLIO), "{}", "{}", start_str),
                        )
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise
        finally:
            lock_file.unlink(missing_ok=True)

        return {
            "campaign_id": campaign_id,
            "lifecycle_state": "ACTIVE",
            "observation_start_utc": start_str,
            "observation_end_utc": end_str,
            "next_scheduled_review_utc": next_review_str,
            "portfolios_initialized": len(SIX_PORTFOLIOS),
            "total_initial_capital_usdt": str(TOTAL_INITIAL_CAPITAL),
        }

    # --- Ledger Helpers ---

    def _get_campaign(self) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runtime_campaigns LIMIT 1").fetchone()
            return dict(row) if row is not None else None

    def _get_ledger(self, campaign_id: str, portfolio_id: str) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM runtime_ledgers WHERE campaign_id = ? AND portfolio_id = ?",
                (campaign_id, portfolio_id),
            ).fetchone()
            if row is None:
                raise PaperRuntimeError(f"LEDGER_NOT_FOUND:{portfolio_id}")
            return {
                "cash_usdt": Decimal(row["cash_usdt"]),
                "holdings": {k: Decimal(v) for k, v in json.loads(row["holdings_json"]).items()},
                "cost_basis": {k: Decimal(v) for k, v in json.loads(row["cost_basis_json"]).items()},
                "realized_pnl_usdt": Decimal(row["realized_pnl_usdt"]),
            }

    def _record_incident(self, campaign_id: Optional[str], severity: str, code: str, message: str, now_utc: datetime) -> None:
        ts = _fmt_utc(now_utc)
        iid = f"INC-{hashlib.sha256(f'{campaign_id}:{code}:{ts}:{message}'.encode()).hexdigest()[:12]}"
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO runtime_incidents (incident_id, campaign_id, severity, code, message, occurred_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                (iid, campaign_id, severity, code, message, ts),
            )

    def pause_for_integrity_failure(self, campaign_id: str, reason: str, now_utc: datetime) -> Dict[str, Any]:
        ts = _fmt_utc(now_utc)
        with self._connect() as conn:
            conn.execute(
                "UPDATE runtime_campaigns SET lifecycle_state = 'INTEGRITY_REVIEW_REQUIRED', integrity_status = ?, updated_at_utc = ? WHERE campaign_id = ?",
                (reason, ts, campaign_id),
            )
        self._record_incident(campaign_id, "CRITICAL", "INTEGRITY_FAILURE", reason, now_utc)
        return {"campaign_id": campaign_id, "lifecycle_state": "INTEGRITY_REVIEW_REQUIRED", "reason": reason}

    # --- Causal Initial Allocation (Network Quote Acquisition Outside SQLite Write Locks!) ---

    def execute_initial_allocation(
        self,
        *,
        now_utc: datetime,
        quote_provider: Callable[[str, int], Optional[BoundedPublicQuote]],
        candles_by_asset: Dict[str, List[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        """Execute causal initial allocation across Portfolios B–F (A stays 100% cash)."""
        camp = self._get_campaign()
        if camp is None:
            raise PaperRuntimeError("NO_ACTIVE_CAMPAIGN")
        if camp["lifecycle_state"] != "ACTIVE":
            raise PaperRuntimeError(f"CAMPAIGN_NOT_ACTIVE:{camp['lifecycle_state']}")
        if camp["initial_allocation_status"] != "PENDING":
            raise PaperRuntimeError(f"DUPLICATE_INITIAL_ALLOCATION_REJECTED:{camp['initial_allocation_status']}")
        if now_utc >= _parse_utc(camp["observation_end_utc"]):
            raise PaperRuntimeError("OBSERVATION_WINDOW_EXPIRED")

        cid = camp["campaign_id"]
        decision_ts = _fmt_utc(now_utc)
        decision_ms = _utc_ms(now_utc)

        # 1. Compute P4 causal weights BEFORE quote acquisition
        p4_weights = compute_p4_causal_weights(candles_by_asset)

        # 2. Persist initial causal decision events BEFORE acquiring any quotes
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for p in SIX_PORTFOLIOS:
                    dec_id = f"INIT-DEC-{cid}-{p['id']}"
                    conn.execute(
                        "INSERT INTO decision_events (decision_id, campaign_id, portfolio_id, decision_ts_utc, reason_code, payload_json) VALUES (?, ?, ?, ?, 'INITIAL_ALLOCATION', ?)",
                        (dec_id, cid, p["id"], decision_ts, json.dumps({"portfolio_id": p["id"], "decision_ms": decision_ms})),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        # 3. Acquire common eligible public quotes OUTSIDE any SQLite write transaction (Rule #10: common quote reuse)
        common_quotes: Dict[str, Optional[BoundedPublicQuote]] = {}
        for sym in RISKY_ASSETS:
            common_quotes[sym] = quote_provider(sym, decision_ms)

        # 4. Execute simulated buys per portfolio with strict Decimal ROUND_DOWN & fee-inclusive cash check
        summary: Dict[str, Any] = {}
        any_failed = False
        b_failed = False
        for p in SIX_PORTFOLIOS:
            pid = p["id"]
            if pid == "PORTFOLIO_A_CASH_CONTROL":
                summary[pid] = {"status": "CASH_CONTROL_NO_TRADES"}
                continue

            weights = p["static_weights"] if p["static_weights"] is not None else p4_weights
            ledger = self._get_ledger(cid, pid)
            intended_legs: List[Dict[str, Any]] = []
            executed_legs: List[Dict[str, Any]] = []
            failed_legs: List[Dict[str, Any]] = []

            for sym in RISKY_ASSETS:
                w = weights.get(sym, Decimal("0"))
                if w <= Decimal("0"):
                    continue
                target_notional = INITIAL_CAPITAL_PER_PORTFOLIO * w
                intended_legs.append({"instrument": sym, "target_notional": str(target_notional)})
                q = common_quotes.get(sym)
                if q is None or q.ask <= Decimal("0"):
                    failed_legs.append({"instrument": sym, "reason": "MISSING_EXECUTION_QUOTE"})
                    any_failed = True
                    continue

                est_fill = q.ask * (Decimal("1") + SLIPPAGE_RATE)
                raw_qty = target_notional / est_fill
                qres = quantize_order_quantity_v5(
                    instrument=sym,
                    raw_qty=raw_qty,
                    execution_price=est_fill,
                    available_cash_usdt=ledger["cash_usdt"],
                    commission_rate=COMMISSION_RATE,
                    side="BUY",
                )
                if not qres["eligible"]:
                    failed_legs.append({"instrument": sym, "reason": qres["reason"]})
                    any_failed = True
                    continue

                qty = Decimal(qres["rounded_qty"])
                vquote = validate_bounded_quote(
                    quote=q,
                    symbol=sym,
                    side="BUY",
                    requested_qty=qty,
                    decision_ms=decision_ms,
                    now_ms=_utc_ms(now_utc),
                )
                if not vquote["eligible"]:
                    failed_legs.append({"instrument": sym, "reason": vquote["reason"]})
                    any_failed = True
                    continue

                fill_price: Decimal = vquote["fill_price"]
                gross_notional = qty * fill_price
                comm = gross_notional * COMMISSION_RATE
                slip_cost = qty * (fill_price - vquote["ref_price"])
                if gross_notional < MIN_NOTIONAL_USDT or (gross_notional + comm) > ledger["cash_usdt"]:
                    failed_legs.append({"instrument": sym, "reason": "INSUFFICIENT_CASH_OR_MIN_NOTIONAL"})
                    any_failed = True
                    continue

                ledger["cash_usdt"] -= (gross_notional + comm)
                ledger["holdings"][sym] = ledger["holdings"].get(sym, Decimal("0")) + qty
                ledger["cost_basis"][sym] = ledger["cost_basis"].get(sym, Decimal("0")) + gross_notional + comm

                tag = f"INIT-{cid}-{pid}-{sym}"
                self.store.record_fill_and_accounting_atomic(
                    event_id=f"EV-{tag}",
                    order_id=f"ORD-{tag}",
                    execution_id=f"EXE-{tag}",
                    accounting_id=f"ACC-{tag}",
                    campaign_id=cid,
                    portfolio_id=pid,
                    instrument=sym,
                    side="BUY",
                    created_ts_utc=decision_ts,
                    exec_ts_utc=decision_ts,
                    ref_price=vquote["ref_price"],
                    fill_price=fill_price,
                    qty=qty,
                    commission_usdt=comm,
                    slippage_usdt=slip_cost,
                    gross_notional_usdt=gross_notional,
                    cash_after_usdt=ledger["cash_usdt"],
                    asset_qty_after=ledger["holdings"][sym],
                    cost_basis_after_usdt=ledger["cost_basis"][sym],
                    realized_pnl_delta_usdt=Decimal("0"),
                    reason_code="INITIAL_ALLOCATION",
                )
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE runtime_ledgers SET cash_usdt = ?, holdings_json = ?, cost_basis_json = ?, updated_at_utc = ? WHERE campaign_id = ? AND portfolio_id = ?",
                        (
                            str(ledger["cash_usdt"]),
                            json.dumps({k: str(v) for k, v in ledger["holdings"].items()}, sort_keys=True),
                            json.dumps({k: str(v) for k, v in ledger["cost_basis"].items()}, sort_keys=True),
                            decision_ts, cid, pid,
                        ),
                    )
                executed_legs.append({"instrument": sym, "status": "FILLED"})

            if pid == "PORTFOLIO_B_BTC_CONTROL" and len(failed_legs) > 0:
                b_failed = True
                summary[pid] = evaluate_portfolio_b_failed_initial_acquisition(
                    initial_capital_usdt=float(ledger["cash_usdt"]),
                    acquisition_failed_after_retry_budget=True,
                )
            else:
                summary[pid] = evaluate_initial_allocation_v5(
                    portfolio_id=pid,
                    intended_legs=intended_legs,
                    executed_legs=executed_legs,
                    failed_legs=failed_legs,
                    unspent_cash_usdt=ledger["cash_usdt"],
                    observation_start_utc=camp["observation_start_utc"],
                )

        final_init_status = "INCOMPLETE" if any_failed else "COMPLETE"
        with self._connect() as conn:
            conn.execute(
                "UPDATE runtime_campaigns SET initial_allocation_status = ?, portfolio_b_init_failed = ?, updated_at_utc = ? WHERE campaign_id = ?",
                (final_init_status, 1 if b_failed else 0, decision_ts, cid),
            )
        return {"campaign_id": cid, "initial_allocation_status": final_init_status, "portfolio_b_init_failed": b_failed, "portfolios": summary}

    # --- Daily UTC Valuation (Missing -> CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE) ---

    def record_daily_valuation(
        self,
        *,
        now_utc: datetime,
        current_prices: Dict[str, Optional[Decimal]],
    ) -> Dict[str, Any]:
        """Record idempotent daily UTC valuation for all 6 portfolios (never forward-fill/zero)."""
        camp = self._get_campaign()
        if camp is None:
            raise PaperRuntimeError("NO_ACTIVE_CAMPAIGN")
        cid = camp["campaign_id"]
        val_date = now_utc.astimezone(timezone.utc).strftime("%Y-%m-%d")
        val_ts = _fmt_utc(now_utc)
        results: Dict[str, Any] = {}

        for p in SIX_PORTFOLIOS:
            pid = p["id"]
            vkey = f"VAL-{cid}-{pid}-{val_date}"
            with self._connect() as conn:
                exists = conn.execute("SELECT valuation_status FROM runtime_valuations WHERE valuation_key = ?", (vkey,)).fetchone()
                if exists is not None:
                    results[pid] = {"status": "ALREADY_RECORDED", "valuation_status": exists["valuation_status"]}
                    continue

            ledger = self._get_ledger(cid, pid)
            vres = evaluate_portfolio_valuation_v5(
                portfolio_id=pid,
                cash_usdt=ledger["cash_usdt"],
                positions=ledger["holdings"],
                current_prices=current_prices,
                valuation_ts_utc=val_ts,
            )
            nav_str = vres.get("nav_usdt")
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO runtime_valuations (valuation_key, campaign_id, portfolio_id, valuation_date_utc, valuation_ts_utc, valuation_status, nav_usdt, created_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (vkey, cid, pid, val_date, val_ts, vres["valuation_status"], nav_str, val_ts),
                )
            results[pid] = {"status": "RECORDED", "valuation_status": vres["valuation_status"]}
        return {"campaign_id": cid, "valuation_date_utc": val_date, "portfolios": results}

    # --- Scheduled 168-Hour Review (Portfolios C, D, E, F Only; Deterministic Sells Before Buys) ---

    def execute_scheduled_review(
        self,
        *,
        review_index: int,
        review_ts_utc: datetime,
        now_utc: datetime,
        quote_provider: Callable[[str, int], Optional[BoundedPublicQuote]],
        candles_by_asset: Dict[str, List[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        """Execute one idempotent 168-hour scheduled review for Portfolios C, D, E, F."""
        camp = self._get_campaign()
        if camp is None:
            raise PaperRuntimeError("NO_ACTIVE_CAMPAIGN")
        if camp["lifecycle_state"] != "ACTIVE":
            raise PaperRuntimeError(f"CAMPAIGN_NOT_ACTIVE:{camp['lifecycle_state']}")
        end_dt = _parse_utc(camp["observation_end_utc"])
        if now_utc >= end_dt or review_ts_utc >= end_dt:
            raise PaperRuntimeError("OBSERVATION_WINDOW_EXPIRED_NO_POST_END_EXECUTION")

        cid = camp["campaign_id"]
        rts_str = _fmt_utc(review_ts_utc)
        decision_ms = _utc_ms(now_utc)
        p4_weights = compute_p4_causal_weights(candles_by_asset)

        # Acquire common quotes outside SQLite write transaction
        common_quotes: Dict[str, Optional[BoundedPublicQuote]] = {
            sym: quote_provider(sym, decision_ms) for sym in RISKY_ASSETS
        }

        review_results: Dict[str, Any] = {}
        for p in SIX_PORTFOLIOS:
            pid = p["id"]
            if not p["rebalance"]:
                continue  # A (cash) and B (buy-and-hold) never receive periodic rebalancing

            rkey = f"REV-{cid}-{pid}-{rts_str}"
            with self._connect() as conn:
                dup = conn.execute("SELECT status FROM runtime_reviews WHERE review_key = ?", (rkey,)).fetchone()
                if dup is not None:
                    raise PaperRuntimeError(f"DUPLICATE_REVIEW_REJECTED:{rkey}")

            ledger = self._get_ledger(cid, pid)
            weights = p["static_weights"] if p["static_weights"] is not None else p4_weights

            # Value current portfolio using mid of eligible quotes
            prices_for_val: Dict[str, Optional[Decimal]] = {}
            for sym in RISKY_ASSETS:
                q = common_quotes.get(sym)
                prices_for_val[sym] = ((q.bid + q.ask) / Decimal("2")) if (q and q.bid > 0 and q.ask > q.bid) else None
            vres = evaluate_portfolio_valuation_v5(
                portfolio_id=pid,
                cash_usdt=ledger["cash_usdt"],
                positions=ledger["holdings"],
                current_prices=prices_for_val,
                valuation_ts_utc=_fmt_utc(now_utc),
            )
            if vres["valuation_status"] == "CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE":
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO runtime_reviews (review_key, campaign_id, portfolio_id, review_ts_utc, review_index, status, reason_code, created_at_utc) VALUES (?, ?, ?, ?, ?, 'SKIPPED_VALUATION_UNAVAILABLE', 'CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE', ?)",
                        (rkey, cid, pid, rts_str, review_index, _fmt_utc(now_utc)),
                    )
                review_results[pid] = {"status": "SKIPPED_VALUATION_UNAVAILABLE"}
                continue

            total_nav = Decimal(vres["nav_usdt"])
            sells: List[Tuple[str, Decimal]] = []
            buys: List[Tuple[str, Decimal]] = []
            for sym in RISKY_ASSETS:
                cur_val = ledger["holdings"].get(sym, Decimal("0")) * (prices_for_val[sym] or Decimal("0"))
                cur_w = (cur_val / total_nav) if total_nav > Decimal("0") else Decimal("0")
                tgt_w = weights.get(sym, Decimal("0"))
                diff_w = tgt_w - cur_w
                if abs(diff_w) < DEADBAND_ABSOLUTE:
                    continue
                delta_notional = abs(diff_w) * total_nav
                if delta_notional < MIN_NOTIONAL_USDT:
                    continue
                if diff_w < Decimal("0"):
                    sells.append((sym, delta_notional))
                else:
                    buys.append((sym, delta_notional))

            # Deterministic SELLS BEFORE BUYS
            executed_count = 0
            failed_count = 0
            for side, legs in (("SELL", sells), ("BUY", buys)):
                for sym, delta_notional in legs:
                    q = common_quotes.get(sym)
                    if q is None:
                        failed_count += 1
                        continue
                    est_px = (q.bid * (Decimal("1") - SLIPPAGE_RATE)) if side == "SELL" else (q.ask * (Decimal("1") + SLIPPAGE_RATE))
                    raw_qty = delta_notional / est_px
                    if side == "SELL":
                        raw_qty = min(raw_qty, ledger["holdings"].get(sym, Decimal("0")))
                    qres = quantize_order_quantity_v5(
                        instrument=sym,
                        raw_qty=raw_qty,
                        execution_price=est_px,
                        available_cash_usdt=ledger["cash_usdt"] if side == "BUY" else None,
                        commission_rate=COMMISSION_RATE,
                        side=side,
                    )
                    if not qres["eligible"]:
                        failed_count += 1
                        continue
                    qty = Decimal(qres["rounded_qty"])
                    vq = validate_bounded_quote(
                        quote=q, symbol=sym, side=side, requested_qty=qty, decision_ms=decision_ms, now_ms=_utc_ms(now_utc)
                    )
                    if not vq["eligible"]:
                        failed_count += 1
                        continue
                    fill_px: Decimal = vq["fill_price"]
                    gross = qty * fill_px
                    comm = gross * COMMISSION_RATE
                    slip = qty * abs(fill_px - vq["ref_price"])
                    if side == "SELL":
                        ledger["holdings"][sym] -= qty
                        ledger["cash_usdt"] += (gross - comm)
                    else:
                        if (gross + comm) > ledger["cash_usdt"]:
                            failed_count += 1
                            continue
                        ledger["cash_usdt"] -= (gross + comm)
                        ledger["holdings"][sym] = ledger["holdings"].get(sym, Decimal("0")) + qty

                    tag = f"REV{review_index}-{cid}-{pid}-{sym}-{side}"
                    self.store.record_fill_and_accounting_atomic(
                        event_id=f"EV-{tag}", order_id=f"ORD-{tag}", execution_id=f"EXE-{tag}", accounting_id=f"ACC-{tag}",
                        campaign_id=cid, portfolio_id=pid, instrument=sym, side=side,
                        created_ts_utc=rts_str, exec_ts_utc=_fmt_utc(now_utc),
                        ref_price=vq["ref_price"], fill_price=fill_px, qty=qty,
                        commission_usdt=comm, slippage_usdt=slip, gross_notional_usdt=gross,
                        cash_after_usdt=ledger["cash_usdt"], asset_qty_after=ledger["holdings"][sym],
                        cost_basis_after_usdt=ledger["cost_basis"].get(sym, Decimal("0")),
                        realized_pnl_delta_usdt=Decimal("0"), reason_code=f"SCHEDULED_REVIEW_{review_index}",
                    )
                    executed_count += 1

            status = "INCOMPLETE_REBALANCE" if failed_count > 0 else ("REBALANCED" if executed_count > 0 else "WITHIN_DEADBAND_NO_TRADE")
            with self._connect() as conn:
                conn.execute(
                    "UPDATE runtime_ledgers SET cash_usdt = ?, holdings_json = ?, updated_at_utc = ? WHERE campaign_id = ? AND portfolio_id = ?",
                    (str(ledger["cash_usdt"]), json.dumps({k: str(v) for k, v in ledger["holdings"].items()}, sort_keys=True), _fmt_utc(now_utc), cid, pid),
                )
                conn.execute(
                    "INSERT INTO runtime_reviews (review_key, campaign_id, portfolio_id, review_ts_utc, review_index, status, reason_code, created_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (rkey, cid, pid, rts_str, review_index, status, status, _fmt_utc(now_utc)),
                )
            review_results[pid] = {"status": status, "executed_legs": executed_count, "failed_legs": failed_count}

        next_rev = _fmt_utc(_parse_utc(camp["observation_start_utc"]) + timedelta(hours=(review_index + 1) * REVIEW_INTERVAL_HOURS))
        with self._connect() as conn:
            conn.execute(
                "UPDATE runtime_campaigns SET next_scheduled_review_utc = ?, updated_at_utc = ? WHERE campaign_id = ?",
                (next_rev, _fmt_utc(now_utc), cid),
            )
        return {"campaign_id": cid, "review_index": review_index, "next_scheduled_review_utc": next_rev, "portfolios": review_results}

    # --- Fixed 4320-Hour Termination (No Automatic Statistical Evaluation!) ---

    def enforce_observation_end(self, *, now_utc: datetime) -> Dict[str, Any]:
        """Enforce fixed [start, end) termination; never runs final statistical evaluation automatically."""
        camp = self._get_campaign()
        if camp is None:
            return {"terminated": False, "reason": "NO_CAMPAIGN"}
        end_dt = _parse_utc(camp["observation_end_utc"])
        if now_utc < end_dt:
            return {"terminated": False, "lifecycle_state": camp["lifecycle_state"]}
        if camp["lifecycle_state"] in ("AWAITING_FINAL_EVALUATION", "COMPLETED"):
            return {"terminated": True, "lifecycle_state": camp["lifecycle_state"], "automatic_final_evaluation": False}
        ts = _fmt_utc(now_utc)
        with self._connect() as conn:
            conn.execute(
                "UPDATE runtime_campaigns SET lifecycle_state = 'AWAITING_FINAL_EVALUATION', updated_at_utc = ? WHERE campaign_id = ?",
                (ts, camp["campaign_id"]),
            )
        return {
            "terminated": True,
            "campaign_id": camp["campaign_id"],
            "lifecycle_state": "AWAITING_FINAL_EVALUATION",
            "terminated_at_utc": ts,
            "automatic_final_evaluation": False,
        }

    # --- Option B Server-Side Allowlisted Operational Snapshot (ZERO Protected Performance!) ---

    def get_option_b_operational_snapshot(self, *, now_utc: Optional[datetime] = None, stale_heartbeat_sec: int = 900) -> Dict[str, Any]:
        """Return ONLY Option B allowlisted operational metadata. Never reads or serializes equity/PnL/fills."""
        now_dt = now_utc or datetime.now(timezone.utc)
        camp = self._get_campaign()
        with self._connect() as conn:
            sched = conn.execute("SELECT * FROM runtime_scheduler_state WHERE singleton_id = 1").fetchone()
            inc_count = conn.execute("SELECT COUNT(*) AS c FROM runtime_incidents").fetchone()["c"]
        hc = self.store.verify_hash_chain()

        sched_dict = dict(sched) if sched is not None else None
        scheduler_healthy = False
        heartbeat_stale = True
        last_hb = None
        if sched_dict is not None:
            last_hb = sched_dict["last_heartbeat_utc"]
            age = (now_dt - _parse_utc(last_hb)).total_seconds()
            heartbeat_stale = age > stale_heartbeat_sec
            scheduler_healthy = (not heartbeat_stale) and sched_dict["status"] in ("RUNNING", "IDLE_HEALTHY")

        if camp is None:
            return {
                "runtime_identity": self.identity,
                "campaign_exists": False,
                "campaign_id": None,
                "lifecycle_state": "INACTIVE",
                "observation_active": False,
                "protocol_locked": False,
                "formal_lock_id": None,
                "observation_start_utc": None,
                "observation_end_utc": None,
                "elapsed_hours": None,
                "remaining_hours": None,
                "next_scheduled_review_utc": None,
                "scheduler_status": sched_dict["status"] if sched_dict else "STOPPED",
                "scheduler_healthy": scheduler_healthy,
                "scheduler_heartbeat_stale": heartbeat_stale,
                "last_scheduler_heartbeat_utc": last_hb,
                "integrity_valid": bool(hc["valid"]),
                "generic_incident_count": int(inc_count),
                "restricted_performance_transmitted": False,
            }

        start_dt = _parse_utc(camp["observation_start_utc"])
        end_dt = _parse_utc(camp["observation_end_utc"])
        elapsed_h = round(max(0.0, min(float(OBSERVATION_DURATION_HOURS), (now_dt - start_dt).total_seconds() / 3600.0)), 2)
        remaining_h = round(max(0.0, (end_dt - now_dt).total_seconds() / 3600.0), 2)
        state = camp["lifecycle_state"]
        if not hc["valid"]:
            state = "INTEGRITY_REVIEW_REQUIRED"

        return {
            "runtime_identity": self.identity,
            "campaign_exists": True,
            "campaign_id": camp["campaign_id"],
            "lifecycle_state": state,
            "observation_active": state == "ACTIVE",
            "protocol_locked": True,
            "formal_lock_id": camp["formal_lock_id"],
            "observation_start_utc": camp["observation_start_utc"],
            "observation_end_utc": camp["observation_end_utc"],
            "elapsed_hours": elapsed_h,
            "remaining_hours": remaining_h,
            "next_scheduled_review_utc": camp["next_scheduled_review_utc"],
            "scheduler_status": sched_dict["status"] if sched_dict else "STOPPED",
            "scheduler_healthy": scheduler_healthy,
            "scheduler_heartbeat_stale": heartbeat_stale,
            "last_scheduler_heartbeat_utc": last_hb,
            "integrity_valid": bool(hc["valid"]),
            "generic_incident_count": int(inc_count),
            "restricted_performance_transmitted": False,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="CBE Paper Observation Runtime CLI (Internal Only)")
    parser.add_argument("--db", required=True, help="Path to persistent SQLite paper event store")
    parser.add_argument("command", choices=["status"], default="status", nargs="?")
    args = parser.parse_args(argv)
    rt = PaperObservationRuntime(Path(args.db))
    print(json.dumps(rt.get_option_b_operational_snapshot(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
