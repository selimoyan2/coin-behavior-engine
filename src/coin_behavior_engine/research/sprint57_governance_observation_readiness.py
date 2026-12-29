"""Master Sprint 57 — Scientific Governance Durability, Observation Retention Dry-Run & Pre-Observation Readiness Audit.

Strictly offline governance, integrity, and synthetic dry-run module.
- ZERO model training, ZERO model activation, ZERO live inference, ZERO production changes.
- ZERO protected OHLCV/outcome inspection, ZERO real protected snapshot creation, ZERO real backup push/upload.
- Implements:
  1. Complete 10-category Governance Backup Inventory & Synthetic Backup/Restore Dry-Run (fail-closed).
  2. 23-field Immutable Observation Retention Contract & 15-case Synthetic Snapshot Dry-Run.
  3. Fail-Closed 9-Condition Evaluation Authorization Gate (`EVALUATION_AUTHORIZED=False`, `NEXTGEN_INTERIM_LOOKS_ALLOWED=0`).
  4. Prospective Forecast Capture Audit & Pre-Observation Start Readiness using IANA Europe/Istanbul & trusted UTC.
  5. Reproducible generator producing all 12 required Sprint 57 deliverables + SHA256 manifest.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import pandas as pd

from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
from coin_behavior_engine.research.sprint52_multiscale_research import _atomic_write_json, _git_head, _now_utc, _sha256_file

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint57_governance_observation_readiness"

GOVERNANCE_BRANCH = "research/sprint53-1-formal-protocol-lock"
EXPECTED_GOV_COMMIT = "169fadc62a692293b3f7fa0adca56ac0bfceaf1f"
EXPECTED_S45_LOCK_SHA = "155f116d4f5e8dfc00491b655c94d9705aa435b935888f826da704ddb4cd6af2"
EXPECTED_NG_LOCK_SHA = "754f970dd6c1b39a8b78dcb28985f431eafd3971d763f1941150089191653678"
EXPECTED_NG_CAND_SHA = "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa"
EXPECTED_NG_FEAT1_SHA = "074e942c10627c011fc48c28cc6e2dc2df349f8f17ee4671bbe3f65fb1b51073"

ZONE_IST = ZoneInfo("Europe/Istanbul")

REQUIRED_SNAPSHOT_FIELDS = (
    "snapshot_identity",
    "scientific_protocol_identity",
    "protocol_checksum",
    "dataset_identity",
    "archive_generation_identity",
    "asset",
    "market_type",
    "timeframe",
    "window_start_utc",
    "window_end_exclusive_utc",
    "first_eligible_origin",
    "last_eligible_origin",
    "target_completion_boundary",
    "expected_raw_grid_count",
    "actual_observation_count",
    "missing_observation_count",
    "duplicate_observation_count",
    "schema_identity",
    "file_checksums",
    "manifest_checksum",
    "creation_timestamp_utc",
    "authorization_identity",
    "access_control_status",
    "immutability_status",
)


def format_ist(utc_iso: str) -> str:
    dt = datetime.fromisoformat(utc_iso.replace("Z", "+00:00")).astimezone(timezone.utc)
    return dt.astimezone(ZONE_IST).strftime("%Y-%m-%d %H:%M TSİ")


# =============================================================================
# 1. Synthetic Governance Backup & Restore Dry-Run (Section 6)
# =============================================================================
def create_synthetic_backup_package(src_dir: Path, dst_dir: Path, commit_sha: str, required_files: List[str]) -> Dict[str, Any]:
    dst_dir.mkdir(parents=True, exist_ok=True)
    entries: Dict[str, Dict[str, Any]] = {}
    for fn in required_files:
        sp = src_dir / fn
        if not sp.exists():
            raise FileNotFoundError(f"MISSING_SOURCE_ARTIFACT:{fn}")
        dp = dst_dir / fn
        shutil.copy2(sp, dp)
        entries[fn] = {"sha256": _sha256_file(dp), "size_bytes": dp.stat().st_size}
    manifest = {
        "package_type": "SYNTHETIC_GOVERNANCE_BACKUP_DRY_RUN",
        "commit_sha": commit_sha,
        "created_at_utc": _now_utc(),
        "artifact_count": len(entries),
        "artifacts": entries,
    }
    raw = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
    manifest["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
    _atomic_write_json(dst_dir / "backup_manifest.json", manifest)
    return manifest


def verify_and_restore_synthetic_backup(backup_dir: Path, restore_dir: Path, expected_commit_sha: str, required_files: List[str]) -> Tuple[bool, List[str]]:
    """Fail-closed backup verification and restore validator."""
    errors: List[str] = []
    mpath = backup_dir / "backup_manifest.json"
    if not mpath.exists():
        return False, ["MISSING_BACKUP_MANIFEST"]
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    stored_msha = manifest.pop("manifest_sha256", None)
    recomp_msha = hashlib.sha256(json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")).hexdigest()
    if stored_msha != recomp_msha:
        errors.append("CORRUPTED_MANIFEST_CHECKSUM")
    if manifest.get("commit_sha") != expected_commit_sha:
        errors.append("WRONG_COMMIT_SHA")
    arts = manifest.get("artifacts", {})
    for fn in required_files:
        if fn not in arts:
            errors.append(f"MISSING_IN_MANIFEST:{fn}")
            continue
        fp = backup_dir / fn
        if not fp.exists():
            errors.append(f"MISSING_BACKUP_FILE:{fn}")
            continue
        if _sha256_file(fp) != arts[fn]["sha256"]:
            errors.append(f"CORRUPTED_ARTIFACT:{fn}")
    if errors:
        return False, errors

    restore_dir.mkdir(parents=True, exist_ok=True)
    for fn in required_files:
        shutil.copy2(backup_dir / fn, restore_dir / fn)
        if _sha256_file(restore_dir / fn) != arts[fn]["sha256"]:
            errors.append(f"RESTORE_VERIFY_FAILED:{fn}")
    return len(errors) == 0, errors


def run_synthetic_backup_restore_dry_run() -> Dict[str, Any]:
    """Run all 5 synthetic backup/restore scenarios in an isolated temporary directory."""
    req = ["protocol_lock.json", "operator_approval.json", "candidate_manifest.json"]
    expected_commit = "synthetic_commit_00000000000000000000000000"
    results: Dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="cbe_s57_backup_dryrun_") as td:
        root = Path(td)
        src = root / "src"
        src.mkdir()
        for fn in req:
            (src / fn).write_text(json.dumps({"fixture": fn, "synthetic": True}), encoding="utf-8")

        # 1) Happy path create & restore
        b_ok = root / "b_ok"
        r_ok = root / "r_ok"
        create_synthetic_backup_package(src, b_ok, expected_commit, req)
        ok, errs = verify_and_restore_synthetic_backup(b_ok, r_ok, expected_commit, req)
        results["happy_path_restore"] = {"passed": ok, "errors": errs}

        # 2) Missing artifact detection
        b_miss = root / "b_miss"
        shutil.copytree(b_ok, b_miss)
        (b_miss / "operator_approval.json").unlink()
        ok_m, errs_m = verify_and_restore_synthetic_backup(b_miss, root / "r_miss", expected_commit, req)
        results["missing_artifact_rejected"] = {"rejected": not ok_m, "errors": errs_m}

        # 3) Corrupted artifact detection
        b_cor = root / "b_cor"
        shutil.copytree(b_ok, b_cor)
        (b_cor / "protocol_lock.json").write_text('{"tampered": true}', encoding="utf-8")
        ok_c, errs_c = verify_and_restore_synthetic_backup(b_cor, root / "r_cor", expected_commit, req)
        results["corrupted_artifact_rejected"] = {"rejected": not ok_c, "errors": errs_c}

        # 4) Wrong commit detection
        ok_w, errs_w = verify_and_restore_synthetic_backup(b_ok, root / "r_wrong", "wrong_commit_1111111111111111111111111111", req)
        results["wrong_commit_rejected"] = {"rejected": not ok_w, "errors": errs_w}

        # 5) Corrupted manifest detection
        b_mcor = root / "b_mcor"
        shutil.copytree(b_ok, b_mcor)
        m_obj = json.loads((b_mcor / "backup_manifest.json").read_text(encoding="utf-8"))
        m_obj["artifact_count"] = 999
        (b_mcor / "backup_manifest.json").write_text(json.dumps(m_obj), encoding="utf-8")
        ok_mc, errs_mc = verify_and_restore_synthetic_backup(b_mcor, root / "r_mcor", expected_commit, req)
        results["corrupted_manifest_rejected"] = {"rejected": not ok_mc, "errors": errs_mc}

    all_passed = (
        results["happy_path_restore"]["passed"]
        and results["missing_artifact_rejected"]["rejected"]
        and results["corrupted_artifact_rejected"]["rejected"]
        and results["wrong_commit_rejected"]["rejected"]
        and results["corrupted_manifest_rejected"]["rejected"]
    )
    return {
        "dry_run_scope": "SYNTHETIC_FIXTURES_ISOLATED_TEMP_STORAGE_ONLY",
        "proves_real_backup_exists": False,
        "all_checks_passed": all_passed,
        "scenarios": results,
    }


# =============================================================================
# 2. Observation Retention Snapshot Validator & 15-Case Synthetic Dry-Run (Sections 8, 9, 11)
# =============================================================================
def validate_observation_snapshot(
    metadata: Dict[str, Any],
    df: pd.DataFrame,
    *,
    expected_protocol_checksum: str,
    expected_asset: str = "BTCUSDT",
    expected_market: str = "BINANCE_SPOT",
    expected_timeframe: str = "1h",
    expected_schema: str = "OHLCV_1H_PARQUET_V1",
    horizon_hours: int = 4,
    data_file_path: Optional[Path] = None,
) -> Tuple[bool, List[str], Dict[str, Any]]:
    """Fail-closed validator for immutable prospective observation snapshots."""
    errors: List[str] = []
    for req_f in REQUIRED_SNAPSHOT_FIELDS:
        if req_f not in metadata:
            errors.append(f"MISSING_METADATA_FIELD:{req_f}")

    if metadata.get("protocol_checksum") != expected_protocol_checksum:
        errors.append("PROTOCOL_CHECKSUM_MISMATCH")
    if metadata.get("asset") != expected_asset:
        errors.append("WRONG_ASSET")
    if metadata.get("market_type") != expected_market:
        errors.append("WRONG_MARKET_TYPE")
    if metadata.get("timeframe") != expected_timeframe:
        errors.append("WRONG_TIMEFRAME")
    if metadata.get("schema_identity") != expected_schema:
        errors.append("SCHEMA_MISMATCH")
    if not metadata.get("archive_generation_identity") or metadata.get("archive_generation_identity") == "MISMATCH":
        errors.append("GENERATION_MISMATCH")
    if metadata.get("immutability_status") != "IMMUTABLE_SNAPSHOT":
        errors.append("NOT_IMMUTABLE_SNAPSHOT")

    # Manifest & file checksum validation
    m_copy = {k: v for k, v in metadata.items() if k != "manifest_checksum"}
    recomp_m = hashlib.sha256(json.dumps(m_copy, indent=2, sort_keys=True).encode("utf-8")).hexdigest()
    if metadata.get("manifest_checksum") != recomp_m:
        errors.append("CORRUPTED_MANIFEST")
    if data_file_path is not None:
        exp_fsha = metadata.get("file_checksums", {}).get(data_file_path.name)
        if not exp_fsha or _sha256_file(data_file_path) != exp_fsha:
            errors.append("CORRUPTED_DATA_FILE")

    # DataFrame boundary, ordering, duplicate, missing, and target completion checks
    start_dt = pd.Timestamp(metadata["window_start_utc"])
    end_dt = pd.Timestamp(metadata["window_end_exclusive_utc"])
    ts = pd.to_datetime(df["open_time"], unit="ms", utc=True)

    if len(ts) > 0:
        if (ts < start_dt).any() or (ts >= end_dt).any():
            errors.append("HALF_OPEN_BOUNDARY_VIOLATION")
        if not ts.is_monotonic_increasing:
            errors.append("OUT_OF_ORDER_OBSERVATIONS")
    if "is_closed" in df.columns and (~df["is_closed"].astype(bool)).any():
        errors.append("INCOMPLETE_OPEN_CANDLE_PRESENT")

    dup_cnt = int(ts.duplicated().sum())
    if dup_cnt > 0:
        errors.append(f"DUPLICATE_OBSERVATIONS:{dup_cnt}")

    step_ms = 3600 * 1000
    expected_grid = int((end_dt - start_dt).total_seconds() // 3600)
    unique_cnt = int(ts.nunique())
    missing_cnt = max(0, expected_grid - unique_cnt)
    if missing_cnt != int(metadata.get("missing_observation_count", -1)):
        errors.append("MISSING_COUNT_DISCLOSURE_MISMATCH")

    # Right-censoring & target completion check
    eligible_origins = 0
    if len(ts) > 0 and dup_cnt == 0 and ts.is_monotonic_increasing:
        ts_set = set(df["open_time"].astype("int64").tolist())
        for ot in df["open_time"].astype("int64").tolist():
            # Target horizon requires h future closed hourly bars strictly inside [start, end)
            if all((ot + k * step_ms) in ts_set for k in range(1, horizon_hours + 1)):
                eligible_origins += 1
    if eligible_origins == 0:
        errors.append("INCOMPLETE_TARGET_HORIZON_ZERO_ELIGIBLE_ORIGINS")

    diag = {
        "expected_raw_grid_count": expected_grid,
        "actual_unique_count": unique_cnt,
        "missing_observation_count": missing_cnt,
        "duplicate_observation_count": dup_cnt,
        "right_censored_eligible_origins": eligible_origins,
    }
    return len(errors) == 0, errors, diag


# =============================================================================
# 3. Fail-Closed Evaluation Authorization Gate (Section 13)
# =============================================================================
def evaluate_authorization_gate(
    *,
    protocol_identity: str,
    protocol_checksum: str,
    expected_protocol_checksum: str,
    model_checksum: str,
    expected_model_checksum: str,
    feature_schema_checksum: str,
    expected_feature_schema_checksum: str,
    current_utc: datetime,
    window_end_exclusive_utc: str,
    target_completion_satisfied: bool,
    snapshot_verified: bool,
    data_support_satisfied: bool,
    explicit_operator_authorization: bool,
    is_nextgen_interim_look: bool = False,
) -> Dict[str, Any]:
    """Fail-closed gate: EVALUATION_AUTHORIZED is True ONLY when all 9 conditions pass."""
    reasons: List[str] = []
    if is_nextgen_interim_look:
        reasons.append("NEXTGEN_ZERO_INTERIM_LOOKS_VIOLATION")
    if protocol_checksum != expected_protocol_checksum:
        reasons.append("LOCKED_PROTOCOL_CHECKSUM_MISMATCH")
    if model_checksum != expected_model_checksum:
        reasons.append("LOCKED_MODEL_CHECKSUM_MISMATCH")
    if feature_schema_checksum != expected_feature_schema_checksum:
        reasons.append("FEATURE_SCHEMA_CHECKSUM_MISMATCH")
    end_dt = datetime.fromisoformat(window_end_exclusive_utc.replace("Z", "+00:00")).astimezone(timezone.utc)
    if current_utc.astimezone(timezone.utc) < end_dt:
        reasons.append("OBSERVATION_WINDOW_NOT_YET_CLOSED")
    if not target_completion_satisfied:
        reasons.append("TARGET_COMPLETION_NOT_SATISFIED")
    if not snapshot_verified:
        reasons.append("IMMUTABLE_SNAPSHOT_NOT_VERIFIED")
    if not data_support_satisfied:
        reasons.append("REQUIRED_DATA_SUPPORT_NOT_SATISFIED")
    if not explicit_operator_authorization:
        reasons.append("MISSING_EXPLICIT_OPERATOR_EVALUATION_AUTHORIZATION")

    return {
        "protocol_identity": protocol_identity,
        "EVALUATION_AUTHORIZED": len(reasons) == 0,
        "NEXTGEN_INTERIM_LOOKS_ALLOWED": 0,
        "blocking_reasons": reasons,
    }


def _make_synthetic_snapshot(tmp_dir: Path, n_hours: int = 24, start_iso: str = "2027-01-01T00:00:00Z") -> Tuple[Dict[str, Any], pd.DataFrame, Path]:
    start_dt = pd.Timestamp(start_iso)
    end_dt = start_dt + pd.Timedelta(hours=n_hours)
    ots = [int((start_dt + pd.Timedelta(hours=i)).timestamp() * 1000) for i in range(n_hours)]
    df = pd.DataFrame({"open_time": ots, "close": [95000.0 + i for i in range(n_hours)], "is_closed": [True] * n_hours})
    fp = tmp_dir / "synthetic_1h.parquet"
    df.to_parquet(fp, index=False)
    meta = {
        "snapshot_identity": "SYNTHETIC-SNAP-001",
        "scientific_protocol_identity": "CBE_NG_020_PROSPECTIVE_VALIDATION",
        "protocol_checksum": EXPECTED_NG_LOCK_SHA,
        "dataset_identity": "SYNTHETIC_BTCUSDT_1H",
        "archive_generation_identity": "GEN-SYNTH-001",
        "asset": "BTCUSDT",
        "market_type": "BINANCE_SPOT",
        "timeframe": "1h",
        "window_start_utc": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_end_exclusive_utc": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "first_eligible_origin": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "last_eligible_origin": (end_dt - pd.Timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target_completion_boundary": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expected_raw_grid_count": n_hours,
        "actual_observation_count": n_hours,
        "missing_observation_count": 0,
        "duplicate_observation_count": 0,
        "schema_identity": "OHLCV_1H_PARQUET_V1",
        "file_checksums": {fp.name: _sha256_file(fp)},
        "creation_timestamp_utc": _now_utc(),
        "authorization_identity": "SYNTHETIC_FIXTURE_ONLY",
        "access_control_status": "RESTRICTED_OFFLINE",
        "immutability_status": "IMMUTABLE_SNAPSHOT",
    }
    meta["manifest_checksum"] = hashlib.sha256(json.dumps(meta, indent=2, sort_keys=True).encode("utf-8")).hexdigest()
    return meta, df, fp


def run_synthetic_snapshot_dry_run() -> Dict[str, Any]:
    """Execute all 15 synthetic snapshot dry-run scenarios in isolated temp storage."""
    cases: Dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="cbe_s57_snap_dryrun_") as td:
        root = Path(td)
        meta, df, fp = _make_synthetic_snapshot(root, n_hours=24)

        def _sign(m: Dict[str, Any]) -> Dict[str, Any]:
            mc = {k: v for k, v in m.items() if k != "manifest_checksum"}
            mc["manifest_checksum"] = hashlib.sha256(json.dumps(mc, indent=2, sort_keys=True).encode("utf-8")).hexdigest()
            return mc

        # 1) Valid half-open & right-censored snapshot (24 bars -> 20 eligible 4h origins!)
        ok, errs, diag = validate_observation_snapshot(meta, df, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA, data_file_path=fp)
        cases["01_valid_half_open_and_right_censoring"] = {"passed": ok and diag["right_censored_eligible_origins"] == 20, "diag": diag, "errors": errs}

        # 2) Open incomplete candle rejected
        df_open = df.copy(); df_open.loc[len(df_open) - 1, "is_closed"] = False
        ok2, errs2, _ = validate_observation_snapshot(meta, df_open, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA)
        cases["02_incomplete_candle_rejected"] = {"rejected": not ok2, "errors": errs2}

        # 3) Missing hourly observation detected & flagged if undisclosed
        df_miss = df.drop(index=[5]).reset_index(drop=True)
        ok3, errs3, d3 = validate_observation_snapshot(meta, df_miss, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA)
        cases["03_missing_hour_detected"] = {"rejected": not ok3 and d3["missing_observation_count"] == 1, "errors": errs3}

        # 4) Duplicate hourly observation rejected
        df_dup = pd.concat([df, df.iloc[[3]]], ignore_index=True).sort_values("open_time").reset_index(drop=True)
        ok4, errs4, _ = validate_observation_snapshot(meta, df_dup, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA)
        cases["04_duplicate_hour_rejected"] = {"rejected": not ok4, "errors": errs4}

        # 5) Out-of-order rejected
        df_ooo = df.iloc[::-1].reset_index(drop=True)
        ok5, errs5, _ = validate_observation_snapshot(meta, df_ooo, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA)
        cases["05_out_of_order_rejected"] = {"rejected": not ok5, "errors": errs5}

        # 6-10) Wrong timeframe, asset, market, schema, generation
        for key, field, bad_val in (
            ("06_wrong_timeframe_rejected", "timeframe", "5m"),
            ("07_wrong_asset_rejected", "asset", "ETHUSDT"),
            ("08_wrong_market_rejected", "market_type", "FUTURES"),
            ("09_schema_mismatch_rejected", "schema_identity", "WRONG_SCHEMA"),
            ("10_generation_mismatch_rejected", "archive_generation_identity", "MISMATCH"),
        ):
            m_bad = _sign({**meta, field: bad_val})
            okx, errsx, _ = validate_observation_snapshot(m_bad, df, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA)
            cases[key] = {"rejected": not okx, "errors": errsx}

        # 11) Corrupted manifest rejected
        m_cor = dict(meta); m_cor["actual_observation_count"] = 999
        ok11, errs11, _ = validate_observation_snapshot(m_cor, df, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA)
        cases["11_corrupted_manifest_rejected"] = {"rejected": not ok11, "errors": errs11}

        # 12) Corrupted data file rejected
        fp_cor = root / "corrupt.parquet"; fp_cor.write_bytes(b"corrupted_bytes")
        m_fcor = _sign({**meta, "file_checksums": {fp_cor.name: "0" * 64}})
        ok12, errs12, _ = validate_observation_snapshot(m_fcor, df, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA, data_file_path=fp_cor)
        cases["12_corrupted_file_rejected"] = {"rejected": not ok12, "errors": errs12}

        # 13) Incomplete target horizon (only 3 bars for 4h horizon -> 0 eligible origins)
        m_short, df_short, _ = _make_synthetic_snapshot(root, n_hours=3)
        ok13, errs13, _ = validate_observation_snapshot(m_short, df_short, expected_protocol_checksum=EXPECTED_NG_LOCK_SHA, horizon_hours=4)
        cases["13_incomplete_target_horizon_rejected"] = {"rejected": not ok13, "errors": errs13}

        # 14) Half-open boundary violation (extra bar at end_dt)
        extra_row = pd.DataFrame({"open_time": [int(pd.Timestamp(meta["window_end_exclusive_utc"]).timestamp() * 1000)], "close": [96000.0], "is_closed": [True]})
        ok14, errs14, _ = validate_observation_snapshot(meta, pd.concat([df, extra_row], ignore_index=True), expected_protocol_checksum=EXPECTED_NG_LOCK_SHA)
        cases["14_half_open_boundary_violation_rejected"] = {"rejected": not ok14, "errors": errs14}

        # 15) Unauthorized evaluation request blocked by gate
        gate_unauth = evaluate_authorization_gate(
            protocol_identity="CBE_NG_020_PROSPECTIVE_VALIDATION",
            protocol_checksum=EXPECTED_NG_LOCK_SHA,
            expected_protocol_checksum=EXPECTED_NG_LOCK_SHA,
            model_checksum=EXPECTED_NG_CAND_SHA,
            expected_model_checksum=EXPECTED_NG_CAND_SHA,
            feature_schema_checksum=EXPECTED_NG_FEAT1_SHA,
            expected_feature_schema_checksum=EXPECTED_NG_FEAT1_SHA,
            current_utc=datetime(2027, 7, 2, 0, 0, tzinfo=timezone.utc),
            window_end_exclusive_utc="2027-07-01T00:00:00Z",
            target_completion_satisfied=True,
            snapshot_verified=True,
            data_support_satisfied=True,
            explicit_operator_authorization=False,
        )
        cases["15_unauthorized_evaluation_rejected"] = {"rejected": not gate_unauth["EVALUATION_AUTHORIZED"], "reasons": gate_unauth["blocking_reasons"]}

    all_ok = all(v.get("passed", v.get("rejected", False)) for v in cases.values())
    return {"dry_run_scope": "SYNTHETIC_HOURLY_FIXTURES_ONLY_ZERO_REAL_OHLCV", "all_15_cases_passed": all_ok, "cases": cases}


# =============================================================================
# 4. Main Reproducible Runner — Generate All 12 Sprint 57 Deliverables
# =============================================================================
def run_sprint57_pipeline() -> Dict[str, Any]:
    t0 = time.perf_counter()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Verify canonical freeze & governance commit/checksums
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29

    gov_sha = subprocess.check_output(["git", "rev-parse", GOVERNANCE_BRANCH], cwd=str(REPO_ROOT), text=True).strip()
    assert gov_sha == EXPECTED_GOV_COMMIT
    gov_remote = subprocess.check_output(["git", "ls-remote", "--heads", "origin", GOVERNANCE_BRANCH], cwd=str(REPO_ROOT), text=True).strip()
    s45_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_Sprint_45_Effective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    ng_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_NG_020_Prospective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    assert s45_sha == EXPECTED_S45_LOCK_SHA and ng_sha == EXPECTED_NG_LOCK_SHA

    now_utc_dt = datetime.now(timezone.utc)
    now_utc_iso = now_utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    now_ist_str = now_utc_dt.astimezone(ZONE_IST).strftime("%Y-%m-%d %H:%M:%S TSİ")

    # 2. CBE_Sprint_57_Governance_Backup_Inventory.json (10 required categories)
    backup_inv = {
        "sprint": "57",
        "generated_at_utc": now_utc_iso,
        "actual_durable_backup_status": "LOCAL_ONLY_NOT_BACKED_UP_REMOTELY_PENDING_OPERATOR_AUTHORIZATION",
        "real_backup_created": False,
        "governance_remote_push_performed": False,
        "categories": {
            "1_governance_branch_and_commit": {"branch": GOVERNANCE_BRANCH, "commit": gov_sha, "remote_status": "REMOTE_BACKED_UP" if gov_remote else "LOCAL_ONLY_NOT_PUSHED"},
            "2_original_protocol_commits": {"sprint45_commit": "dbc75ccb398398a2fd1a73905ca32cbbcce09943", "sprint47_amendment_commit": "7e93402ebafc8d00f78a7f88703e1aa02488ae84", "sprint48_draft_commit": "fe40973ad2fe0bd49a14c1b7e6d68b93e0a19bd3"},
            "3_effective_protocol_locks": {"sprint45_lock_sha256": s45_sha, "nextgen_lock_sha256": ng_sha},
            "4_operator_authorization_records": {"sprint45_approval": "CBE_Sprint_45_Amendment_v1_Operator_Approval.json", "nextgen_approval": "CBE_NG_020_Prospective_Operator_Approval.json"},
            "5_artifact_manifests": {"sprint53_1_manifest": "4ab768edda0f47c90c4e27ff0d37a140021cf8df8ec895b5a09ec5f827fc7701"},
            "6_locked_candidate_model_artifact": {"model_identity": "CBE-NG-0.2.0-RESEARCH-CANDIDATE", "checksum_sha256": EXPECTED_NG_CAND_SHA},
            "7_required_feature_schema": {"schema_version": "NG-FEAT-1.0.0", "checksum_sha256": EXPECTED_NG_FEAT1_SHA},
            "8_evaluation_implementation_dependencies": ["src/coin_behavior_engine/research/nextgen/", "src/coin_behavior_engine/research/sprint47_model_development.py", "src/coin_behavior_engine/research/sprint48_independent_audit.py"],
            "9_reproducible_environment": {"python": platform.python_version(), "os": platform.system(), "lockfile": "pyproject.toml"},
            "10_immutable_dataset_identity": {"dataset_id": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "checksum_sha256": "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127", "protected_market_data_excluded_from_backup": True},
        },
        "secrets_excluded": True,
        "protected_observations_excluded": True,
    }
    _atomic_write_json(OUT_DIR / "CBE_Sprint_57_Governance_Backup_Inventory.json", backup_inv)

    # 3. CBE_Sprint_57_Backup_Procedure.md
    backup_proc_md = f"""# COIN BEHAVIOR ENGINE — GOVERNANCE BACKUP PROCEDURE (SPRINT 57)

> **Status:** `PROCEDURE_READY_PENDING_OPERATOR_AUTHORIZATION` (`REAL_BACKUP_CREATED = FALSE`)

## 1. Authorized Execution Steps (Only After Separate Operator Authorization)
1. Verify `git rev-parse {GOVERNANCE_BRANCH}` == `{EXPECTED_GOV_COMMIT}` and both lock checksums (`{EXPECTED_S45_LOCK_SHA}`, `{EXPECTED_NG_LOCK_SHA}`).
2. Create an offline encrypted Git bundle containing `{GOVERNANCE_BRANCH}` and its ancestor protocol/model commits (excluding secrets and protected OHLCV), or push `{GOVERNANCE_BRANCH}` to an access-controlled private backup remote (NEVER merge into `main`, NEVER trigger Coolify).
3. Restore into a clean temporary clone, verify commit SHA, verify all SHA-256 lock manifests, and confirm `CBE-NG-0.2.0-RESEARCH-CANDIDATE` (`{EXPECTED_NG_CAND_SHA}`) and `NG-FEAT-1.0.0` (`{EXPECTED_NG_FEAT1_SHA}`) are intact.
"""
    (OUT_DIR / "CBE_Sprint_57_Backup_Procedure.md").write_text(backup_proc_md, encoding="utf-8")

    # 4. CBE_Sprint_57_Synthetic_Restore_Evidence.json
    restore_ev = run_synthetic_backup_restore_dry_run()
    assert restore_ev["all_checks_passed"] is True
    _atomic_write_json(OUT_DIR / "CBE_Sprint_57_Synthetic_Restore_Evidence.json", restore_ev)

    # 5. CBE_Sprint_57_Observation_Retention_Contract.json
    retention_contract = {
        "contract_id": "CBE_IMMUTABLE_OBSERVATION_RETENTION_CONTRACT_1.0",
        "status": "DESIGN_AND_SYNTHETIC_DRY_RUN_VERIFIED_NO_REAL_SNAPSHOT_CREATED",
        "required_metadata_fields": list(REQUIRED_SNAPSHOT_FIELDS),
        "immutability_distinctions": {
            "READ_ONLY_MOUNT": "Container mount flag (:ro) prevents container writes but does not prevent host-level mutation of the underlying operational archive.",
            "CONTENT_CHECKSUM_VERIFIED": "SHA-256 digest confirms file content matches manifest at inspection time, but does not enforce write protection or off-host retention.",
            "IMMUTABLE_SNAPSHOT": "Write-protected, content-addressed, access-controlled boundary copy frozen at Gate A/B/C close with explicit lineage and missing-bar disclosure.",
            "DURABLE_BACKUP": "Off-host/redundant encrypted copy of immutable snapshots and governance locks verified by restore dry-run.",
        },
        "locked_scientific_calendar": {
            "NEXTGEN_OBSERVATION_START": {"utc": "2027-01-01T00:00:00Z", "istanbul": format_ist("2027-01-01T00:00:00Z")},
            "GATE_A_SPRINT45_LOOK_1": {"utc": "2027-03-14T20:00:00Z", "istanbul": format_ist("2027-03-14T20:00:00Z"), "expected_raw_hourly_grid": 2160},
            "GATE_B_SPRINT45_LOOK_2": {"utc": "2027-06-12T20:00:00Z", "istanbul": format_ist("2027-06-12T20:00:00Z"), "expected_raw_hourly_grid": 4320},
            "GATE_C_NEXTGEN_FINAL": {"utc": "2027-07-01T00:00:00Z", "istanbul": format_ist("2027-07-01T00:00:00Z"), "expected_raw_hourly_grid": 4344},
        },
        "raw_grid_vs_eligible_origins_disclosure": "Expected raw hourly grid counts (2160, 4320, 4344) are NOT eligible target counts; horizon-specific right censoring, feature warmup, and missing-bar exclusions apply per locked protocol.",
    }
    _atomic_write_json(OUT_DIR / "CBE_Sprint_57_Observation_Retention_Contract.json", retention_contract)

    # 6. CBE_Sprint_57_Forecast_Capture_Audit.json
    capture_audit = {
        "sprint": "57",
        "audited_at_utc": now_utc_iso,
        "distinction": {
            "A_raw_market_data_collection": "Active continuous 5m/1h Binance Spot collection into cbe_btcusdt_spot_refreshed_archive (operational archive).",
            "B_timestamped_prospective_forecast_capture": "Disabled (START_WORKER=false); NOT required by either formally locked deterministic offline replay protocol.",
            "C_frozen_model_replay_after_closure": "Authorized by both locked protocols on immutable closed 1h BTCUSDT observations after Gate A/B/C closure, using frozen SHA-256 verified models and causal prefix-invariant feature pipelines.",
        },
        "sprint45_authorized_evaluation_method": "FROZEN_MODEL_CAUSAL_REPLAY_ON_IMMUTABLE_CLOSED_OBSERVATIONS_AFTER_GATE_A_AND_B",
        "nextgen_authorized_evaluation_method": "FROZEN_MODEL_CAUSAL_REPLAY_ON_IMMUTABLE_CLOSED_OBSERVATIONS_AFTER_GATE_C_ZERO_INTERIM_LOOKS",
        "unresolved_capture_requirements": "NONE_FOR_FORECAST_CAPTURE_IMMUTABLE_GATE_SNAPSHOT_STORAGE_AND_REMOTE_GOVERNANCE_BACKUP_PENDING_OPERATOR_ACTION",
        "prospective_worker_activation_required": False,
        "protected_observations_inspected": False,
    }
    _atomic_write_json(OUT_DIR / "CBE_Sprint_57_Forecast_Capture_Audit.json", capture_audit)

    # 7. CBE_Sprint_57_Synthetic_Snapshot_Evidence.json
    snap_ev = run_synthetic_snapshot_dry_run()
    assert snap_ev["all_15_cases_passed"] is True
    _atomic_write_json(OUT_DIR / "CBE_Sprint_57_Synthetic_Snapshot_Evidence.json", snap_ev)

    # 8. CBE_Sprint_57_Evaluation_Authorization_Gate.json
    cur_gate = evaluate_authorization_gate(
        protocol_identity="CBE_NG_020_PROSPECTIVE_VALIDATION",
        protocol_checksum=EXPECTED_NG_LOCK_SHA,
        expected_protocol_checksum=EXPECTED_NG_LOCK_SHA,
        model_checksum=EXPECTED_NG_CAND_SHA,
        expected_model_checksum=EXPECTED_NG_CAND_SHA,
        feature_schema_checksum=EXPECTED_NG_FEAT1_SHA,
        expected_feature_schema_checksum=EXPECTED_NG_FEAT1_SHA,
        current_utc=now_utc_dt,
        window_end_exclusive_utc="2027-07-01T00:00:00Z",
        target_completion_satisfied=False,
        snapshot_verified=False,
        data_support_satisfied=False,
        explicit_operator_authorization=False,
    )
    assert cur_gate["EVALUATION_AUTHORIZED"] is False
    _atomic_write_json(OUT_DIR / "CBE_Sprint_57_Evaluation_Authorization_Gate.json", {
        "gate_identity": "CBE_FAIL_CLOSED_EVALUATION_AUTHORIZATION_GATE_1.0",
        "current_evaluation_check": cur_gate,
        "automatic_evaluation_prohibited": True,
        "automatic_promotion_prohibited": True,
        "automatic_production_activation_prohibited": True,
    })

    # 9. CBE_Sprint_57_Prospective_Start_Readiness.json
    ng_start_dt = datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    start_status = "BEFORE_SCHEDULED_START" if now_utc_dt < ng_start_dt else "SCHEDULED_START_REACHED"
    readiness = {
        "checked_at_utc": now_utc_iso,
        "checked_at_istanbul": now_ist_str,
        "nextgen_scheduled_start_utc": "2027-01-01T00:00:00Z",
        "nextgen_scheduled_start_istanbul": format_ist("2027-01-01T00:00:00Z"),
        "nextgen_start_readiness_status": start_status,
        "readiness_dimensions": {
            "RAW_MARKET_COLLECTION_READINESS": "ACTIVE_CONTINUOUS_5M_1H_SPOT_COLLECTION",
            "FORECAST_CAPTURE_READINESS": "NOT_APPLICABLE_FROZEN_CAUSAL_REPLAY_AUTHORIZED_BY_LOCKED_PROTOCOLS",
            "FROZEN_REPLAY_READINESS": "VERIFIED_OFFLINE_ARTIFACTS_PENDING_WINDOW_CLOSURE",
            "PROTOCOL_COMPLIANCE_READINESS": "VERIFIED_LOCKED_PROTOCOLS_AND_FAIL_CLOSED_GATE",
            "OBSERVATION_RETENTION_READINESS": "DESIGN_AND_SYNTHETIC_DRY_RUN_VERIFIED_REAL_STORAGE_PENDING_OPERATOR_ACTION",
            "ACTUAL_DURABLE_BACKUP_STATUS": "LOCAL_ONLY_NOT_BACKED_UP_REMOTELY_PENDING_OPERATOR_AUTHORIZATION",
        },
        "collapsed_readiness_percentage_prohibited": True,
    }
    _atomic_write_json(OUT_DIR / "CBE_Sprint_57_Prospective_Start_Readiness.json", readiness)

    # 10. CBE_Sprint_57_Model_Disposition_Proposal.json
    disp_prop = {
        "sprint": "57",
        "proposal_status": "PROPOSED_AWAITING_EXPLICIT_OPERATOR_AUTHORIZATION",
        "automatic_archival_or_deletion_performed": False,
        "sprint56_relative_volatility_models": {
            "H4": {"model_identity": "CBE-NG-REL-H4-0.1.0-RESEARCH", "evidence": "+1.62% RMSE vs B3_LOG_HAR_DIRECT, p_holm=0.0838, CLASS_C", "proposed_disposition": "PROPOSED_ARCHIVED_INCONCLUSIVE_EVIDENCE"},
            "H12": {"model_identity": "CBE-NG-REL-H12-0.1.0-RESEARCH", "evidence": "-0.82% RMSE vs B3_LOG_HAR_DIRECT, p_holm=1.0000, CLASS_D; low-denom -7.68%", "proposed_disposition": "PROPOSED_ARCHIVED_NEGATIVE_INCREMENTAL_EVIDENCE"},
            "H24": {"model_identity": "CBE-NG-REL-H24-0.1.0-RESEARCH", "evidence": "-4.91% RMSE vs B3_LOG_HAR_DIRECT, p_holm=1.0000, CLASS_D; low-denom -25.80%", "proposed_disposition": "PROPOSED_ARCHIVED_NEGATIVE_INCREMENTAL_EVIDENCE"},
        },
        "sprint54_probability_models_preserved": "PROPOSED_ARCHIVED_EXPLORATORY_NEGATIVE_EVIDENCE (pending operator authorization)",
        "new_prospective_protocol_locked": False,
    }
    _atomic_write_json(OUT_DIR / "CBE_Sprint_57_Model_Disposition_Proposal.json", disp_prop)

    # 11. CBE_Sprint_57_Future_Research_Recommendation.md
    s58_rec_md = """# COIN BEHAVIOR ENGINE — RECOMMENDED SPRINT 58 SCOPE
## Track: Causal Market Regime Transition Dynamics (Offline Research Only)

- **Scientific Question:** Can causal multi-scale volatility and market-behavior features (`NG-FEAT-2.0.0`, `F2`) forecast 4h/12h/24h transitions into `HIGH_VOLATILITY` or `TRENDING_BEAR` better than a stationary empirical Markov transition matrix and persistence baseline?
- **Canonical Limitation Preserved:** Frozen canonical `CBE-0.7.0` `predict_bar()` suffers from single-row percentile collapse (Sprint 42/43 Defect A) and MUST NOT be used; use only verified causal offline historical regime labels.
- **Methodological Guardrails:** Predeclare rare-transition minimum support (`>= 25` transitions), Brier/LogLoss proper scoring rules, calibration diagnostics, Newey-West HAC + circular block bootstrap, Holm-Bonferroni multiplicity control, and strict `RETROSPECTIVE_RESEARCH_REUSE` disclosure (zero protected outcome access).
- **Status:** `RECOMMENDATION_ONLY — DO NOT START SPRINT 58 WITHOUT OPERATOR AUTHORIZATION`.
"""
    (OUT_DIR / "CBE_Sprint_57_Future_Research_Recommendation.md").write_text(s58_rec_md, encoding="utf-8")

    total_sec = round(time.perf_counter() - t0, 3)

    # 1. CBE_Sprint_57_Readiness_Report.md
    report_md = f"""# COIN BEHAVIOR ENGINE — MASTER SPRINT 57 READINESS REPORT
## Scientific Governance Durability, Observation Retention Dry-Run & Pre-Observation Readiness Audit

- **Final Decision:** `SPRINT57_READINESS_DESIGN_ACCEPTED_PENDING_OPERATOR_ACTION`
- **Actual UTC / Istanbul Clock:** `{now_utc_iso}` / `{now_ist_str}` (`{start_status}` vs NextGen `2027-01-01T00:00:00Z`)
- **Governance Branch:** `{GOVERNANCE_BRANCH}` @ `{gov_sha}` (`LOCAL_ONLY_NOT_PUSHED`; both formal lock checksums verified)
- **Synthetic Backup/Restore Dry-Run:** `5/5 PASS` (proves procedure readiness ONLY; `ACTUAL_DURABLE_BACKUP_STATUS = LOCAL_ONLY_NOT_BACKED_UP_REMOTELY_PENDING_OPERATOR_AUTHORIZATION`)
- **Synthetic Snapshot Dry-Run:** `15/15 PASS` (zero real OHLCV loaded; `ACTUAL_PROTECTED_SNAPSHOT_CREATED = FALSE`)
- **Fail-Closed Evaluation Authorization Gate:** `EVALUATION_AUTHORIZED = FALSE`, `NEXTGEN_INTERIM_LOOKS_ALLOWED = 0`
- **Execution Time:** `{total_sec}s`
"""
    (OUT_DIR / "CBE_Sprint_57_Readiness_Report.md").write_text(report_md, encoding="utf-8")

    # 12. CBE_Sprint_57_SHA256_Artifact_Manifest.json
    deliverables = [
        "CBE_Sprint_57_Readiness_Report.md",
        "CBE_Sprint_57_Governance_Backup_Inventory.json",
        "CBE_Sprint_57_Backup_Procedure.md",
        "CBE_Sprint_57_Synthetic_Restore_Evidence.json",
        "CBE_Sprint_57_Observation_Retention_Contract.json",
        "CBE_Sprint_57_Forecast_Capture_Audit.json",
        "CBE_Sprint_57_Synthetic_Snapshot_Evidence.json",
        "CBE_Sprint_57_Evaluation_Authorization_Gate.json",
        "CBE_Sprint_57_Prospective_Start_Readiness.json",
        "CBE_Sprint_57_Model_Disposition_Proposal.json",
        "CBE_Sprint_57_Future_Research_Recommendation.md",
    ]
    arts = {}
    for fn in deliverables:
        fp = OUT_DIR / fn
        assert fp.exists(), f"Missing deliverable: {fn}"
        arts[fn] = {"sha256": _sha256_file(fp), "size_bytes": fp.stat().st_size}
    manifest = {"sprint": "57", "generated_at_utc": now_utc_iso, "artifact_count": len(arts), "execution_seconds": total_sec, "artifacts": arts}
    mp = OUT_DIR / "CBE_Sprint_57_SHA256_Artifact_Manifest.json"
    _atomic_write_json(mp, manifest)
    return {
        "manifest_sha256": _sha256_file(mp),
        "actual_utc": now_utc_iso,
        "actual_istanbul": now_ist_str,
        "nextgen_start_status": start_status,
        "execution_seconds": total_sec,
    }


if __name__ == "__main__":
    res = run_sprint57_pipeline()
    print("SPRINT57_COMPLETE:", json.dumps(res, indent=2, ensure_ascii=False))
