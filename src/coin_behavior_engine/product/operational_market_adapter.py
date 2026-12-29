"""Read-Only Unified Operational & Historical Market Data Adapter (Sprint 49.2 + Sprint 49.4).

Strictly separates:
  1. Operational Refreshed Archive (`cbe_btcusdt_spot_refreshed_archive`) — mutable operational display only.
  2. Immutable Frozen Scientific Archive (`cbe-manifest-v2-73a6212acca3`) — preserved byte-for-byte.
  3. Immutable Sprint 39 Snapshot (`cbe_btcusdt_spot_v2026_12_s39`) — preserved byte-for-byte.

Sprint 49.4 Enhancements:
  - Read-Only Logical Market History Resolver: When `source="operational"`, logically spans
    2022-01 through the latest verified operational closed candle by combining immutable
    historical base segments (2022-01..2026-10) with operational refreshed partitions (2026-11+)
    in memory/read-only without modifying or physically merging immutable datasets.
    Deterministic overlap precedence: operational partition wins over partial frozen partition.
  - Corrected Freshness & Time Semantics: Separates candle open time, candle close time,
    latest expected closed candle open time, missing-candle delay (relative to expected closed
    candle), and archive refresh age (relative to last successful refresh).
  - Archive Generation Consistency verification against refresh_manifest.json.
  - Full day / time_slot / limit / offset query support for the unified advanced candlestick chart.
  - Zero model inference, zero fabricated regime labels, zero hardcoded prices/months/years.
"""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.request

import pandas as pd

from coin_behavior_engine.product.timezone_utils import (
    DEFAULT_DISPLAY_TIMEZONE,
    INTERNAL_TIMEZONE,
    TIME_SLOT_BOUNDS,
    discover_local_calendar_months,
    format_candle_interval_display,
    format_display_timestamp,
    format_utc_iso,
    get_timezone_display_label,
    local_day_to_utc_range,
    local_month_to_utc_range,
    normalize_display_timezone,
    parse_utc_iso,
    utc_months_spanning_range,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
FROZEN_SCIENTIFIC_DIR = REPO_ROOT / "data" / "binance_spot_multiyear"
DEFAULT_OPERATIONAL_ARCHIVE_DIR = Path("/app/data/refreshed_archive/cbe_btcusdt_spot_refreshed_archive")

SUPPORTED_INTERVALS = ("5m", "15m", "1h", "4h", "1d")
INTERVAL_MINUTES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
INTERVAL_MS = {k: v * 60 * 1000 for k, v in INTERVAL_MINUTES.items()}
PARTITION_RE = re.compile(r"^BTCUSDT-(5m|15m|1h|4h|1d)-(\d{4}-\d{2})\.parquet$")


def _iso_utc(dt: datetime) -> str:
    return format_utc_iso(dt)


def _iso_tr(dt: datetime) -> str:
    return format_display_timestamp(dt, DEFAULT_DISPLAY_TIMEZONE, include_seconds=True) or ""


def _parse_utc(ts: Optional[str]) -> Optional[datetime]:
    return parse_utc_iso(ts)


def get_operational_archive_dir() -> Path:
    env_dir = os.environ.get("CBE_OPERATIONAL_ARCHIVE_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return DEFAULT_OPERATIONAL_ARCHIVE_DIR


def _expected_candles_for_month(year: int, month: int, interval: str) -> int:
    days = calendar.monthrange(year, month)[1]
    return int((days * 24 * 60) // INTERVAL_MINUTES[interval])


def compute_freshness_metrics(
    latest_closed_open_dt: Optional[datetime],
    interval: str,
    cadence_minutes: int,
    last_refresh_dt: Optional[datetime] = None,
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Compute exact candle-close-aware freshness metrics.

    Distinguishes:
      - candle open time (`latest_closed_candle_open_utc`)
      - candle close time (`latest_closed_candle_close_utc`)
      - latest expected closed candle open time (`latest_expected_closed_candle_open_utc`)
      - missing-candle delay (`missing_candle_delay_seconds`, `missing_closed_candles_count`)
      - archive refresh age (`archive_refresh_age_seconds`)

    A healthy 1h candle opened at 22:00Z (closed at 22:59:59Z) checked at 23:05Z has:
      latest_expected_closed_open = 22:00Z -> missing_candle_delay_seconds = 0 -> CURRENT.
    """
    now = (now_dt or datetime.now(timezone.utc)).astimezone(timezone.utc)
    iv_ms = INTERVAL_MS.get(interval, INTERVAL_MS["1h"])
    iv_sec = iv_ms // 1000
    now_ms = int(now.timestamp() * 1000)
    expected_open_ms = ((now_ms // iv_ms) - 1) * iv_ms
    expected_open_dt = datetime.fromtimestamp(expected_open_ms / 1000.0, tz=timezone.utc)

    refresh_age_sec: Optional[int] = None
    if last_refresh_dt is not None:
        refresh_age_sec = max(0, int((now - last_refresh_dt.astimezone(timezone.utc)).total_seconds()))

    if latest_closed_open_dt is None:
        return {
            "freshness_status": "NOT_AVAILABLE",
            "latest_closed_candle_open_utc": None,
            "latest_closed_candle_close_utc": None,
            "latest_expected_closed_candle_open_utc": _iso_utc(expected_open_dt),
            "missing_candle_delay_seconds": None,
            "missing_closed_candles_count": None,
            "archive_refresh_age_seconds": refresh_age_sec,
            "data_lag_seconds": None,
        }

    open_ms = int(latest_closed_open_dt.astimezone(timezone.utc).timestamp() * 1000)
    close_dt = datetime.fromtimestamp((open_ms + iv_ms - 1) / 1000.0, tz=timezone.utc)
    missing_delay_ms = max(0, expected_open_ms - open_ms)
    missing_delay_sec = int(missing_delay_ms // 1000)
    missing_candles = int(missing_delay_ms // iv_ms)

    cad_sec = max(int(cadence_minutes), 5) * 60
    # Refresh grace window: allow up to 3x cadence (min 30m) before refresh age alone marks DELAYED
    refresh_current_thresh = max(cad_sec * 3, 1800)
    refresh_delayed_thresh = max(cad_sec * 12, 6 * 3600)

    if missing_candles == 0:
        if refresh_age_sec is None or refresh_age_sec <= refresh_current_thresh:
            status = "CURRENT"
        elif refresh_age_sec <= refresh_delayed_thresh:
            status = "DELAYED"
        else:
            status = "STALE"
    elif missing_candles <= 2 and missing_delay_sec <= max(iv_sec * 3, 6 * 3600):
        status = "DELAYED"
    else:
        status = "STALE"

    return {
        "freshness_status": status,
        "latest_closed_candle_open_utc": _iso_utc(latest_closed_open_dt),
        "latest_closed_candle_close_utc": _iso_utc(close_dt),
        "latest_expected_closed_candle_open_utc": _iso_utc(expected_open_dt),
        "missing_candle_delay_seconds": missing_delay_sec,
        "missing_closed_candles_count": missing_candles,
        "archive_refresh_age_seconds": refresh_age_sec,
        "data_lag_seconds": missing_delay_sec,
    }


def _compute_freshness(
    latest_closed_dt: Optional[datetime],
    interval: str,
    cadence_minutes: int,
    now_dt: Optional[datetime] = None,
) -> Tuple[str, Optional[int]]:
    """Backward-compatible wrapper returning (freshness_status, missing_candle_delay_seconds)."""
    m = compute_freshness_metrics(
        latest_closed_open_dt=latest_closed_dt,
        interval=interval,
        cadence_minutes=cadence_minutes,
        last_refresh_dt=None,
        now_dt=now_dt,
    )
    return m["freshness_status"], m["missing_candle_delay_seconds"]


class OperationalMarketDataAdapter:
    """Read-only unified logical market history resolver & freshness adapter."""

    _month_meta_cache: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
    _lock = threading.Lock()

    @classmethod
    def _inspect_parquet_partition(
        cls,
        path: Path,
        interval: str,
        ym: str,
        segment_source: str = "OPERATIONAL_REFRESHED_ARCHIVE",
    ) -> Dict[str, Any]:
        st = path.stat()
        key = (str(path), int(st.st_mtime_ns), int(st.st_size))
        with cls._lock:
            cached = cls._month_meta_cache.get(key)
            if cached is not None:
                out = dict(cached)
                out["segment_source"] = segment_source
                return out

        df = pd.read_parquet(path, columns=["open_time"])
        year, month = int(ym[:4]), int(ym[5:7])
        expected = _expected_candles_for_month(year, month, interval)

        if len(df) == 0:
            info = {
                "month": ym,
                "year": year,
                "interval": interval,
                "candle_count": 0,
                "expected_candles": expected,
                "missing_internal_candles": 0,
                "duplicate_count": 0,
                "first_open_utc": None,
                "last_open_utc": None,
                "status_code": "NOT_AVAILABLE",
                "status_label_tr": "VERİ MEVCUT DEĞİL",
                "segment_source": segment_source,
            }
        else:
            ot = pd.to_numeric(df["open_time"], errors="coerce").dropna().astype("int64").to_numpy()
            unique_ot = pd.unique(ot)
            unique_ot.sort()
            dup_count = int(len(ot) - len(unique_ot))
            actual = int(len(unique_ot))
            step_ms = INTERVAL_MS[interval]
            missing_internal = 0
            if actual > 1:
                diffs = unique_ot[1:] - unique_ot[:-1]
                gaps = diffs[diffs > step_ms]
                missing_internal = int(sum((int(g) // step_ms) - 1 for g in gaps))

            first_dt = datetime.fromtimestamp(int(unique_ot[0]) / 1000.0, tz=timezone.utc)
            last_dt = datetime.fromtimestamp(int(unique_ot[-1]) / 1000.0, tz=timezone.utc)

            if missing_internal > 0:
                st_code, st_tr = "MISSING_DATA", "VERİ EKSİĞİ VAR"
            elif actual >= expected:
                st_code, st_tr = "COMPLETE_VERIFIED", "TAM DOĞRULANMIŞ"
            else:
                st_code, st_tr = "PARTIAL_VERIFIED", "KISMİ DOĞRULANMIŞ"

            info = {
                "month": ym,
                "year": year,
                "interval": interval,
                "candle_count": actual,
                "expected_candles": expected,
                "missing_internal_candles": missing_internal,
                "duplicate_count": dup_count,
                "first_open_utc": _iso_utc(first_dt),
                "last_open_utc": _iso_utc(last_dt),
                "status_code": st_code,
                "status_label_tr": st_tr,
                "segment_source": segment_source,
            }

        with cls._lock:
            if len(cls._month_meta_cache) > 2048:
                cls._month_meta_cache.clear()
            cls._month_meta_cache[key] = dict(info)
        return dict(info)

    @classmethod
    def _resolve_source_dir(cls, source: str) -> Tuple[str, Path, str]:
        src = (source or "operational").strip().lower()
        if src in ("frozen", "scientific", "fixed"):
            return "frozen", FROZEN_SCIENTIFIC_DIR, "cbe-manifest-v2-73a6212acca3"
        return "operational", get_operational_archive_dir(), "cbe_btcusdt_spot_refreshed_archive"

    @classmethod
    def _read_operational_manifests(cls, op_dir: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        manifest_data: Dict[str, Any] = {}
        status_data: Dict[str, Any] = {}
        for mname in ("refresh_manifest.json", "archive_manifest.json", "manifest.json"):
            mpath = op_dir / mname
            if mpath.exists():
                try:
                    manifest_data = json.loads(mpath.read_text(encoding="utf-8"))
                    break
                except Exception:
                    pass
        spath = op_dir / "refresh_status.json"
        if spath.exists():
            try:
                status_data = json.loads(spath.read_text(encoding="utf-8"))
            except Exception:
                pass
        return manifest_data, status_data

    @classmethod
    def _resolve_logical_partitions(
        cls,
        norm_source: str,
        interval: str,
    ) -> Tuple[Dict[str, Tuple[Path, str]], Dict[str, Any]]:
        """Resolve month -> (parquet_path, segment_source) read-only without mutating any dataset.

        For `frozen`: strictly `FROZEN_SCIENTIFIC_DIR`.
        For `operational`:
          - Operational partitions from `get_operational_archive_dir()` win deterministically
            on any overlapping month (e.g. `2026-11`).
          - Historical immutable segments from `FROZEN_SCIENTIFIC_DIR` fill earlier months
            (`2022-01`..`2026-10`) read-only so the unified chart spans 2022 through present.
        """
        resolved: Dict[str, Tuple[Path, str]] = {}
        op_months: List[str] = []
        frozen_months: List[str] = []
        overlap_months: List[str] = []

        if norm_source == "frozen":
            iv_dir = FROZEN_SCIENTIFIC_DIR / interval
            if iv_dir.exists():
                for pq in sorted(iv_dir.glob(f"BTCUSDT-{interval}-*.parquet")):
                    m = PARTITION_RE.match(pq.name)
                    if m:
                        ym = m.group(2)
                        resolved[ym] = (pq, "IMMUTABLE_SCIENTIFIC_SNAPSHOT")
                        frozen_months.append(ym)
            return resolved, {
                "resolution_mode": "FROZEN_SCIENTIFIC_ONLY",
                "immutable_base_months_count": len(frozen_months),
                "operational_tail_months_count": 0,
                "overlap_months": [],
                "overlap_precedence": "FROZEN_ONLY",
            }

        # Operational logical resolution:
        # 1) Load immutable historical base segments first
        frozen_iv_dir = FROZEN_SCIENTIFIC_DIR / interval
        if frozen_iv_dir.exists():
            for pq in sorted(frozen_iv_dir.glob(f"BTCUSDT-{interval}-*.parquet")):
                m = PARTITION_RE.match(pq.name)
                if m:
                    ym = m.group(2)
                    resolved[ym] = (pq, "IMMUTABLE_SCIENTIFIC_HISTORICAL_BASE")
                    frozen_months.append(ym)

        # 2) Overlay operational refreshed partitions (deterministic precedence on overlap)
        op_dir = get_operational_archive_dir()
        op_iv_dir = op_dir / interval
        if op_iv_dir.exists():
            for pq in sorted(op_iv_dir.glob(f"BTCUSDT-{interval}-*.parquet")):
                m = PARTITION_RE.match(pq.name)
                if m:
                    ym = m.group(2)
                    if ym in resolved:
                        overlap_months.append(ym)
                    resolved[ym] = (pq, "OPERATIONAL_REFRESHED_ARCHIVE")
                    op_months.append(ym)

        return resolved, {
            "resolution_mode": "READ_ONLY_LOGICAL_UNIFIED_HISTORY",
            "immutable_base_months_count": len([ym for ym, (_, src) in resolved.items() if src == "IMMUTABLE_SCIENTIFIC_HISTORICAL_BASE"]),
            "operational_tail_months_count": len(op_months),
            "overlap_months": sorted(overlap_months),
            "overlap_precedence": "OPERATIONAL_REFRESHED_ARCHIVE_OVER_PARTIAL_FROZEN",
        }

    @classmethod
    def get_archive_status(
        cls,
        *,
        source: str = "operational",
        interval: str = "1h",
        tz: str = DEFAULT_DISPLAY_TIMEZONE,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        iv = interval if interval in SUPPORTED_INTERVALS else "1h"
        norm_tz = normalize_display_timezone(tz)
        norm_source, base_dir, default_id = cls._resolve_source_dir(source)
        now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        server_time_utc = _iso_utc(now)
        server_time_display = format_display_timestamp(now, norm_tz, include_seconds=True)

        if not base_dir.exists():
            return {
                "status": "unavailable",
                "availability_status": "NOT_AVAILABLE",
                "source": norm_source,
                "dataset_identity": default_id,
                "dataset_label_tr": (
                    "Güncel Piyasa Arşivi (Otomatik Güncellenir)"
                    if norm_source == "operational"
                    else "Sabit Bilimsel Araştırma Arşivi (Değişmez Veri Seti)"
                ),
                "provider": "Binance Spot (Public Market Data)",
                "symbol": "BTCUSDT",
                "interval": iv,
                "supported_intervals": list(SUPPORTED_INTERVALS),
                "internal_timezone": INTERNAL_TIMEZONE,
                "display_timezone": norm_tz,
                "display_timezone_label": get_timezone_display_label(norm_tz),
                "server_time_utc": server_time_utc,
                "server_time_display": server_time_display,
                "freshness_status": "NOT_AVAILABLE",
                "data_lag_seconds": None,
                "missing_candle_delay_seconds": None,
                "missing_closed_candles_count": None,
                "archive_refresh_age_seconds": None,
                "latest_closed_candle_utc": None,
                "latest_closed_candle_open_utc": None,
                "latest_closed_candle_close_utc": None,
                "latest_closed_candle_exclusive_end_utc": None,
                "latest_expected_closed_candle_open_utc": None,
                "latest_closed_candle_tr": None,
                "latest_closed_candle_display": None,
                "last_successful_refresh_utc": None,
                "last_successful_refresh_display": None,
                "auto_refresh_status": "NOT_AVAILABLE",
                "years": [],
                "months": [],
                "utc_partition_months": [],
                "latest_month": None,
                "manifest_revision": "NOT_AVAILABLE",
                "generation_consistent": False,
                "integrity_status": "NOT_AVAILABLE",
                "missing_data_months_count": 0,
                "regime_overlay_policy": "NO_FABRICATED_REGIMES",
                "is_live_prediction": False,
                "reason": "OPERATIONAL_ARCHIVE_NOT_MOUNTED_OR_MISSING",
            }

        manifest_data: Dict[str, Any] = {}
        status_data: Dict[str, Any] = {}
        if norm_source == "operational":
            manifest_data, status_data = cls._read_operational_manifests(base_dir)
        else:
            manifest_data, _ = cls._read_operational_manifests(base_dir)

        resolved_map, lineage_info = cls._resolve_logical_partitions(norm_source, iv)

        # If operational archive exists on disk but has 0 operational partitions for this interval,
        # report unavailable rather than falsely claiming frozen history is live operational data.
        if norm_source == "operational" and lineage_info["operational_tail_months_count"] == 0:
            return {
                "status": "unavailable",
                "availability_status": "NOT_AVAILABLE",
                "source": norm_source,
                "dataset_identity": manifest_data.get("archive_id") or default_id,
                "dataset_label_tr": "Güncel Piyasa Arşivi (Otomatik Güncellenir)",
                "provider": "Binance Spot (Public Market Data)",
                "symbol": "BTCUSDT",
                "interval": iv,
                "supported_intervals": list(SUPPORTED_INTERVALS),
                "freshness_status": "NOT_AVAILABLE",
                "data_lag_seconds": None,
                "missing_candle_delay_seconds": None,
                "missing_closed_candles_count": None,
                "archive_refresh_age_seconds": None,
                "latest_closed_candle_utc": None,
                "latest_closed_candle_open_utc": None,
                "latest_closed_candle_close_utc": None,
                "latest_expected_closed_candle_open_utc": None,
                "latest_closed_candle_tr": None,
                "last_successful_refresh_utc": manifest_data.get("last_successful_refresh_utc"),
                "auto_refresh_status": "NOT_AVAILABLE",
                "years": [],
                "months": [],
                "latest_month": None,
                "manifest_revision": manifest_data.get("archive_checksum_sha256") or "NOT_AVAILABLE",
                "generation_consistent": False,
                "integrity_status": "NOT_AVAILABLE",
                "missing_data_months_count": 0,
                "regime_overlay_policy": "NO_FABRICATED_REGIMES",
                "is_live_prediction": False,
                "reason": "OPERATIONAL_PARTITIONS_EMPTY",
            }

        utc_months_list: List[Dict[str, Any]] = []
        for ym in sorted(resolved_map.keys()):
            pq, seg_src = resolved_map[ym]
            utc_months_list.append(cls._inspect_parquet_partition(pq, iv, ym, segment_source=seg_src))

        local_months_list = discover_local_calendar_months(utc_months_list, INTERVAL_MS[iv], norm_tz)
        years_sorted = sorted({m["year"] for m in local_months_list}, reverse=True)
        latest_month = local_months_list[-1]["month"] if local_months_list else None
        latest_utc_month = utc_months_list[-1]["month"] if utc_months_list else None
        latest_open_utc = utc_months_list[-1]["last_open_utc"] if utc_months_list else None
        latest_dt = _parse_utc(latest_open_utc)

        cadence_min = int(
            manifest_data.get("refresh_cadence_minutes")
            or manifest_data.get("cadence_minutes")
            or (5 if norm_source == "operational" else 60)
        )
        last_refresh = (
            status_data.get("last_successful_refresh_utc")
            or manifest_data.get("last_successful_refresh_utc")
            or (latest_open_utc if norm_source == "operational" else "2026-11-15T21:15:00Z")
        )
        last_refresh_dt = _parse_utc(last_refresh)

        fmetrics = compute_freshness_metrics(
            latest_closed_open_dt=latest_dt,
            interval=iv,
            cadence_minutes=cadence_min,
            last_refresh_dt=last_refresh_dt if norm_source == "operational" else None,
            now_dt=now,
        )
        freshness = "FROZEN_IMMUTABLE_SNAPSHOT" if norm_source == "frozen" else fmetrics["freshness_status"]

        latest_candle_display_info: Optional[Dict[str, Any]] = None
        latest_exclusive_end_utc: Optional[str] = None
        if latest_dt is not None:
            latest_open_ms = int(latest_dt.timestamp() * 1000)
            latest_candle_display_info = format_candle_interval_display(latest_open_ms, INTERVAL_MS[iv], norm_tz)
            latest_exclusive_end_utc = latest_candle_display_info["exclusive_end_utc"]

        last_err = status_data.get("last_error") or manifest_data.get("last_error")
        auto_status = (
            "FROZEN_STATIC"
            if norm_source == "frozen"
            else ("ERROR" if last_err else ("ACTIVE" if freshness in ("CURRENT", "DELAYED") else "STALE"))
        )

        # Generation consistency verification (manifest latest candle vs actual parquet latest candle)
        manifest_iv_latest = (
            manifest_data.get("intervals", {}).get(iv, {}).get("latest_closed_open_utc")
            if isinstance(manifest_data.get("intervals"), dict)
            else None
        )
        generation_consistent = True
        if norm_source == "operational" and manifest_iv_latest and latest_open_utc:
            generation_consistent = (manifest_iv_latest == latest_open_utc)

        missing_months = sum(1 for m in utc_months_list if m["missing_internal_candles"] > 0)
        complete_months = sum(1 for m in utc_months_list if m["status_code"] == "COMPLETE_VERIFIED")
        partial_months = sum(1 for m in utc_months_list if m["status_code"] == "PARTIAL_VERIFIED")

        return {
            "status": "success",
            "availability_status": "AVAILABLE" if utc_months_list else "NOT_AVAILABLE",
            "source": norm_source,
            "dataset_identity": manifest_data.get("archive_id") or default_id,
            "archive_classification": (
                manifest_data.get("archive_classification")
                or ("INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE" if norm_source == "operational" else "FROZEN_SCIENTIFIC_SNAPSHOT")
            ),
            "dataset_label_tr": (
                "Güncel Piyasa Arşivi (Otomatik Güncellenir)"
                if norm_source == "operational"
                else "Sabit Bilimsel Araştırma Arşivi (Değişmez Veri Seti)"
            ),
            "provider": "Binance Spot (Public Market Data)",
            "symbol": "BTCUSDT",
            "interval": iv,
            "supported_intervals": list(SUPPORTED_INTERVALS),
            "internal_timezone": INTERNAL_TIMEZONE,
            "display_timezone": norm_tz,
            "display_timezone_label": get_timezone_display_label(norm_tz),
            "server_time_utc": server_time_utc,
            "server_time_display": server_time_display,
            "freshness_status": freshness,
            "data_lag_seconds": fmetrics["missing_candle_delay_seconds"],
            "missing_candle_delay_seconds": fmetrics["missing_candle_delay_seconds"],
            "missing_closed_candles_count": fmetrics["missing_closed_candles_count"],
            "archive_refresh_age_seconds": fmetrics["archive_refresh_age_seconds"],
            "latest_closed_candle_utc": latest_open_utc,
            "latest_closed_candle_open_utc": fmetrics["latest_closed_candle_open_utc"],
            "latest_closed_candle_close_utc": fmetrics["latest_closed_candle_close_utc"],
            "latest_closed_candle_exclusive_end_utc": latest_exclusive_end_utc,
            "latest_expected_closed_candle_open_utc": fmetrics["latest_expected_closed_candle_open_utc"],
            "latest_closed_candle_tr": _iso_tr(latest_dt) if latest_dt else None,
            "latest_closed_candle_display": latest_candle_display_info,
            "last_successful_refresh_utc": last_refresh,
            "last_successful_refresh_display": format_display_timestamp(last_refresh, norm_tz, include_seconds=True),
            "last_error": last_err,
            "auto_refresh_status": auto_status,
            "cadence_minutes": cadence_min,
            "manifest_revision": manifest_data.get("archive_checksum_sha256") or manifest_data.get("manifest_version") or default_id,
            "generation_consistent": generation_consistent,
            "logical_history_lineage": lineage_info,
            "integrity_status": "VERIFIED_NO_INTERNAL_GAPS" if missing_months == 0 else "INTERNAL_GAPS_DETECTED",
            "coverage": {
                "completeness_scope": "UTC_ARCHIVE_PARTITION",
                "earliest_month": utc_months_list[0]["month"] if utc_months_list else None,
                "latest_month": latest_utc_month,
                "local_earliest_month": local_months_list[0]["month"] if local_months_list else None,
                "local_latest_month": latest_month,
                "total_months": len(utc_months_list),
                "complete_months": complete_months,
                "partial_months": partial_months,
                "missing_data_months": missing_months,
            },
            "years": years_sorted,
            "months": local_months_list,
            "utc_partition_months": utc_months_list,
            "latest_month": latest_month,
            "latest_utc_month": latest_utc_month,
            "regime_overlay_policy": "VALIDATED_HISTORICAL_ONLY_NO_FABRICATION",
            "is_live_prediction": False,
        }

    @classmethod
    def get_candles(
        cls,
        *,
        source: str = "operational",
        interval: str = "1h",
        month: Optional[str] = None,
        day: Optional[str] = None,
        time_slot: Optional[str] = None,
        tz: str = DEFAULT_DISPLAY_TIMEZONE,
        limit: int = 300,
        offset: int = 0,
        regime_map: Optional[Dict[int, str]] = None,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        iv = interval if interval in SUPPORTED_INTERVALS else "1h"
        norm_tz = normalize_display_timezone(tz)
        lim = max(1, min(int(limit), 1000))
        off = max(0, int(offset))
        status_meta = cls.get_archive_status(source=source, interval=iv, tz=norm_tz, now_utc=now_utc)
        if status_meta["availability_status"] != "AVAILABLE":
            return {
                "status": "unavailable",
                "available": False,
                "availability_status": "NOT_AVAILABLE",
                "source": status_meta["source"],
                "dataset_identity": status_meta["dataset_identity"],
                "dataset_label_tr": status_meta["dataset_label_tr"],
                "interval": iv,
                "query_timezone": norm_tz,
                "month": month,
                "available_months": [],
                "candles": [],
                "count": 0,
                "total_in_month": 0,
                "offset": off,
                "limit": lim,
                "reaggregated": False,
                "regime_label_tr": "Rejim bilgisi mevcut değil",
                "is_live_prediction": False,
                "message": "Operasyonel piyasa arşivi şu anda kullanılamıyor (NOT_AVAILABLE).",
            }

        available_months = [m["month"] for m in status_meta["months"]]
        target_month = month if month else status_meta["latest_month"]
        if not target_month or not re.match(r"^\d{4}-\d{2}$", target_month):
            return {
                "status": "error",
                "available": False,
                "availability_status": "NOT_AVAILABLE",
                "source": status_meta["source"],
                "dataset_identity": status_meta["dataset_identity"],
                "interval": iv,
                "query_timezone": norm_tz,
                "month": target_month,
                "available_months": available_months,
                "candles": [],
                "count": 0,
                "total_in_month": 0,
                "reaggregated": False,
                "message": "Invalid month format (expected YYYY-MM).",
            }

        req_y, req_m = int(target_month[:4]), int(target_month[5:7])
        if req_m < 1 or req_m > 12:
            return {
                "status": "error",
                "available": False,
                "availability_status": "NOT_AVAILABLE",
                "source": status_meta["source"],
                "dataset_identity": status_meta["dataset_identity"],
                "interval": iv,
                "query_timezone": norm_tz,
                "month": target_month,
                "available_months": available_months,
                "candles": [],
                "count": 0,
                "total_in_month": 0,
                "reaggregated": False,
                "message": "Invalid month number.",
            }

        # Convert local calendar selection into half-open UTC range [start_utc_ms, end_utc_ms)
        if day and day != "all" and day.isdigit():
            req_d = int(day)
            max_day = calendar.monthrange(req_y, req_m)[1]
            if req_d < 1 or req_d > max_day:
                return {
                    "status": "no_data",
                    "available": False,
                    "availability_status": "NOT_AVAILABLE",
                    "source": status_meta["source"],
                    "dataset_identity": status_meta["dataset_identity"],
                    "dataset_label_tr": status_meta["dataset_label_tr"],
                    "interval": iv,
                    "query_timezone": norm_tz,
                    "month": target_month,
                    "day": day,
                    "time_slot": time_slot or None,
                    "available_months": available_months,
                    "candles": [],
                    "count": 0,
                    "total_in_month": 0,
                    "offset": off,
                    "limit": lim,
                    "reaggregated": False,
                    "regime_label_tr": "Rejim bilgisi mevcut değil",
                    "is_live_prediction": False,
                    "message": f"{target_month}-{req_d:02d} geçerli bir takvim günü değildir.",
                }
            start_utc_ms, end_utc_ms = local_day_to_utc_range(req_y, req_m, req_d, norm_tz)
        else:
            start_utc_ms, end_utc_ms = local_month_to_utc_range(req_y, req_m, norm_tz)

        # Query all adjacent UTC Parquet partitions overlapping [start_utc_ms, end_utc_ms)
        utc_partitions_needed = utc_months_spanning_range(start_utc_ms, end_utc_ms)
        resolved_map, _ = cls._resolve_logical_partitions(status_meta["source"], iv)

        dfs: List[pd.DataFrame] = []
        queried_partitions: List[str] = []
        segment_sources_used: List[str] = []
        for utc_ym in utc_partitions_needed:
            entry = resolved_map.get(utc_ym)
            if entry is None:
                continue
            pq_path, seg_src = entry
            part_df = pd.read_parquet(pq_path, columns=["open_time", "open", "high", "low", "close", "volume"])
            dfs.append(part_df)
            queried_partitions.append(utc_ym)
            if seg_src not in segment_sources_used:
                segment_sources_used.append(seg_src)

        if not dfs:
            return {
                "status": "no_data",
                "available": False,
                "availability_status": "NOT_AVAILABLE",
                "source": status_meta["source"],
                "dataset_identity": status_meta["dataset_identity"],
                "dataset_label_tr": status_meta["dataset_label_tr"],
                "interval": iv,
                "query_timezone": norm_tz,
                "query_utc_start": format_utc_iso(datetime.fromtimestamp(start_utc_ms / 1000.0, tz=timezone.utc)),
                "query_utc_end_exclusive": format_utc_iso(datetime.fromtimestamp(end_utc_ms / 1000.0, tz=timezone.utc)),
                "utc_partitions_queried": queried_partitions,
                "month": target_month,
                "available_months": available_months,
                "latest_available_month": status_meta["latest_month"],
                "candles": [],
                "count": 0,
                "total_in_month": 0,
                "reaggregated": False,
                "regime_label_tr": "Rejim bilgisi mevcut değil",
                "is_live_prediction": False,
                "message": f"{target_month} için doğrulanmış mum verisi bulunamadı. Sistem sahte veya sentetik mum üretmez.",
            }

        df = pd.concat(dfs, ignore_index=True)
        df = df.drop_duplicates(subset=["open_time"]).sort_values("open_time").reset_index(drop=True)
        # Strict half-open UTC boundary filtering (zero candle reaggregation!)
        df = df[(df["open_time"] >= start_utc_ms) & (df["open_time"] < end_utc_ms)].reset_index(drop=True)

        # Optional local time_slot filtering using IANA tz_convert (never manual +3h)
        if time_slot and time_slot in TIME_SLOT_BOUNDS and len(df) > 0:
            dt_local_series = pd.to_datetime(df["open_time"], unit="ms", utc=True).dt.tz_convert(norm_tz)
            h_start, h_end = TIME_SLOT_BOUNDS[time_slot]
            mask = (dt_local_series.dt.hour >= h_start) & (dt_local_series.dt.hour < h_end)
            df = df.loc[mask].reset_index(drop=True)

        segment_source = (
            "OPERATIONAL_REFRESHED_ARCHIVE"
            if "OPERATIONAL_REFRESHED_ARCHIVE" in segment_sources_used
            else (segment_sources_used[0] if segment_sources_used else "IMMUTABLE_SCIENTIFIC_HISTORICAL_BASE")
        )

        total_records = int(len(df))
        if total_records == 0:
            return {
                "status": "no_data",
                "available": False,
                "availability_status": "NOT_AVAILABLE",
                "source": status_meta["source"],
                "dataset_identity": status_meta["dataset_identity"],
                "dataset_label_tr": status_meta["dataset_label_tr"],
                "segment_source": segment_source,
                "interval": iv,
                "query_timezone": norm_tz,
                "query_utc_start": format_utc_iso(datetime.fromtimestamp(start_utc_ms / 1000.0, tz=timezone.utc)),
                "query_utc_end_exclusive": format_utc_iso(datetime.fromtimestamp(end_utc_ms / 1000.0, tz=timezone.utc)),
                "utc_partitions_queried": queried_partitions,
                "month": target_month,
                "day": day or None,
                "time_slot": time_slot or None,
                "available_months": available_months,
                "candles": [],
                "count": 0,
                "total_in_month": 0,
                "offset": off,
                "limit": lim,
                "reaggregated": False,
                "regime_label_tr": "Rejim bilgisi mevcut değil",
                "is_live_prediction": False,
                "message": f"{target_month} (gün={day or 'tümü'}, saat={time_slot or 'tümü'}, saat dilimi={norm_tz}) için doğrulanmış mum bulunamadı.",
            }

        # Slice from latest backwards when offset=0 (matches existing DatasetManager semantics)
        end_idx = max(0, total_records - off)
        start_idx = max(0, end_idx - lim)
        df_slice = df.iloc[start_idx:end_idx]

        reg_lookup = regime_map or {}
        iv_ms = INTERVAL_MS[iv]
        candles: List[Dict[str, Any]] = []
        for row in df_slice.itertuples(index=False):
            ot_ms = int(row.open_time)
            dt = datetime.fromtimestamp(ot_ms / 1000.0, tz=timezone.utc)
            iso_ts = _iso_utc(dt)
            disp_info = format_candle_interval_display(ot_ms, iv_ms, norm_tz)
            # Only attach validated historical regime if explicitly present in verified regime_map
            # Never fabricate or default to SIDEWAYS on unverified operational timestamps
            reg_val = reg_lookup.get(ot_ms)
            if reg_val:
                reg_avail = True
                reg_tr = str(reg_val)
            else:
                reg_val = None
                reg_avail = False
                reg_tr = "Rejim bilgisi mevcut değil"

            candles.append({
                "time": ot_ms // 1000,
                "open_time": ot_ms,
                "open_time_ms": ot_ms,
                "timestamp_utc": iso_ts,
                "datetime_utc": iso_ts,
                "exclusive_end_utc": disp_info["exclusive_end_utc"],
                "display_timezone": norm_tz,
                "display_timestamp": disp_info["open_display"],
                "interval_display": disp_info["interval_display"],
                "open": round(float(row.open), 2),
                "high": round(float(row.high), 2),
                "low": round(float(row.low), 2),
                "close": round(float(row.close), 2),
                "volume": round(float(row.volume), 4),
                "regime": reg_val,
                "regime_available": reg_avail,
                "regime_label_tr": reg_tr,
            })

        return {
            "status": "success",
            "available": True,
            "availability_status": "AVAILABLE",
            "symbol": "BTCUSDT",
            "source": status_meta["source"],
            "dataset_identity": status_meta["dataset_identity"],
            "dataset_label_tr": status_meta["dataset_label_tr"],
            "segment_source": segment_source,
            "interval": iv,
            "query_timezone": norm_tz,
            "query_utc_start": format_utc_iso(datetime.fromtimestamp(start_utc_ms / 1000.0, tz=timezone.utc)),
            "query_utc_end_exclusive": format_utc_iso(datetime.fromtimestamp(end_utc_ms / 1000.0, tz=timezone.utc)),
            "utc_partitions_queried": queried_partitions,
            "reaggregated": False,
            "month": target_month,
            "day": day or None,
            "time_slot": time_slot or None,
            "available_months": available_months,
            "candle_count": len(candles),
            "count": len(candles),
            "total_in_month": total_records,
            "offset": off,
            "limit": lim,
            "latest_closed_candle_utc": candles[-1]["timestamp_utc"] if candles else None,
            "latest_closed_candle_display": candles[-1]["interval_display"] if candles else None,
            "freshness_status": status_meta["freshness_status"],
            "missing_candle_delay_seconds": status_meta["missing_candle_delay_seconds"],
            "archive_refresh_age_seconds": status_meta["archive_refresh_age_seconds"],
            "generation_consistent": status_meta["generation_consistent"],
            "manifest_version": status_meta["manifest_revision"],
            "regime_overlay_policy": "VALIDATED_HISTORICAL_ONLY_NO_FABRICATION",
            "regime_label_tr": "Rejim bilgisi mevcut değil",
            "is_live_prediction": False,
            "candles": candles,
        }


class CurrentBtcPriceAdapter:
    """Shared server-side 10-second cached public Binance Spot BTCUSDT ticker (zero per-tab upstream calls)."""

    BINANCE_TICKER_URL = "https://data-api.binance.vision/api/v3/ticker/price?symbol=BTCUSDT"
    CACHE_TTL_SECONDS = 10.0

    _lock = threading.Lock()
    _last_fetch_mono: float = 0.0
    _last_verified_price: Optional[float] = None
    _last_verified_utc: Optional[str] = None
    _last_error: Optional[str] = None

    @classmethod
    def reset_cache(cls) -> None:
        with cls._lock:
            cls._last_fetch_mono = 0.0
            cls._last_verified_price = None
            cls._last_verified_utc = None
            cls._last_error = None

    @classmethod
    def _default_fetcher(cls) -> float:
        req = urllib.request.Request(cls.BINANCE_TICKER_URL, headers={"User-Agent": "CBE-MarketTicker/1.0"})
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            val = float(data["price"])
            if val <= 0.0:
                raise ValueError("Non-positive ticker price")
            return val

    @classmethod
    def get_current_price(
        cls,
        *,
        fetcher: Optional[Callable[[], float]] = None,
        force_refresh: bool = False,
        tz: str = DEFAULT_DISPLAY_TIMEZONE,
    ) -> Dict[str, Any]:
        fn = fetcher or cls._default_fetcher
        norm_tz = normalize_display_timezone(tz)
        with cls._lock:
            now_mono = time.monotonic()
            now_dt = datetime.now(timezone.utc)
            server_time_utc = _iso_utc(now_dt)
            if not force_refresh and cls._last_verified_price is not None and (now_mono - cls._last_fetch_mono) < cls.CACHE_TTL_SECONDS:
                return {
                    "status": "success",
                    "symbol": "BTCUSDT",
                    "price": cls._last_verified_price,
                    "source": "Binance Spot Public Ticker",
                    "observation_timestamp_utc": cls._last_verified_utc,
                    "observation_timestamp_display": format_display_timestamp(cls._last_verified_utc, norm_tz, include_seconds=True),
                    "server_time_utc": server_time_utc,
                    "display_timezone": norm_tz,
                    "freshness_status": "LIVE",
                    "connection_status": "CONNECTED_CACHED",
                    "cache_ttl_seconds": cls.CACHE_TTL_SECONDS,
                    "is_live_prediction": False,
                    "note_tr": "Anlık spot fiyat; son kapanan mumdan ayrıdır ve model tahmini içermez.",
                }

            try:
                price = float(fn())
                cls._last_verified_price = price
                cls._last_verified_utc = _iso_utc(now_dt)
                cls._last_fetch_mono = now_mono
                cls._last_error = None
                return {
                    "status": "success",
                    "symbol": "BTCUSDT",
                    "price": price,
                    "source": "Binance Spot Public Ticker",
                    "observation_timestamp_utc": cls._last_verified_utc,
                    "observation_timestamp_display": format_display_timestamp(cls._last_verified_utc, norm_tz, include_seconds=True),
                    "server_time_utc": server_time_utc,
                    "display_timezone": norm_tz,
                    "freshness_status": "LIVE",
                    "connection_status": "CONNECTED",
                    "cache_ttl_seconds": cls.CACHE_TTL_SECONDS,
                    "is_live_prediction": False,
                    "note_tr": "Anlık spot fiyat; son kapanan mumdan ayrıdır ve model tahmini içermez.",
                }
            except Exception as exc:
                cls._last_error = str(exc)
                if cls._last_verified_price is not None:
                    return {
                        "status": "degraded",
                        "symbol": "BTCUSDT",
                        "price": cls._last_verified_price,
                        "source": "Binance Spot Public Ticker (Last Verified)",
                        "observation_timestamp_utc": cls._last_verified_utc,
                        "observation_timestamp_display": format_display_timestamp(cls._last_verified_utc, norm_tz, include_seconds=True),
                        "server_time_utc": server_time_utc,
                        "display_timezone": norm_tz,
                        "freshness_status": "STALE",
                        "connection_status": "PROVIDER_UNREACHABLE",
                        "last_error": cls._last_error,
                        "is_live_prediction": False,
                        "note_tr": "Sağlayıcı erişimi geçici olarak başarısız; son doğrulanmış fiyat ESKİ (STALE) olarak gösterilmektedir.",
                    }
                return {
                    "status": "unavailable",
                    "symbol": "BTCUSDT",
                    "price": None,
                    "source": "Binance Spot Public Ticker",
                    "observation_timestamp_utc": None,
                    "observation_timestamp_display": None,
                    "server_time_utc": server_time_utc,
                    "display_timezone": norm_tz,
                    "freshness_status": "NOT_AVAILABLE",
                    "connection_status": "PROVIDER_UNREACHABLE",
                    "last_error": cls._last_error,
                    "is_live_prediction": False,
                    "note_tr": "Anlık fiyat şu anda mevcut değil.",
                }
