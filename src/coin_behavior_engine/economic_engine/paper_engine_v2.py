"""CBE Inactive Paper Portfolio Service & Prospective Execution Contract V2.

Identity: CBE-PAPER-PORTFOLIO-0.2.0-INACTIVE
Resolves F-64-01 (Prospective Execution Contract V2), F-64-02 (Policy Hashes & 169h Warmup),
and F-64-04 (Technical Scientific Isolation Allowlists).
Strictly inactive by default (observation_active=False, protocol_locked=False).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    CostConfig,
    enforce_simulation_only,
)
from coin_behavior_engine.economic_engine.paper_portfolio_design import (
    PaperPortfolioActivationGate,
    PaperPortfolioGovernanceError,
)

PAPER_ENGINE_IDENTITY = "CBE-PAPER-PORTFOLIO-0.2.0-INACTIVE"
SIMULATION_ONLY = True
REAL_EXECUTION_ALLOWED = False
PRODUCTION_APPROVED = False
OBSERVATION_ACTIVE = False
PROTOCOL_LOCKED = False
COLLECTOR_ENABLED = False
CURRENT_CAMPAIGN_STATE = "DRAFT"

REPO_ROOT = Path(__file__).resolve().parents[3]

# Prospective Execution Contract V2 predeclared thresholds (unoptimized)
MAX_QUOTE_AGE_SEC = 30.0
MAX_EXECUTION_WINDOW_SEC = 300.0
CLOCK_TOLERANCE_SEC = 2.0
PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES = 169  # 168 valid hourly log returns

FORBIDDEN_SCIENTIFIC_PATH_TOKENS = (
    "prospective/lockbox",
    "prospective\\lockbox",
    "shadow_v080",
    "sprint45",
    "protected_observations",
    "data/models/cbe_070",
    "data\\models\\cbe_070",
)


def enforce_scientific_isolation_path(path_str: str) -> None:
    """Fail-closed technical isolation guard preventing paper services from reading protected scientific paths."""
    low = str(path_str).lower()
    for tok in FORBIDDEN_SCIENTIFIC_PATH_TOKENS:
        if tok in low:
            raise PaperPortfolioGovernanceError(f"SCIENTIFIC_ISOLATION_VIOLATION_BLOCKED: {path_str}")


@dataclass(frozen=True)
class SyntheticQuote:
    symbol: str
    bid: Decimal
    ask: Decimal
    quote_observed_ms: int
    local_receipt_ms: int


def evaluate_prospective_quote_execution(
    *,
    symbol: str,
    side: str,
    order_created_ms: int,
    quote: Optional[SyntheticQuote],
    now_ms: int,
    cost: CostConfig = COST_SCENARIOS["SCENARIO_BASE_COST"],
    include_extra_slippage: bool = True,
) -> Dict[str, Any]:
    """Prospective Execution Contract V2: post-decision bid/ask validation, zero retrospective fills.

    Buy reference = eligible observed ask; Sell reference = eligible observed bid.
    Spread is explicitly separated from modeled slippage to prevent double-counting.
    """
    enforce_simulation_only(is_simulated=True, allow_real_order=False)
    if quote is None:
        return {"eligible": False, "status": "CANCELLED", "reason": "MISSING_EXECUTION_QUOTE"}
    if quote.symbol != symbol:
        return {"eligible": False, "status": "CANCELLED", "reason": "QUOTE_SYMBOL_MISMATCH"}
    if quote.bid <= Decimal("0") or quote.ask <= Decimal("0") or quote.bid >= quote.ask:
        return {"eligible": False, "status": "CANCELLED", "reason": "INVALID_OR_CROSSED_BID_ASK_QUOTE"}

    # Strictly post-decision quote check (never fill retrospectively at an earlier candle open!)
    if quote.quote_observed_ms < order_created_ms - int(CLOCK_TOLERANCE_SEC * 1000):
        return {"eligible": False, "status": "CANCELLED", "reason": "PRE_DECISION_RETROSPECTIVE_QUOTE_REJECTED"}

    # Bounded execution window check
    if (quote.quote_observed_ms - order_created_ms) > int(MAX_EXECUTION_WINDOW_SEC * 1000):
        return {"eligible": False, "status": "CANCELLED", "reason": "EXECUTION_WINDOW_EXCEEDED"}

    # Stale quote check
    quote_age_sec = (now_ms - quote.quote_observed_ms) / 1000.0
    if quote_age_sec > MAX_QUOTE_AGE_SEC:
        return {"eligible": False, "status": "CANCELLED", "reason": "STALE_QUOTE_REJECTED", "quote_age_sec": round(quote_age_sec, 3)}

    mid = (quote.bid + quote.ask) / Decimal("2")
    ref_price = quote.ask if side == "BUY" else quote.bid
    half_spread = abs(ref_price - mid)
    slip_mult = cost.slippage_rate if include_extra_slippage else Decimal("0")
    fill_price = ref_price * (Decimal("1") + slip_mult) if side == "BUY" else ref_price * (Decimal("1") - slip_mult)

    return {
        "eligible": True,
        "status": "ELIGIBLE_POST_DECISION_FILL",
        "side": side,
        "mid_price": str(mid),
        "reference_price": str(ref_price),
        "observed_half_spread": str(half_spread),
        "modeled_extra_slippage_bps": str(cost.slippage_bps if include_extra_slippage else Decimal("0")),
        "simulated_fill_price": str(fill_price),
        "spread_and_slippage_separated": True,
        "quote_observed_ms": quote.quote_observed_ms,
        "local_receipt_ms": quote.local_receipt_ms,
    }


def validate_portfolio_f_warmup(candles_by_asset: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Verify >= 169 contiguous closed 1h candles across BTC, ETH, SOL, BNB (168 valid hourly returns)."""
    required = ("BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT")
    hour_ms = 3600 * 1000
    for sym in required:
        rows = candles_by_asset.get(sym, [])
        if len(rows) < PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES:
            return {"ready": False, "status": "PAPER_PORTFOLIO_WARMUP_NOT_READY", "reason": f"INSUFFICIENT_CANDLES_{sym}_{len(rows)}_OF_{PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES}"}
        tail = sorted(rows, key=lambda r: r["open_time_ms"])[-PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES:]
        for i in range(1, len(tail)):
            if (tail[i]["open_time_ms"] - tail[i - 1]["open_time_ms"]) != hour_ms:
                return {"ready": False, "status": "PAPER_PORTFOLIO_WARMUP_NOT_READY", "reason": f"MISSING_INTERVAL_GAP_{sym}"}
        closes = [float(r["close"]) for r in tail]
        if any((not math.isfinite(c)) or c <= 0.0 for c in closes):
            return {"ready": False, "status": "PAPER_PORTFOLIO_WARMUP_NOT_READY", "reason": f"INVALID_PRICE_{sym}"}
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
        if len(rets) < 168:
            return {"ready": False, "status": "PAPER_PORTFOLIO_WARMUP_NOT_READY", "reason": f"INSUFFICIENT_RETURNS_{sym}"}
    # Verify common timestamp alignment
    ts_sets = [set(r["open_time_ms"] for r in sorted(candles_by_asset[s], key=lambda x: x["open_time_ms"])[-PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES:]) for s in required]
    if any(s != ts_sets[0] for s in ts_sets[1:]):
        return {"ready": False, "status": "PAPER_PORTFOLIO_WARMUP_NOT_READY", "reason": "CROSS_ASSET_TIMESTAMP_MISALIGNMENT"}
    return {"ready": True, "status": "WARMUP_VERIFIED_SYNTHETIC", "contiguous_bars_per_asset": PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES, "valid_hourly_returns": 168}


def compute_policy_hash_manifest() -> Dict[str, Any]:
    """Compute exact SHA-256 hashes of all policy, accounting, and execution implementation files."""
    files = {
        "accounting_single_asset": "src/coin_behavior_engine/economic_engine/accounting.py",
        "accounting_multi_asset": "src/coin_behavior_engine/economic_engine/multi_asset.py",
        "strategies_b0_b4": "src/coin_behavior_engine/economic_engine/strategies.py",
        "strategies_b5_e1_e5": "src/coin_behavior_engine/economic_engine/sprint59_strategies.py",
        "policies_p0_p4_r20_r50": "src/coin_behavior_engine/economic_engine/sprint62_runner.py",
        "prospective_execution_v2": "src/coin_behavior_engine/economic_engine/paper_engine_v2.py",
        "event_store_v1": "src/coin_behavior_engine/economic_engine/paper_event_store.py",
    }
    hashes = {}
    for k, rel in files.items():
        p = REPO_ROOT / rel
        hashes[k] = {"path": rel, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    return hashes


class InactivePaperPortfolioService:
    """Read-only inactive service layer (fails closed on any activation or protocol lock attempt)."""

    identity = PAPER_ENGINE_IDENTITY

    @staticmethod
    def attempt_activate(conditions: Optional[Dict[str, bool]] = None) -> None:
        PaperPortfolioActivationGate.enforce(conditions or {})
        raise PaperPortfolioGovernanceError("PAPER_OBSERVATION_ACTIVATION_NOT_AUTHORIZED_IN_SPRINT65")

    @staticmethod
    def attempt_lock_protocol() -> None:
        raise PaperPortfolioGovernanceError("PAPER_PROTOCOL_LOCK_NOT_AUTHORIZED_IN_SPRINT65")
