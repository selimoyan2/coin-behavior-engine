# COIN BEHAVIOR ENGINE — SPRINT 39
## MARKET DATA RECOVERY, FRESHNESS, RESEARCH DATASET INTEGRITY AND TARGETED DASHBOARD HARDENING REPORT

**Audit & Execution Timestamp (UTC):** `2026-12-14T20:27:00Z`  
**Repository:** `selimoyan2/coin-behavior-engine`  
**Base Commit (`main`):** `bb59548bd0e0d5f3210d629e8e47026f4275071f`  
**Sprint 39 Branch:** `research/sprint39-data-recovery-hardening`  
**Canonical Model:** `CBE-0.7.0 (STRICTLY_FROZEN)`  
**Live Trading Policy:** `PERMANENTLY_PROHIBITED`  
**Production Deployment:** `NOT_EXECUTED (STRICTLY_NOT_DEPLOYED)`  
**Final Acceptance Decision:** `SPRINT39_DATA_FOUNDATION_AND_STAGING_ACCEPTED`

---

## 1. Executive Summary

Sprint 39 established a scientifically verified, up-to-date market research data foundation without altering the immutable Sprint 37/38 research dataset, canonical model `CBE-0.7.0`, or the live production environment.

Key outcomes:
- **Root causes verified with direct evidence:** Both archive staleness (`2026-11-15T21:15:00Z`) and worker staleness (`2026-10-23T21:15:00Z`) are intentional offline/lockbox isolation states, not runtime malfunctions.
- **Authoritative market data recovered:** `12,014` new closed candles (`8,340` 5m bars) recovered from Binance Spot public API (`https://data-api.binance.vision`) across `5m`, `15m`, `1h`, `4h`, and `1d` up to `2026-12-14T20:15:00Z`.
- **All 8 known missing 5m candles verified and recovered** into the new separately versioned dataset (`cbe_btcusdt_spot_v2026_12_s39`) with `0` synthetic candles, `0` duplicates, and `0` unresolved 5m gaps.
- **Original dataset preserved byte-for-byte:** `data/binance_spot_multiyear/` manifest SHA-256 remained `1ff50222c31a486b094a7f2ac9f06d38b1258527e5492acbef5faf9a73c55f14` before and after Sprint 39.
- **Data freshness reporting improved:** Deterministic status categories (`FRESH`, `DELAYED`, `STALE`, `FROZEN_RESEARCH_SNAPSHOT`, `PROVIDER_UNAVAILABLE`, `UNKNOWN`) now clearly separate archive cutoff, worker last processed bar, and current UTC.
- **All 3 targeted Dashboard V15 issues fixed and verified** in isolated local staging with `0` browser console errors and `0` critical network errors across all `23` modules.

---

## 2. Archive Staleness Root Cause

- **Observed Cutoff:** `2026-11-15T21:15:00Z` (`data/binance_spot_multiyear/{5m,15m,1h,4h,1d}/BTCUSDT-*-2026-11.parquet`).
- **Verified Root Cause:** **INTENTIONAL_FROZEN_RESEARCH_SNAPSHOT + NO_ARCHIVE_SCHEDULER**. The 59-month parquet archive (`2022-01..2026-11`) was assembled as a static offline research snapshot during Sprints 35–36. No scheduler writes to `data/binance_spot_multiyear/`. A separate container (`cbe-080-live-capture`, ID `50b43f0da76a`) continues capturing live `BTCUSDT` candles (`persisted=18820`, `2026-12-14T20:14:59Z`) to its own isolated shadow capture store, not to `data/binance_spot_multiyear/`.

---

## 3. Worker Staleness Root Cause

- **Observed Cutoff:** `2026-10-23T21:15:00Z` (`last_worker_heartbeat: 2026-10-23T21:20:07Z`, `prediction_count: 8432`, `outcome_count: 66835` in `/app/data/prospective/current_state.json`).
- **Verified Root Cause:** **INTENTIONALLY_DISABLED_FOR_PROSPECTIVE_LOCKBOX_ISOLATION**.
  - `src/coin_behavior_engine/web/server.py:1582-1586` explicitly disables `ProspectiveWorker` unless both `CBE_PROSPECTIVE_OBSERVATION_ENABLED=true` and `START_WORKER=true`.
  - Production container `c8f75c8c59e3` startup log confirms: `Background ProspectiveWorker disabled (Read-only / Staging mode).`
  - `/health` reads the preserved `current_state.json` from the 30-day prospective lockbox run (`2026-09-24`–`2026-10-23`), which retained its last `"worker_status": "RUNNING"` string from `2026-10-23T21:20:07Z`. It is **not** a malfunction and was intentionally left frozen to protect prospective lockbox integrity.

---

## 4. Original Dataset Preservation

- **Original Dataset ID:** `cbe-manifest-v2-73a6212acca3` (`data/binance_spot_multiyear/`)
- **Manifest SHA-256 Before Sprint 39:** `1ff50222c31a486b094a7f2ac9f06d38b1258527e5492acbef5faf9a73c55f14`
- **Manifest SHA-256 After Sprint 39:** `1ff50222c31a486b094a7f2ac9f06d38b1258527e5492acbef5faf9a73c55f14`
- **Preservation Status:** `PRESERVED_UNCHANGED` (`0` files modified in `data/binance_spot_multiyear/`).

---

## 5. Actual Data Provider Identity

- **Provider:** Binance Public Market Data API (`https://data-api.binance.vision`, fallback `https://api.binance.com`)
- **Exchange / Market Type / Quote:** `BINANCE` / `SPOT` / `USDT`
- **Asset Universe (unchanged):** `BTCUSDT` (`1` asset)
- **Supported Timeframes:** `5m`, `15m`, `1h`, `4h`, `1d`
- **Authentication Required:** None (public klines endpoint only; zero exchange trading credentials used).
- **Provider Server Time at Recovery Execution:** `2026-12-14T20:23:18Z` (dynamic target; no hardcoded end date).

---

## 6. Recovered Market Data Intervals

Implemented in `src/coin_behavior_engine/research/historical/sprint39_market_data_recovery.py` with bounded retry, exponential backoff, rate-limit pausing, checkpointing, duplicate prevention, atomic `.tmp` writes, and strict exclusion of open/incomplete candles:

- **5m Recovery Interval:** `2026-11-15T21:20:00Z` through `2026-12-14T20:15:00Z` (`8,340` newly appended closed 5m candles + `8` recovered gap candles).
- **All 5 Timeframes (`5m`, `15m`, `1h`, `4h`, `1d`):** `12,014` newly appended closed candles total (`2026-11` completed + `2026-12` partial through latest closed bar).
- **Immutable Storage Reuse:** `290` historical parquet files (`2022-01..2026-10` × 5 intervals) reused by reference without duplicating immutable history.

---

## 7. Eight Known Missing Candle Results (`BTCUSDT` / `BINANCE` / `SPOT` / `5m`)

All 8 previously documented missing 5m bars in `2026-11` were queried directly from `https://data-api.binance.vision/api/v3/klines` and recovered into the **new versioned dataset only**:

| # | Expected UTC | Prev Adjacent (Orig) | Next Adjacent (Orig) | Source Available | Classification | Recovered Close | Recovered Vol | Result |
|---:|---|---|---|---:|---|---:|---:|---|
| 1 | `2026-11-03T05:15:00Z` | `2026-11-03T05:10:00Z` | `2026-11-03T05:30:00Z` | Yes | `RECOVERABLE_SOURCE_GAP` | `76828.01` | `21.04243` | **RECOVERED** |
| 2 | `2026-11-03T05:20:00Z` | `2026-11-03T05:10:00Z` | `2026-11-03T05:30:00Z` | Yes | `RECOVERABLE_SOURCE_GAP` | `76826.01` | `17.19345` | **RECOVERED** |
| 3 | `2026-11-03T05:25:00Z` | `2026-11-03T05:10:00Z` | `2026-11-03T05:30:00Z` | Yes | `RECOVERABLE_SOURCE_GAP` | `76725.09` | `31.12485` | **RECOVERED** |
| 4 | `2026-11-04T22:00:00Z` | `2026-11-04T21:55:00Z` | `2026-11-04T22:05:00Z` | Yes | `RECOVERABLE_SOURCE_GAP` | `80288.59` | `20.38993` | **RECOVERED** |
| 5 | `2026-11-05T01:35:00Z` | `2026-11-05T01:30:00Z` | `2026-11-05T01:40:00Z` | Yes | `RECOVERABLE_SOURCE_GAP` | `80655.85` | `44.13514` | **RECOVERED** |
| 6 | `2026-11-07T09:00:00Z` | `2026-11-07T08:55:00Z` | `2026-11-07T09:15:00Z` | Yes | `RECOVERABLE_SOURCE_GAP` | `76176.00` | `32.38346` | **RECOVERED** |
| 7 | `2026-11-07T09:05:00Z` | `2026-11-07T08:55:00Z` | `2026-11-07T09:15:00Z` | Yes | `RECOVERABLE_SOURCE_GAP` | `76155.20` | `13.39727` | **RECOVERED** |
| 8 | `2026-11-07T09:10:00Z` | `2026-11-07T08:55:00Z` | `2026-11-07T09:15:00Z` | Yes | `RECOVERABLE_SOURCE_GAP` | `76193.61` | `11.79149` | **RECOVERED** |

---

## 8. Additional Gaps & Documented Alignment Corrections

- **Additional 5m Gaps Discovered (`2026-11`–`2026-12`):** `0` (`0` unresolved 5m gaps).
- **Documented Misalignment Corrections in Original `2026-11` Live-Capture Aggregations (`15m` and `1h`):**
  - Validation detected `1` misaligned bar (`2026-11-04T22:05:00Z`) and `2` missing bars (`2026-11-03T05:15:00Z`, `2026-11-07T09:00:00Z`) in the original `15m` `2026-11` file, plus `2` misaligned bars (`2026-11-04T22:05:00Z`, `2026-11-07T09:15:00Z`) in the original `1h` `2026-11` file—all caused by the original 8 missing 5m capture bars.
  - These were explicitly documented in `dataset_manifest.json` (`documented_corrections`) and repaired in the **new versioned dataset only** using authoritative Binance Spot klines. All remaining untouched original rows matched identically (`shared_historical_overlap_verified = true`).

---

## 9. New Dataset Identity and Manifest

- **New Dataset ID:** `cbe_btcusdt_spot_v2026_12_s39`
- **Local Versioned Path (gitignored raw parquet):** `data/versioned_datasets/cbe_btcusdt_spot_v2026_12_s39/`
- **Committed Manifest Path:** `research_outputs/sprint39_data_recovery/dataset_manifest.json`
- **Dataset Checksum (SHA-256):** `a3e6cc8837689e507f31a81e9b2b0c6e723eaeb0327d0db8586afafbea51c778`
- **Coverage:** `2022-01-01T00:00:00Z` through `2026-12-14T20:15:00Z` (`60` months: `59` complete + `1` partial `2026-12`).
- **Promoted to Canonical Production:** `false` (explicitly isolated for future research).

---

## 10. Data Quality Validation

- **Temporal Integrity:** `PASS` across all 5 intervals (`UTC` timezone, exact interval alignment `misaligned_count = 0`, strictly ordered timestamps, `0` duplicates, `0` future timestamps, `0` open/incomplete candles, `0` unresolved gaps).
- **OHLCV Integrity:** `PASS` (all values finite, prices `> 0`, volume `>= 0`, `high >= low`, `high >= open/close`, `low <= open/close`).
- **Persistence Integrity:** `PASS` (atomic `.tmp` writes via `os.replace`, checkpointing, idempotent re-import tested, live production SQLite `PRAGMA integrity_check = ok`).
- **Scientific Integrity:** `PASS` (`0` synthetic candles, `0` interpolated bars, original dataset unchanged).

---

## 11. Worker Catch-Up and Isolation Results

- **Worker Type:** `ProspectiveWorker` is a **live prospective prediction & outcome evaluation worker** for `CBE-0.7.0` (`src/coin_behavior_engine/prospective/worker.py`), **not** a historical archive ingestion worker.
- **Isolation Decision:** Because `ProspectiveWorker` writes to the frozen prospective lockbox (`data/prospective/`), it was **preserved frozen/disabled** (`CBE_PROSPECTIVE_OBSERVATION_ENABLED=false`, `START_WORKER=false`) and NOT restarted against production or the frozen prospective store.
- **Repeatable Data Refresh Mechanism:** `src/coin_behavior_engine/research/historical/sprint39_market_data_recovery.py` provides a safe, standalone, public-API-only incremental research dataset refresh mechanism with checkpointing and atomic persistence. No production scheduler was activated.

---

## 12. Freshness Reporting Verification

Updated `DatasetManager.get_freshness_metrics()` and added deterministic `DatasetManager.classify_freshness_status()` in `src/coin_behavior_engine/product/dataset_manager.py`:
- Implements exact categories: `FRESH`, `DELAYED`, `STALE`, `FROZEN_RESEARCH_SNAPSHOT`, `PROVIDER_UNAVAILABLE`, `UNKNOWN`.
- Clearly separates `archive_latest_closed_candle_utc` (`2026-11-15T21:15:00Z` on original archive), `research_snapshot_cutoff_utc`, `worker_last_processed_bar_utc` (`2026-10-23T21:15:00Z`), `latest_successful_ingestion_utc`, and `current_utc_timestamp`.
- Never displays a frozen research archive as live market data (`archive_freshness_status = FROZEN_RESEARCH_SNAPSHOT`, `live_connectivity_implication = ZERO_LIVE_CONNECTIVITY (STRICTLY_OFFLINE)`).

---

## 13. Three Targeted Dashboard V15 Fixes

1. **FIX 1 — `renderRegimeTransitionMatrix` (`src/coin_behavior_engine/product/dashboard_ui.py`):**
   - **Root Cause:** `/api/v1/product/regime-transition-matrix` returns `credible_interval_95: [low, high]`, whereas `dashboard_ui.py` read `cellObj.bayesian_ci_lower_95` and `cellObj.bayesian_ci_upper_95` (`undefined`) and invoked `.toFixed(2)`.
   - **Fix:** Added proper parsing of `credible_interval_95` (with fallback to `bayesian_ci_lower_95`/`bayesian_ci_upper_95`), strict `Number.isFinite` guards, matrix dimension checks, and a truthful empty/unavailable state row (`Rejim geçiş matrisi verisi şu anda mevcut değil.`) when data is absent.
2. **FIX 2 — HTML `<title>` (`src/coin_behavior_engine/product/dashboard_ui.py`):**
   - Defined authoritative `DASHBOARD_VERSION = "V15"` and updated `<title>` and `<meta name="application-name">` from `V13` to `Coin Behavior Engine | Araştırma Portalı & Piyasa İstihbaratı V15` (no V16 introduced).
3. **FIX 3 — `/api/v1/product/runtime-build` Environment Identity (`src/coin_behavior_engine/product/dashboard_api.py`):**
   - Replaced silent `os.environ.get("CBE_ENV", "staging")` default with truthful resolution: returns `"UNCONFIGURED"` and `"environment_configured": false` when `CBE_ENV` is unset/empty, without guessing from hostname or hardcoding `"production"`.
   - **Future Approved Production Release Requirement:** Set `CBE_ENV=production` in Coolify application environment variables during a future approved deployment.

---

## 14. Rollback Readiness Assessment

- **Readiness Level:** `DOCUMENTED_BUT_UNVERIFIED_ROLLBACK`
- **Details:**
  - Git source for previous production commit `c0951f606dead784e0485b55ba2e470ccdaf2228` (`Dockerfile`, `pyproject.toml`, full source) is intact in Git.
  - Pre-deployment persistent data tarball `/var/backups/cbe_sprint38_predeploy_backup/prospective_data_backup.tar.gz` (`11,180,650` bytes, SHA-256 `017ff50682e7a53d0e68e8f470eae7f3f320a71afec7a91584851caa6f85afd0`) is verified intact and readable.
  - Current production image `sha256:9912873c6a33eefa8c23a7221cde216b49fba52ebe0e704d8552b6bf60ba7c23` is untouched.
  - Previous local Docker rollback image (`f0709b1e3100`) was pruned by host GC prior to Sprint 39; because an isolated Docker rebuild of `c0951f6` was not executed in this sprint, readiness is honestly reported as `DOCUMENTED_BUT_UNVERIFIED_ROLLBACK`.

---

## 15. Working Tree Hygiene Assessment

All 5 untracked `(1)` duplicate files were audited without deletion:

| Untracked File | Size | SHA-256 (prefix) | Identical to Tracked? | Sensitive Data? | Recommended Action |
|---|---:|---|---:|---:|---|
| `research_outputs/sprint38_predictive_intelligence/07_regime_persistence_intelligence (1).json` | 3,903 | `d4c3ce107750` | No (older timestamp) | No | Delete after user confirmation |
| `research_outputs/sprint38_predictive_intelligence/09_scientific_scorecard_reconciliation (1).json` | 29,898 | `02d1b585de48` | No (older timestamp) | No | Delete after user confirmation |
| `research_outputs/sprint38_predictive_intelligence/14_production_isolation_evidence (1).json` | 1,025 | `4f26a45c598e` | No (older timestamp) | No | Delete after user confirmation |
| `research_outputs/sprint38_predictive_intelligence/15_sha256_delivery_manifest (1).json` | 3,403 | `d235f2f228e3` | No (older manifest) | No | Delete after user confirmation |
| `scripts/generate_sprint38_artifacts (1).py` | 22,836 | `def907446dde` | No (older script) | No | Delete after user confirmation |

All 5 files were excluded from Sprint 39 commits and left untouched pending explicit user authorization.

---

## 16. Scientific Integrity Verification

- **Previous Hypotheses Preserved:** `30` total (`4 SUPPORTED`, `25 NOT_SUPPORTED`, `1 INCONCLUSIVE`) — verified untouched against `research_outputs/sprint37_predictive_validity/09_scientific_scorecard.json`.
- **Candidate Future Out-of-Sample Holdout Interval:** `2026-11-15T21:20:00Z` through `2026-12-14T20:15:00Z` (`8,340` 5m bars). Documented as `CANDIDATE_UNTOUCHED_POST_SNAPSHOT_INTERVAL` — not previously used in any training, model selection, threshold tuning, feature selection, or Sprint 37/38 hypothesis testing. No new performance claims were generated in Sprint 39.

---

## 17. Canonical Model Integrity

- **Canonical Model Version:** `CBE-0.7.0` (`STRICTLY_FROZEN`)
- **Checksum (`reproducibility_manifest_hash`):** `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`
- **Canonical Hashes Verified:** `29 / 29` (`0` mismatches; `tests/test_freeze_v2.py` 9/9 passed).

---

## 18. Current Test Results

- **Previously Accepted Full Regression Baseline (Sprint 38):** `3687 passed, 8 skipped, 0 failed`.
- **Newly Executed Focused Pytest Suite (`pytest -q tests/test_sprint39_data_recovery_and_hardening.py tests/test_freeze_v2.py tests/test_sprint37_predictive_validity.py tests/test_sprint38_predictive_intelligence.py`):** **61 passed, 0 skipped, 0 failed** in `18.04s`.
- **Isolated Local Staging Playwright Smoke Test (`127.0.0.1:18098`):**
  - Title: `Coin Behavior Engine | Araştırma Portalı & Piyasa İstihbaratı V15`
  - `runtime-build` with `CBE_ENV` unset: `environment=UNCONFIGURED`, `environment_configured=false`
  - Dashboard modules verified: `23 / 23`
  - `renderRegimeTransitionMatrix(null)` empty state verified: `true`
  - Console errors: `0` | Page errors: `0` | HTTP 5xx: `0` | Failed network requests: `0`
  - Live trading prohibition: **5/5 HTTP 403 Forbidden**.

---

## 19. Production Safety Confirmation

- **Production Changes:** `NONE`
- **Production Deployment:** `NOT_EXECUTED`
- **Production Database / Volumes / Containers / Scheduler:** `UNTOUCHED`
- **Branch Isolation:** All Sprint 39 changes committed only on local `research/sprint39-data-recovery-hardening`; `main` was not modified or pushed.

---

## 20. Remaining Blockers

None for Sprint 39 staging acceptance. Production deployment of the 3 Dashboard V15 fixes (with `CBE_ENV=production`) and cleanup of the 5 untracked `(1)` files remain gated on explicit operator approval.

---

## 21. Sprint 40 Readiness Assessment

`YES` — A verified, gap-free, separately versioned research dataset (`cbe_btcusdt_spot_v2026_12_s39`) with an untouched post-snapshot holdout candidate (`2026-11-15T21:20:00Z..2026-12-14T20:15:00Z`) and hardened Dashboard V15 staging candidate are ready for operator review. Sprint 40 has **not** been started.
