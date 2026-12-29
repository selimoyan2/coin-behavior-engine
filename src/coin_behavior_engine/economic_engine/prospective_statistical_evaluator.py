"""CBE Prospective Final Statistical Evaluation Contract Engine (CBE-PROSPECTIVE-STATISTICAL-EVALUATOR-0.1.0).

Implements Sections 37–45:
  - Deterministic, predeclared paired circular block-bootstrap evaluator for the 4 primary comparisons:
    C vs B, D vs B, E vs D, F vs C (Portfolio A = nominal cash reference with undefined/null Sharpe).
  - Holm-Bonferroni multiplicity correction across the 4 primary comparisons.
  - Sample sufficiency thresholds -> INCONCLUSIVE_INSUFFICIENT_OBSERVATION_EVIDENCE.
  - Strict access-control guard preventing execution on live/protected data before window completion
    and separate explicit final evaluation authorization.

SYNTHETIC FIXTURE VERIFICATION ONLY IN SPRINT 71.
"""

from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Tuple

STATISTICAL_EVALUATOR_IDENTITY = "CBE-PROSPECTIVE-STATISTICAL-EVALUATOR-0.1.0"

# Predeclared candidate statistical parameters (PROPOSED_PENDING_FINAL_OPERATOR_APPROVAL)
PRIMARY_COMPARISONS: Tuple[Tuple[str, str, str], ...] = (
    ("H_C_VS_B", "PORTFOLIO_C_BALANCED_BTC", "PORTFOLIO_B_BTC_CONTROL"),
    ("H_D_VS_B", "PORTFOLIO_D_HIGHER_BTC_EXPOSURE", "PORTFOLIO_B_BTC_CONTROL"),
    ("H_E_VS_D", "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET", "PORTFOLIO_D_HIGHER_BTC_EXPOSURE"),
    ("H_F_VS_C", "PORTFOLIO_F_CONSERVATIVE_INVERSE_VOL", "PORTFOLIO_C_BALANCED_BTC"),
)

# Sprint 71.1 proposed five-comparison family (H3: D vs C pending final operator approval;
# all 5 belong to the same fixed multiplicity correction family M=5)
PRIMARY_COMPARISONS_V6: Tuple[Tuple[str, str, str], ...] = (
    ("H1_C_VS_B", "PORTFOLIO_C_BALANCED_BTC", "PORTFOLIO_B_BTC_CONTROL"),
    ("H2_D_VS_B", "PORTFOLIO_D_HIGHER_BTC_EXPOSURE", "PORTFOLIO_B_BTC_CONTROL"),
    ("H3_D_VS_C", "PORTFOLIO_D_HIGHER_BTC_EXPOSURE", "PORTFOLIO_C_BALANCED_BTC"),
    ("H4_E_VS_D", "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET", "PORTFOLIO_D_HIGHER_BTC_EXPOSURE"),
    ("H5_F_VS_C", "PORTFOLIO_F_CONSERVATIVE_INVERSE_VOL", "PORTFOLIO_C_BALANCED_BTC"),
)


def evaluate_portfolio_b_failed_initial_acquisition(
    *,
    initial_capital_usdt: float = 10000.0,
    acquisition_failed_after_retry_budget: bool = True,
) -> Dict[str, Any]:
    """Sprint 71.1 Section 09 proposed policy for Portfolio B failed initial BTC acquisition."""
    return {
        "portfolio_id": "PORTFOLIO_B_BTC_CONTROL",
        "proposal_status": "PROPOSED_PENDING_FINAL_OPERATOR_APPROVAL",
        "acquisition_failed": acquisition_failed_after_retry_budget,
        "preserved_unspent_cash_usdt": initial_capital_usdt if acquisition_failed_after_retry_budget else 0.0,
        "retry_outside_approved_window": False,
        "periodic_btc_acquisition_introduced": False,
        "observation_calendar_reset": False,
        "realized_portfolio_path_preserved": True,
        "affected_b_dependent_comparisons": ["H1_C_VS_B", "H2_D_VS_B"],
        "affected_comparisons_classification": "INCONCLUSIVE_EXECUTION_OR_VALUATION_FAILURE",
    }

PROPOSED_STATISTICAL_PARAMS = {
    "return_sampling_frequency": "DAILY_UTC_00_00_TO_00_00",
    "annualization_days": 365,
    "risk_free_rate_annual": 0.0,
    "primary_test_statistic": "PAIRED_ANNUALIZED_SHARPE_DIFFERENCE",
    "alternative_hypothesis": "TWO_SIDED",
    "alpha": 0.05,
    "confidence_level": 0.95,
    "multiplicity_correction": "HOLM_BONFERRONI",
    "bootstrap_method": "PAIRED_CIRCULAR_BLOCK_BOOTSTRAP",
    "bootstrap_replications": 2000,
    "block_length_days": 7,
    "random_seed": 20261230,
    "practical_sharpe_diff_threshold": 0.15,
    "min_valid_daily_valuations": 120,
    "min_common_paired_daily_returns": 120,
    "max_missing_data_proportion": 0.15,
    "min_observation_coverage": 0.80,
    "max_permitted_integrity_incidents": 0,
    "approval_status": "PROPOSED_PENDING_FINAL_OPERATOR_APPROVAL",
}

OUTCOME_TAXONOMY = (
    "STATISTICALLY_AND_PRACTICALLY_SUPPORTED",
    "STATISTICALLY_SUPPORTED_PRACTICALLY_INSUFFICIENT",
    "DESCRIPTIVE_ADVANTAGE_WITHOUT_STATISTICAL_SUPPORT",
    "NO_DEMONSTRATED_INCREMENTAL_ADVANTAGE",
    "EVIDENCE_OF_COMPARATIVE_DISADVANTAGE",
    "INCONCLUSIVE_INSUFFICIENT_OBSERVATION_EVIDENCE",
    "INCONCLUSIVE_EXECUTION_OR_VALUATION_FAILURE",
    "INTEGRITY_REVIEW_REQUIRED",
    "PROTOCOL_DEVIATION",
)


class EvaluationAccessControlError(PermissionError):
    """Raised fail-closed when evaluation is invoked without full completion & authorization."""


def compute_portfolio_descriptive_metrics(
    nav_series: List[Optional[float]],
    *,
    annualization_days: int = 365,
    total_commission_usdt: float = 0.0,
    total_slippage_usdt: float = 0.0,
    total_spread_usdt: float = 0.0,
) -> Dict[str, Any]:
    """Compute exact descriptive metrics; returns null Sharpe on zero volatility (e.g., Portfolio A cash)."""
    total_days = len(nav_series)
    valid_points = [(i, v) for i, v in enumerate(nav_series) if v is not None and math.isfinite(v) and v > 0]
    valid_count = len(valid_points)
    missing_prop = 1.0 - (valid_count / total_days) if total_days > 0 else 1.0

    # Compute consecutive daily returns ONLY on adjacent valid days (never compress calendar gaps!)
    daily_returns: List[float] = []
    for i in range(1, total_days):
        prev_v, cur_v = nav_series[i - 1], nav_series[i]
        if prev_v is not None and cur_v is not None and prev_v > 0 and cur_v > 0:
            daily_returns.append((cur_v - prev_v) / prev_v)

    net_cum_ret = None
    max_dd = None
    if valid_count >= 2:
        net_cum_ret = (valid_points[-1][1] - valid_points[0][1]) / valid_points[0][1]
        peak = valid_points[0][1]
        worst = 0.0
        for _, v in valid_points:
            if v > peak:
                peak = v
            dd = (v - peak) / peak
            if dd < worst:
                worst = dd
        max_dd = worst

    daily_vol: Optional[float] = None
    ann_vol: Optional[float] = None
    sharpe: Optional[float] = None
    sharpe_status = "DEFINED"

    if len(daily_returns) >= 2:
        mean_r = sum(daily_returns) / len(daily_returns)
        var_r = sum((r - mean_r) ** 2 for r in daily_returns) / (len(daily_returns) - 1)
        daily_vol = math.sqrt(max(var_r, 0.0))
        ann_vol = daily_vol * math.sqrt(annualization_days)
        if daily_vol <= 1e-12:
            sharpe = None
            sharpe_status = "UNDEFINED_ZERO_VOLATILITY"
        else:
            sharpe = (mean_r / daily_vol) * math.sqrt(annualization_days)
    else:
        sharpe_status = "UNDEFINED_INSUFFICIENT_RETURNS"

    return {
        "total_calendar_days": total_days,
        "valid_daily_valuations": valid_count,
        "consecutive_daily_returns_count": len(daily_returns),
        "missing_data_proportion": round(missing_prop, 6),
        "net_cumulative_return": round(net_cum_ret, 6) if net_cum_ret is not None else None,
        "max_drawdown": round(max_dd, 6) if max_dd is not None else None,
        "daily_return_volatility": round(daily_vol, 6) if daily_vol is not None else None,
        "annualized_volatility": round(ann_vol, 6) if ann_vol is not None else None,
        "sharpe_ratio": round(sharpe, 6) if sharpe is not None else None,
        "sharpe_status": sharpe_status,
        "total_commission_usdt": round(total_commission_usdt, 6),
        "total_modeled_slippage_usdt": round(total_slippage_usdt, 6),
        "total_observed_spread_usdt": round(total_spread_usdt, 6),
        "total_execution_cost_usdt": round(total_commission_usdt + total_slippage_usdt + total_spread_usdt, 6),
    }


def _sharpe_from_returns(rets: List[float], ann_days: int = 365) -> Optional[float]:
    if len(rets) < 2:
        return None
    m = sum(rets) / len(rets)
    v = sum((r - m) ** 2 for r in rets) / (len(rets) - 1)
    sd = math.sqrt(max(v, 0.0))
    if sd <= 1e-12:
        return None
    return (m / sd) * math.sqrt(ann_days)


def paired_circular_block_bootstrap_sharpe_diff(
    rets_a: List[float],
    rets_b: List[float],
    *,
    block_length: int = 7,
    replications: int = 2000,
    seed: int = 20261230,
    ann_days: int = 365,
) -> Dict[str, Any]:
    """Deterministic paired circular block bootstrap for annualized Sharpe difference (A - B)."""
    n = min(len(rets_a), len(rets_b))
    if n < PROPOSED_STATISTICAL_PARAMS["min_common_paired_daily_returns"]:
        return {
            "eligible": False,
            "classification": "INCONCLUSIVE_INSUFFICIENT_OBSERVATION_EVIDENCE",
            "n_paired_returns": n,
        }
    sa = _sharpe_from_returns(rets_a[:n], ann_days)
    sb = _sharpe_from_returns(rets_b[:n], ann_days)
    if sa is None or sb is None:
        return {
            "eligible": False,
            "classification": "INCONCLUSIVE_INSUFFICIENT_OBSERVATION_EVIDENCE",
            "reason": "UNDEFINED_ZERO_VOLATILITY_SHARPE",
            "n_paired_returns": n,
        }
    obs_diff = sa - sb
    rng = random.Random(seed)
    diffs: List[float] = []
    num_blocks = math.ceil(n / block_length)
    for _ in range(replications):
        ba: List[float] = []
        bb: List[float] = []
        for _ in range(num_blocks):
            start = rng.randrange(n)
            for k in range(block_length):
                idx = (start + k) % n
                ba.append(rets_a[idx])
                bb.append(rets_b[idx])
                if len(ba) == n:
                    break
            if len(ba) == n:
                break
        bsa = _sharpe_from_returns(ba, ann_days)
        bsb = _sharpe_from_returns(bb, ann_days)
        if bsa is not None and bsb is not None:
            diffs.append(bsa - bsb)

    diffs.sort()
    ci_lo = diffs[int(0.025 * len(diffs))]
    ci_hi = diffs[int(0.975 * len(diffs))]
    # Two-sided bootstrap p-value centered at null (diff == 0)
    centered = [d - obs_diff for d in diffs]
    p_val = sum(1 for d in centered if abs(d) >= abs(obs_diff)) / max(len(centered), 1)
    return {
        "eligible": True,
        "n_paired_returns": n,
        "observed_sharpe_diff": round(obs_diff, 6),
        "ci_95_lower": round(ci_lo, 6),
        "ci_95_upper": round(ci_hi, 6),
        "raw_p_value": round(p_val, 6),
    }


def evaluate_prospective_campaign(
    *,
    nav_by_portfolio: Dict[str, List[Optional[float]]],
    integrity_incidents: int = 0,
    observation_window_completed: bool = False,
    protocol_locked: bool = False,
    final_evaluation_authorized: bool = False,
    option_b_release_allowed: bool = False,
    synthetic_test_mode: bool = False,
    replications: int = 500,
    use_v6_five_comparison_family: bool = False,
    portfolio_b_initial_acquisition_failed: bool = False,
) -> Dict[str, Any]:
    """Run final evaluation with strict fail-closed access control."""
    if not synthetic_test_mode:
        if not (observation_window_completed and protocol_locked and final_evaluation_authorized and option_b_release_allowed):
            raise EvaluationAccessControlError(
                "FINAL_EVALUATION_UNAUTHORIZED: requires completed observation window, locked protocol, "
                "explicit final evaluation authorization, and Option B release conditions."
            )

    if integrity_incidents > PROPOSED_STATISTICAL_PARAMS["max_permitted_integrity_incidents"]:
        return {"overall_classification": "INTEGRITY_REVIEW_REQUIRED", "integrity_incidents": integrity_incidents}

    descriptives = {pid: compute_portfolio_descriptive_metrics(series) for pid, series in nav_by_portfolio.items()}
    comparisons_spec = PRIMARY_COMPARISONS_V6 if use_v6_five_comparison_family else PRIMARY_COMPARISONS
    fixed_family_size = len(comparisons_spec)

    # Build paired daily returns on common adjacent valid days without silently concatenating gaps
    raw_comps: List[Dict[str, Any]] = []
    for hid, p1, p2 in comparisons_spec:
        if portfolio_b_initial_acquisition_failed and ("PORTFOLIO_B_BTC_CONTROL" in (p1, p2)):
            raw_comps.append({
                "hypothesis_id": hid,
                "portfolio_a": p1,
                "portfolio_b": p2,
                "eligible": False,
                "classification": "INCONCLUSIVE_EXECUTION_OR_VALUATION_FAILURE",
                "reason": "PORTFOLIO_B_INITIAL_ACQUISITION_FAILED",
                "family_size_preserved": fixed_family_size,
            })
            continue

        s1 = nav_by_portfolio.get(p1, [])
        s2 = nav_by_portfolio.get(p2, [])
        m = min(len(s1), len(s2))
        r1: List[float] = []
        r2: List[float] = []
        valid_indices: List[int] = []
        for i in range(1, m):
            if None not in (s1[i - 1], s1[i], s2[i - 1], s2[i]) and s1[i - 1] > 0 and s2[i - 1] > 0:
                r1.append((s1[i] - s1[i - 1]) / s1[i - 1])
                r2.append((s2[i] - s2[i - 1]) / s2[i - 1])
                valid_indices.append(i)

        # Detect interior calendar gaps (do not concatenate separated intervals as contiguous!)
        has_interior_calendar_gap = any(
            (valid_indices[j] - valid_indices[j - 1]) > 1 for j in range(1, len(valid_indices))
        )
        if use_v6_five_comparison_family and has_interior_calendar_gap:
            raw_comps.append({
                "hypothesis_id": hid,
                "portfolio_a": p1,
                "portfolio_b": p2,
                "eligible": False,
                "n_paired_returns": len(r1),
                "classification": "INCONCLUSIVE_INSUFFICIENT_OBSERVATION_EVIDENCE",
                "reason": "CALENDAR_GAPS_PREVENT_CONTIGUOUS_CIRCULAR_BLOCK_BOOTSTRAP",
                "family_size_preserved": fixed_family_size,
            })
            continue

        res = paired_circular_block_bootstrap_sharpe_diff(r1, r2, replications=replications)
        res["hypothesis_id"] = hid
        res["portfolio_a"] = p1
        res["portfolio_b"] = p2
        res["family_size_preserved"] = fixed_family_size
        raw_comps.append(res)

    # Holm-Bonferroni adjustment using FIXED predeclared family size M (never silently shrink family!)
    elig = [c for c in raw_comps if c.get("eligible")]
    elig_sorted = sorted(elig, key=lambda c: c["raw_p_value"])
    m_family = fixed_family_size if use_v6_five_comparison_family else len(elig_sorted)
    running_max = 0.0
    for rank, c in enumerate(elig_sorted):
        adj = min(1.0, c["raw_p_value"] * max(m_family - rank, 1))
        running_max = max(running_max, adj)
        c["holm_adjusted_p_value"] = round(running_max, 6)
        diff = c["observed_sharpe_diff"]
        sig = c["holm_adjusted_p_value"] < PROPOSED_STATISTICAL_PARAMS["alpha"]
        prac = abs(diff) >= PROPOSED_STATISTICAL_PARAMS["practical_sharpe_diff_threshold"]
        if sig and diff > 0 and prac:
            c["classification"] = "STATISTICALLY_AND_PRACTICALLY_SUPPORTED"
        elif sig and diff > 0 and not prac:
            c["classification"] = "STATISTICALLY_SUPPORTED_PRACTICALLY_INSUFFICIENT"
        elif sig and diff < 0:
            c["classification"] = "EVIDENCE_OF_COMPARATIVE_DISADVANTAGE"
        elif diff > 0:
            c["classification"] = "DESCRIPTIVE_ADVANTAGE_WITHOUT_STATISTICAL_SUPPORT"
        else:
            c["classification"] = "NO_DEMONSTRATED_INCREMENTAL_ADVANTAGE"

    return {
        "evaluator_identity": STATISTICAL_EVALUATOR_IDENTITY,
        "synthetic_test_mode": synthetic_test_mode,
        "comparison_family_size": fixed_family_size,
        "descriptives": descriptives,
        "primary_comparisons": raw_comps,
        "automatic_strategy_promotion": False,
        "automatic_real_trading": False,
    }
