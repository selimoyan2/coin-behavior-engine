"""CBE Dedicated Paper Observation Scheduler (CBE-PAPER-OBSERVATION-SCHEDULER-1.0.0).

Resolves P0-S72-02. Completely separate from the disabled predictive ProspectiveWorker (START_WORKER=false).
Supports:
  - Single-owner concurrency lock (rejects duplicate concurrent scheduler processes)
  - Persistent operational heartbeat & schedule state in SQLite WAL
  - Daily UTC 00:00 valuation recording (idempotent, no retroactive fabrication)
  - 168-hour scheduled review cadence for Portfolios C, D, E, F (no duplicate reviews on restart)
  - Fixed 4320-hour [start, end) termination enforcement
  - Fail-closed integrity checks (pauses campaign on hash-chain corruption)
  - Standalone process execution independent of the development agent session
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import signal
import sys
import time
from typing import Any, Callable, Dict, List, Optional

from coin_behavior_engine.economic_engine.paper_observation_runtime import (
    BoundedPublicQuote,
    OBSERVATION_DURATION_HOURS,
    PaperObservationRuntime,
    PaperRuntimeError,
    REVIEW_INTERVAL_HOURS,
    _fmt_utc,
    _parse_utc,
)

PAPER_SCHEDULER_IDENTITY = "CBE-PAPER-OBSERVATION-SCHEDULER-1.0.0"


class SchedulerConcurrencyError(RuntimeError):
    """Raised fail-closed when a second scheduler process attempts to start concurrently."""


class PaperObservationScheduler:
    """Dedicated restart-safe paper observation scheduler."""

    identity = PAPER_SCHEDULER_IDENTITY

    def __init__(
        self,
        db_path: Path,
        *,
        quote_provider: Optional[Callable[[str, int], Optional[BoundedPublicQuote]]] = None,
        candles_provider: Optional[Callable[[], Dict[str, List[Dict[str, Any]]]]] = None,
        valuation_price_provider: Optional[Callable[[], Dict[str, Optional[Decimal]]]] = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.runtime = PaperObservationRuntime(self.db_path)
        self.lock_path = self.db_path.parent / f".{self.db_path.name}.scheduler.lock"
        self._owns_lock = False
        self._stop_requested = False
        self.quote_provider = quote_provider
        self.candles_provider = candles_provider
        self.valuation_price_provider = valuation_price_provider

    def acquire_owner_lock(self) -> None:
        """Fail-closed single-owner process lock rejecting concurrent scheduler instances."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
            os.close(fd)
            self._owns_lock = True
        except FileExistsError as exc:
            raise SchedulerConcurrencyError(f"CONCURRENT_SCHEDULER_REJECTED:{self.lock_path.name}") from exc

    def release_owner_lock(self) -> None:
        if self._owns_lock:
            self.lock_path.unlink(missing_ok=True)
            self._owns_lock = False

    def _write_heartbeat(
        self,
        *,
        now_utc: datetime,
        status: str,
        last_cycle_status: str,
        next_review_utc: Optional[str],
        last_val_date: Optional[str],
    ) -> int:
        ts = _fmt_utc(now_utc)
        with self.runtime._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT cycle_count FROM runtime_scheduler_state WHERE singleton_id = 1").fetchone()
                cnt = (int(row["cycle_count"]) + 1) if row is not None else 1
                conn.execute(
                    """INSERT INTO runtime_scheduler_state (
                        singleton_id, scheduler_identity, owner_pid, status,
                        last_heartbeat_utc, last_cycle_status, cycle_count,
                        next_scheduled_review_utc, last_valuation_date_utc, updated_at_utc
                    ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(singleton_id) DO UPDATE SET
                        scheduler_identity=excluded.scheduler_identity,
                        owner_pid=excluded.owner_pid,
                        status=excluded.status,
                        last_heartbeat_utc=excluded.last_heartbeat_utc,
                        last_cycle_status=excluded.last_cycle_status,
                        cycle_count=excluded.cycle_count,
                        next_scheduled_review_utc=excluded.next_scheduled_review_utc,
                        last_valuation_date_utc=COALESCE(excluded.last_valuation_date_utc, runtime_scheduler_state.last_valuation_date_utc),
                        updated_at_utc=excluded.updated_at_utc""",
                    (self.identity, os.getpid(), status, ts, last_cycle_status, cnt, next_review_utc, last_val_date, ts),
                )
                conn.execute("COMMIT")
                return cnt
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def run_once(self, *, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
        """Execute one idempotent scheduler cycle (heartbeat, integrity, termination, valuation, 168h review)."""
        now_dt = now_utc or datetime.now(timezone.utc)
        camp = self.runtime._get_campaign()

        # Always verify hash-chain integrity first
        hc = self.runtime.store.verify_hash_chain()
        if not hc["valid"]:
            if camp is not None:
                self.runtime.pause_for_integrity_failure(camp["campaign_id"], hc.get("reason", "HASH_CHAIN_INVALID"), now_dt)
            cnt = self._write_heartbeat(
                now_utc=now_dt,
                status="INTEGRITY_HALTED",
                last_cycle_status="HASH_CHAIN_CORRUPTION_DETECTED",
                next_review_utc=camp["next_scheduled_review_utc"] if camp else None,
                last_val_date=None,
            )
            return {"cycle_count": cnt, "status": "INTEGRITY_HALTED", "integrity_valid": False}

        # No active campaign -> remain cleanly INACTIVE (never auto-activate!)
        if camp is None:
            cnt = self._write_heartbeat(
                now_utc=now_dt,
                status="IDLE_HEALTHY",
                last_cycle_status="INACTIVE_NO_CAMPAIGN",
                next_review_utc=None,
                last_val_date=None,
            )
            return {"cycle_count": cnt, "status": "IDLE_HEALTHY", "campaign_exists": False}

        if camp["lifecycle_state"] != "ACTIVE":
            cnt = self._write_heartbeat(
                now_utc=now_dt,
                status="IDLE_HEALTHY",
                last_cycle_status=f"CAMPAIGN_{camp['lifecycle_state']}",
                next_review_utc=camp["next_scheduled_review_utc"],
                last_val_date=None,
            )
            return {"cycle_count": cnt, "status": "IDLE_HEALTHY", "lifecycle_state": camp["lifecycle_state"]}

        # Enforce fixed 4320h [start, end) termination
        term = self.runtime.enforce_observation_end(now_utc=now_dt)
        if term.get("terminated"):
            cnt = self._write_heartbeat(
                now_utc=now_dt,
                status="IDLE_HEALTHY",
                last_cycle_status="OBSERVATION_TERMINATED_4320H",
                next_review_utc=None,
                last_val_date=None,
            )
            return {"cycle_count": cnt, "status": "OBSERVATION_TERMINATED", "termination": term}

        # Daily UTC valuation recording (idempotent per UTC calendar day)
        val_date = now_dt.astimezone(timezone.utc).strftime("%Y-%m-%d")
        val_res = None
        if self.valuation_price_provider is not None:
            val_res = self.runtime.record_daily_valuation(now_utc=now_dt, current_prices=self.valuation_price_provider())

        # Scheduled 168-hour review check (never retroactively execute missed older reviews; never duplicate!)
        start_dt = _parse_utc(camp["observation_start_utc"])
        next_rev_dt = _parse_utc(camp["next_scheduled_review_utc"])
        review_res = None
        updated_next_rev = camp["next_scheduled_review_utc"]

        if now_dt >= next_rev_dt and self.quote_provider is not None and self.candles_provider is not None:
            elapsed_hours = int((next_rev_dt - start_dt).total_seconds() // 3600)
            review_idx = max(1, elapsed_hours // REVIEW_INTERVAL_HOURS)
            # Only execute if within bounded review window (no retroactive catch-up after >1h drift!)
            if (now_dt - next_rev_dt) <= timedelta(hours=1):
                try:
                    review_res = self.runtime.execute_scheduled_review(
                        review_index=review_idx,
                        review_ts_utc=next_rev_dt,
                        now_utc=now_dt,
                        quote_provider=self.quote_provider,
                        candles_by_asset=self.candles_provider(),
                    )
                    updated_next_rev = review_res["next_scheduled_review_utc"]
                except PaperRuntimeError as exc:
                    if "DUPLICATE_REVIEW_REJECTED" not in str(exc):
                        self.runtime._record_incident(camp["campaign_id"], "WARN", "REVIEW_EXECUTION_ERROR", str(exc), now_dt)
            else:
                # Advance next scheduled review without retroactive execution
                missed_k = int((now_dt - start_dt).total_seconds() // (REVIEW_INTERVAL_HOURS * 3600)) + 1
                updated_next_rev = _fmt_utc(start_dt + timedelta(hours=missed_k * REVIEW_INTERVAL_HOURS))
                with self.runtime._connect() as conn:
                    conn.execute(
                        "UPDATE runtime_campaigns SET next_scheduled_review_utc = ?, updated_at_utc = ? WHERE campaign_id = ?",
                        (updated_next_rev, _fmt_utc(now_dt), camp["campaign_id"]),
                    )
                self.runtime._record_incident(
                    camp["campaign_id"], "WARN", "MISSED_REVIEW_NOT_RETROACTIVELY_EXECUTED",
                    f"Skipped missed review at {camp['next_scheduled_review_utc']}; next={updated_next_rev}", now_dt,
                )

        cnt = self._write_heartbeat(
            now_utc=now_dt,
            status="RUNNING",
            last_cycle_status="CYCLE_OK",
            next_review_utc=updated_next_rev,
            last_val_date=val_date if val_res else None,
        )
        return {
            "cycle_count": cnt,
            "status": "RUNNING",
            "heartbeat_utc": _fmt_utc(now_dt),
            "valuation": val_res,
            "review": review_res,
            "next_scheduled_review_utc": updated_next_rev,
        }

    def run_loop(self, *, interval_sec: float = 60.0, max_cycles: Optional[int] = None) -> List[Dict[str, Any]]:
        """Run standalone scheduler process loop with single-owner lock and graceful shutdown."""
        self.acquire_owner_lock()
        results: List[Dict[str, Any]] = []
        try:
            cycles = 0
            while not self._stop_requested:
                res = self.run_once()
                results.append(res)
                cycles += 1
                if max_cycles is not None and cycles >= max_cycles:
                    break
                time.sleep(interval_sec)
        finally:
            self.release_owner_lock()
        return results


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="CBE Dedicated Paper Observation Scheduler")
    parser.add_argument("--db", required=True, help="Path to persistent SQLite paper event store")
    parser.add_argument("--interval-sec", type=float, default=60.0, help="Heartbeat/check interval in seconds")
    parser.add_argument("--max-cycles", type=int, default=None, help="Optional finite cycle limit for smoke tests")
    args = parser.parse_args(argv)

    sched = PaperObservationScheduler(Path(args.db))

    def _handle_sig(_signum: int, _frame: Any) -> None:
        sched._stop_requested = True

    signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    out = sched.run_loop(interval_sec=args.interval_sec, max_cycles=args.max_cycles)
    print(json.dumps({"scheduler_identity": PAPER_SCHEDULER_IDENTITY, "cycles_executed": len(out), "last_cycle": out[-1] if out else None}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
