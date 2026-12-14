"""Sprint 41: Cross-Asset Predictive Validity & Volatility Signal Transferability Engine.

Reuses Sprint 40's exact causal regime classifier (`DERIVED_RESEARCH_CLASSIFIER`) and
forward realized volatility definitions to evaluate ETHUSDT, SOLUSDT, and BNBUSDT
under the pre-registered Sprint 41 protocol (`CBE_Sprint_41_Preregistered_Protocol.json`),
with synchronized calendar-time block bootstrap, paired 4h forecast-loss comparison
against causal EWMA (lambda=0.94), and Holm-Bonferroni FWER across all m=9 confirmatory tests.
"""

from __future__ import annotations

import csv
import json
import math
import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
from scipy import stats

from coin_behavior_engine.research.sprint40_temporal_replication import (
    CANONICAL_REGIMES,
    EVAL_END_1H_UTC,
    EVAL_START_1H_UTC,
    WARMUP_END_1H_UTC,
    assign_causal_regimes,
    compute_forward_volatility_and_returns,
    holm_bonferroni,
    load_causal_1h_series_from_sprint39_dataset,
    newey_west_hac_diff,
    sha256_file,
    summarize_regime_episodes,
    verify_prefix_invariance,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data" / "versioned_datasets" / "sprint41_cross_asset_1h"
OUTPUT_DIR = REPO_ROOT / "research_outputs" / "sprint41_cross_asset_validity"
PROTOCOL_PATH = OUTPUT_DIR / "CBE_Sprint_41_Preregistered_Protocol.json"
DATASET_MANIFEST_PATH = OUTPUT_DIR / "CBE_Sprint_41_Dataset_Manifest.json"

NEW_ASSETS = ["ETHUSDT", "SOLUSDT", "BNBUSDT"]
HORIZONS_S41 = [4, 12]


def generate_synchronized_block_indices(
    n: int,
    block_length: int,
    n_boot: int = 2000,
    seed: int = 42,
) -> np.ndarray:
    """Generate shared calendar-time circular block bootstrap indices for cross-asset resampling."""
    rng = np.random.default_rng(seed)
    n_blocks = int(math.ceil(n / block_length))
    starts = rng.integers(0, n, size=(n_boot, n_blocks))
    offsets = np.arange(block_length)
    return (starts[:, :, None] + offsets[None, None, :]).reshape(n_boot, -1)[:, :n] % n


def eval_diff_in_means_with_indices(
    is_hv: np.ndarray,
    values: np.ndarray,
    boot_indices: np.ndarray,
    block_length: int,
) -> Dict[str, Any]:
    obs_delta = float(np.mean(values[is_hv]) - np.mean(values[~is_hv]))
    boot_deltas: List[float] = []
    for b in range(boot_indices.shape[0]):
        b_idx = boot_indices[b]
        b_hv = is_hv[b_idx]
        if not np.any(b_hv) or np.all(b_hv):
            continue
        b_vals = values[b_idx]
        boot_deltas.append(float(np.mean(b_vals[b_hv]) - np.mean(b_vals[~b_hv])))

    boot_arr = np.array(boot_deltas, dtype=np.float64)
    ci_low = float(np.percentile(boot_arr, 2.5))
    ci_high = float(np.percentile(boot_arr, 97.5))
    centered = boot_arr - float(np.mean(boot_arr))
    p_one_pos = float((np.sum(centered >= obs_delta) + 1) / (len(centered) + 1))
    p_two = float((np.sum(np.abs(centered) >= abs(obs_delta)) + 1) / (len(centered) + 1))
    return {
        "observed_delta_pct": round(obs_delta, 4),
        "ci_95_lower_pct": round(ci_low, 4),
        "ci_95_upper_pct": round(ci_high, 4),
        "p_value_one_sided_pos": round(p_one_pos, 6),
        "p_value_two_sided": round(p_two, 6),
        "valid_bootstrap_replicates": int(len(boot_arr)),
        "block_length_hours": int(block_length),
    }


def eval_paired_loss_diff_with_indices(
    loss_diff: np.ndarray,
    boot_indices: np.ndarray,
    block_length: int,
    hac_maxlags: int = 4,
) -> Dict[str, Any]:
    """Paired squared-error loss difference d_t = e_ewma^2 - e_regime^2 (positive favors regime)."""
    obs_mean = float(np.mean(loss_diff))
    boot_means = np.mean(loss_diff[boot_indices], axis=1)
    ci_low = float(np.percentile(boot_means, 2.5))
    ci_high = float(np.percentile(boot_means, 97.5))
    centered = boot_means - float(np.mean(boot_means))
    p_one_pos = float((np.sum(centered >= obs_mean) + 1) / (len(centered) + 1))
    p_two = float((np.sum(np.abs(centered) >= abs(obs_mean)) + 1) / (len(centered) + 1))

    # Newey-West HAC sensitivity for mean of d_t
    n = len(loss_diff)
    resid = loss_diff - obs_mean
    var_nw = float(np.sum(resid ** 2))
    for lag in range(1, min(hac_maxlags, n - 1) + 1):
        w = 1.0 - lag / (hac_maxlags + 1.0)
        var_nw += 2.0 * w * float(np.sum(resid[lag:] * resid[:-lag]))
    se_nw = float(np.sqrt(max(var_nw, 1e-12)) / n)
    hac_t = float(obs_mean / se_nw)
    hac_p_one_pos = float(1.0 - stats.t.cdf(hac_t, df=max(n - 1, 1)))

    return {
        "mean_squared_error_diff": round(obs_mean, 4),
        "ci_95_lower": round(ci_low, 4),
        "ci_95_upper": round(ci_high, 4),
        "p_value_one_sided_pos": round(p_one_pos, 6),
        "p_value_two_sided": round(p_two, 6),
        "block_length_hours": int(block_length),
        "hac_t_stat": round(hac_t, 4),
        "hac_p_one_sided_pos": round(hac_p_one_pos, 6),
    }


def run_sprint41_cross_asset_evaluation() -> Dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    protocol_sha = sha256_file(PROTOCOL_PATH)
    ds_manifest = json.loads(DATASET_MANIFEST_PATH.read_text(encoding="utf-8"))

    warmup_end_ts = pd.Timestamp(WARMUP_END_1H_UTC)
    eval_start_ts = pd.Timestamp(EVAL_START_1H_UTC)
    eval_end_ts = pd.Timestamp(EVAL_END_1H_UTC)

    # Load and prepare all 3 new assets + BTC reference (BTC used only for cross-asset correlation context)
    prepared_hist: Dict[str, pd.DataFrame] = {}
    prepared_eval: Dict[str, pd.DataFrame] = {}
    prefix_audits: Dict[str, Any] = {}
    regime_coverage_all: Dict[str, Any] = {}

    for symbol in NEW_ASSETS:
        pq_path = DATA_DIR / f"{symbol}-1h-2022-01_to_2026-12.parquet"
        assert sha256_file(pq_path) == protocol["dataset_checksums"][symbol], f"Checksum mismatch for {symbol}"
        raw_df = pd.read_parquet(pq_path)

        # Prefix invariance audit on each new asset
        pa = verify_prefix_invariance(raw_df, warmup_end_ts)
        assert pa["prefix_invariance_passed"], f"Prefix invariance failed for {symbol}: {pa}"
        prefix_audits[symbol] = pa

        df = assign_causal_regimes(raw_df)
        df = compute_forward_volatility_and_returns(df, HORIZONS_S41)

        hist_df = df[df["datetime"] <= warmup_end_ts].copy().reset_index(drop=True)
        eval_df = df[(df["datetime"] >= eval_start_ts) & (df["datetime"] <= eval_end_ts)].copy().reset_index(drop=True)
        prepared_hist[symbol] = hist_df
        prepared_eval[symbol] = eval_df

        cov = summarize_regime_episodes(eval_df)
        hist_hv_share = round(float((hist_df["regime"] == "HIGH_VOLATILITY").mean() * 100.0), 2)
        cov["historical_hv_share_pct"] = hist_hv_share
        cov["evaluation_hv_share_pct"] = cov["per_regime_coverage"]["HIGH_VOLATILITY"]["share_pct"]
        regime_coverage_all[symbol] = cov

    # Load BTC reference solely for cross-asset correlation diagnostics
    btc_raw = load_causal_1h_series_from_sprint39_dataset()
    btc_df = compute_forward_volatility_and_returns(assign_causal_regimes(btc_raw), [4])
    btc_eval = btc_df[(btc_df["datetime"] >= eval_start_ts) & (btc_df["datetime"] <= eval_end_ts)].copy().reset_index(drop=True)

    # Cross-asset correlation matrices on aligned evaluation calendar timestamps
    ret_frame = pd.DataFrame({"BTCUSDT": btc_eval["return"].to_numpy()})
    vol4_frame = pd.DataFrame({"BTCUSDT": btc_eval["fwd_vol_4h_pct"].to_numpy()})
    for sym in NEW_ASSETS:
        ret_frame[sym] = prepared_eval[sym]["return"].to_numpy()
        vol4_frame[sym] = prepared_eval[sym]["fwd_vol_4h_pct"].to_numpy()

    cross_asset_corr = {
        "hourly_return_pearson_corr": ret_frame.corr().round(4).to_dict(),
        "forward_4h_vol_pearson_corr": vol4_frame.dropna().corr().round(4).to_dict(),
    }

    # Synchronized calendar-time block bootstrap indices per horizon (shared across all 3 new assets!)
    sync_indices: Dict[int, np.ndarray] = {}
    for h in HORIZONS_S41:
        n_elig = 694 - h
        sync_indices[h] = generate_synchronized_block_indices(n=n_elig, block_length=max(h, 24), n_boot=2000, seed=42)

    min_obs = protocol["sample_adequacy_requirements"]["min_regime_observations"]
    min_eps = protocol["sample_adequacy_requirements"]["min_distinct_regime_episodes"]
    min_non_ov = protocol["sample_adequacy_requirements"]["min_non_overlapping_windows"]

    association_results: List[Dict[str, Any]] = []
    forecast_superiority_4h: List[Dict[str, Any]] = []
    baseline_comparison: Dict[str, Any] = {
        "protocol_sha256": protocol_sha,
        "forecast_calibration_policy": protocol["forecast_calibration_policy"],
        "assets": {},
    }

    for sym in NEW_ASSETS:
        hist_df = prepared_hist[sym]
        eval_df = prepared_eval[sym]
        hv_eps = regime_coverage_all[sym]["per_regime_coverage"]["HIGH_VOLATILITY"]["distinct_episodes"]
        baseline_comparison["assets"][sym] = {}

        for h in HORIZONS_S41:
            col_vol = f"fwd_vol_{h}h_pct"
            max_eval_ts = eval_end_ts - pd.Timedelta(hours=h)
            elig = eval_df[(eval_df["datetime"] <= max_eval_ts) & eval_df[col_vol].notna()].copy().reset_index(drop=True)
            assert len(elig) == 694 - h, f"Unexpected eligible count for {sym} {h}h: {len(elig)}"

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

            rho1 = float(pd.Series(vals).autocorr(lag=1)) if n_total > 2 else 0.0
            n_eff = round(n_total * (1.0 - rho1) / (1.0 + rho1), 1) if abs(rho1) < 0.999 else 1.0

            adequacy = "ADEQUATE"
            if n_hv < min_obs or hv_eps < min_eps:
                adequacy = "INCONCLUSIVE_INSUFFICIENT_REGIME_COVERAGE"
            elif non_ov_windows < min_non_ov:
                adequacy = "INCONCLUSIVE_INSUFFICIENT_SAMPLE"

            boot = eval_diff_in_means_with_indices(is_hv, vals, sync_indices[h], block_length=max(h, 24))
            hac = newey_west_hac_diff(is_hv, vals, maxlags=h)

            # Asset-local causal baselines (strictly fitted on <= 2026-11-15T21:00:00Z)
            pred_uncond = np.full(n_total, hist_uncond_mean, dtype=np.float64)
            pred_lagged = elig["lagged_vol_24h_pct"].to_numpy(dtype=np.float64)
            pred_ewma = elig["ewma_vol_pct"].to_numpy(dtype=np.float64)
            pred_regime = np.where(is_hv, hist_hv_mean, hist_non_hv_mean)

            def _err(pred: np.ndarray) -> Dict[str, float]:
                d = pred - vals
                return {
                    "rmse": round(float(np.sqrt(np.mean(d ** 2))), 4),
                    "mae": round(float(np.mean(np.abs(d))), 4),
                }

            b_uncond = _err(pred_uncond)
            b_lagged = _err(pred_lagged)
            b_ewma = _err(pred_ewma)
            b_regime = _err(pred_regime)
            rel_rmse_vs_ewma_pct = round(((b_ewma["rmse"] - b_regime["rmse"]) / b_ewma["rmse"]) * 100.0, 2)

            bl_entry: Dict[str, Any] = {
                "eligible_observations": n_total,
                "unconditional_historical_mean_vol": b_uncond,
                "trailing_24h_realized_vol_persistence": b_lagged,
                "causal_ewma_vol_lambda_0_94": b_ewma,
                "regime_conditioned_historical_mean_vol": b_regime,
                "relative_rmse_advantage_vs_ewma_pct": rel_rmse_vs_ewma_pct,
            }

            if h == 4:
                loss_diff = (pred_ewma - vals) ** 2 - (pred_regime - vals) ** 2
                paired = eval_paired_loss_diff_with_indices(
                    loss_diff=loss_diff,
                    boot_indices=sync_indices[4],
                    block_length=24,
                    hac_maxlags=4,
                )
                bl_entry["paired_4h_loss_vs_ewma"] = paired
                forecast_superiority_4h.append(
                    {
                        "test_id": f"{sym}_4h_VS_EWMA",
                        "asset": sym,
                        "horizon_hours": 4,
                        "regime_rmse": b_regime["rmse"],
                        "ewma_rmse": b_ewma["rmse"],
                        "relative_rmse_advantage_pct": rel_rmse_vs_ewma_pct,
                        "paired_loss": paired,
                    }
                )

            baseline_comparison["assets"][sym][f"{h}h"] = bl_entry

            association_results.append(
                {
                    "test_id": f"{sym}_{h}h",
                    "asset": sym,
                    "horizon_hours": h,
                    "tier": "PRIMARY" if h == 4 else "SECONDARY",
                    "sample_adequacy": adequacy,
                    "eligible_total_obs": n_total,
                    "hv_obs": n_hv,
                    "non_hv_obs": n_non_hv,
                    "hv_distinct_episodes": hv_eps,
                    "non_overlapping_windows": non_ov_windows,
                    "lag1_autocorrelation": round(rho1, 4),
                    "effective_sample_size_approx": n_eff,
                    "historical_delta_pct": hist_delta,
                    "hv_mean_vol_pct": round(float(np.mean(vals[is_hv])), 4),
                    "non_hv_mean_vol_pct": round(float(np.mean(vals[~is_hv])), 4),
                    "observed_delta_pct": boot["observed_delta_pct"],
                    "block_bootstrap": boot,
                    "newey_west_hac": hac,
                }
            )

    # Joint Holm-Bonferroni FWER across all m=9 confirmatory tests (6 association + 3 paired 4h superiority)
    all_raw_p_one = [r["block_bootstrap"]["p_value_one_sided_pos"] for r in association_results] + [
        f["paired_loss"]["p_value_one_sided_pos"] for f in forecast_superiority_4h
    ]
    all_raw_p_two = [r["block_bootstrap"]["p_value_two_sided"] for r in association_results] + [
        f["paired_loss"]["p_value_two_sided"] for f in forecast_superiority_4h
    ]
    holm_one_9 = holm_bonferroni(all_raw_p_one)
    holm_two_9 = holm_bonferroni(all_raw_p_two)

    for i, r in enumerate(association_results):
        r["holm_9_adj_p_one_sided_pos"] = holm_one_9[i]
        r["holm_9_adj_p_two_sided"] = holm_two_9[i]
        if r["sample_adequacy"] != "ADEQUATE":
            r["replication_classification"] = r["sample_adequacy"]
        else:
            d = r["observed_delta_pct"]
            ci_lo = r["block_bootstrap"]["ci_95_lower_pct"]
            ci_hi = r["block_bootstrap"]["ci_95_upper_pct"]
            if d > 0 and holm_one_9[i] < 0.05 and ci_lo > 0:
                r["replication_classification"] = "REPLICATED"
            elif d < 0 and holm_two_9[i] < 0.05 and ci_hi < 0:
                r["replication_classification"] = "CONTRADICTORY_EVIDENCE"
            else:
                r["replication_classification"] = "NOT_REPLICATED"

    for j, f in enumerate(forecast_superiority_4h):
        idx = len(association_results) + j
        f["holm_9_adj_p_one_sided_pos"] = holm_one_9[idx]
        f["holm_9_adj_p_two_sided"] = holm_two_9[idx]
        if f["regime_rmse"] >= f["ewma_rmse"]:
            verdict = "NO_OBSERVED_RMSE_ADVANTAGE"
        elif holm_one_9[idx] < 0.05 and f["paired_loss"]["ci_95_lower"] > 0:
            verdict = "SUPPORTED_INCREMENTAL_PREDICTIVE_VALUE"
        else:
            verdict = "LOWER_RMSE_BUT_SUPERIORITY_UNPROVEN"
        f["incremental_predictive_value_verdict"] = verdict
        baseline_comparison["assets"][f["asset"]]["4h"]["incremental_predictive_value_verdict"] = verdict
        baseline_comparison["assets"][f["asset"]]["4h"]["holm_9_adj_p_one_sided_pos"] = holm_one_9[idx]

    summary_counts = {
        "REPLICATED": sum(1 for r in association_results if r["replication_classification"] == "REPLICATED"),
        "NOT_REPLICATED": sum(1 for r in association_results if r["replication_classification"] == "NOT_REPLICATED"),
        "CONTRADICTORY_EVIDENCE": sum(1 for r in association_results if r["replication_classification"] == "CONTRADICTORY_EVIDENCE"),
        "INCONCLUSIVE": sum(1 for r in association_results if r["replication_classification"].startswith("INCONCLUSIVE")),
        "INVALID_DATA_LEAKAGE": 0,
    }

    cross_asset_payload = {
        "sprint_id": "CBE_SPRINT_41_CROSS_ASSET_VALIDITY",
        "executed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "protocol_sha256": protocol_sha,
        "software_versions": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__},
        "random_seed": 42,
        "prefix_invariance_audits": prefix_audits,
        "cross_asset_correlations": cross_asset_corr,
        "summary_counts": summary_counts,
        "association_results": association_results,
        "forecast_superiority_4h_results": forecast_superiority_4h,
    }

    (OUTPUT_DIR / "CBE_Sprint_41_Cross_Asset_Results.json").write_text(
        json.dumps(cross_asset_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (OUTPUT_DIR / "CBE_Sprint_41_Baseline_Comparison.json").write_text(
        json.dumps(baseline_comparison, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (OUTPUT_DIR / "CBE_Sprint_41_Regime_Coverage.json").write_text(
        json.dumps(
            {
                "evaluation_period_1h_utc": [EVAL_START_1H_UTC, EVAL_END_1H_UTC],
                "cross_asset_correlations": cross_asset_corr,
                "assets": regime_coverage_all,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Compact CSV summary
    csv_path = OUTPUT_DIR / "CBE_Sprint_41_Cross_Asset_Results.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(
            cf,
            fieldnames=[
                "test_id", "asset", "horizon_hours", "tier", "sample_adequacy",
                "eligible_total_obs", "hv_obs", "hv_distinct_episodes",
                "historical_delta_pct", "observed_delta_pct", "ci_95_lower_pct",
                "ci_95_upper_pct", "raw_p_one_sided_pos", "holm_9_adj_p_one_sided_pos",
                "hac_t_stat", "replication_classification",
            ],
        )
        w.writeheader()
        for r in association_results:
            w.writerow(
                {
                    "test_id": r["test_id"],
                    "asset": r["asset"],
                    "horizon_hours": r["horizon_hours"],
                    "tier": r["tier"],
                    "sample_adequacy": r["sample_adequacy"],
                    "eligible_total_obs": r["eligible_total_obs"],
                    "hv_obs": r["hv_obs"],
                    "hv_distinct_episodes": r["hv_distinct_episodes"],
                    "historical_delta_pct": r["historical_delta_pct"],
                    "observed_delta_pct": r["observed_delta_pct"],
                    "ci_95_lower_pct": r["block_bootstrap"]["ci_95_lower_pct"],
                    "ci_95_upper_pct": r["block_bootstrap"]["ci_95_upper_pct"],
                    "raw_p_one_sided_pos": r["block_bootstrap"]["p_value_one_sided_pos"],
                    "holm_9_adj_p_one_sided_pos": r["holm_9_adj_p_one_sided_pos"],
                    "hac_t_stat": r["newey_west_hac"]["hac_t_stat"],
                    "replication_classification": r["replication_classification"],
                }
            )

    # Section 16: Longer BTC 90-day and 180-day prospective research plan (not executed in Sprint 41)
    prospective_plan = {
        "plan_id": "CBE_BTC_LONGER_HORIZON_OUT_OF_SAMPLE_PLAN_V1",
        "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "asset": "BTCUSDT",
        "exchange": "BINANCE",
        "market_type": "SPOT",
        "data_source": "cbe_btcusdt_spot_refreshed_archive (hourly automated refresh, untouched by Sprint 40)",
        "sprint40_cutoff_boundaries": {
            "5m_last_evaluated_utc": "2026-12-14T20:15:00Z",
            "1h_last_evaluated_utc": "2026-12-14T19:00:00Z",
        },
        "next_evaluation_start_boundaries": {
            "5m_start_utc": "2026-12-14T20:20:00Z",
            "1h_start_utc": "2026-12-14T20:00:00Z",
        },
        "planned_windows": {
            "btc_90_day_window": {
                "start_1h_utc": "2026-12-14T20:00:00Z",
                "fixed_cutoff_1h_utc": "2027-03-14T20:00:00Z",
                "expected_1h_bars": 2160,
                "no_early_peeking": True,
                "no_early_stopping": True,
            },
            "btc_180_day_window": {
                "start_1h_utc": "2026-12-14T20:00:00Z",
                "fixed_cutoff_1h_utc": "2027-06-12T20:00:00Z",
                "expected_1h_bars": 4320,
                "no_early_peeking": True,
                "no_early_stopping": True,
            },
        },
        "isolation_rules": {
            "prospective_lockbox_reused": False,
            "shadow_capture_outcomes_reused": False,
            "production_cron_modified": False,
            "executed_in_sprint41": False,
        },
    }
    (OUTPUT_DIR / "CBE_Sprint_41_Prospective_Research_Plan.json").write_text(
        json.dumps(prospective_plan, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    return cross_asset_payload


if __name__ == "__main__":
    res = run_sprint41_cross_asset_evaluation()
    print(
        json.dumps(
            {
                "prefix_invariance": {k: v["prefix_invariance_passed"] for k, v in res["prefix_invariance_audits"].items()},
                "summary_counts": res["summary_counts"],
                "association": [
                    {
                        "id": r["test_id"],
                        "n_hv": r["hv_obs"],
                        "eps": r["hv_distinct_episodes"],
                        "delta": r["observed_delta_pct"],
                        "ci95": [r["block_bootstrap"]["ci_95_lower_pct"], r["block_bootstrap"]["ci_95_upper_pct"]],
                        "p_raw": r["block_bootstrap"]["p_value_one_sided_pos"],
                        "p_holm9": r["holm_9_adj_p_one_sided_pos"],
                        "verdict": r["replication_classification"],
                    }
                    for r in res["association_results"]
                ],
                "forecast_4h_vs_ewma": [
                    {
                        "id": f["test_id"],
                        "regime_rmse": f["regime_rmse"],
                        "ewma_rmse": f["ewma_rmse"],
                        "rel_adv_pct": f["relative_rmse_advantage_pct"],
                        "loss_diff": f["paired_loss"]["mean_squared_error_diff"],
                        "ci95": [f["paired_loss"]["ci_95_lower"], f["paired_loss"]["ci_95_upper"]],
                        "p_raw": f["paired_loss"]["p_value_one_sided_pos"],
                        "p_holm9": f["holm_9_adj_p_one_sided_pos"],
                        "verdict": f["incremental_predictive_value_verdict"],
                    }
                    for f in res["forecast_superiority_4h_results"]
                ],
            },
            indent=2,
        )
    )
