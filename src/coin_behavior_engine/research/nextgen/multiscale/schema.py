"""Versioned Multi-Scale Causal Feature Schema NG-FEAT-2.0.0 (Sprint 51).

Strictly independent of NG-FEAT-1.0.0 (which remains completely untouched).
Declares every feature's mathematical definition, input columns, lookback duration,
units, availability timestamp, minimum observation requirement, missing-data
behavior, zero-denominator behavior, numerical stability policy, fixed feature
groups (G0-G4), and deduplicated ablation sets (F0-F4).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from typing import Any, Dict, List, Tuple

from coin_behavior_engine.research.nextgen.contracts import SUPPORTED_MARKET

FEATURE_SCHEMA_V2_VERSION = "NG-FEAT-2.0.0"
PREVIOUS_FEATURE_SCHEMA_VERSION = "NG-FEAT-1.0.0"

# Hard read-layer boundary for Sprint 51 research (strictly < 2026-11-15T22:00:00Z -> max open <= 21:00:00Z)
HARD_READ_LAYER_BOUNDARY_UTC = "2026-11-15T22:00:00Z"
MAX_ALLOWED_DEV_BAR_OPEN_UTC = "2026-11-15T21:00:00Z"
PRE_ASSESSMENT_CUTOFF_UTC = "2026-07-01T00:00:00Z"

# Derived mathematically from longest nested dependency:
# realized_vol_24h_ann_pct becomes available at bar index 24 (25 bars);
# vol_pct_rank_720h requires 720 consecutive valid realized_vol_24h values -> index 24 + 720 - 1 = 743 -> 744 closed 1h bars.
MINIMUM_WARMUP_BARS_V2 = 744
HOUR_MS = 3_600_000
ANNUALIZATION_FACTOR = (24.0 * 365.0) ** 0.5 * 100.0
DENOMINATOR_EPSILON = 1e-12


@dataclass(frozen=True)
class FeatureDefinition:
    name: str
    version: str
    group: str
    mathematical_definition: str
    input_columns: Tuple[str, ...]
    lookback_hours: int
    min_closed_bars: int
    units: str
    availability_timestamp: str
    missing_data_behavior: str
    zero_denominator_behavior: str
    numerical_stability_policy: str
    canonical_alias_of: str | None = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["input_columns"] = list(self.input_columns)
        return d


_STD_MISSING = "FAIL_CLOSED_NAN: Requires exact elapsed calendar hours with zero bridged gaps; any missing constituent hour yields NaN."
_STD_ZERO_DENOM_RATIO = "FAIL_CLOSED_NAN: If denominator <= 1e-12 or non-finite, return NaN and mark feature unavailable (ZERO_DENOMINATOR); never substitute 0, 1, or Inf."
_STD_ZERO_DENOM_NA = "NOT_APPLICABLE (no ratio denominator; requires positive finite close prices)."
_STD_STABILITY = "IEEE-754 float64; reject NaN/Inf/non-positive prices/invalid OHLC; clamp variance >= 0.0 before sqrt; ddof=1 for sample std."
_STD_AVAIL = "candle_close_utc + 1ms == forecast_origin_utc (open_time + 3,600,000 ms)"


FEATURE_DEFINITIONS_V2: Tuple[FeatureDefinition, ...] = (
    # --- G0: Original NG-FEAT-1.0.0 Features (Preserved Verbatim) ---
    FeatureDefinition(
        name="log_return_1h",
        version="1.0.0",
        group="G0",
        mathematical_definition="ln(close_t / close_{t-1h}) where open_time_t - open_time_{t-1h} == 3600000 ms",
        input_columns=("open_time", "close"),
        lookback_hours=1,
        min_closed_bars=2,
        units="log_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="realized_vol_6h_ann_pct",
        version="1.0.0",
        group="G0",
        mathematical_definition="std_ddof1(log_return_1h[t-5h..t]) * sqrt(8760) * 100",
        input_columns=("open_time", "close"),
        lookback_hours=6,
        min_closed_bars=7,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="realized_vol_24h_ann_pct",
        version="1.0.0",
        group="G0",
        mathematical_definition="std_ddof1(log_return_1h[t-23h..t]) * sqrt(8760) * 100",
        input_columns=("open_time", "close"),
        lookback_hours=24,
        min_closed_bars=25,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="vol_compression_6h_24h",
        version="1.0.0",
        group="G0",
        mathematical_definition="realized_vol_6h_ann_pct / realized_vol_24h_ann_pct",
        input_columns=("open_time", "close"),
        lookback_hours=24,
        min_closed_bars=25,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="parkinson_vol_24h_ann_pct",
        version="1.0.0",
        group="G0",
        mathematical_definition="sqrt((1 / (4*ln(2))) * mean((ln(high/low))^2 over [t-23h..t])) * sqrt(8760) * 100",
        input_columns=("open_time", "high", "low"),
        lookback_hours=24,
        min_closed_bars=24,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="momentum_24h_pct",
        version="1.0.0",
        group="G0",
        mathematical_definition="((close_t / close_{t-24h}) - 1.0) * 100 where open_time_t - open_time_{t-24h} == 24*3600000 ms",
        input_columns=("open_time", "close"),
        lookback_hours=24,
        min_closed_bars=25,
        units="pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="relative_volume_24h",
        version="1.0.0",
        group="G0",
        mathematical_definition="volume_t / mean(volume[t-23h..t])",
        input_columns=("open_time", "volume"),
        lookback_hours=24,
        min_closed_bars=24,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    # --- G1: HAR-RV Compatible Subset (Sprint 48/50 Exact Convention) ---
    FeatureDefinition(
        name="har_rv_daily_24h",
        version="2.0.0",
        group="G1",
        mathematical_definition="std_ddof1(log_return_1h[t-23h..t]) * sqrt(8760) * 100 (exact Sprint 48/50 HAR-RV daily component)",
        input_columns=("open_time", "close"),
        lookback_hours=24,
        min_closed_bars=25,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
        canonical_alias_of="realized_vol_24h_ann_pct",
    ),
    FeatureDefinition(
        name="har_rv_weekly_168h",
        version="2.0.0",
        group="G1",
        mathematical_definition="std_ddof1(log_return_1h[t-167h..t]) * sqrt(8760) * 100 (exact Sprint 48/50 HAR-RV weekly component, elapsed 168h)",
        input_columns=("open_time", "close"),
        lookback_hours=168,
        min_closed_bars=169,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="har_rv_monthly_720h",
        version="2.0.0",
        group="G1",
        mathematical_definition="std_ddof1(log_return_1h[t-719h..t]) * sqrt(8760) * 100 (exact Sprint 48/50 HAR-RV monthly component, elapsed 720h)",
        input_columns=("open_time", "close"),
        lookback_hours=720,
        min_closed_bars=721,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    # --- G2: Additional Multi-Scale Realized Volatility (Deduplicated with G0/G1) ---
    FeatureDefinition(
        name="rv_4h_ann_pct",
        version="2.0.0",
        group="G2",
        mathematical_definition="std_ddof1(log_return_1h[t-3h..t]) * sqrt(8760) * 100 (elapsed 4h)",
        input_columns=("open_time", "close"),
        lookback_hours=4,
        min_closed_bars=5,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="rv_12h_ann_pct",
        version="2.0.0",
        group="G2",
        mathematical_definition="std_ddof1(log_return_1h[t-11h..t]) * sqrt(8760) * 100 (elapsed 12h)",
        input_columns=("open_time", "close"),
        lookback_hours=12,
        min_closed_bars=13,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="rv_72h_ann_pct",
        version="2.0.0",
        group="G2",
        mathematical_definition="std_ddof1(log_return_1h[t-71h..t]) * sqrt(8760) * 100 (elapsed 72h)",
        input_columns=("open_time", "close"),
        lookback_hours=72,
        min_closed_bars=73,
        units="annualized_pct",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    # --- G3: Volatility Term Structure & Expansion/Compression (Descriptive Only) ---
    FeatureDefinition(
        name="rv_ratio_4h_24h",
        version="2.0.0",
        group="G3",
        mathematical_definition="rv_4h_ann_pct / realized_vol_24h_ann_pct",
        input_columns=("open_time", "close"),
        lookback_hours=24,
        min_closed_bars=25,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="rv_ratio_12h_24h",
        version="2.0.0",
        group="G3",
        mathematical_definition="rv_12h_ann_pct / realized_vol_24h_ann_pct",
        input_columns=("open_time", "close"),
        lookback_hours=24,
        min_closed_bars=25,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="rv_ratio_24h_168h",
        version="2.0.0",
        group="G3",
        mathematical_definition="realized_vol_24h_ann_pct / har_rv_weekly_168h",
        input_columns=("open_time", "close"),
        lookback_hours=168,
        min_closed_bars=169,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="rv_ratio_168h_720h",
        version="2.0.0",
        group="G3",
        mathematical_definition="har_rv_weekly_168h / har_rv_monthly_720h",
        input_columns=("open_time", "close"),
        lookback_hours=720,
        min_closed_bars=721,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="rv_ratio_24h_720h",
        version="2.0.0",
        group="G3",
        mathematical_definition="realized_vol_24h_ann_pct / har_rv_monthly_720h",
        input_columns=("open_time", "close"),
        lookback_hours=720,
        min_closed_bars=721,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="vol_expansion_short_vs_weekly",
        version="2.0.0",
        group="G3",
        mathematical_definition="(rv_4h_ann_pct - har_rv_weekly_168h) / har_rv_weekly_168h (descriptive relative expansion)",
        input_columns=("open_time", "close"),
        lookback_hours=168,
        min_closed_bars=169,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="vol_expansion_weekly_vs_monthly",
        version="2.0.0",
        group="G3",
        mathematical_definition="(har_rv_weekly_168h - har_rv_monthly_720h) / har_rv_monthly_720h (descriptive relative expansion)",
        input_columns=("open_time", "close"),
        lookback_hours=720,
        min_closed_bars=721,
        units="dimensionless_ratio",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_RATIO,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="vol_change_24h",
        version="2.0.0",
        group="G3",
        mathematical_definition="realized_vol_24h_ann_pct[t] - realized_vol_24h_ann_pct[t-24h] (exact 24h elapsed)",
        input_columns=("open_time", "close"),
        lookback_hours=48,
        min_closed_bars=49,
        units="annualized_pct_diff",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="vol_accel_24h",
        version="2.0.0",
        group="G3",
        mathematical_definition="vol_change_24h[t] - vol_change_24h[t-24h] (second difference of 24h RV over 24h steps)",
        input_columns=("open_time", "close"),
        lookback_hours=72,
        min_closed_bars=73,
        units="annualized_pct_diff2",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="vol_pct_rank_720h",
        version="2.0.0",
        group="G3",
        mathematical_definition="mean(realized_vol_24h_ann_pct[t-719h..t] <= realized_vol_24h_ann_pct[t]) strictly causal in [0, 1]",
        input_columns=("open_time", "close"),
        lookback_hours=743,
        min_closed_bars=744,
        units="percentile_0_to_1",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior="FAIL_CLOSED_NAN: Requires 720 consecutive valid realized_vol_24h_ann_pct values (744 contiguous 1h bars); zero future data.",
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy="Strictly causal empirical CDF rank in [1/720, 1.0]; no global fitting, no single-row collapse.",
    ),
    # --- G4: Multi-Scale Backward-Looking Log-Return Momentum (Descriptive Only) ---
    FeatureDefinition(
        name="mom_log_24h",
        version="2.0.0",
        group="G4",
        mathematical_definition="ln(close_t / close_{t-24h}) where open_time_t - open_time_{t-24h} == 24*3600000 ms",
        input_columns=("open_time", "close"),
        lookback_hours=24,
        min_closed_bars=25,
        units="log_return",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="mom_log_72h",
        version="2.0.0",
        group="G4",
        mathematical_definition="ln(close_t / close_{t-72h}) where open_time_t - open_time_{t-72h} == 72*3600000 ms",
        input_columns=("open_time", "close"),
        lookback_hours=72,
        min_closed_bars=73,
        units="log_return",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="mom_log_168h",
        version="2.0.0",
        group="G4",
        mathematical_definition="ln(close_t / close_{t-168h}) where open_time_t - open_time_{t-168h} == 168*3600000 ms",
        input_columns=("open_time", "close"),
        lookback_hours=168,
        min_closed_bars=169,
        units="log_return",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
    FeatureDefinition(
        name="mom_log_720h",
        version="2.0.0",
        group="G4",
        mathematical_definition="ln(close_t / close_{t-720h}) where open_time_t - open_time_{t-720h} == 720*3600000 ms",
        input_columns=("open_time", "close"),
        lookback_hours=720,
        min_closed_bars=721,
        units="log_return",
        availability_timestamp=_STD_AVAIL,
        missing_data_behavior=_STD_MISSING,
        zero_denominator_behavior=_STD_ZERO_DENOM_NA,
        numerical_stability_policy=_STD_STABILITY,
    ),
)

FEATURE_COLUMNS_V2: Tuple[str, ...] = tuple(f.name for f in FEATURE_DEFINITIONS_V2)

FEATURE_GROUPS_V2: Dict[str, Tuple[str, ...]] = {
    "G0": tuple(f.name for f in FEATURE_DEFINITIONS_V2 if f.group == "G0"),
    "G1": tuple(f.name for f in FEATURE_DEFINITIONS_V2 if f.group == "G1"),
    "G2": tuple(f.name for f in FEATURE_DEFINITIONS_V2 if f.group == "G2"),
    "G3": tuple(f.name for f in FEATURE_DEFINITIONS_V2 if f.group == "G3"),
    "G4": tuple(f.name for f in FEATURE_DEFINITIONS_V2 if f.group == "G4"),
}


def _deduplicate_group_union(groups: Tuple[str, ...]) -> Tuple[str, ...]:
    """Deduplicate mathematically identical alias features (e.g. har_rv_daily_24h vs realized_vol_24h_ann_pct)."""
    by_name = {f.name: f for f in FEATURE_DEFINITIONS_V2}
    out: List[str] = []
    seen_canonical: set[str] = set()
    for g in groups:
        for name in FEATURE_GROUPS_V2[g]:
            defn = by_name[name]
            canon = defn.canonical_alias_of or defn.name
            if canon in seen_canonical:
                continue
            seen_canonical.add(canon)
            out.append(name)
    return tuple(out)


ABLATION_SETS_V2: Dict[str, Dict[str, Any]] = {
    "F0": {
        "groups": ["G0"],
        "description": "Original NG-FEAT-1.0.0 baseline feature set",
        "features": list(_deduplicate_group_union(("G0",))),
    },
    "F1": {
        "groups": ["G1"],
        "description": "HAR-RV compatible daily (24h), weekly (168h), and monthly (720h) features only",
        "features": list(_deduplicate_group_union(("G1",))),
    },
    "F2": {
        "groups": ["G0", "G1"],
        "description": "NG-FEAT-1.0.0 + HAR-RV weekly/monthly (deduplicated har_rv_daily_24h == realized_vol_24h_ann_pct)",
        "features": list(_deduplicate_group_union(("G0", "G1"))),
    },
    "F3": {
        "groups": ["G0", "G1", "G2", "G3"],
        "description": "Full multi-scale volatility + term structure + expansion/compression (deduplicated)",
        "features": list(_deduplicate_group_union(("G0", "G1", "G2", "G3"))),
    },
    "F4": {
        "groups": ["G0", "G1", "G2", "G3", "G4"],
        "description": "Full NG-FEAT-2.0.0 architecture including multi-scale log-return momentum (deduplicated)",
        "features": list(_deduplicate_group_union(("G0", "G1", "G2", "G3", "G4"))),
    },
}


def get_feature_schema_v2_manifest() -> Dict[str, Any]:
    return {
        "schema_version": FEATURE_SCHEMA_V2_VERSION,
        "previous_schema_version": PREVIOUS_FEATURE_SCHEMA_VERSION,
        "market": SUPPORTED_MARKET,
        "hard_read_layer_boundary_utc": HARD_READ_LAYER_BOUNDARY_UTC,
        "minimum_warmup_bars": MINIMUM_WARMUP_BARS_V2,
        "total_defined_columns": len(FEATURE_DEFINITIONS_V2),
        "unique_deduplicated_feature_count": len(ABLATION_SETS_V2["F4"]["features"]),
        "original_g0_feature_count": len(FEATURE_GROUPS_V2["G0"]),
        "feature_groups": {k: list(v) for k, v in FEATURE_GROUPS_V2.items()},
        "ablation_sets": ABLATION_SETS_V2,
        "target_columns_excluded": True,
        "forward_target_relationship_note": (
            "NG-FEAT-2.0.0 backward-looking RV features use 1h log returns ln(C_t/C_{t-1}) with sample std (ddof=1) * sqrt(8760) * 100 "
            "over strictly contiguous elapsed calendar hours, matching NG-FEAT-1.0.0 and Sprint 48/50 HAR-RV. "
            "Sprint 46/50 forward targets (fwd_realized_vol_{4,12,24}h_ann_pct) use strictly future simple 1h returns with ddof=0 std * sqrt(8760) * 100 "
            "and are NEVER exposed as model inputs."
        ),
        "features": [f.to_dict() for f in FEATURE_DEFINITIONS_V2],
    }


def get_feature_schema_v2_checksum() -> str:
    payload = json.dumps(get_feature_schema_v2_manifest(), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
