"""Master Sprint 63: Paper Portfolio Architecture Contract & Synthetic Lifecycle Verification (DESIGN ONLY).

CBE-PAPER-PORTFOLIO-0.1.0-DESIGN
Strictly offline design & contract verification only.
NEVER activates observation, NEVER locks protocol, NEVER accesses protected scientific lockbox.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional, Set

from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    RealExecutionProhibitedError,
    enforce_simulation_only,
)
from coin_behavior_engine.economic_engine.multi_asset import MultiAssetPortfolioLedger, ZERO

PAPER_PORTFOLIO_DESIGN_IDENTITY = "CBE-PAPER-PORTFOLIO-0.1.0-DESIGN"
SIMULATION_ONLY = True
REAL_EXECUTION_ALLOWED = False
PRODUCTION_APPROVED = False
OBSERVATION_ACTIVE = False
PROTOCOL_LOCKED = False

VALID_STATES = (
    "DRAFT",
    "AWAITING_APPROVAL",
    "PROTOCOL_LOCKED",
    "READY_NOT_STARTED",
    "OBSERVING",
    "PAUSED",
    "DATA_UNAVAILABLE",
    "COMPLETED",
    "AWAITING_FINAL_EVALUATION",
    "EVALUATED",
    "INTEGRITY_REVIEW_REQUIRED",
)

ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    "DRAFT": {"AWAITING_APPROVAL"},
    "AWAITING_APPROVAL": {"PROTOCOL_LOCKED", "DRAFT"},
    "PROTOCOL_LOCKED": {"READY_NOT_STARTED", "INTEGRITY_REVIEW_REQUIRED"},
    "READY_NOT_STARTED": {"OBSERVING", "INTEGRITY_REVIEW_REQUIRED"},
    "OBSERVING": {"PAUSED", "DATA_UNAVAILABLE", "COMPLETED", "INTEGRITY_REVIEW_REQUIRED"},
    "PAUSED": {"OBSERVING", "COMPLETED", "INTEGRITY_REVIEW_REQUIRED"},
    "DATA_UNAVAILABLE": {"OBSERVING", "PAUSED", "INTEGRITY_REVIEW_REQUIRED"},
    "COMPLETED": {"AWAITING_FINAL_EVALUATION", "INTEGRITY_REVIEW_REQUIRED"},
    "AWAITING_FINAL_EVALUATION": {"EVALUATED", "INTEGRITY_REVIEW_REQUIRED"},
    "EVALUATED": set(),
    "INTEGRITY_REVIEW_REQUIRED": set(),
}

REQUIRED_GATE_CONDITIONS = (
    "A_INDEPENDENT_ECONOMIC_ARCHITECTURE_AUDIT_PASSED",
    "B_EXACT_PORTFOLIO_POLICY_HASHES_VERIFIED",
    "C_OBSERVATION_PROTOCOL_EXPLICITLY_APPROVED",
    "D_PROTOCOL_FORMALLY_LOCKED_BEFORE_START",
    "E_IMMUTABLE_OR_APPEND_ONLY_STORAGE_VERIFIED",
    "F_MARKET_DATA_ELIGIBILITY_VERIFIED",
    "G_PROTECTED_SCIENTIFIC_DATA_ISOLATION_VERIFIED",
    "H_PRODUCTION_SAFETY_VERIFICATION_PASSED",
    "I_SEPARATE_DEPLOYMENT_AUTHORIZATION_GRANTED",
    "J_SEPARATE_PAPER_OBSERVATION_ACTIVATION_GRANTED",
    "K_GOVERNANCE_BACKUP_RESOLVED_OR_OPERATOR_EXCEPTION",
)


class PaperPortfolioGovernanceError(PermissionError):
    """Fail-closed governance violation for unauthorized activation, backdating, or lockbox access."""


class PaperPortfolioActivationGate:
    """Fail-closed activation gate requiring all 11 conditions A-K before OBSERVING is permitted."""

    @staticmethod
    def evaluate(conditions: Dict[str, bool]) -> Dict[str, Any]:
        missing = [k for k in REQUIRED_GATE_CONDITIONS if not bool(conditions.get(k, False))]
        return {
            "gate_passed": len(missing) == 0,
            "conditions_met": len(REQUIRED_GATE_CONDITIONS) - len(missing),
            "conditions_total": len(REQUIRED_GATE_CONDITIONS),
            "missing_conditions": missing,
        }

    @classmethod
    def enforce(cls, conditions: Dict[str, bool]) -> None:
        res = cls.evaluate(conditions)
        if not res["gate_passed"]:
            raise PaperPortfolioGovernanceError(f"ACTIVATION_DENIED_MISSING_GATES: {res['missing_conditions']}")


class PaperPortfolioStateMachine:
    """Explicit 11-state campaign lifecycle preventing silent resets, backdating, and unauth transitions."""

    def __init__(self, campaign_id: str, expected_protocol_sha256: str) -> None:
        enforce_simulation_only(is_simulated=True, allow_real_order=False)
        self.campaign_id = campaign_id
        self.expected_protocol_sha256 = expected_protocol_sha256
        self.state = "DRAFT"
        self.started_at_utc: Optional[str] = None
        self.history: List[Dict[str, Any]] = []

    def transition(self, target_state: str, reason: str, current_utc: str, *, gate_conditions: Optional[Dict[str, bool]] = None, observed_protocol_sha256: Optional[str] = None, requested_start_utc: Optional[str] = None) -> None:
        if target_state not in VALID_STATES:
            raise PaperPortfolioGovernanceError(f"INVALID_STATE: {target_state}")
        if target_state not in ALLOWED_TRANSITIONS[self.state]:
            raise PaperPortfolioGovernanceError(f"FORBIDDEN_TRANSITION: {self.state} -> {target_state}")
        if observed_protocol_sha256 is not None and observed_protocol_sha256 != self.expected_protocol_sha256:
            self.state = "INTEGRITY_REVIEW_REQUIRED"
            raise PaperPortfolioGovernanceError("PROTOCOL_HASH_MISMATCH_REJECTED")
        if target_state == "OBSERVING":
            PaperPortfolioActivationGate.enforce(gate_conditions or {})
            if requested_start_utc is not None and requested_start_utc < current_utc:
                raise PaperPortfolioGovernanceError("BACKDATED_OBSERVATION_START_PROHIBITED")
            if self.started_at_utc is None:
                self.started_at_utc = requested_start_utc or current_utc
        self.history.append({"from": self.state, "to": target_state, "reason": reason, "timestamp_utc": current_utc})
        self.state = target_state

    def attempt_silent_reset(self) -> None:
        if self.state != "DRAFT":
            raise PaperPortfolioGovernanceError("LOCKED_OR_ACTIVE_CAMPAIGN_CANNOT_BE_SILENTLY_RESET")

    def performance_summary(self) -> Dict[str, Any]:
        if self.started_at_utc is None:
            return {"status": "NOT_STARTED", "net_return_pct": None, "sharpe": None, "max_drawdown_pct": None}
        return {"status": self.state, "started_at_utc": self.started_at_utc}


class AppendOnlyPaperCampaignStore:
    """Append-only idempotent JSONL event store with hash chain & protected lockbox isolation guard."""

    FORBIDDEN_PATH_TOKENS = ("prospective/lockbox", "prospective\\lockbox", "shadow_v080", "sprint45", "protected_observations")

    def __init__(self, path: Path) -> None:
        self.path = path
        self._seen_event_ids: Set[str] = set()
        self._seen_exec_ids: Set[str] = set()
        self._last_hash = "0" * 64
        if self.path.exists():
            self._recover_from_disk()

    @classmethod
    def check_data_source_isolation(cls, source_path: str) -> None:
        low = source_path.lower()
        for tok in cls.FORBIDDEN_PATH_TOKENS:
            if tok in low:
                raise PaperPortfolioGovernanceError(f"PROTECTED_SCIENTIFIC_DATA_ACCESS_REJECTED: {source_path}")

    def _recover_from_disk(self) -> None:
        self._seen_event_ids.clear()
        self._seen_exec_ids.clear()
        prev = "0" * 64
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            expected_prev = rec.pop("prev_hash")
            rec_hash = rec.pop("event_hash")
            if expected_prev != prev:
                raise PaperPortfolioGovernanceError("HASH_CHAIN_BROKEN_ON_RECOVERY")
            recalc = hashlib.sha256((prev + json.dumps(rec, sort_keys=True)).encode()).hexdigest()
            if recalc != rec_hash:
                raise PaperPortfolioGovernanceError("EVENT_TAMPERING_DETECTED_ON_RECOVERY")
            prev = rec_hash
            self._seen_event_ids.add(rec["event_id"])
            if rec.get("event_type") == "VIRTUAL_EXECUTION":
                self._seen_exec_ids.add(rec["execution_id"])
        self._last_hash = prev

    def append_event(self, event: Dict[str, Any]) -> bool:
        eid = event["event_id"]
        if eid in self._seen_event_ids:
            return False  # Idempotent duplicate rejection
        if event.get("event_type") == "VIRTUAL_EXECUTION":
            exid = event["execution_id"]
            if exid in self._seen_exec_ids:
                return False  # Duplicate virtual fill prevented
            self._seen_exec_ids.add(exid)
        payload = dict(event)
        ev_hash = hashlib.sha256((self._last_hash + json.dumps(payload, sort_keys=True)).encode()).hexdigest()
        stored = {**payload, "prev_hash": self._last_hash, "event_hash": ev_hash}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(stored, sort_keys=True) + "\n")
            f.flush()
        self._seen_event_ids.add(eid)
        self._last_hash = ev_hash
        return True


def run_15_synthetic_lifecycle_verifications() -> Dict[str, Any]:
    """Execute all 15 required synthetic lifecycle verification scenarios (Section 24)."""
    results: Dict[str, Any] = {}
    proto_hash = "a" * 64
    all_gates_ok = {k: True for k in REQUIRED_GATE_CONDITIONS}
    assets = ["BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT"]
    px = {a: Decimal("100") for a in assets}
    base_cost = COST_SCENARIOS["SCENARIO_BASE_COST"]

    # 1. Unauthorized activation rejected
    sm1 = PaperPortfolioStateMachine("CAMP_1", proto_hash)
    sm1.transition("AWAITING_APPROVAL", "submit", "2027-01-01T00:00:00Z")
    sm1.transition("PROTOCOL_LOCKED", "lock", "2027-01-01T00:00:00Z", observed_protocol_sha256=proto_hash)
    sm1.transition("READY_NOT_STARTED", "ready", "2027-01-01T00:00:00Z")
    unauth_blocked = False
    try:
        sm1.transition("OBSERVING", "try_unauth", "2027-01-01T00:00:00Z", gate_conditions={"A_INDEPENDENT_ECONOMIC_ARCHITECTURE_AUDIT_PASSED": True})
    except PaperPortfolioGovernanceError:
        unauth_blocked = True
    results["01_UNAUTHORIZED_ACTIVATION_REJECTED"] = {"passed": unauth_blocked and sm1.state == "READY_NOT_STARTED"}

    with tempfile.TemporaryDirectory() as td:
        store_path = Path(td) / "campaign.jsonl"
        st = AppendOnlyPaperCampaignStore(store_path)

        # 2. Duplicate market event ignored
        ok1 = st.append_event({"event_id": "MKT-001", "event_type": "MARKET_CANDLE", "ts": "2027-01-01T01:00:00Z"})
        ok2 = st.append_event({"event_id": "MKT-001", "event_type": "MARKET_CANDLE", "ts": "2027-01-01T01:00:00Z"})
        results["02_DUPLICATE_MARKET_EVENT_IGNORED"] = {"passed": ok1 is True and ok2 is False}

        # 3. Duplicate virtual execution prevented
        ex1 = st.append_event({"event_id": "EX-001", "event_type": "VIRTUAL_EXECUTION", "execution_id": "FILL-1"})
        ex2 = st.append_event({"event_id": "EX-002", "event_type": "VIRTUAL_EXECUTION", "execution_id": "FILL-1"})
        results["03_DUPLICATE_VIRTUAL_EXECUTION_PREVENTED"] = {"passed": ex1 is True and ex2 is False}

        # 4. Atomic ledger recovery after interruption
        st_rec = AppendOnlyPaperCampaignStore(store_path)
        dup_after_rec = st_rec.append_event({"event_id": "MKT-001", "event_type": "MARKET_CANDLE"})
        results["04_ATOMIC_LEDGER_RECOVERY_AFTER_INTERRUPTION"] = {"passed": dup_after_rec is False and st_rec._last_hash == st._last_hash}

    # 5. Missing next-open execution canceled
    l5 = MultiAssetPortfolioLedger("SYN_5", assets, Decimal("10000"))
    l5.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices={"BNBUSDT": Decimal("100"), "BTCUSDT": None, "ETHUSDT": Decimal("100"), "SOLUSDT": Decimal("100")}, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=1704067200000, exec_ts_ms=1704070800000, reason="MISS")
    results["05_MISSING_NEXT_OPEN_EXECUTION_CANCELED"] = {"passed": l5.qty["BTCUSDT"] == ZERO and len(l5.cancelled_orders) == 1}

    # 6. Stale / unavailable valuation handled explicitly
    results["06_STALE_OR_UNAVAILABLE_VALUATION_EXPLICIT"] = {"passed": l5.marked_equity({"BNBUSDT": None, "BTCUSDT": Decimal("100"), "ETHUSDT": Decimal("100"), "SOLUSDT": Decimal("100")}) is None}

    # 7. Portfolio capital conservation
    l7 = MultiAssetPortfolioLedger("SYN_7", assets, Decimal("10000"))
    l7.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=1704067200000, exec_ts_ms=1704070800000, reason="INIT")
    unr7 = sum(v for v in l7.unrealized_pnl_by_asset(px).values() if v is not None)
    diff7 = abs(l7.marked_equity(px) - (Decimal("10000") + l7.total_realized_pnl() + unr7))
    results["07_PORTFOLIO_CAPITAL_CONSERVATION"] = {"passed": diff7 <= Decimal("0.00000005")}

    # 8. Independent portfolio ledgers (zero shared capital)
    la = MultiAssetPortfolioLedger("PORT_A", assets, Decimal("10000"))
    lb = MultiAssetPortfolioLedger("PORT_B", assets, Decimal("10000"))
    lb.execute_rebalance(target_weights={"BTCUSDT": Decimal("0.50"), "BNBUSDT": ZERO, "ETHUSDT": ZERO, "SOLUSDT": ZERO}, exec_prices=px, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=1704067200000, exec_ts_ms=1704070800000, reason="B")
    results["08_INDEPENDENT_PORTFOLIO_LEDGERS"] = {"passed": la.cash_usdt == Decimal("10000.00000000") and lb.cash_usdt < Decimal("6000")}

    # 9. Pause and resume without history deletion
    sm1.transition("OBSERVING", "authorized_start", "2027-01-01T00:00:00Z", gate_conditions=all_gates_ok)
    sm1.transition("PAUSED", "maintenance_pause", "2027-01-02T00:00:00Z")
    sm1.transition("OBSERVING", "maintenance_resume", "2027-01-03T00:00:00Z", gate_conditions=all_gates_ok)
    results["09_PAUSE_AND_RESUME_PRESERVES_HISTORY"] = {"passed": sm1.state == "OBSERVING" and len(sm1.history) == 6}

    # 10. Protocol hash mismatch rejected
    sm10 = PaperPortfolioStateMachine("CAMP_10", proto_hash)
    sm10.transition("AWAITING_APPROVAL", "sub", "2027-01-01T00:00:00Z")
    mismatch_rejected = False
    try:
        sm10.transition("PROTOCOL_LOCKED", "bad_lock", "2027-01-01T00:00:00Z", observed_protocol_sha256="b" * 64)
    except PaperPortfolioGovernanceError:
        mismatch_rejected = True
    results["10_PROTOCOL_HASH_MISMATCH_REJECTED"] = {"passed": mismatch_rejected and sm10.state == "INTEGRITY_REVIEW_REQUIRED"}

    # 11. Protected scientific data access rejected
    lockbox_rejected = False
    try:
        AppendOnlyPaperCampaignStore.check_data_source_isolation("data/prospective/lockbox_manifest.json")
    except PaperPortfolioGovernanceError:
        lockbox_rejected = True
    results["11_PROTECTED_SCIENTIFIC_DATA_ACCESS_REJECTED"] = {"passed": lockbox_rejected}

    # 12. Real exchange execution rejected
    real_rejected = False
    try:
        enforce_simulation_only(is_simulated=False, allow_real_order=True)
    except RealExecutionProhibitedError:
        real_rejected = True
    results["12_REAL_EXCHANGE_EXECUTION_REJECTED"] = {"passed": real_rejected}

    # 13. Observation cannot be backdated
    sm13 = PaperPortfolioStateMachine("CAMP_13", proto_hash)
    sm13.transition("AWAITING_APPROVAL", "s", "2027-01-10T00:00:00Z")
    sm13.transition("PROTOCOL_LOCKED", "l", "2027-01-10T00:00:00Z", observed_protocol_sha256=proto_hash)
    sm13.transition("READY_NOT_STARTED", "r", "2027-01-10T00:00:00Z")
    backdate_rejected = False
    try:
        sm13.transition("OBSERVING", "backdate", "2027-01-10T00:00:00Z", gate_conditions=all_gates_ok, requested_start_utc="2026-12-01T00:00:00Z")
    except PaperPortfolioGovernanceError:
        backdate_rejected = True
    results["13_OBSERVATION_CANNOT_BE_BACKDATED"] = {"passed": backdate_rejected}

    # 14. Performance remains unavailable before start
    perf_before = sm13.performance_summary()
    results["14_PERFORMANCE_UNAVAILABLE_BEFORE_START"] = {"passed": perf_before["status"] == "NOT_STARTED" and perf_before["net_return_pct"] is None and perf_before["sharpe"] is None}

    # 15. Locked campaign cannot be silently reset
    reset_rejected = False
    try:
        sm13.attempt_silent_reset()
    except PaperPortfolioGovernanceError:
        reset_rejected = True
    results["15_LOCKED_CAMPAIGN_CANNOT_BE_SILENTLY_RESET"] = {"passed": reset_rejected}

    all_ok = all(v["passed"] for v in results.values())
    return {
        "overall_status": "ALL_15_SYNTHETIC_LIFECYCLE_SCENARIOS_PASSED" if all_ok else "FAILED",
        "scenarios_passed": sum(1 for v in results.values() if v["passed"]),
        "scenarios_total": len(results),
        "scenarios": results,
    }
