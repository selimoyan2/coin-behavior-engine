"""Sprint 40: Temporal Predictive Validity Independent Replication Engine.

Strictly executes the pre-registered protocol (`CBE_Sprint_40_Preregistered_Protocol.json`)
on the immutable accepted Sprint 39 dataset (`cbe_btcusdt_spot_v2026_12_s39`) without
modifying CBE-0.7.0, original datasets, or prior Sprint 37/38 scientific results.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[3]
ORIGINAL_ARCHIVE_DIR = REPO_ROOT / "data" / "binance_spot_multiyear"
SPRINT39_DATASET_DIR = REPO_ROOT / "data" / "versioned_datasets" / "cbe_btcusdt_spot_v2026_12_s39"
OUTPUT_DIR = REPO_ROOT / "research_outputs" / "sprint40_temporal_replication"
PROTOCOL_PATH = OUTPUT_DIR / "CBE_Sprint_40_Preregistered_Protocol.json"

WARMUP_END_1H_UTC = "2026-11-15T21:00:00Z"
EVAL_START_1H_UTC = "2026-11-15T22:00:00Z"
EVAL_END_1H_UTC = "2026-12-14T19:00:00Z"

CANONICAL_REGIMES = [
    "SIDEWAYS",
    "UNCERTAIN",
    "TRENDING_BULL",
    "TRENDING_BEAR",
    "POSSIBLE_REVERSAL",
    "HIGH_VOLATILITY",
]
REPLICATION_HORIZONS = [4, 12, 24, 72]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def load_causal_1h_series_from_sprint39_dataset(
    original_dir: Path = ORIGINAL_ARCHIVE_DIR,
    sprint39_dir: Path = SPRINT39_DATASET_DIR,
) -> pd.DataFrame:
    """Load 2022-01..2026-10 from immutable original archive + 2026-11..2026-12 from immutable Sprint 39 dataset."""
    dfs: List[pd.DataFrame] = []
    orig_1h = original_dir / "1h"
    for pq in sorted(orig_1h.glob("BTCUSDT-1h-*.parquet")):
        if pq.name.endswith("-2026-11.parquet") or pq.name.endswith("-2026-12.parquet"):
            continue
        dfs.append(pd.read_parquet(pq))

    s39_1h = sprint39_dir / "1h"
    for pq in sorted(s39_1h.glob("BTCUSDT-1h-*.parquet")):
        dfs.append(pd.read_parquet(pq))

    full_df = pd.concat(dfs, ignore_index=True)
    full_df.sort_values("open_time", inplace=True)
    full_df.drop_duplicates(subset=["open_time"], keep="first", inplace=True)
    full_df.reset_index(drop=True, inplace=True)
    return full_df


def assign_causal_regimes(df: pd.DataFrame) -> pd.DataFrame:
    """Exact causal derived regime classifier from MarketBehaviorAnalyticsEngine.load_hourly_series."""
    out = df.copy()
    out["return"] = out["close"].pct_change().fillna(0.0)
    out["log_return"] = np.log(out["close"] / out["close"].shift(1)).fillna(0.0)

    ret_roll_vol = out["return"].rolling(24).std().fillna(0.0)
    ret_roll_mom = (out["close"] / out["close"].shift(24) - 1.0).fillna(0.0)
    vol_p75 = ret_roll_vol.expanding(min_periods=100).quantile(0.75).fillna(0.015)
    vol_p25 = ret_roll_vol.expanding(min_periods=100).quantile(0.25).fillna(0.005)

    regimes: List[str] = []
    for i in range(len(out)):
        v = ret_roll_vol.iloc[i]
        m = ret_roll_mom.iloc[i]
        vp75 = vol_p75.iloc[i]
        vp25 = vol_p25.iloc[i]
        if v >= vp75 * 1.3:
            regimes.append("HIGH_VOLATILITY")
        elif m >= 0.035:
            regimes.append("TRENDING_BULL")
        elif m <= -0.035:
            regimes.append("TRENDING_BEAR")
        elif v <= vp25:
            regimes.append("UNCERTAIN")
        elif abs(m) >= 0.02 and v >= vp75:
            regimes.append("POSSIBLE_REVERSAL")
        else:
            regimes.append("SIDEWAYS")

    out["regime"] = regimes
    out["lagged_vol_24h_pct"] = (ret_roll_vol * np.sqrt(24 * 365) * 100.0).fillna(40.0)

    # Causal EWMA volatility (lambda=0.94) annualized pct
    lam = 0.94
    rets = out["return"].to_numpy(dtype=np.float64)
    ewma_var = np.empty(len(rets), dtype=np.float64)
    ewma_var[0] = float(np.var(rets[:24])) if len(rets) >= 24 else 1e-4
    for i in range(1, len(rets)):
        ewma_var[i] = lam * ewma_var[i - 1] + (1.0 - lam) * (rets[i] ** 2)
    out["ewma_vol_pct"] = np.sqrt(np.maximum(ewma_var, 0.0)) * np.sqrt(24 * 365) * 100.0
    return out


def compute_forward_volatility_and_returns(df: pd.DataFrame, horizons: List[int]) -> pd.DataFrame:
    """Compute strictly future realized annualized volatility (%) and returns (%) for each horizon."""
    out = df.copy()
    closes = out["close"].to_numpy(dtype=np.float64)
    open_times = out["open_time"].to_numpy(dtype=np.int64)
    n = len(out)
    hour_ms = 3600 * 1000

    for h in horizons:
        fwd_vol = np.full(n, np.nan, dtype=np.float64)
        fwd_ret = np.full(n, np.nan, dtype=np.float64)
        for i in range(n - h):
            # Strict continuity check: ensure exact h-hour span with zero missing intermediate bars
            if open_times[i + h] - open_times[i] != h * hour_ms:
                continue
            p0 = closes[i]
            path = closes[i + 1 : i + h + 1]
            fwd_ret[i] = ((path[-1] - p0) / p0) * 100.0
            seq = np.insert(path, 0, p0)
            rets = np.diff(seq) / seq[:-1]
            fwd_vol[i] = float(np.std(rets) * np.sqrt(24 * 365) * 100.0)
        out[f"fwd_vol_{h}h_pct"] = fwd_vol
        out[f"fwd_ret_{h}h_pct"] = fwd_ret
    return out


def verify_prefix_invariance(full_raw_df: pd.DataFrame, cutoff_ts: pd.Timestamp) -> Dict[str, Any]:
    """Verify that future evaluation bars do NOT alter any historical regime labels (zero look-ahead)."""
    full_reg = assign_causal_regimes(full_raw_df)
    hist_only_raw = full_raw_df[full_raw_df["datetime"] <= cutoff_ts].copy().reset_index(drop=True)
    hist_only_reg = assign_causal_regimes(hist_only_raw)

    full_hist_slice = full_reg[full_reg["datetime"] <= cutoff_ts].reset_index(drop=True)
    mismatches = int((full_hist_slice["regime"] != hist_only_reg["regime"]).sum())
    return {
        "historical_bars_checked": int(len(hist_only_reg)),
        "regime_label_mismatches": mismatches,
        "prefix_invariance_passed": mismatches == 0,
    }


def block_bootstrap_diff_in_means(
    is_hv: np.ndarray,
    values: np.ndarray,
    block_length: int,
    n_boot: int = 2000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Circular moving-block bootstrap for difference in means E[Y|HV] - E[Y|not HV]."""
    n = len(values)
    obs_hv = values[is_hv]
    obs_non = values[~is_hv]
    obs_delta = float(np.mean(obs_hv) - np.mean(obs_non))

    rng = np.random.default_rng(seed)
    n_blocks = int(math.ceil(n / block_length))
    starts = rng.integers(0, n, size=(n_boot, n_blocks))
    offsets = np.arange(block_length)
    idx = (starts[:, :, None] + offsets[None, None, :]).reshape(n_boot, -1)[:, :n] % n

    boot_deltas: List[float] = []
    for b in range(n_boot):
        b_idx = idx[b]
        b_hv = is_hv[b_idx]
        if not np.any(b_hv) or np.all(b_hv):
            continue
        b_vals = values[b_idx]
        boot_deltas.append(float(np.mean(b_vals[b_hv]) - np.mean(b_vals[~b_hv])))

    boot_arr = np.array(boot_deltas, dtype=np.float64)
    ci_low = float(np.percentile(boot_arr, 2.5))
    ci_high = float(np.percentile(boot_arr, 97.5))
    # Centered bootstrap null distribution for p-values
    centered = boot_arr - float(np.mean(boot_arr))
    p_one_sided_pos = float((np.sum(centered >= obs_delta) + 1) / (len(centered) + 1))
    p_two_sided = float((np.sum(np.abs(centered) >= abs(obs_delta)) + 1) / (len(centered) + 1))

    return {
        "observed_delta_pct": round(obs_delta, 4),
        "ci_95_lower_pct": round(ci_low, 4),
        "ci_95_upper_pct": round(ci_high, 4),
        "p_value_one_sided_pos": round(p_one_sided_pos, 6),
        "p_value_two_sided": round(p_two_sided, 6),
        "valid_bootstrap_replicates": int(len(boot_arr)),
        "block_length_hours": int(block_length),
    }


def newey_west_hac_diff(is_hv: np.ndarray, values: np.ndarray, maxlags: int) -> Dict[str, Any]:
    """Newey-West HAC OLS t-stat and p-value for Y = b0 + b1 * I(HV) + e."""
    n = len(values)
    x = np.column_stack([np.ones(n), is_hv.astype(np.float64)])
    xtx_inv = np.linalg.inv(x.T @ x)
    beta = xtx_inv @ (x.T @ values)
    resid = values - x @ beta

    # Bartlett kernel HAC covariance
    xe = x * resid[:, None]
    s_mat = xe.T @ xe
    for lag in range(1, min(maxlags, n - 1) + 1):
        w = 1.0 - lag / (maxlags + 1.0)
        gamma_l = xe[lag:].T @ xe[:-lag]
        s_mat = s_mat + w * (gamma_l + gamma_l.T)

    cov_nw = xtx_inv @ s_mat @ xtx_inv
    se_b1 = float(np.sqrt(max(cov_nw[1, 1], 1e-12)))
    t_stat = float(beta[1] / se_b1)
    p_two = float(2.0 * (1.0 - stats.t.cdf(abs(t_stat), df=max(n - 2, 1))))
    p_one_pos = float(1.0 - stats.t.cdf(t_stat, df=max(n - 2, 1)))
    return {
        "slope_delta_pct": round(float(beta[1]), 4),
        "hac_se": round(se_b1, 4),
        "hac_t_stat": round(t_stat, 4),
        "hac_p_one_sided_pos": round(p_one_pos, 6),
        "hac_p_two_sided": round(p_two, 6),
        "maxlags": int(maxlags),
    }


def holm_bonferroni(p_values: List[float]) -> List[float]:
    m = len(p_values)
    order = np.argsort(p_values)
    adj = [1.0] * m
    running_max = 0.0
    for rank, idx in enumerate(order, start=1):
        val = min(1.0, float(p_values[idx]) * (m - rank + 1))
        running_max = max(running_max, val)
        adj[idx] = round(running_max, 6)
    return adj


def summarize_regime_episodes(eval_df: pd.DataFrame) -> Dict[str, Any]:
    """Compute descriptive regime coverage, episode counts, and censoring over the evaluation period."""
    regimes_seq = eval_df["regime"].tolist()
    n_total = len(regimes_seq)

    # Identify contiguous runs (episodes)
    episodes: List[Dict[str, Any]] = []
    if n_total > 0:
        cur_reg = regimes_seq[0]
        start_i = 0
        for i in range(1, n_total):
            if regimes_seq[i] != cur_reg:
                episodes.append(
                    {
                        "regime": cur_reg,
                        "start_idx": start_i,
                        "end_idx": i - 1,
                        "duration_hours": i - start_i,
                        "left_censored": start_i == 0,
                        "right_censored": False,
                    }
                )
                cur_reg = regimes_seq[i]
                start_i = i
        episodes.append(
            {
                "regime": cur_reg,
                "start_idx": start_i,
                "end_idx": n_total - 1,
                "duration_hours": n_total - start_i,
                "left_censored": start_i == 0,
                "right_censored": True,
            }
        )

    per_regime: Dict[str, Any] = {}
    for reg in CANONICAL_REGIMES:
        obs_count = int((eval_df["regime"] == reg).sum())
        reg_eps = [e for e in episodes if e["regime"] == reg]
        completed_eps = [e for e in reg_eps if not e["left_censored"] and not e["right_censored"]]
        censored_eps = [e for e in reg_eps if e["left_censored"] or e["right_censored"]]
        per_regime[reg] = {
            "observations_1h": obs_count,
            "share_pct": round((obs_count / n_total) * 100.0, 2) if n_total > 0 else 0.0,
            "distinct_episodes": len(reg_eps),
            "completed_episodes": len(completed_eps),
            "censored_episodes": len(censored_eps),
            "mean_episode_hours": round(float(np.mean([e["duration_hours"] for e in reg_eps])), 2) if reg_eps else 0.0,
        }

    return {
        "evaluation_period_1h_utc": [EVAL_START_1H_UTC, EVAL_END_1H_UTC],
        "total_evaluation_1h_bars": n_total,
        "total_distinct_episodes": len(episodes),
        "regimes_observed": [r for r, info in per_regime.items() if info["observations_1h"] > 0],
        "missing_regimes": [r for r, info in per_regime.items() if info["observations_1h"] == 0],
        "per_regime_coverage": per_regime,
    }


def run_sprint40_replication() -> Dict[str, Any]:
    """Execute pre-registered Sprint 40 temporal replication and write all compact artifacts."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    protocol_sha = sha256_file(PROTOCOL_PATH)

    # Verify dataset checksums before running
    s39_manifest = json.loads((SPRINT39_DATASET_DIR / "dataset_manifest.json").read_text(encoding="utf-8"))
    assert s39_manifest["dataset_checksum_sha256"] == protocol["datasets"]["evaluation_dataset"]["checksum_sha256"]
    assert s39_manifest["parent_dataset"]["manifest_sha256_after"] == protocol["datasets"]["original_research_dataset"]["manifest_sha256"]

    raw_1h = load_causal_1h_series_from_sprint39_dataset()
    warmup_end_ts = pd.Timestamp(WARMUP_END_1H_UTC)
    eval_start_ts = pd.Timestamp(EVAL_START_1H_UTC)
    eval_end_ts = pd.Timestamp(EVAL_END_1H_UTC)

    # Phase F: Verify prefix invariance (zero look-ahead bias)
    prefix_audit = verify_prefix_invariance(raw_1h, warmup_end_ts)
    assert prefix_audit["prefix_invariance_passed"], f"Prefix invariance failed: {prefix_audit}"

    # Compute causal regimes and strictly future forward volatility/returns
    df = assign_causal_regimes(raw_1h)
    df = compute_forward_volatility_and_returns(df, REPLICATION_HORIZONS)

    # Partition strictly into historical fit period (<= warmup_end_ts) and untouched evaluation period
    hist_df = df[df["datetime"] <= warmup_end_ts].copy().reset_index(drop=True)
    eval_df = df[(df["datetime"] >= eval_start_ts) & (df["datetime"] <= eval_end_ts)].copy().reset_index(drop=True)

    # Phase L: Regime coverage descriptive summary
    regime_coverage = summarize_regime_episodes(eval_df)
    (OUTPUT_DIR / "CBE_Sprint_40_Regime_Coverage.json").write_text(
        json.dumps(regime_coverage, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Phase G, H, I: Evaluate the 4 pre-registered hypotheses + baselines
    min_obs = protocol["sample_adequacy_requirements"]["min_regime_observations"]
    min_eps = protocol["sample_adequacy_requirements"]["min_distinct_regime_episodes"]
    min_non_ov = protocol["sample_adequacy_requirements"]["min_non_overlapping_windows"]

    hv_episodes_total = regime_coverage["per_regime_coverage"]["HIGH_VOLATILITY"]["distinct_episodes"]
    raw_results: List[Dict[str, Any]] = []
    baseline_results: Dict[str, Any] = {
        "protocol_sha256": protocol_sha,
        "historical_fit_period_1h_utc": [str(hist_df["datetime"].min()), WARMUP_END_1H_UTC],
        "evaluation_period_1h_utc": [EVAL_START_1H_UTC, EVAL_END_1H_UTC],
        "horizons": {},
    }

    for h_spec in protocol["hypotheses_family"]:
        hid = h_spec["hypothesis_id"]
        h = int(h_spec["horizon_hours"])
        col_vol = f"fwd_vol_{h}h_pct"
        col_ret = f"fwd_ret_{h}h_pct"

        # Right-censoring: keep only evaluation rows whose full h-hour future window ends <= eval_end_ts
        max_eligible_ts = eval_end_ts - pd.Timedelta(hours=h)
        elig = eval_df[(eval_df["datetime"] <= max_eligible_ts) & eval_df[col_vol].notna()].copy().reset_index(drop=True)

        # Historical reference stats on pre-cutoff period (strictly <= warmup_end_ts - h)
        hist_max_ts = warmup_end_ts - pd.Timedelta(hours=h)
        hist_elig = hist_df[(hist_df["datetime"] <= hist_max_ts) & hist_df[col_vol].notna()]
        hist_hv_mean = float(hist_elig[hist_elig["regime"] == "HIGH_VOLATILITY"][col_vol].mean())
        hist_non_hv_mean = float(hist_elig[hist_elig["regime"] != "HIGH_VOLATILITY"][col_vol].mean())
        hist_uncond_mean = float(hist_elig[col_vol].mean())
        hist_delta = round(hist_hv_mean - hist_non_hv_mean, 4)

        is_hv = (elig["regime"] == "HIGH_VOLATILITY").to_numpy()
        vals = elig[col_vol].to_numpy(dtype=np.float64)
        n_total = int(len(elig))
        n_hv = int(np.sum(is_hv))
        n_non_hv = int(n_total - n_hv)
        non_ov_windows = n_total // h

        # Effective sample size approximation via lag-1 autocorrelation of outcome series
        rho1 = float(pd.Series(vals).autocorr(lag=1)) if n_total > 2 else 0.0
        n_eff = round(n_total * (1.0 - rho1) / (1.0 + rho1), 1) if abs(rho1) < 0.999 else 1.0

        # Adequacy check
        adequacy_status = "ADEQUATE"
        if n_hv < min_obs or hv_episodes_total < min_eps:
            adequacy_status = "INCONCLUSIVE_INSUFFICIENT_REGIME_COVERAGE"
        elif non_ov_windows < min_non_ov:
            adequacy_status = "INCONCLUSIVE_INSUFFICIENT_SAMPLE"

        mean_hv = round(float(np.mean(vals[is_hv])), 4) if n_hv > 0 else None
        mean_non_hv = round(float(np.mean(vals[~is_hv])), 4) if n_non_hv > 0 else None

        # Primary dependence-aware inference: circular block bootstrap
        if n_hv > 0 and n_non_hv > 0:
            boot = block_bootstrap_diff_in_means(
                is_hv=is_hv,
                values=vals,
                block_length=max(h, 24),
                n_boot=2000,
                seed=42,
            )
            hac = newey_west_hac_diff(is_hv=is_hv, values=vals, maxlags=h)

            # Sensitivity 2: Non-overlapping h-hour stride
            stride_df = elig.iloc[::h]
            s_hv = stride_df[stride_df["regime"] == "HIGH_VOLATILITY"][col_vol].to_numpy()
            s_non = stride_df[stride_df["regime"] != "HIGH_VOLATILITY"][col_vol].to_numpy()
            non_ov_delta = round(float(np.mean(s_hv) - np.mean(s_non)), 4) if len(s_hv) > 0 and len(s_non) > 0 else None
        else:
            boot = {
                "observed_delta_pct": None,
                "ci_95_lower_pct": None,
                "ci_95_upper_pct": None,
                "p_value_one_sided_pos": 1.0,
                "p_value_two_sided": 1.0,
                "valid_bootstrap_replicates": 0,
                "block_length_hours": max(h, 24),
            }
            hac = None
            non_ov_delta = None

        # Reference baselines (all parameters fixed on historical period <= 2026-11-15T21:00:00Z)
        pred_uncond = np.full(n_total, hist_uncond_mean, dtype=np.float64)
        pred_lagged = elig["lagged_vol_24h_pct"].to_numpy(dtype=np.float64)
        pred_ewma = elig["ewma_vol_pct"].to_numpy(dtype=np.float64)
        pred_regime = np.where(is_hv, hist_hv_mean, hist_non_hv_mean)

        def _err(pred: np.ndarray) -> Dict[str, float]:
            diff = pred - vals
            return {
                "rmse": round(float(np.sqrt(np.mean(diff ** 2))), 4),
                "mae": round(float(np.mean(np.abs(diff))), 4),
            }

        b_uncond = _err(pred_uncond)
        b_lagged = _err(pred_lagged)
        b_ewma = _err(pred_ewma)
        b_regime = _err(pred_regime)

        baseline_results["horizons"][f"{h}h"] = {
            "eligible_observations": n_total,
            "historical_unconditional_mean_vol_pct": round(hist_uncond_mean, 4),
            "historical_hv_mean_vol_pct": round(hist_hv_mean, 4),
            "historical_non_hv_mean_vol_pct": round(hist_non_hv_mean, 4),
            "unconditional_historical_mean_vol": b_uncond,
            "trailing_24h_realized_vol_persistence": b_lagged,
            "causal_ewma_vol_lambda_0_94": b_ewma,
            "regime_conditioned_historical_mean_vol": b_regime,
            "regime_beats_unconditional_rmse": b_regime["rmse"] < b_uncond["rmse"],
            "regime_beats_lagged_24h_rmse": b_regime["rmse"] < b_lagged["rmse"],
            "regime_beats_ewma_rmse": b_regime["rmse"] < b_ewma["rmse"],
        }

        raw_results.append(
            {
                "hypothesis_id": hid,
                "regime": "HIGH_VOLATILITY",
                "horizon_hours": h,
                "expected_direction": "POSITIVE",
                "original_sample_size": h_spec["original_sprint37_metrics"]["sample_size"],
                "original_hv_mean_vol_pct": h_spec["original_sprint37_metrics"]["mean_fwd_realized_vol_pct"],
                "original_historical_delta_pct": hist_delta,
                "new_eligible_total_obs": n_total,
                "new_hv_obs": n_hv,
                "new_non_hv_obs": n_non_hv,
                "new_hv_distinct_episodes": hv_episodes_total,
                "non_overlapping_windows": non_ov_windows,
                "lag1_autocorrelation": round(rho1, 4),
                "effective_sample_size_approx": n_eff,
                "sample_adequacy": adequacy_status,
                "new_hv_mean_vol_pct": mean_hv,
                "new_non_hv_mean_vol_pct": mean_non_hv,
                "observed_delta_pct": boot["observed_delta_pct"],
                "observed_direction": (
                    "POSITIVE" if (boot["observed_delta_pct"] or 0) > 0
                    else ("NEGATIVE" if (boot["observed_delta_pct"] or 0) < 0 else "NEUTRAL")
                ),
                "block_bootstrap": boot,
                "newey_west_hac_sensitivity": hac,
                "non_overlapping_stride_delta_pct": non_ov_delta,
                "non_overlapping_hv_count": int(len(s_hv)) if n_hv > 0 and n_non_hv > 0 else 0,
                "ci_compatible_with_original_delta": bool(
                    boot["ci_95_lower_pct"] is not None
                    and boot["ci_95_lower_pct"] <= hist_delta <= boot["ci_95_upper_pct"]
                ),
                "baseline_rmse_regime": b_regime["rmse"],
                "baseline_rmse_unconditional": b_uncond["rmse"],
                "baseline_rmse_ewma": b_ewma["rmse"],
            }
        )

    # Phase H: Holm-Bonferroni FWER across m=4 selected replication hypotheses
    p_one_list = [r["block_bootstrap"]["p_value_one_sided_pos"] for r in raw_results]
    p_two_list = [r["block_bootstrap"]["p_value_two_sided"] for r in raw_results]
    holm_one = holm_bonferroni(p_one_list)
    holm_two = holm_bonferroni(p_two_list)

    for i, r in enumerate(raw_results):
        r["holm_adj_p_one_sided_pos"] = holm_one[i]
        r["holm_adj_p_two_sided"] = holm_two[i]

        # Apply pre-registered Phase K classification rules strictly
        if r["sample_adequacy"] != "ADEQUATE":
            verdict = r["sample_adequacy"]
        else:
            delta = r["observed_delta_pct"]
            ci_lo = r["block_bootstrap"]["ci_95_lower_pct"]
            ci_hi = r["block_bootstrap"]["ci_95_upper_pct"]
            if delta is not None and delta > 0 and holm_one[i] < 0.05 and ci_lo is not None and ci_lo > 0:
                verdict = "REPLICATED"
            elif delta is not None and delta < 0 and holm_two[i] < 0.05 and ci_hi is not None and ci_hi < 0:
                verdict = "CONTRADICTORY_EVIDENCE"
            else:
                verdict = "NOT_REPLICATED"
        r["replication_classification"] = verdict

    summary_counts = {
        "REPLICATED": sum(1 for r in raw_results if r["replication_classification"] == "REPLICATED"),
        "NOT_REPLICATED": sum(1 for r in raw_results if r["replication_classification"] == "NOT_REPLICATED"),
        "CONTRADICTORY_EVIDENCE": sum(1 for r in raw_results if r["replication_classification"] == "CONTRADICTORY_EVIDENCE"),
        "INCONCLUSIVE": sum(1 for r in raw_results if r["replication_classification"].startswith("INCONCLUSIVE")),
        "NOT_EVALUABLE": sum(1 for r in raw_results if r["replication_classification"] == "NOT_EVALUABLE"),
        "INVALID_DATA_LEAKAGE": sum(1 for r in raw_results if r["replication_classification"] == "INVALID_DATA_LEAKAGE"),
    }

    replication_payload = {
        "sprint_id": "CBE_SPRINT_40_TEMPORAL_PREDICTIVE_VALIDITY_REPLICATION",
        "executed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "protocol_sha256": protocol_sha,
        "evaluation_dataset_id": s39_manifest["dataset_id"],
        "evaluation_dataset_checksum_sha256": s39_manifest["dataset_checksum_sha256"],
        "original_dataset_checksum_sha256": s39_manifest["parent_dataset"]["manifest_sha256_after"],
        "software_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
        },
        "random_seed": 42,
        "prefix_invariance_audit": prefix_audit,
        "summary_counts": summary_counts,
        "hypotheses": raw_results,
    }

    (OUTPUT_DIR / "CBE_Sprint_40_Hypothesis_Replication_Results.json").write_text(
        json.dumps(replication_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (OUTPUT_DIR / "CBE_Sprint_40_Baseline_Comparison.json").write_text(
        json.dumps(baseline_results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Compact CSV summary
    csv_path = OUTPUT_DIR / "CBE_Sprint_40_Hypothesis_Replication_Results.csv"
    fieldnames = [
        "hypothesis_id",
        "horizon_hours",
        "sample_adequacy",
        "new_eligible_total_obs",
        "new_hv_obs",
        "new_hv_distinct_episodes",
        "original_historical_delta_pct",
        "observed_delta_pct",
        "ci_95_lower_pct",
        "ci_95_upper_pct",
        "raw_p_one_sided_pos",
        "holm_adj_p_one_sided_pos",
        "hac_t_stat",
        "non_overlapping_stride_delta_pct",
        "replication_classification",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(cf, fieldnames=fieldnames)
        w.writeheader()
        for r in raw_results:
            w.writerow(
                {
                    "hypothesis_id": r["hypothesis_id"],
                    "horizon_hours": r["horizon_hours"],
                    "sample_adequacy": r["sample_adequacy"],
                    "new_eligible_total_obs": r["new_eligible_total_obs"],
                    "new_hv_obs": r["new_hv_obs"],
                    "new_hv_distinct_episodes": r["new_hv_distinct_episodes"],
                    "original_historical_delta_pct": r["original_historical_delta_pct"],
                    "observed_delta_pct": r["observed_delta_pct"],
                    "ci_95_lower_pct": r["block_bootstrap"]["ci_95_lower_pct"],
                    "ci_95_upper_pct": r["block_bootstrap"]["ci_95_upper_pct"],
                    "raw_p_one_sided_pos": r["block_bootstrap"]["p_value_one_sided_pos"],
                    "holm_adj_p_one_sided_pos": r["holm_adj_p_one_sided_pos"],
                    "hac_t_stat": (r["newey_west_hac_sensitivity"] or {}).get("hac_t_stat"),
                    "non_overlapping_stride_delta_pct": r["non_overlapping_stride_delta_pct"],
                    "replication_classification": r["replication_classification"],
                }
            )

    return replication_payload


if __name__ == "__main__":
    res = run_sprint40_replication()
    print(
        json.dumps(
            {
                "prefix_invariance": res["prefix_invariance_audit"],
                "summary_counts": res["summary_counts"],
                "hypotheses": [
                    {
                        "id": h["hypothesis_id"],
                        "adequacy": h["sample_adequacy"],
                        "n_hv": h["new_hv_obs"],
                        "eps": h["new_hv_distinct_episodes"],
                        "orig_delta": h["original_historical_delta_pct"],
                        "new_delta": h["observed_delta_pct"],
                        "ci95": [h["block_bootstrap"]["ci_95_lower_pct"], h["block_bootstrap"]["ci_95_upper_pct"]],
                        "p_raw": h["block_bootstrap"]["p_value_one_sided_pos"],
                        "p_holm": h["holm_adj_p_one_sided_pos"],
                        "hac_t": (h["newey_west_hac_sensitivity"] or {}).get("hac_t_stat"),
                        "verdict": h["replication_classification"],
                    }
                    for h in res["hypotheses"]
                ],
            },
            indent=2,
        )
    )
