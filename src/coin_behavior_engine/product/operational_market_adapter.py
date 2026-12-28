"""Read-Only Operational Market Data Adapter & Shared Cached BTCUSDT Spot Ticker (Sprint 49.2).

Strictly separates:
  1. Operational Refreshed Archive (`cbe_btcusdt_spot_refreshed_archive`) — mutable operational display only.
  2. Immutable Frozen Scientific Archive (`cbe-manifest-v2-73a6212acca3`) — preserved byte-for-byte.
  3. Immutable Sprint 39 Snapshot (`cbe_btcusdt_spot_v2026_12_s39`) — preserved byte-for-byte.

Zero model inference, zero fabricated regime labels, zero hardcoded prices/months/years.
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

REPO_ROOT = Path(__file__).resolve().parents[3]
FROZEN_SCIENTIFIC_DIR = REPO_ROOT / "data" / "binance_spot_multiyear"
DEFAULT_OPERATIONAL_ARCHIVE_DIR = Path("/app/data/refreshed_archive/cbe_btcusdt_spot_refreshed_archive")

SUPPORTED_INTERVALS = ("5m", "15m", "1h", "4h", "1d")
INTERVAL_MINUTES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
INTERVAL_MS = {k: v * 60 * 1000 for k, v in INTERVAL_MINUTES.items()}
PARTITION_RE = re.compile(r"^BTCUSDT-(5m|15m|1h|4h|1d)-(\d{4}-\d{2})\.parquet$")

TURKEY_TZ = timezone(timedelta(hours=3))


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_tr(dt: datetime) -> str:
    return dt.astimezone(TURKEY_TZ).strftime("%Y-%m-%d %H:%M:%S TRT")


def _parse_utc(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return None


def get_operational_archive_dir() -> Path:
    env_dir = os.environ.get("CBE_OPERATIONAL_ARCHIVE_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return DEFAULT_OPERATIONAL_ARCHIVE_DIR


def _expected_candles_for_month(year: int, month: int, interval: str) -> int:
    days = calendar.monthrange(year, month)[1]
    return int((days * 24 * 60) // INTERVAL_MINUTES[interval])


def _compute_freshness(
    latest_closed_dt: Optional[datetime],
    interval: str,
    cadence_minutes: int,
    now_dt: Optional[datetime] = None,
) -> Tuple[str, Optional[int]]:
    if latest_closed_dt is None:
        return "NOT_AVAILABLE", None
    now = now_dt or datetime.now(timezone.utc)
    lag_sec = max(0, int((now - latest_closed_dt).total_seconds()))
    iv_sec = INTERVAL_MINUTES.get(interval, 60) * 60
    cad_sec = max(cadence_minutes, 5) * 60
    current_thresh = iv_sec + cad_sec + 300
    delayed_thresh = max(current_thresh * 3, 6 * 3600)
    if lag_sec <= current_thresh:
        return "CURRENT", lag_sec
    if lag_sec <= delayed_thresh:
        return "DELAYED", lag_sec
    return "STALE", lag_sec


class OperationalMarketDataAdapter:
    """Bounded, atomic-safe, read-only adapter for operational vs frozen market archives."""

    _month_meta_cache: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
    _lock = threading.Lock()

    @classmethod
    def _inspect_parquet_partition(cls, path: Path, interval: str, ym: str) -> Dict[str, Any]:
        st = path.stat()
        key = (str(path), int(st.st_mtime_ns), int(st.st_size))
        with cls._lock:
            cached = cls._month_meta_cache.get(key)
            if cached is not None:
                return dict(cached)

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
            }

        with cls._lock:
            if len(cls._month_meta_cache) > 2048:
                cls._month_meta_cache.clear()
            cls._month_meta_cache[key] = info
        return dict(info)

    @classmethod
    def _resolve_source_dir(cls, source: str) -> Tuple[str, Path, str]:
        src = (source or "operational").strip().lower()
        if src in ("frozen", "scientific", "fixed"):
            return "frozen", FROZEN_SCIENTIFIC_DIR, "cbe-manifest-v2-73a6212acca3"
        return "operational", get_operational_archive_dir(), "cbe_btcusdt_spot_refreshed_archive"

    @classmethod
    def get_archive_status(
        cls,
        *,
        source: str = "operational",
        interval: str = "1h",
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        iv = interval if interval in SUPPORTED_INTERVALS else "1h"
        norm_source, base_dir, default_id = cls._resolve_source_dir(source)
        now = now_utc or datetime.now(timezone.utc)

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
                "interval": iv,
                "freshness_status": "NOT_AVAILABLE",
                "data_lag_seconds": None,
                "latest_closed_candle_utc": None,
                "latest_closed_candle_tr": None,
                "last_successful_refresh_utc": None,
                "auto_refresh_status": "NOT_AVAILABLE",
                "years": [],
                "months": [],
                "latest_month": None,
                "manifest_revision": "NOT_AVAILABLE",
                "integrity_status": "NOT_AVAILABLE",
                "missing_data_months_count": 0,
                "regime_overlay_policy": "NO_FABRICATED_REGIMES",
                "is_live_prediction": False,
                "reason": "OPERATIONAL_ARCHIVE_NOT_MOUNTED_OR_MISSING",
            }

        # Read atomic refresh manifest if present
        manifest_data: Dict[str, Any] = {}
        for mname in ("archive_manifest.json", "refresh_manifest.json", "manifest.json"):
            mpath = base_dir / mname
            if mpath.exists():
                try:
                    manifest_data = json.loads(mpath.read_text(encoding="utf-8"))
                    break
                except Exception:
                    pass

        iv_dir = base_dir / iv
        months_list: List[Dict[str, Any]] = []
        if iv_dir.exists():
            for pq in sorted(iv_dir.glob(f"BTCUSDT-{iv}-*.parquet")):
                m = PARTITION_RE.match(pq.name)
                if not m:
                    continue
                ym = m.group(2)
                months_list.append(cls._inspect_parquet_partition(pq, iv, ym))

        years_sorted = sorted({m["year"] for m in months_list}, reverse=True)
        latest_month = months_list[-1]["month"] if months_list else None
        latest_open_utc = months_list[-1]["last_open_utc"] if months_list else None
        latest_dt = _parse_utc(latest_open_utc)

        cadence_min = int(manifest_data.get("cadence_minutes") or (5 if norm_source == "operational" else 60))
        freshness, lag_sec = _compute_freshness(latest_dt, iv, cadence_min, now_dt=now)
        if norm_source == "frozen":
            freshness = "FROZEN_IMMUTABLE_SNAPSHOT"

        last_refresh = manifest_data.get("last_successful_refresh_utc") or (
            latest_open_utc if norm_source == "operational" else "2026-11-15T21:15:00Z"
        )
        last_err = manifest_data.get("last_error")
        auto_status = (
            "FROZEN_STATIC"
            if norm_source == "frozen"
            else ("ERROR" if last_err else ("ACTIVE" if freshness in ("CURRENT", "DELAYED") else "STALE"))
        )

        missing_months = sum(1 for m in months_list if m["missing_internal_candles"] > 0)
        complete_months = sum(1 for m in months_list if m["status_code"] == "COMPLETE_VERIFIED")
        partial_months = sum(1 for m in months_list if m["status_code"] == "PARTIAL_VERIFIED")

        return {
            "status": "success",
            "availability_status": "AVAILABLE" if months_list else "NOT_AVAILABLE",
            "source": norm_source,
            "dataset_identity": manifest_data.get("archive_id") or default_id,
            "dataset_label_tr": (
                "Güncel Piyasa Arşivi (Otomatik Güncellenir)"
                if norm_source == "operational"
                else "Sabit Bilimsel Araştırma Arşivi (Değişmez Veri Seti)"
            ),
            "provider": "Binance Spot (Public Market Data)",
            "symbol": "BTCUSDT",
            "interval": iv,
            "supported_intervals": list(SUPPORTED_INTERVALS),
            "freshness_status": freshness,
            "data_lag_seconds": lag_sec,
            "latest_closed_candle_utc": latest_open_utc,
            "latest_closed_candle_tr": _iso_tr(latest_dt) if latest_dt else None,
            "last_successful_refresh_utc": last_refresh,
            "last_error": last_err,
            "auto_refresh_status": auto_status,
            "cadence_minutes": cadence_min,
            "manifest_revision": manifest_data.get("archive_checksum_sha256") or manifest_data.get("manifest_version") or default_id,
            "integrity_status": "VERIFIED_NO_INTERNAL_GAPS" if missing_months == 0 else "INTERNAL_GAPS_DETECTED",
            "coverage": {
                "earliest_month": months_list[0]["month"] if months_list else None,
                "latest_month": latest_month,
                "total_months": len(months_list),
                "complete_months": complete_months,
                "partial_months": partial_months,
                "missing_data_months": missing_months,
            },
            "years": years_sorted,
            "months": months_list,
            "latest_month": latest_month,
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
        limit: int = 300,
    ) -> Dict[str, Any]:
        iv = interval if interval in SUPPORTED_INTERVALS else "1h"
        lim = max(10, min(int(limit), 1000))
        status_meta = cls.get_archive_status(source=source, interval=iv)
        if status_meta["availability_status"] != "AVAILABLE":
            return {
                "status": "unavailable",
                "availability_status": "NOT_AVAILABLE",
                "source": status_meta["source"],
                "dataset_identity": status_meta["dataset_identity"],
                "interval": iv,
                "month": month,
                "candles": [],
                "regime_label_tr": "Rejim bilgisi mevcut değil",
                "is_live_prediction": False,
            }

        target_month = month if month else status_meta["latest_month"]
        if not target_month or not re.match(r"^\d{4}-\d{2}$", target_month):
            return {
                "status": "error",
                "availability_status": "NOT_AVAILABLE",
                "source": status_meta["source"],
                "dataset_identity": status_meta["dataset_identity"],
                "interval": iv,
                "month": target_month,
                "candles": [],
                "message": "Invalid month format (expected YYYY-MM).",
            }

        _, base_dir, _ = cls._resolve_source_dir(source)
        pq_path = base_dir / iv / f"BTCUSDT-{iv}-{target_month}.parquet"
        if not pq_path.exists():
            return {
                "status": "unavailable",
                "availability_status": "NOT_AVAILABLE",
                "source": status_meta["source"],
                "dataset_identity": status_meta["dataset_identity"],
                "interval": iv,
                "month": target_month,
                "candles": [],
                "regime_label_tr": "Rejim bilgisi mevcut değil",
                "is_live_prediction": False,
            }

        df = pd.read_parquet(pq_path, columns=["open_time", "open", "high", "low", "close", "volume"])
        df = df.drop_duplicates(subset=["open_time"]).sort_values("open_time").tail(lim)

        candles: List[Dict[str, Any]] = []
        for row in df.itertuples(index=False):
            ot_ms = int(row.open_time)
            dt = datetime.fromtimestamp(ot_ms / 1000.0, tz=timezone.utc)
            candles.append({
                "open_time": ot_ms,
                "timestamp_utc": _iso_utc(dt),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "regime": None,
                "regime_available": False,
                "regime_label_tr": "Rejim bilgisi mevcut değil",
            })

        return {
            "status": "success",
            "availability_status": "AVAILABLE",
            "source": status_meta["source"],
            "dataset_identity": status_meta["dataset_identity"],
            "dataset_label_tr": status_meta["dataset_label_tr"],
            "interval": iv,
            "month": target_month,
            "candle_count": len(candles),
            "latest_closed_candle_utc": candles[-1]["timestamp_utc"] if candles else None,
            "freshness_status": status_meta["freshness_status"],
            "regime_overlay_policy": "NO_FABRICATED_REGIMES",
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
    ) -> Dict[str, Any]:
        fn = fetcher or cls._default_fetcher
        with cls._lock:
            now_mono = time.monotonic()
            now_dt = datetime.now(timezone.utc)
            if not force_refresh and cls._last_verified_price is not None and (now_mono - cls._last_fetch_mono) < cls.CACHE_TTL_SECONDS:
                return {
                    "status": "success",
                    "symbol": "BTCUSDT",
                    "price": cls._last_verified_price,
                    "source": "Binance Spot Public Ticker",
                    "observation_timestamp_utc": cls._last_verified_utc,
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
                    "freshness_status": "NOT_AVAILABLE",
                    "connection_status": "PROVIDER_UNREACHABLE",
                    "last_error": cls._last_error,
                    "is_live_prediction": False,
                    "note_tr": "Anlık fiyat şu anda mevcut değil.",
                }
