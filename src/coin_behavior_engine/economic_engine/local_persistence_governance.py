"""CBE Local Persistence Governance & Five Finalized Protocol Rules (CBE-LOCAL-PERSISTENCE-GOVERNANCE-0.1.0).

Implements Operator Authorizations A71-01 through A71-06:
  - storage_governance_mode = LOCAL_ONLY_OPERATOR_ACCEPTED_RESIDUAL_RISK
  - external_backup_required = False, external_backup_enabled = False, external_worm_available = False
  - Atomic local SQLite Online Backup API (includes committed WAL), manifest, chained local checkpoint,
    14-point isolated restore verification, and dry-run-default 730-day retention allowlist.
  - Finalized DRAFT_V5 protocol rules: Decimal ROUND_DOWN precision, failed initial allocation,
    missing valuation handling, and fixed 4320h observation calendar.

LOCAL & SYNTHETIC VERIFICATION ONLY. Zero external storage calls, zero production mutations.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

from coin_behavior_engine.economic_engine.paper_event_store import (
    SCHEMA_VERSION,
    PaperPortfolioEventStore,
)

LOCAL_GOVERNANCE_IDENTITY = "CBE-LOCAL-PERSISTENCE-GOVERNANCE-0.1.0"
STORAGE_GOVERNANCE_MODE = "LOCAL_ONLY_OPERATOR_ACCEPTED_RESIDUAL_RISK"
STORAGE_SECURITY_LABEL = "APPLICATION_LEVEL_TAMPER_EVIDENCE_LOCAL_ONLY"
OVERALL_DURABILITY_CLASS = "LOCAL_DURABILITY_WITHOUT_INDEPENDENT_IMMUTABILITY"

EXTERNAL_BACKUP_REQUIRED = False
EXTERNAL_BACKUP_ENABLED = False
EXTERNAL_BACKUP_VERIFIED = False
EXTERNAL_WORM_AVAILABLE = False
INDEPENDENT_OFFHOST_CHECKPOINT_AVAILABLE = False

DEFAULT_RETENTION_DAYS = 730
MANAGED_SUBDIRS = ("database", "backups", "checkpoints", "manifests", "recovery", "quarantine")


class LocalGovernanceError(RuntimeError):
    """Raised fail-closed on backup/restore integrity, path traversal, or metadata violations."""


@dataclass(frozen=True)
class InstrumentPrecisionSpec:
    instrument: str
    qty_step: Decimal
    price_precision_decimals: int
    min_notional_usdt: Decimal
    metadata_identity: str


# Verified instrument precision metadata (never fabricated at runtime; missing symbol fails closed)
VERIFIED_INSTRUMENT_SPECS: Dict[str, InstrumentPrecisionSpec] = {
    "BTCUSDT": InstrumentPrecisionSpec("BTCUSDT", Decimal("0.00001"), 2, Decimal("10"), "BINANCE_SPOT_FILTERS_2026_12"),
    "ETHUSDT": InstrumentPrecisionSpec("ETHUSDT", Decimal("0.0001"), 2, Decimal("10"), "BINANCE_SPOT_FILTERS_2026_12"),
    "SOLUSDT": InstrumentPrecisionSpec("SOLUSDT", Decimal("0.001"), 2, Decimal("10"), "BINANCE_SPOT_FILTERS_2026_12"),
    "BNBUSDT": InstrumentPrecisionSpec("BNBUSDT", Decimal("0.001"), 2, Decimal("10"), "BINANCE_SPOT_FILTERS_2026_12"),
}


# ---------------------------------------------------------------------------
# Five Finalized Protocol Rules (Sections 13–17)
# ---------------------------------------------------------------------------

def quantize_order_quantity_v5(
    *,
    instrument: str,
    raw_qty: Decimal,
    execution_price: Decimal,
    available_cash_usdt: Optional[Decimal] = None,
    commission_rate: Decimal = Decimal("0.001"),
    side: str = "BUY",
    specs: Dict[str, InstrumentPrecisionSpec] = VERIFIED_INSTRUMENT_SPECS,
) -> Dict[str, Any]:
    """Proposal 1 Finalized: Decimal ROUND_DOWN to verified instrument qty_step; fail-closed if metadata missing."""
    if isinstance(raw_qty, float) or isinstance(execution_price, float):
        raise LocalGovernanceError("BINARY_FLOAT_PROHIBITED_FOR_LEDGER_AMOUNTS")
    spec = specs.get(instrument)
    if spec is None or spec.qty_step <= Decimal("0"):
        return {"eligible": False, "reason": "INSTRUMENT_METADATA_UNAVAILABLE"}
    if raw_qty <= Decimal("0") or execution_price <= Decimal("0"):
        return {"eligible": False, "reason": "NONPOSITIVE_QTY_OR_PRICE"}

    # Strict ROUND_DOWN (never round upward!)
    rounded_qty = (raw_qty / spec.qty_step).to_integral_value(rounding=ROUND_DOWN) * spec.qty_step
    if rounded_qty <= Decimal("0"):
        return {"eligible": False, "reason": "DUST_BELOW_QTY_STEP", "residual_qty": str(raw_qty)}

    notional = rounded_qty * execution_price
    if notional < spec.min_notional_usdt:
        return {"eligible": False, "reason": "BELOW_MINIMUM_NOTIONAL", "notional_usdt": str(notional)}

    commission = notional * commission_rate
    if side == "BUY" and available_cash_usdt is not None:
        if (notional + commission) > available_cash_usdt:
            # Step down cleanly so fees never produce negative cash!
            max_affordable_qty = (available_cash_usdt / (execution_price * (Decimal("1") + commission_rate)))
            rounded_qty = (max_affordable_qty / spec.qty_step).to_integral_value(rounding=ROUND_DOWN) * spec.qty_step
            if rounded_qty <= Decimal("0") or (rounded_qty * execution_price) < spec.min_notional_usdt:
                return {"eligible": False, "reason": "INSUFFICIENT_CASH_INCLUSIVE_OF_FEES"}
            notional = rounded_qty * execution_price
            commission = notional * commission_rate

    return {
        "eligible": True,
        "instrument": instrument,
        "metadata_identity": spec.metadata_identity,
        "qty_step": str(spec.qty_step),
        "rounded_qty": str(rounded_qty),
        "residual_dust_qty": str(raw_qty - rounded_qty),
        "execution_price_full_decimal": str(execution_price),
        "notional_usdt": str(notional),
        "commission_usdt": str(commission),
    }


def evaluate_initial_allocation_v5(
    *,
    portfolio_id: str,
    intended_legs: List[Dict[str, Any]],
    executed_legs: List[Dict[str, Any]],
    failed_legs: List[Dict[str, Any]],
    unspent_cash_usdt: Decimal,
    observation_start_utc: str,
) -> Dict[str, Any]:
    """Proposal 2 Finalized: failed initial allocation stays in cash; never resets 4320h observation clock."""
    incomplete = len(failed_legs) > 0
    return {
        "portfolio_id": portfolio_id,
        "status": "INITIAL_ALLOCATION_INCOMPLETE" if incomplete else "INITIAL_ALLOCATION_COMPLETE",
        "observation_clock_reset": False,
        "observation_start_utc": observation_start_utc,
        "intended_leg_count": len(intended_legs),
        "executed_leg_count": len(executed_legs),
        "failed_legs": failed_legs,
        "preserved_unspent_cash_usdt": str(unspent_cash_usdt),
        "redistribution_applied": False,
        "next_action": (
            "RE_EVALUATE_AT_NEXT_168H_REVIEW"
            if portfolio_id != "PORTFOLIO_B_BTC_CONTROL"
            else "OPERATOR_DECISION_REQUIRED_FOR_FAILED_BUY_AND_HOLD_INIT"
        ) if incomplete else "HOLD_UNTIL_NEXT_SCHEDULED_REVIEW",
    }


def evaluate_portfolio_valuation_v5(
    *,
    portfolio_id: str,
    cash_usdt: Decimal,
    positions: Dict[str, Decimal],
    current_prices: Dict[str, Optional[Decimal]],
    valuation_ts_utc: str,
    last_known_stale_nav_usdt: Optional[Decimal] = None,
    last_known_stale_ts_utc: Optional[str] = None,
) -> Dict[str, Any]:
    """Proposal 4 Finalized: missing held-asset valuation -> CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE (never 0/stale)."""
    held_assets = [sym for sym, qty in positions.items() if qty > Decimal("0")]
    if not held_assets:
        return {
            "portfolio_id": portfolio_id,
            "valuation_status": "CURRENT_NOMINAL_CASH_VALUATION_AVAILABLE",
            "nav_usdt": str(cash_usdt),
            "valuation_ts_utc": valuation_ts_utc,
            "usdt_nominal_disclaimer": "USDT-denominated nominal cash valuation; does not imply fiat USD equivalence or absence of stablecoin risk.",
        }

    missing = [sym for sym in held_assets if current_prices.get(sym) is None or current_prices[sym] <= Decimal("0")]
    if missing:
        return {
            "portfolio_id": portfolio_id,
            "valuation_status": "CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE",
            "nav_usdt": None,
            "missing_assets": sorted(missing),
            "valuation_ts_utc": valuation_ts_utc,
            "last_known_stale_valuation": {
                "nav_usdt": str(last_known_stale_nav_usdt) if last_known_stale_nav_usdt is not None else None,
                "original_ts_utc": last_known_stale_ts_utc,
                "is_stale": True,
                "usable_as_current": False,
            },
        }

    pos_val = sum((positions[s] * current_prices[s] for s in held_assets), Decimal("0"))
    return {
        "portfolio_id": portfolio_id,
        "valuation_status": "CURRENT_PORTFOLIO_VALUATION_AVAILABLE",
        "nav_usdt": str(cash_usdt + pos_val),
        "cash_usdt": str(cash_usdt),
        "positions_value_usdt": str(pos_val),
        "valuation_ts_utc": valuation_ts_utc,
    }


def evaluate_fixed_calendar_v5(
    *,
    start_utc: str,
    paused_hours_total: float,
    fixed_duration_hours: int = 4320,
) -> Dict[str, Any]:
    """Proposal 5 Finalized: fixed 4320h [start, end) UTC calendar; paused intervals never extend end."""
    dt_start = datetime.fromisoformat(start_utc.replace("Z", "+00:00")).astimezone(timezone.utc)
    dt_end = dt_start + timedelta(hours=fixed_duration_hours)
    return {
        "interval_convention": "[start, end)",
        "start_utc": dt_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_utc": dt_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fixed_duration_hours": fixed_duration_hours,
        "paused_hours_recorded": paused_hours_total,
        "automatic_extension_allowed": False,
        "retroactive_pause_fill_allowed": False,
    }


# ---------------------------------------------------------------------------
# Local Persistence, Atomic Online Backup, Chained Checkpoint, Restore & Retention
# ---------------------------------------------------------------------------

def _ensure_safe_managed_path(root: Path, target: Path) -> Path:
    if ".." in target.parts:
        raise LocalGovernanceError(f"PATH_TRAVERSAL_REJECTED:{target}")
    root_res = root.resolve()
    target_res = target.resolve()
    try:
        target_res.relative_to(root_res)
    except ValueError as exc:
        raise LocalGovernanceError(f"PATH_ESCAPE_REJECTED:{target_res}") from exc
    return target_res


def init_local_governance_dirs(root: Path) -> Dict[str, Path]:
    paths: Dict[str, Path] = {}
    for sub in MANAGED_SUBDIRS:
        p = root / sub
        p.mkdir(parents=True, exist_ok=True)
        paths[sub] = p
    return paths


def create_local_consistent_backup(
    *,
    root: Path,
    store: PaperPortfolioEventStore,
    backup_id: str,
    protocol_identity: str,
    implementation_binding_sha256: str,
    previous_checkpoint_id: Optional[str] = None,
    previous_checkpoint_hash: str = "0" * 64,
    campaign_id: str = "SYNTHETIC_INACTIVE",
) -> Dict[str, Any]:
    """Atomic SQLite Online Backup (includes committed WAL) + manifest + chained local checkpoint."""
    dirs = init_local_governance_dirs(root)
    lock_file = dirs["backups"] / ".backup_job.lock"
    try:
        fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
        os.close(fd)
    except FileExistsError as exc:
        raise LocalGovernanceError("OVERLAPPING_LOCAL_BACKUP_JOB_REJECTED") from exc

    t0 = time.perf_counter()
    try:
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tmp_db = dirs["backups"] / f".{backup_id}.sqlite3.tmp"
        final_db = dirs["backups"] / f"{backup_id}.sqlite3"
        if final_db.exists():
            raise LocalGovernanceError(f"DUPLICATE_BACKUP_ID:{backup_id}")

        # SQLite Online Backup API (captures committed WAL cleanly)
        store.backup_to(tmp_db)

        # Verify integrity of backup copy before finalizing
        conn = sqlite3.connect(str(tmp_db))
        ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
        conn.close()
        if ic != "ok":
            tmp_db.unlink(missing_ok=True)
            raise LocalGovernanceError(f"BACKUP_INTEGRITY_CHECK_FAILED:{ic}")

        bak_store = PaperPortfolioEventStore(tmp_db)
        hc = bak_store.verify_hash_chain()
        if not hc["valid"]:
            tmp_db.unlink(missing_ok=True)
            raise LocalGovernanceError(f"BACKUP_HASH_CHAIN_INVALID:{hc}")
        schema_ver = bak_store.get_schema_version()

        os.replace(tmp_db, final_db)
        db_sha = hashlib.sha256(final_db.read_bytes()).hexdigest()

        manifest = {
            "backup_id": backup_id,
            "created_at_utc": now_utc,
            "schema_version": schema_ver,
            "source_database_identity": "CBE-PAPER-EVENT-STORE-0.1.0",
            "event_count": hc["events_checked"],
            "last_event_seq": hc["events_checked"],
            "last_event_hash": hc["head_hash"],
            "database_sha256": db_sha,
            "protocol_identity": protocol_identity,
            "implementation_binding_sha256": implementation_binding_sha256,
            "integrity_check": ic,
            "storage_governance_mode": STORAGE_GOVERNANCE_MODE,
            "security_label": STORAGE_SECURITY_LABEL,
        }
        tmp_man = dirs["manifests"] / f".{backup_id}.manifest.json.tmp"
        final_man = dirs["manifests"] / f"{backup_id}.manifest.json"
        tmp_man.write_bytes((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        os.replace(tmp_man, final_man)

        cp_body = {
            "checkpoint_id": f"CP-{backup_id}",
            "campaign_id": campaign_id,
            "event_seq": hc["events_checked"],
            "event_count": hc["events_checked"],
            "last_event_hash": hc["head_hash"],
            "previous_checkpoint_id": previous_checkpoint_id,
            "previous_checkpoint_hash": previous_checkpoint_hash,
            "database_sha256": db_sha,
            "created_at_utc": now_utc,
            "protocol_identity": protocol_identity,
            "security_label": STORAGE_SECURITY_LABEL,
        }
        cp_sha = hashlib.sha256(json.dumps(cp_body, sort_keys=True).encode("utf-8")).hexdigest()
        cp_body["checkpoint_sha256"] = cp_sha
        tmp_cp = dirs["checkpoints"] / f".CP-{backup_id}.json.tmp"
        final_cp = dirs["checkpoints"] / f"CP-{backup_id}.json"
        tmp_cp.write_bytes((json.dumps(cp_body, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        os.replace(tmp_cp, final_cp)

        return {
            "backup_id": backup_id,
            "backup_path": str(final_db),
            "manifest_path": str(final_man),
            "checkpoint_path": str(final_cp),
            "database_sha256": db_sha,
            "checkpoint_sha256": cp_sha,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "manifest": manifest,
            "checkpoint": cp_body,
        }
    finally:
        lock_file.unlink(missing_ok=True)


def verify_and_restore_local_backup(
    *,
    root: Path,
    backup_id: str,
    expected_protocol_identity: str,
    expected_schema_version: int = SCHEMA_VERSION,
) -> Dict[str, Any]:
    """14-point isolated local restore verification (never restores over live database)."""
    t0 = time.perf_counter()
    dirs = init_local_governance_dirs(root)
    bak_db = _ensure_safe_managed_path(dirs["backups"], dirs["backups"] / f"{backup_id}.sqlite3")
    man_p = _ensure_safe_managed_path(dirs["manifests"], dirs["manifests"] / f"{backup_id}.manifest.json")
    cp_p = _ensure_safe_managed_path(dirs["checkpoints"], dirs["checkpoints"] / f"CP-{backup_id}.json")

    if not (bak_db.exists() and man_p.exists() and cp_p.exists()):
        raise LocalGovernanceError(f"INCOMPLETE_BACKUP_PACKAGE:{backup_id}")

    manifest = json.loads(man_p.read_text(encoding="utf-8"))
    cp = json.loads(cp_p.read_text(encoding="utf-8"))

    # 1. Protocol & schema checks
    if manifest.get("protocol_identity") != expected_protocol_identity:
        raise LocalGovernanceError("WRONG_PROTOCOL_IDENTITY_IN_MANIFEST")
    if int(manifest.get("schema_version", -1)) != expected_schema_version:
        raise LocalGovernanceError("WRONG_SCHEMA_VERSION_IN_MANIFEST")

    # 2. Byte SHA-256 verification
    actual_sha = hashlib.sha256(bak_db.read_bytes()).hexdigest()
    if actual_sha != manifest.get("database_sha256") or actual_sha != cp.get("database_sha256"):
        raise LocalGovernanceError("BACKUP_OR_CHECKPOINT_SHA256_MISMATCH")

    # 3. Copy into isolated recovery/ path
    rec_db = _ensure_safe_managed_path(dirs["recovery"], dirs["recovery"] / f"restored_{backup_id}.sqlite3")
    rec_db.write_bytes(bak_db.read_bytes())

    # 4. SQLite integrity_check + schema + hash chain + checkpoint match
    conn = sqlite3.connect(str(rec_db))
    ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
    conn.close()
    if ic != "ok":
        raise LocalGovernanceError(f"RESTORED_SQLITE_INTEGRITY_FAILED:{ic}")

    rest_store = PaperPortfolioEventStore(rec_db)
    if rest_store.get_schema_version() != expected_schema_version:
        raise LocalGovernanceError("RESTORED_SCHEMA_VERSION_MISMATCH")
    hc = rest_store.verify_hash_chain()
    if not hc["valid"]:
        raise LocalGovernanceError(f"RESTORED_HASH_CHAIN_INVALID:{hc}")
    if hc["events_checked"] != manifest["event_count"] or hc["head_hash"] != cp["last_event_hash"]:
        raise LocalGovernanceError("RESTORED_EVENT_COUNT_OR_HASH_MISMATCH")

    return {
        "status": "LOCAL_SYNTHETIC_RESTORE_VERIFIED",
        "backup_id": backup_id,
        "restored_path": str(rec_db),
        "integrity_check": ic,
        "schema_version": rest_store.get_schema_version(),
        "events_verified": hc["events_checked"],
        "head_hash": hc["head_hash"],
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "is_offhost_disaster_recovery": False,
    }


def plan_local_retention_cleanup(
    *,
    root: Path,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    min_keep_copies: int = 3,
    dry_run: bool = True,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Dry-run-by-default managed local backup retention planner (strictly allowlisted to backups/)."""
    dirs = init_local_governance_dirs(root)
    now = now_utc or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=retention_days)
    backups = sorted(dirs["backups"].glob("*.sqlite3"))
    eligible: List[str] = []
    kept: List[str] = []
    for i, fp in enumerate(backups):
        _ensure_safe_managed_path(dirs["backups"], fp)
        mtime = datetime.fromtimestamp(fp.stat().st_mtime, tz=timezone.utc)
        remaining_after = len(backups) - len(eligible) - 1
        if mtime < cutoff and remaining_after >= min_keep_copies:
            eligible.append(fp.name)
            if not dry_run:
                fp.unlink(missing_ok=True)
        else:
            kept.append(fp.name)
    return {
        "dry_run": dry_run,
        "retention_days": retention_days,
        "min_keep_copies": min_keep_copies,
        "eligible_for_deletion": eligible,
        "kept_backups": kept,
    }
