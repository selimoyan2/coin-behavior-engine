"""Sprint 42: Canonical Model Parity and Predictive Value Audit Engine.

Strictly offline, read-only model audit comparing:
  A. Frozen canonical CBE-0.7.0 (via CanonicalModelResearchBridge PREDECLARED_FROZEN
     and UnifiedMarketStateEngine.predict_bar() diagnostic).
  B. Derived research classifier (assign_causal_regimes from Sprint 40/41).
  C. Causal EWMA volatility baseline (lambda=0.94).

All performance comparisons on Sprint 40/41 windows are strictly labeled
RETROSPECTIVE_EXPLORATORY_MODEL_AUDIT / EXPLORATORY_ONLY.
Zero modifications to CBE-0.7.0, production, prospective worker, or lockbox.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from coin_behavior_engine.market_state.engine import MarketStateId
from coin_behavior_engine.product.btc_timing_research.canonical_model_research_bridge import (
    CanonicalModelResearchBridge,
    CausalCalibrationMode,
    FROZEN_DISCOVERY_THRESHOLDS,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.sprint40_temporal_replication import (
    CANONICAL_REGIMES as DERIVED_REGIMES,
    EVAL_END_1H_UTC,
    EVAL_START_1H_UTC,
    WARMUP_END_1H_UTC,
    assign_causal_regimes,
    block_bootstrap_diff_in_means,
    compute_forward_volatility_and_returns,
    load_causal_1h_series_from_sprint39_dataset,
    sha256_file,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = REPO_ROOT / "research_outputs" / "sprint42_canonical_parity_audit"
CROSS_ASSET_DIR = REPO_ROOT / "data" / "versioned_datasets" / "sprint41_cross_asset_1h"
PROTOCOL_PATH = OUTPUT_DIR / "CBE_Sprint_42_Model_Audit_Protocol.json"
MAPPING_PATH = OUTPUT_DIR / "CBE_Sprint_42_Regime_Mapping.json"

FUTURE_HOLDOUT_BOUNDARY_1H_UTC = "2026-12-14T20:00:00Z"

CANONICAL_ALL_STATES = [s.value for s in MarketStateId]
CANONICAL_ELEVATED_VOL_STATES = {"HIGH_VOLATILITY", "TAIL_RISK_ELEVATED"}
AUDIT_HORIZONS = [4, 12]

EXPECTED_CROSS_ASSET_SHA256 = {
    "ETHUSDT": "bba7fa03c7f402d970945296095ada561b86215779fde4fe70d05025a29c85d5",
    "SOLUSDT": "fc8d77852bcf770d93c507b6c898e64e45c562c960379369b33e42277172a1e1",
    "BNBUSDT": "72813102550dda2a601092acaaec8e3f33b818256db0ec2bdc48c8cc8ddd480a",
}


def cohens_kappa(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Compute unweighted Cohen's kappa without external sklearn dependency."""
    n = len(y_true)
    if n == 0:
        return 0.0
    labels = sorted(set(y_true.tolist()) | set(y_pred.tolist()))
    label_to_idx = {lbl: i for i, lbl in enumerate(labels)}
    k = len(labels)
    cm = np.zeros((k, k), dtype=np.float64)
    for a, b in zip(y_true, y_pred):
        cm[label_to_idx[a], label_to_idx[b]] += 1.0
    p_o = float(np.trace(cm) / n)
    p_e = float(np.sum(cm.sum(axis=0) * cm.sum(axis=1)) / (n * n))
    if abs(1.0 - p_e) < 1e-12:
        return 1.0 if abs(p_o - 1.0) < 1e-12 else 0.0
    return float((p_o - p_e) / (1.0 - p_e))


def binary_2x2_metrics(canon_pos: np.ndarray, research_pos: np.ndarray) -> Dict[str, Any]:
    """Compute 2x2 breakdown, agreement %, Cohen's kappa, and Jaccard overlap."""
    c = canon_pos.astype(bool)
    r = research_pos.astype(bool)
    n = int(len(c))
    both = int(np.sum(c & r))
    canon_only = int(np.sum(c & (~r)))
    research_only = int(np.sum((~c) & r))
    neither = int(np.sum((~c) & (~r)))
    agree_pct = round(100.0 * (both + neither) / max(n, 1), 4)
    kappa = round(cohens_kappa(c.astype(int), r.astype(int)), 4)
    union = both + canon_only + research_only
    jaccard = round(both / union, 4) if union > 0 else 0.0
    precision_c_wrt_r = round(both / (both + canon_only), 4) if (both + canon_only) > 0 else 0.0
    recall_c_wrt_r = round(both / (both + research_only), 4) if (both + research_only) > 0 else 0.0
    return {
        "total_bars": n,
        "BOTH": both,
        "CANONICAL_ONLY": canon_only,
        "RESEARCH_ONLY": research_only,
        "NEITHER": neither,
        "canonical_positive_count": both + canon_only,
        "canonical_positive_pct": round(100.0 * (both + canon_only) / max(n, 1), 4),
        "research_positive_count": both + research_only,
        "research_positive_pct": round(100.0 * (both + research_only) / max(n, 1), 4),
        "exact_agreement_pct": agree_pct,
        "cohens_kappa": kappa,
        "jaccard_index": jaccard,
        "canonical_precision_wrt_research": precision_c_wrt_r,
        "canonical_recall_wrt_research": recall_c_wrt_r,
    }


def summarize_transitions_and_episodes(series: pd.Series, allowed_labels: List[str]) -> Dict[str, Any]:
    """Compute transition counts/rates and contiguous episode duration distributions."""
    vals = series.astype(str).tolist()
    n = len(vals)
    if n == 0:
        return {"total_bars": 0, "total_transitions": 0, "transition_rate": 0.0, "episodes_by_regime": {}}

    transitions = sum(1 for i in range(1, n) if vals[i] != vals[i - 1])
    trans_rate = transitions / max(n - 1, 1)

    episodes: Dict[str, List[int]] = {lbl: [] for lbl in allowed_labels}
    cur_lbl = vals[0]
    cur_len = 1
    for i in range(1, n):
        if vals[i] == cur_lbl:
            cur_len += 1
        else:
            episodes.setdefault(cur_lbl, []).append(cur_len)
            cur_lbl = vals[i]
            cur_len = 1
    episodes.setdefault(cur_lbl, []).append(cur_len)

    ep_summary: Dict[str, Any] = {}
    for lbl, lengths in episodes.items():
        if not lengths:
            ep_summary[lbl] = {
                "episode_count": 0,
                "total_bars": 0,
                "mean_duration_hours": 0.0,
                "median_duration_hours": 0.0,
                "p90_duration_hours": 0.0,
                "max_duration_hours": 0,
            }
        else:
            arr = np.array(lengths, dtype=np.float64)
            ep_summary[lbl] = {
                "episode_count": int(len(lengths)),
                "total_bars": int(np.sum(arr)),
                "mean_duration_hours": round(float(np.mean(arr)), 2),
                "median_duration_hours": round(float(np.median(arr)), 2),
                "p90_duration_hours": round(float(np.percentile(arr, 90)), 2),
                "max_duration_hours": int(np.max(arr)),
            }

    return {
        "total_bars": n,
        "total_transitions": int(transitions),
        "transition_rate_per_bar": round(float(trans_rate), 6),
        "self_transition_rate": round(float(1.0 - trans_rate), 6),
        "episodes_by_regime": ep_summary,
    }


def project_comparable_buckets(canon_series: pd.Series, derived_series: pd.Series) -> Dict[str, Any]:
    """Project canonical and derived labels onto pre-registered 4-group semantic buckets."""
    def map_c(lbl: str) -> str:
        if lbl in CANONICAL_ELEVATED_VOL_STATES:
            return "ELEVATED_VOL"
        if lbl == "QUIET":
            return "LOW_VOL"
        if lbl == "NORMAL":
            return "BASELINE"
        return "CANONICAL_ONLY_STRUCTURE"

    def map_d(lbl: str) -> str:
        if lbl == "HIGH_VOLATILITY":
            return "ELEVATED_VOL"
        if lbl == "UNCERTAIN":
            return "LOW_VOL"
        if lbl == "SIDEWAYS":
            return "BASELINE"
        return "DERIVED_ONLY_DIRECTIONAL"

    c_proj = np.array([map_c(x) for x in canon_series.astype(str)])
    d_proj = np.array([map_d(x) for x in derived_series.astype(str)])
    n = len(c_proj)
    full_agree = round(100.0 * float(np.mean(c_proj == d_proj)), 4) if n > 0 else 0.0
    full_kappa = round(cohens_kappa(c_proj, d_proj), 4)

    comparable_mask = (c_proj != "CANONICAL_ONLY_STRUCTURE") & (d_proj != "DERIVED_ONLY_DIRECTIONAL")
    n_comp = int(np.sum(comparable_mask))
    if n_comp > 0:
        comp_agree = round(100.0 * float(np.mean(c_proj[comparable_mask] == d_proj[comparable_mask])), 4)
        comp_kappa = round(cohens_kappa(c_proj[comparable_mask], d_proj[comparable_mask]), 4)
    else:
        comp_agree = 0.0
        comp_kappa = 0.0

    return {
        "all_bars_4group_exact_agreement_pct": full_agree,
        "all_bars_4group_cohens_kappa": full_kappa,
        "comparable_subset_bars": n_comp,
        "comparable_subset_coverage_pct": round(100.0 * n_comp / max(n, 1), 4),
        "comparable_subset_exact_agreement_pct": comp_agree,
        "comparable_subset_cohens_kappa": comp_kappa,
        "canonical_only_structure_bars": int(np.sum(c_proj == "CANONICAL_ONLY_STRUCTURE")),
        "derived_only_directional_bars": int(np.sum(d_proj == "DERIVED_ONLY_DIRECTIONAL")),
    }


def build_confusion_matrix(canon_series: pd.Series, derived_series: pd.Series) -> Dict[str, Dict[str, int]]:
    """Build exact 9x6 confusion matrix (canonical row -> derived col)."""
    ct = pd.crosstab(canon_series, derived_series).reindex(
        index=CANONICAL_ALL_STATES,
        columns=DERIVED_REGIMES,
        fill_value=0,
    )
    return {
        str(c_lbl): {str(d_lbl): int(ct.loc[c_lbl, d_lbl]) for d_lbl in DERIVED_REGIMES}
        for c_lbl in CANONICAL_ALL_STATES
    }


def extract_top_disagreement_episodes(
    eval_df: pd.DataFrame,
    mask: np.ndarray,
    episode_type: str,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """Deterministically extract top-k longest contiguous disagreement episodes (ties broken chronologically)."""
    n = len(eval_df)
    raw_eps: List[Tuple[int, int]] = []
    in_ep = False
    start = 0
    for i in range(n):
        if mask[i] and not in_ep:
            in_ep = True
            start = i
        elif not mask[i] and in_ep:
            raw_eps.append((start, i - 1))
            in_ep = False
    if in_ep:
        raw_eps.append((start, n - 1))

    # Sort by duration desc, then start index asc (chronological tie-break)
    raw_eps.sort(key=lambda pair: (-(pair[1] - pair[0] + 1), pair[0]))

    results: List[Dict[str, Any]] = []
    for s_idx, e_idx in raw_eps[:top_k]:
        sub = eval_df.iloc[s_idx : e_idx + 1]
        c_counts = sub["canonical_regime"].value_counts().to_dict()
        d_counts = sub["regime"].value_counts().to_dict()
        mean_c_vol_pct = float(sub["volatility_realized_24h"].mean() * 100.0)
        mean_d_vol_pct = float(sub["lagged_vol_24h_pct"].mean())
        mean_d_thresh_pct = float(sub["derived_hv_threshold_pct"].mean())
        results.append({
            "episode_type": episode_type,
            "start_utc": str(sub["datetime"].iloc[0].strftime("%Y-%m-%dT%H:%M:%SZ")),
            "end_utc": str(sub["datetime"].iloc[-1].strftime("%Y-%m-%dT%H:%M:%SZ")),
            "duration_hours": int(e_idx - s_idx + 1),
            "canonical_labels": {str(k): int(v) for k, v in c_counts.items()},
            "derived_labels": {str(k): int(v) for k, v in d_counts.items()},
            "mean_canonical_vol_24h_pct": round(mean_c_vol_pct, 2),
            "mean_derived_vol_24h_pct": round(mean_d_vol_pct, 2),
            "canonical_hv_threshold_pct": round(FROZEN_DISCOVERY_THRESHOLDS["vol_p75"] * 100.0, 2),
            "canonical_tail_threshold_pct": round(FROZEN_DISCOVERY_THRESHOLDS["vol_p75"] * 1.25 * 100.0, 2),
            "mean_derived_hv_threshold_pct": round(mean_d_thresh_pct, 2),
            "mean_fwd_vol_4h_pct": round(float(sub["fwd_vol_4h_pct"].mean()), 2) if sub["fwd_vol_4h_pct"].notna().any() else None,
        })
    return results


def categorize_disagreement_root_causes(eval_df: pd.DataFrame) -> Dict[str, Any]:
    """Attribute every elevated-volatility disagreement bar in eval_df to deterministic root causes."""
    c_hv_strict = eval_df["canonical_regime"] == "HIGH_VOLATILITY"
    c_tail = eval_df["canonical_regime"] == "TAIL_RISK_ELEVATED"
    c_elev = c_hv_strict | c_tail
    d_hv = eval_df["regime"] == "HIGH_VOLATILITY"

    # 1. Strict-nominal mismatch caused purely by canonical TAIL_RISK_ELEVATED escalation
    tail_split_bars = int(np.sum(c_tail & d_hv))

    # 2. Semantic union CANONICAL_ONLY (canonical >= 45.40%, derived < expanding_p75 * 1.3)
    canon_only_mask = c_elev & (~d_hv)
    canon_only_derived_breakdown = eval_df.loc[canon_only_mask, "regime"].value_counts().to_dict()
    canon_only_momentum_override = int(
        np.sum(canon_only_mask & eval_df["regime"].isin(["TRENDING_BULL", "TRENDING_BEAR", "POSSIBLE_REVERSAL"]))
    )

    # 3. Semantic union RESEARCH_ONLY (derived >= expanding_p75 * 1.3, canonical < 45.40%)
    res_only_mask = (~c_elev) & d_hv
    res_only_canon_breakdown = eval_df.loc[res_only_mask, "canonical_regime"].value_counts().to_dict()
    res_only_comp_override = int(
        np.sum(res_only_mask & eval_df["canonical_regime"].isin(["COMPRESSION", "EXPANSION_WATCH"]))
    )

    return {
        "eval_total_bars": int(len(eval_df)),
        "strict_nominal_hv_tail_escalation_split_bars": tail_split_bars,
        "semantic_union_canonical_only_bars": int(np.sum(canon_only_mask)),
        "semantic_union_canonical_only_derived_regime_breakdown": {
            str(k): int(v) for k, v in canon_only_derived_breakdown.items()
        },
        "semantic_union_canonical_only_with_derived_momentum_label": canon_only_momentum_override,
        "semantic_union_research_only_bars": int(np.sum(res_only_mask)),
        "semantic_union_research_only_canonical_regime_breakdown": {
            str(k): int(v) for k, v in res_only_canon_breakdown.items()
        },
        "semantic_union_research_only_with_canonical_compression_label": res_only_comp_override,
        "threshold_comparison_in_eval_window": {
            "canonical_fixed_hv_threshold_pct": round(FROZEN_DISCOVERY_THRESHOLDS["vol_p75"] * 100.0, 4),
            "canonical_fixed_tail_threshold_pct": round(FROZEN_DISCOVERY_THRESHOLDS["vol_p75"] * 1.25 * 100.0, 4),
            "derived_expanding_hv_threshold_mean_pct": round(float(eval_df["derived_hv_threshold_pct"].mean()), 4),
            "derived_expanding_hv_threshold_min_pct": round(float(eval_df["derived_hv_threshold_pct"].min()), 4),
            "derived_expanding_hv_threshold_max_pct": round(float(eval_df["derived_hv_threshold_pct"].max()), 4),
        },
        "top_5_canonical_only_episodes": extract_top_disagreement_episodes(
            eval_df, canon_only_mask.to_numpy(), "SEMANTIC_UNION_CANONICAL_ONLY", top_k=5
        ),
        "top_5_research_only_episodes": extract_top_disagreement_episodes(
            eval_df, res_only_mask.to_numpy(), "SEMANTIC_UNION_RESEARCH_ONLY", top_k=5
        ),
        "top_5_strict_nominal_tail_split_episodes": extract_top_disagreement_episodes(
            eval_df, (c_tail & d_hv).to_numpy(), "STRICT_NOMINAL_TAIL_ESCALATION_SPLIT", top_k=5
        ),
    }


def paired_sq_error_block_bootstrap(
    se_model: np.ndarray,
    se_ref: np.ndarray,
    block_length: int = 24,
    n_boot: int = 2000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Circular moving-block bootstrap for paired squared-error difference d = SE_model - SE_ref (negative = model better)."""
    diff = se_model - se_ref
    n = len(diff)
    obs_mean = float(np.mean(diff))
    rng = np.random.default_rng(seed)
    n_blocks = int(math.ceil(n / block_length))
    starts = rng.integers(0, n, size=(n_boot, n_blocks))
    offsets = np.arange(block_length)
    idx = (starts[:, :, None] + offsets[None, None, :]).reshape(n_boot, -1)[:, :n] % n
    boot_means = np.mean(diff[idx], axis=1)
    ci_low = float(np.percentile(boot_means, 2.5))
    ci_high = float(np.percentile(boot_means, 97.5))
    centered = boot_means - float(np.mean(boot_means))
    p_one_sided_better = float((np.sum(centered <= obs_mean) + 1) / (len(centered) + 1))
    return {
        "mean_sq_err_diff": round(obs_mean, 4),
        "ci_95_lower": round(ci_low, 4),
        "ci_95_upper": round(ci_high, 4),
        "p_value_one_sided_model_better": round(p_one_sided_better, 6),
        "ci_excludes_zero_in_favor_of_model": bool(ci_high < 0.0),
        "block_length_hours": block_length,
        "n_boot": n_boot,
    }


def evaluate_window_parity(df_win: pd.DataFrame) -> Dict[str, Any]:
    """Compute complete Task F parity metrics on a given aligned dataframe slice."""
    c_reg = df_win["canonical_regime"]
    d_reg = df_win["regime"]

    c_hv_strict = (c_reg == "HIGH_VOLATILITY").to_numpy()
    c_hv_union = c_reg.isin(CANONICAL_ELEVATED_VOL_STATES).to_numpy()
    d_hv = (d_reg == "HIGH_VOLATILITY").to_numpy()

    conf = df_win["canonical_confidence"].to_numpy(dtype=np.float64)
    conf_by_state = {
        str(st): {
            "count": int(len(g)),
            "mean_confidence": round(float(g["canonical_confidence"].mean()), 4),
            "std_confidence": round(float(g["canonical_confidence"].std(ddof=0)), 4),
        }
        for st, g in df_win.groupby("canonical_regime")
    }

    return {
        "aligned_observations": int(len(df_win)),
        "start_utc": str(df_win["datetime"].iloc[0].strftime("%Y-%m-%dT%H:%M:%SZ")),
        "end_utc": str(df_win["datetime"].iloc[-1].strftime("%Y-%m-%dT%H:%M:%SZ")),
        "canonical_regime_distribution": {str(k): int(v) for k, v in c_reg.value_counts().to_dict().items()},
        "derived_regime_distribution": {str(k): int(v) for k, v in d_reg.value_counts().to_dict().items()},
        "confusion_matrix_9x6": build_confusion_matrix(c_reg, d_reg),
        "high_volatility_strict_nominal": binary_2x2_metrics(c_hv_strict, d_hv),
        "high_volatility_semantic_elevated_union": binary_2x2_metrics(c_hv_union, d_hv),
        "comparable_4group_projection": project_comparable_buckets(c_reg, d_reg),
        "canonical_transitions_and_episodes": summarize_transitions_and_episodes(c_reg, CANONICAL_ALL_STATES),
        "derived_transitions_and_episodes": summarize_transitions_and_episodes(d_reg, DERIVED_REGIMES),
        "confidence_and_uncertainty_comparison": {
            "canonical_confidence_mean": round(float(np.mean(conf)), 4),
            "canonical_confidence_std": round(float(np.std(conf)), 4),
            "canonical_confidence_p10": round(float(np.percentile(conf, 10)), 4),
            "canonical_confidence_p90": round(float(np.percentile(conf, 90)), 4),
            "canonical_confidence_by_state": conf_by_state,
            "derived_classifier_confidence_available": False,
            "derived_classifier_note": "DERIVED_RESEARCH_CLASSIFIER outputs hard deterministic labels with no confidence or uncertainty score.",
        },
    }


def run_exploratory_forecast_comparison(
    aligned_df: pd.DataFrame,
    asset: str,
    horizons: List[int] = AUDIT_HORIZONS,
) -> Dict[str, Any]:
    """Task H: Strictly EXPLORATORY_ONLY forecast comparison on Sprint 40/41 evaluation window."""
    warmup_end = pd.Timestamp(WARMUP_END_1H_UTC)
    eval_start = pd.Timestamp(EVAL_START_1H_UTC)
    eval_end = pd.Timestamp(EVAL_END_1H_UTC)

    train_df = aligned_df[aligned_df["datetime"] <= warmup_end].copy()
    eval_df = aligned_df[(aligned_df["datetime"] >= eval_start) & (aligned_df["datetime"] <= eval_end)].copy()

    horizon_results: Dict[str, Any] = {}
    for h in horizons:
        col = f"fwd_vol_{h}h_pct"
        tr = train_df[train_df[col].notna()].copy()
        ev = eval_df[eval_df[col].notna()].copy()

        y_true = ev[col].to_numpy(dtype=np.float64)
        global_train_mean = float(tr[col].mean())

        # 1. CANONICAL_LABEL_CONDITIONED_RESEARCH_FORECAST (fit strictly on train <= warmup_end)
        c_means = tr.groupby("canonical_regime")[col].mean().to_dict()
        pred_c_label = ev["canonical_regime"].map(c_means).fillna(global_train_mean).to_numpy(dtype=np.float64)

        # 2. CANONICAL_ELEVATED_VOL_BINARY_FORECAST (high_vol_flag)
        c_bin_means = tr.groupby("high_vol_flag")[col].mean().to_dict()
        pred_c_bin = ev["high_vol_flag"].map(c_bin_means).fillna(global_train_mean).to_numpy(dtype=np.float64)

        # 3. NATIVE_CANONICAL_VOL_PASSTHROUGH (predict_bar fallback = volatility_realized_24h * 100)
        pred_c_native = (ev["volatility_realized_24h"].to_numpy(dtype=np.float64) * 100.0)

        # 4. DERIVED_RESEARCH_CLASSIFIER (Sprint 40/41 exact regime-conditioned mean)
        d_means = tr.groupby("regime")[col].mean().to_dict()
        pred_derived = ev["regime"].map(d_means).fillna(global_train_mean).to_numpy(dtype=np.float64)

        # 5. CAUSAL_EWMA_LAMBDA_0_94
        pred_ewma = ev["ewma_vol_pct"].to_numpy(dtype=np.float64)

        se_ewma = (y_true - pred_ewma) ** 2
        rmse_ewma = float(np.sqrt(np.mean(se_ewma)))
        mae_ewma = float(np.mean(np.abs(y_true - pred_ewma)))

        models_map = {
            "CANONICAL_LABEL_CONDITIONED_RESEARCH_FORECAST": pred_c_label,
            "CANONICAL_ELEVATED_VOL_BINARY_FORECAST": pred_c_bin,
            "NATIVE_CANONICAL_VOL_PASSTHROUGH": pred_c_native,
            "DERIVED_RESEARCH_CLASSIFIER": pred_derived,
            "CAUSAL_EWMA_LAMBDA_0_94": pred_ewma,
        }

        model_metrics: Dict[str, Any] = {}
        for m_name, preds in models_map.items():
            se = (y_true - preds) ** 2
            rmse = float(np.sqrt(np.mean(se)))
            mae = float(np.mean(np.abs(y_true - preds)))
            rel_red_vs_ewma = ((rmse_ewma - rmse) / rmse_ewma) * 100.0 if rmse_ewma > 0 else 0.0
            entry: Dict[str, Any] = {
                "rmse": round(rmse, 4),
                "mae": round(mae, 4),
                "relative_rmse_reduction_vs_ewma_pct": round(rel_red_vs_ewma, 4),
                "eval_n": int(len(y_true)),
            }
            if m_name != "CAUSAL_EWMA_LAMBDA_0_94":
                entry["paired_sq_err_vs_ewma"] = paired_sq_error_block_bootstrap(
                    se, se_ewma, block_length=24, n_boot=2000, seed=42
                )
            model_metrics[m_name] = entry

        # Direct paired comparison: CANONICAL_LABEL_CONDITIONED vs DERIVED_RESEARCH_CLASSIFIER
        se_c_label = (y_true - pred_c_label) ** 2
        se_derived = (y_true - pred_derived) ** 2
        canonical_vs_derived_paired = paired_sq_error_block_bootstrap(
            se_c_label, se_derived, block_length=24, n_boot=2000, seed=42
        )

        # Exploratory association effect sizes (HIGH_VOLATILITY vs non-HV)
        d_hv_mask = (ev["regime"] == "HIGH_VOLATILITY").to_numpy()
        c_hv_strict_mask = (ev["canonical_regime"] == "HIGH_VOLATILITY").to_numpy()
        c_hv_union_mask = ev["canonical_regime"].isin(CANONICAL_ELEVATED_VOL_STATES).to_numpy()

        def safe_assoc(mask_arr: np.ndarray) -> Dict[str, Any]:
            n_pos = int(np.sum(mask_arr))
            n_neg = int(np.sum(~mask_arr))
            if n_pos < 2 or n_neg < 2:
                return {"n_pos": n_pos, "n_neg": n_neg, "status": "INSUFFICIENT_GROUP_SIZE"}
            res = block_bootstrap_diff_in_means(mask_arr, y_true, block_length=24, n_boot=2000, seed=42)
            res["n_pos"] = n_pos
            res["n_neg"] = n_neg
            return res

        horizon_results[f"{h}h"] = {
            "exploratory_status": "EXPLORATORY_ONLY",
            "train_n": int(len(tr)),
            "eval_n": int(len(ev)),
            "models": model_metrics,
            "paired_canonical_label_vs_derived_classifier": canonical_vs_derived_paired,
            "exploratory_association_effects": {
                "derived_HIGH_VOLATILITY": safe_assoc(d_hv_mask),
                "canonical_strict_HIGH_VOLATILITY": safe_assoc(c_hv_strict_mask),
                "canonical_elevated_vol_union_HV_or_TAIL": safe_assoc(c_hv_union_mask),
            },
        }

    return {
        "asset": asset,
        "audit_classification": "RETROSPECTIVE_EXPLORATORY_MODEL_AUDIT",
        "exploratory_only": True,
        "train_window_utc": [str(train_df["datetime"].iloc[0].strftime("%Y-%m-%dT%H:%M:%SZ")), WARMUP_END_1H_UTC],
        "eval_window_utc": [EVAL_START_1H_UTC, EVAL_END_1H_UTC],
        "horizons": horizon_results,
    }


def load_asset_1h_dataframe(asset: str) -> Tuple[pd.DataFrame, str]:
    """Load immutable 1h spot OHLCV dataframe strictly capped at EVAL_END_1H_UTC."""
    if asset == "BTCUSDT":
        df = load_causal_1h_series_from_sprint39_dataset()
        source_sha = "a3e6cc8837689e507f31a81e9b2b0c6e723eaeb0327d0db8586afafbea51c778"
    else:
        pq_path = CROSS_ASSET_DIR / f"{asset}-1h-2022-01_to_2026-12.parquet"
        if not pq_path.exists():
            raise FileNotFoundError(f"Immutable Sprint 41 dataset missing: {pq_path}")
        source_sha = sha256_file(pq_path)
        expected = EXPECTED_CROSS_ASSET_SHA256[asset]
        if source_sha != expected:
            raise ValueError(f"SHA256 mismatch for {asset}: got {source_sha}, expected {expected}")
        df = pd.read_parquet(pq_path)

    df["datetime"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    # STRICT FUTURE HOLDOUT PROTECTION: never read any bar >= 2026-12-14T20:00:00Z
    cutoff_ts = pd.Timestamp(EVAL_END_1H_UTC)
    df = df[df["datetime"] <= cutoff_ts].copy().sort_values("open_time").reset_index(drop=True)
    return df, source_sha


def run_aligned_replay_for_asset(
    bridge: CanonicalModelResearchBridge,
    asset: str,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Run both canonical bridge and derived classifier on identical aligned 1h timestamps."""
    raw_df, source_sha = load_asset_1h_dataframe(asset)

    # 1. Canonical offline replay (PREDECLARED_FROZEN, SPOT_ONLY_U0)
    canon_res = bridge.evaluate_historical_dataset(
        raw_df,
        dataset_id=f"SPRINT42_{asset}_1H",
        causal_mode=CausalCalibrationMode.PREDECLARED_FROZEN,
    )
    canon_df = canon_res.classified_series[
        [
            "open_time",
            "canonical_regime",
            "canonical_confidence",
            "fallback_level",
            "volatility_realized_24h",
            "volatility_compression_ratio",
            "volume_zscore",
            "tail_risk_flag",
            "high_vol_flag",
            "attribution_tier",
        ]
    ].copy()

    # 2. Derived research classifier replay (exact Sprint 40/41)
    derived_df = assign_causal_regimes(raw_df)
    # Also compute exact derived HV threshold in annualized % for disagreement forensics
    ret_roll_vol = derived_df["return"].rolling(24).std().fillna(0.0)
    vol_p75 = ret_roll_vol.expanding(min_periods=100).quantile(0.75).fillna(0.015)
    derived_df["derived_hv_threshold_pct"] = vol_p75 * 1.3 * np.sqrt(24 * 365) * 100.0
    derived_df = compute_forward_volatility_and_returns(derived_df, AUDIT_HORIZONS)

    # Strict 1-to-1 timestamp alignment check
    if len(canon_df) != len(derived_df) or not np.array_equal(
        canon_df["open_time"].to_numpy(), derived_df["open_time"].to_numpy()
    ):
        raise RuntimeError(f"Timestamp alignment mismatch detected for {asset}")

    merged = pd.concat(
        [
            derived_df.reset_index(drop=True),
            canon_df.drop(columns=["open_time"]).reset_index(drop=True),
        ],
        axis=1,
    )

    replay_meta = {
        "asset": asset,
        "dataset_sha256": source_sha,
        "total_aligned_bars": int(len(merged)),
        "first_timestamp_utc": str(merged["datetime"].iloc[0].strftime("%Y-%m-%dT%H:%M:%SZ")),
        "last_timestamp_utc": str(merged["datetime"].iloc[-1].strftime("%Y-%m-%dT%H:%M:%SZ")),
        "active_fallback_level": canon_res.active_fallback_level,
        "attribution_tier": canon_res.attribution_tier,
        "causal_calibration_mode": canon_res.causal_calibration_mode,
        "feature_availability_pct": round(float(canon_res.feature_availability_pct), 2),
        "strict_future_holdout_excluded": bool(merged["datetime"].max() < pd.Timestamp(FUTURE_HOLDOUT_BOUNDARY_1H_UTC)),
    }
    return merged, replay_meta


def verify_replay_determinism_and_authoritative_diagnostic(
    bridge: CanonicalModelResearchBridge,
    btc_raw_df: pd.DataFrame,
    btc_aligned_df: pd.DataFrame,
) -> Dict[str, Any]:
    """Verify 100% replay determinism, prefix invariance, and document authoritative predict_bar() behavior."""
    # 1. Determinism check on last 1000 bars (covering full Sprint 40/41 window + warmup)
    slice_df = btc_raw_df.tail(1000).copy().reset_index(drop=True)
    r1 = bridge.evaluate_historical_dataset(
        slice_df, dataset_id="DET_RUN_1", causal_mode=CausalCalibrationMode.PREDECLARED_FROZEN
    )
    r2 = bridge.evaluate_historical_dataset(
        slice_df, dataset_id="DET_RUN_2", causal_mode=CausalCalibrationMode.PREDECLARED_FROZEN
    )
    reg_identical = bool(
        (r1.classified_series["canonical_regime"] == r2.classified_series["canonical_regime"]).all()
    )
    conf_identical = bool(
        np.array_equal(
            r1.classified_series["canonical_confidence"].to_numpy(),
            r2.classified_series["canonical_confidence"].to_numpy(),
        )
    )

    # 2. Prefix invariance check on BTCUSDT slice
    pi_slice = btc_raw_df.tail(2500).copy().reset_index(drop=True)
    pi_res = bridge.evaluate_prefix_invariance(
        pi_slice,
        test_indices=[500, 1000, 1500],
        append_horizons=[24, 72, 168, 720],
        causal_mode=CausalCalibrationMode.PREDECLARED_FROZEN,
    )

    # 3. Authoritative single-bar predict_bar() diagnostic on 20 evenly spaced eval bars
    eval_start = pd.Timestamp(EVAL_START_1H_UTC)
    eval_end = pd.Timestamp(EVAL_END_1H_UTC)
    eval_slice = btc_aligned_df[
        (btc_aligned_df["datetime"] >= eval_start) & (btc_aligned_df["datetime"] <= eval_end)
    ].reset_index(drop=True)
    sample_indices = list(range(0, len(eval_slice), 35))[:20]
    auth_states: Dict[str, int] = {}
    vol_passthrough_matches = 0
    for idx in sample_indices:
        row = eval_slice.iloc[idx].to_dict()
        row["datetime_open"] = str(eval_slice.iloc[idx]["datetime"].strftime("%Y-%m-%dT%H:%M:%SZ"))
        pred = bridge.predict_bar_authoritative(row)
        st = str(pred["current_market_state"])
        auth_states[st] = auth_states.get(st, 0) + 1
        if abs(pred["volatility_forecasts"]["4h"]["mean"] - float(row["volatility_realized_24h"])) < 1e-12:
            vol_passthrough_matches += 1

    return {
        "replay_determinism_passed": bool(reg_identical and conf_identical),
        "determinism_bars_checked": int(len(slice_df)),
        "prefix_invariance_passed": bool(pi_res["all_passed"]),
        "prefix_invariance_horizons_tested": pi_res["horizons_tested"],
        "authoritative_predict_bar_diagnostic": {
            "sample_bars_tested": int(len(sample_indices)),
            "returned_states_distribution": auth_states,
            "single_row_percentile_collapse_confirmed": bool(len(auth_states) == 1),
            "vol_forecast_equals_trailing_vol_24h_count": int(vol_passthrough_matches),
            "lockbox_u0_vol_models_empty": bool(len(bridge.engine.vol_models.get("U0", {})) == 0),
        },
    }


def run_sprint42_audit() -> Dict[str, Any]:
    """Execute full Sprint 42 canonical parity & exploratory predictive value audit."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Verify CBE-0.7.0 canonical freeze V2 (STRICTLY_FROZEN)
    freeze_res = verify_sprint07_freeze(raise_on_error=True)

    # 2. Initialize read-only canonical bridge (auto-loads frozen lockbox without mutating)
    bridge = CanonicalModelResearchBridge(enforce_read_only=True, auto_load_lockbox=True)

    assets = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"]
    parity_by_asset: Dict[str, Any] = {}
    exploratory_by_asset: Dict[str, Any] = {}
    replay_metadata: Dict[str, Any] = {}

    eval_start = pd.Timestamp(EVAL_START_1H_UTC)
    eval_end = pd.Timestamp(EVAL_END_1H_UTC)

    btc_raw_df, _ = load_asset_1h_dataframe("BTCUSDT")
    btc_aligned_df: Optional[pd.DataFrame] = None

    for asset in assets:
        aligned_df, meta = run_aligned_replay_for_asset(bridge, asset)
        replay_metadata[asset] = meta
        if asset == "BTCUSDT":
            btc_aligned_df = aligned_df

        eval_df = aligned_df[
            (aligned_df["datetime"] >= eval_start) & (aligned_df["datetime"] <= eval_end)
        ].copy().reset_index(drop=True)

        asset_parity = {
            "role": "PRIMARY_PARITY_TARGET" if asset == "BTCUSDT" else "SECONDARY_CROSS_ASSET_DIAGNOSTIC",
            "cross_asset_threshold_limitation": (
                None
                if asset == "BTCUSDT"
                else "BTC_CALIBRATED_FIXED_THRESHOLDS_CROSS_ASSET_LIMITATION"
            ),
            "replay_metadata": meta,
            "full_aligned_history": evaluate_window_parity(aligned_df),
            "sprint40_41_audit_window": evaluate_window_parity(eval_df),
        }
        if asset == "BTCUSDT":
            asset_parity["disagreement_root_cause_audit_eval_window"] = categorize_disagreement_root_causes(eval_df)
        parity_by_asset[asset] = asset_parity

        exploratory_by_asset[asset] = run_exploratory_forecast_comparison(aligned_df, asset=asset)

    assert btc_aligned_df is not None
    verification_checks = verify_replay_determinism_and_authoritative_diagnostic(
        bridge, btc_raw_df, btc_aligned_df
    )

    parity_payload = {
        "document_id": "CBE_SPRINT_42_PARITY_RESULTS_V1",
        "sprint": "42",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "audit_classification": "RETROSPECTIVE_EXPLORATORY_MODEL_AUDIT",
        "protocol_sha256": sha256_file(PROTOCOL_PATH),
        "regime_mapping_sha256": sha256_file(MAPPING_PATH),
        "canonical_freeze_verification": {
            "status": freeze_res["status"],
            "verified": freeze_res["verified"],
            "canonical_hashes_verified": f"{freeze_res['canonical_hashes_verified']}/29",
            "legacy_manifest_sha256": freeze_res["legacy_manifest_sha256"],
        },
        "replay_verification": verification_checks,
        "assets": parity_by_asset,
    }

    exploratory_payload = {
        "document_id": "CBE_SPRINT_42_EXPLORATORY_COMPARISON_V1",
        "sprint": "42",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "audit_classification": "RETROSPECTIVE_EXPLORATORY_MODEL_AUDIT",
        "exploratory_only": True,
        "confirmatory_claims_permitted": False,
        "protocol_sha256": sha256_file(PROTOCOL_PATH),
        "assets": exploratory_by_asset,
    }

    parity_out = OUTPUT_DIR / "CBE_Sprint_42_Parity_Results.json"
    expl_out = OUTPUT_DIR / "CBE_Sprint_42_Exploratory_Comparison.json"
    parity_out.write_text(json.dumps(parity_payload, indent=2), encoding="utf-8")
    expl_out.write_text(json.dumps(exploratory_payload, indent=2), encoding="utf-8")

    return {
        "parity_path": str(parity_out),
        "exploratory_path": str(expl_out),
        "parity": parity_payload,
        "exploratory": exploratory_payload,
    }


if __name__ == "__main__":
    result = run_sprint42_audit()
    btc_p = result["parity"]["assets"]["BTCUSDT"]
    btc_e = result["exploratory"]["assets"]["BTCUSDT"]["horizons"]
    print("SPRINT 42 AUDIT COMPLETE")
    print("Determinism:", result["parity"]["replay_verification"]["replay_determinism_passed"])
    print("Prefix invariance:", result["parity"]["replay_verification"]["prefix_invariance_passed"])
    print("BTC Full HV strict:", btc_p["full_aligned_history"]["high_volatility_strict_nominal"])
    print("BTC Full HV union:", btc_p["full_aligned_history"]["high_volatility_semantic_elevated_union"])
    print("BTC Eval HV strict:", btc_p["sprint40_41_audit_window"]["high_volatility_strict_nominal"])
    print("BTC Eval HV union:", btc_p["sprint40_41_audit_window"]["high_volatility_semantic_elevated_union"])
    for h in ["4h", "12h"]:
        print(f"BTC Eval {h} RMSEs:", {k: v["rmse"] for k, v in btc_e[h]["models"].items()})
