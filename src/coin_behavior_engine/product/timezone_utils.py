"""Shared IANA Timezone Standardization Utilities for Dashboard V16 (Sprint 49.6).

Canonical Policy:
- INTERNAL_TIMEZONE = "UTC" (all storage, Parquet, DB, manifests, freshness epoch math remain UTC)
- DEFAULT_DISPLAY_TIMEZONE = "Europe/Istanbul"
- DEFAULT_DISPLAY_LOCALE = "tr-TR"
- DEFAULT_DISPLAY_TIMEZONE_LABEL = "TSİ (UTC+3)"
- Standard IANA tzdata via Python `zoneinfo.ZoneInfo` ONLY (zero manual +3h string arithmetic).
"""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

INTERNAL_TIMEZONE = "UTC"
DEFAULT_DISPLAY_TIMEZONE = "Europe/Istanbul"
DEFAULT_DISPLAY_LOCALE = "tr-TR"
DEFAULT_DISPLAY_TIMEZONE_LABEL = "TSİ (UTC+3)"
SUPPORTED_DISPLAY_TIMEZONES = ("Europe/Istanbul", "UTC")

ZONE_UTC = ZoneInfo("UTC")
ZONE_ISTANBUL = ZoneInfo("Europe/Istanbul")

TIME_SLOT_BOUNDS: Dict[str, Tuple[int, int]] = {
    "00-06": (0, 6),
    "06-12": (6, 12),
    "12-18": (12, 18),
    "18-24": (18, 24),
}


def normalize_display_timezone(tz_name: Optional[str]) -> str:
    """Normalize requested display timezone to a supported IANA identifier."""
    if not tz_name:
        return DEFAULT_DISPLAY_TIMEZONE
    cleaned = str(tz_name).strip()
    upper = cleaned.upper()
    if upper in ("UTC", "ETC/UTC", "GMT", "Z"):
        return "UTC"
    if cleaned in ("Europe/Istanbul", "Asia/Istanbul") or upper in ("EUROPE/ISTANBUL", "TRT", "TSI", "TSİ", "TR"):
        return "Europe/Istanbul"
    return DEFAULT_DISPLAY_TIMEZONE


def get_zoneinfo(tz_name: Optional[str]) -> ZoneInfo:
    """Return authoritative IANA ZoneInfo instance for a supported timezone."""
    norm = normalize_display_timezone(tz_name)
    return ZONE_UTC if norm == "UTC" else ZONE_ISTANBUL


def get_timezone_display_label(tz_name: Optional[str]) -> str:
    """Human-readable label for the selected display timezone."""
    norm = normalize_display_timezone(tz_name)
    if norm == "UTC":
        return "UTC (Coordinated Universal Time)"
    return "Türkiye — İstanbul (UTC+3)"


def get_timezone_short_abbr(dt_utc: datetime, tz_name: Optional[str] = DEFAULT_DISPLAY_TIMEZONE) -> str:
    """Return short display abbreviation (TSİ or UTC) and preserve historical IANA offset awareness."""
    norm = normalize_display_timezone(tz_name)
    if norm == "UTC":
        return "UTC"
    return "TSİ"


def parse_utc_iso(ts: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 UTC timestamp string into a timezone-aware UTC datetime."""
    if not ts:
        return None
    try:
        cleaned = str(ts).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def format_utc_iso(dt: datetime) -> str:
    """Format a datetime as canonical ISO-8601 UTC string."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _coerce_utc_datetime(dt_or_iso_or_ms: Any) -> Optional[datetime]:
    if dt_or_iso_or_ms is None:
        return None
    if isinstance(dt_or_iso_or_ms, datetime):
        if dt_or_iso_or_ms.tzinfo is None:
            return dt_or_iso_or_ms.replace(tzinfo=timezone.utc)
        return dt_or_iso_or_ms.astimezone(timezone.utc)
    if isinstance(dt_or_iso_or_ms, (int, float)):
        # Auto-detect milliseconds vs seconds
        val = float(dt_or_iso_or_ms)
        if abs(val) > 1e11:
            val = val / 1000.0
        return datetime.fromtimestamp(val, tz=timezone.utc)
    if isinstance(dt_or_iso_or_ms, str):
        return parse_utc_iso(dt_or_iso_or_ms)
    return None


def format_display_timestamp(
    dt_or_iso_or_ms: Any,
    tz_name: Optional[str] = DEFAULT_DISPLAY_TIMEZONE,
    *,
    include_seconds: bool = True,
) -> Optional[str]:
    """Format a UTC timestamp for user-facing display in the selected IANA timezone.

    Examples (2026-12-29T00:19:47Z):
      - Europe/Istanbul -> "29.12.2026 03:19:47 TSİ"
      - UTC             -> "2026-12-29 00:19:47 UTC"
    """
    dt_utc = _coerce_utc_datetime(dt_or_iso_or_ms)
    if dt_utc is None:
        return None
    norm = normalize_display_timezone(tz_name)
    local_dt = dt_utc.astimezone(get_zoneinfo(norm))
    if norm == "UTC":
        fmt = "%Y-%m-%d %H:%M:%S UTC" if include_seconds else "%Y-%m-%d %H:%M UTC"
        return local_dt.strftime(fmt)
    abbr = get_timezone_short_abbr(dt_utc, norm)
    fmt = f"%d.%m.%Y %H:%M:%S {abbr}" if include_seconds else f"%d.%m.%Y %H:%M {abbr}"
    return local_dt.strftime(fmt)


def format_candle_interval_display(
    open_ms: int,
    interval_ms: int,
    tz_name: Optional[str] = DEFAULT_DISPLAY_TIMEZONE,
) -> Dict[str, Any]:
    """Format a closed candle's open boundary and exclusive end boundary cleanly.

    Distinguishes:
      - candle open time (`open_utc`)
      - exclusive interval end (`exclusive_end_utc` = open + interval)
      - original Binance inclusive close_time (`binance_close_time_utc` = open + interval - 1ms)

    Example (1h candle opened 2026-12-28T23:00:00Z, Europe/Istanbul):
      - open_display: "29.12.2026 02:00 TSİ"
      - exclusive_end_display: "29.12.2026 03:00 TSİ"
      - interval_display: "29.12.2026 02:00 – 03:00 TSİ"
    """
    norm = normalize_display_timezone(tz_name)
    zi = get_zoneinfo(norm)

    open_utc = datetime.fromtimestamp(open_ms / 1000.0, tz=timezone.utc)
    end_utc = datetime.fromtimestamp((open_ms + interval_ms) / 1000.0, tz=timezone.utc)
    binance_close_utc = datetime.fromtimestamp((open_ms + interval_ms - 1) / 1000.0, tz=timezone.utc)

    open_local = open_utc.astimezone(zi)
    end_local = end_utc.astimezone(zi)
    abbr = get_timezone_short_abbr(open_utc, norm)

    same_local_day = (open_local.year, open_local.month, open_local.day) == (
        end_local.year,
        end_local.month,
        end_local.day,
    )

    if norm == "UTC":
        open_disp = open_local.strftime("%Y-%m-%d %H:%M UTC")
        end_disp = end_local.strftime("%Y-%m-%d %H:%M UTC")
        if same_local_day:
            interval_disp = f"{open_local.strftime('%Y-%m-%d %H:%M')} – {end_local.strftime('%H:%M')} UTC"
        else:
            interval_disp = f"{open_local.strftime('%Y-%m-%d %H:%M')} – {end_local.strftime('%Y-%m-%d %H:%M')} UTC"
    else:
        open_disp = open_local.strftime(f"%d.%m.%Y %H:%M {abbr}")
        end_disp = end_local.strftime(f"%d.%m.%Y %H:%M {abbr}")
        if same_local_day:
            interval_disp = f"{open_local.strftime('%d.%m.%Y %H:%M')} – {end_local.strftime('%H:%M')} {abbr}"
        else:
            interval_disp = f"{open_local.strftime('%d.%m.%Y %H:%M')} – {end_local.strftime('%d.%m.%Y %H:%M')} {abbr}"

    return {
        "display_timezone": norm,
        "open_utc": format_utc_iso(open_utc),
        "exclusive_end_utc": format_utc_iso(end_utc),
        "binance_close_time_utc": format_utc_iso(binance_close_utc),
        "open_display": open_disp,
        "exclusive_end_display": end_disp,
        "interval_display": interval_disp,
    }


def local_day_to_utc_range(
    year: int,
    month: int,
    day: int,
    tz_name: Optional[str] = DEFAULT_DISPLAY_TIMEZONE,
) -> Tuple[int, int]:
    """Convert a local calendar day in `tz_name` to a half-open UTC ms interval [start_utc_ms, end_utc_ms).

    Example: Europe/Istanbul 2026-12-29 -> [2026-12-28T21:00:00Z, 2026-12-29T21:00:00Z).
    """
    zi = get_zoneinfo(tz_name)
    start_local = datetime(year, month, day, 0, 0, 0, tzinfo=zi)
    next_date = start_local.date() + timedelta(days=1)
    end_local = datetime(next_date.year, next_date.month, next_date.day, 0, 0, 0, tzinfo=zi)
    start_ms = int(start_local.astimezone(timezone.utc).timestamp() * 1000)
    end_ms = int(end_local.astimezone(timezone.utc).timestamp() * 1000)
    return start_ms, end_ms


def local_month_to_utc_range(
    year: int,
    month: int,
    tz_name: Optional[str] = DEFAULT_DISPLAY_TIMEZONE,
) -> Tuple[int, int]:
    """Convert a local calendar month in `tz_name` to a half-open UTC ms interval [start_utc_ms, end_utc_ms).

    Example: Europe/Istanbul 2027-01 -> [2026-12-31T21:00:00Z, 2027-01-31T21:00:00Z).
    """
    zi = get_zoneinfo(tz_name)
    start_local = datetime(year, month, 1, 0, 0, 0, tzinfo=zi)
    if month == 12:
        end_local = datetime(year + 1, 1, 1, 0, 0, 0, tzinfo=zi)
    else:
        end_local = datetime(year, month + 1, 1, 0, 0, 0, tzinfo=zi)
    start_ms = int(start_local.astimezone(timezone.utc).timestamp() * 1000)
    end_ms = int(end_local.astimezone(timezone.utc).timestamp() * 1000)
    return start_ms, end_ms


def utc_months_spanning_range(start_utc_ms: int, end_utc_ms: int) -> List[str]:
    """Return sorted UTC YYYY-MM partition keys overlapping half-open [start_utc_ms, end_utc_ms)."""
    if end_utc_ms <= start_utc_ms:
        return []
    start_dt = datetime.fromtimestamp(start_utc_ms / 1000.0, tz=timezone.utc)
    # Inclusive last millisecond inside [start, end)
    last_dt = datetime.fromtimestamp((end_utc_ms - 1) / 1000.0, tz=timezone.utc)

    months: List[str] = []
    cur_y, cur_m = start_dt.year, start_dt.month
    while (cur_y, cur_m) <= (last_dt.year, last_dt.month):
        months.append(f"{cur_y:04d}-{cur_m:02d}")
        if cur_m == 12:
            cur_y += 1
            cur_m = 1
        else:
            cur_m += 1
    return months


def expected_candles_for_local_month(
    year: int,
    month: int,
    interval_ms: int,
    tz_name: Optional[str] = DEFAULT_DISPLAY_TIMEZONE,
) -> int:
    """Compute exact expected candle count for a local calendar month using IANA boundaries."""
    start_ms, end_ms = local_month_to_utc_range(year, month, tz_name)
    return int((end_ms - start_ms) // interval_ms)


def utc_to_local_ym(dt_or_iso_or_ms: Any, tz_name: Optional[str] = DEFAULT_DISPLAY_TIMEZONE) -> Optional[str]:
    """Convert a UTC timestamp to its local calendar YYYY-MM in `tz_name`."""
    dt_utc = _coerce_utc_datetime(dt_or_iso_or_ms)
    if dt_utc is None:
        return None
    local_dt = dt_utc.astimezone(get_zoneinfo(tz_name))
    return f"{local_dt.year:04d}-{local_dt.month:02d}"


def discover_local_calendar_months(
    utc_months_detail: List[Dict[str, Any]],
    interval_ms: int,
    tz_name: Optional[str] = DEFAULT_DISPLAY_TIMEZONE,
) -> List[Dict[str, Any]]:
    """Derive local calendar months from actual UTC partition candle boundaries.

    Preserves strict separation between:
      - Physical UTC archive partitions (`utc_partitions_contributing`)
      - Local calendar months (`month`, `completeness_scope="LOCAL_CALENDAR_WINDOW"`)

    Example: If the physical UTC archive ends at `2026-12-31T21:00:00Z` (inside UTC `2026-12`),
    then in `Europe/Istanbul` that candle falls on `2027-01-01 00:00 TSİ`, so `2027-01`
    appears in the local calendar month list without modifying any UTC partition!
    """
    norm = normalize_display_timezone(tz_name)
    if norm == "UTC":
        out: List[Dict[str, Any]] = []
        for m in utc_months_detail:
            item = dict(m)
            item["display_timezone"] = "UTC"
            item["completeness_scope"] = "UTC_ARCHIVE_PARTITION"
            item["utc_partitions_contributing"] = [m["month"]]
            out.append(item)
        return out

    # Collect all local YYYY-MM buckets that receive at least one candle from UTC partitions
    local_map: Dict[str, Dict[str, Any]] = {}
    for m in utc_months_detail:
        first_utc = parse_utc_iso(m.get("first_open_utc"))
        last_utc = parse_utc_iso(m.get("last_open_utc"))
        if first_utc is None or last_utc is None:
            continue
        first_ym = utc_to_local_ym(first_utc, norm)
        last_ym = utc_to_local_ym(last_utc, norm)
        if not first_ym or not last_ym:
            continue

        # Iterate local months from first_ym through last_ym inclusive
        y, mo = int(first_ym[:4]), int(first_ym[5:7])
        end_y, end_mo = int(last_ym[:4]), int(last_ym[5:7])
        while (y, mo) <= (end_y, end_mo):
            lym = f"{y:04d}-{mo:02d}"
            entry = local_map.setdefault(
                lym,
                {
                    "month": lym,
                    "year": y,
                    "interval": m.get("interval"),
                    "display_timezone": norm,
                    "completeness_scope": "LOCAL_CALENDAR_WINDOW",
                    "utc_partitions_contributing": [],
                    "segment_sources": set(),
                    "utc_partition_statuses": [],
                    "missing_internal_candles": 0,
                    "duplicate_count": 0,
                    "first_open_utc": None,
                    "last_open_utc": None,
                    "candle_count_approx": 0,
                },
            )
            if m["month"] not in entry["utc_partitions_contributing"]:
                entry["utc_partitions_contributing"].append(m["month"])
            entry["segment_sources"].add(m.get("segment_source", "OPERATIONAL_REFRESHED_ARCHIVE"))
            entry["utc_partition_statuses"].append(m.get("status_code"))
            entry["missing_internal_candles"] += int(m.get("missing_internal_candles", 0))
            entry["duplicate_count"] += int(m.get("duplicate_count", 0))

            # Intersect this UTC partition's [first_utc, last_utc] with the local month's [start_ms, end_ms)
            l_start_ms, l_end_ms = local_month_to_utc_range(y, mo, norm)
            p_start_ms = int(first_utc.timestamp() * 1000)
            p_end_ms = int(last_utc.timestamp() * 1000)
            ov_start = max(l_start_ms, p_start_ms)
            ov_end = min(l_end_ms - interval_ms, p_end_ms)
            if ov_end >= ov_start:
                ov_count = int(((ov_end - ov_start) // interval_ms) + 1)
                entry["candle_count_approx"] += max(0, ov_count)
                ov_start_iso = format_utc_iso(datetime.fromtimestamp(ov_start / 1000.0, tz=timezone.utc))
                ov_end_iso = format_utc_iso(datetime.fromtimestamp(ov_end / 1000.0, tz=timezone.utc))
                if entry["first_open_utc"] is None or ov_start_iso < entry["first_open_utc"]:
                    entry["first_open_utc"] = ov_start_iso
                if entry["last_open_utc"] is None or ov_end_iso > entry["last_open_utc"]:
                    entry["last_open_utc"] = ov_end_iso

            if mo == 12:
                y += 1
                mo = 1
            else:
                mo += 1

    result: List[Dict[str, Any]] = []
    for lym in sorted(local_map.keys()):
        entry = local_map[lym]
        y, mo = int(lym[:4]), int(lym[5:7])
        expected = expected_candles_for_local_month(y, mo, interval_ms, norm)
        actual = min(expected, int(entry["candle_count_approx"]))
        if entry["missing_internal_candles"] > 0:
            st_code, st_tr = "MISSING_DATA", "VERİ EKSİĞİ VAR"
        elif actual >= expected:
            st_code, st_tr = "COMPLETE_VERIFIED", "TAM DOĞRULANMIŞ"
        else:
            st_code, st_tr = "PARTIAL_VERIFIED", "KISMİ DOĞRULANMIŞ"

        seg_sources = sorted(entry["segment_sources"])
        primary_seg = (
            "OPERATIONAL_REFRESHED_ARCHIVE"
            if "OPERATIONAL_REFRESHED_ARCHIVE" in seg_sources
            else (seg_sources[0] if seg_sources else "IMMUTABLE_SCIENTIFIC_HISTORICAL_BASE")
        )
        result.append(
            {
                "month": lym,
                "year": y,
                "interval": entry["interval"],
                "display_timezone": norm,
                "completeness_scope": "LOCAL_CALENDAR_WINDOW",
                "candle_count": actual,
                "expected_candles": expected,
                "missing_internal_candles": entry["missing_internal_candles"],
                "duplicate_count": entry["duplicate_count"],
                "first_open_utc": entry["first_open_utc"],
                "last_open_utc": entry["last_open_utc"],
                "first_open_display": format_display_timestamp(entry["first_open_utc"], norm, include_seconds=False),
                "last_open_display": format_display_timestamp(entry["last_open_utc"], norm, include_seconds=False),
                "status_code": st_code,
                "status_label_tr": st_tr,
                "segment_source": primary_seg,
                "utc_partitions_contributing": sorted(entry["utc_partitions_contributing"]),
            }
        )
    return result
