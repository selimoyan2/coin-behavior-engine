# CBE SPRINT 49.2 — ROOT CAUSE REPORT
## Why Dashboard V16 Displayed November 15, 2026 Offline Data Instead of Live Refreshed Archive Data

**Production URL:** `https://coin.ozelweb.com.tr`  
**Verified Production Commit:** `5bac17e0a62ee7fb682187607e56665d09a652c9` (Container `0482468152d4`)  
**Verified Cron Host Archive:** `/var/lib/cbe_datasets/refreshed_archive/cbe_btcusdt_spot_refreshed_archive`  
**Latest Verified Cron Refresh (UTC):** `2026-12-28T22:05:13Z` (`5m: 2026-12-28T22:00:00Z`, `1h: 2026-12-28T21:00:00Z`, `last_error: null`)  

---

## 1. Verified Two-Part Root Cause

1. **Missing Read-Only Operational Archive Volume Mount in Production Container (`0482468152d4`):**
   - `/usr/local/bin/cbe_market_data_refresh.sh` writes incrementally refreshed Parquet partitions to host path `/var/lib/cbe_datasets/refreshed_archive/cbe_btcusdt_spot_refreshed_archive`.
   - `docker inspect` of production container `0482468152d4` confirmed only a single mount exists: `/var/lib/docker/volumes/6t63aehpaw0cw1bbt4zcm09g-cbe_prospective_data/_data -> /app/data/prospective`.
   - The refreshed archive directory was **never mounted** into the running web container.

2. **Hardcoded Frozen Offline Snapshot Paths in Application & UI Layers:**
   - `src/coin_behavior_engine/product/dataset_manager.py` (`DEFAULT_MULTIYEAR_DIR = data/binance_spot_multiyear`) and `src/coin_behavior_engine/product/dataset_registry.py` (`HistoricalDatasetRegistry`) read exclusively from the image-baked frozen snapshot `cbe-manifest-v2-73a6212acca3` (cutoff `2026-11-15T21:15:00Z`).
   - `src/coin_behavior_engine/product/dashboard_api.py` and `src/coin_behavior_engine/product/dashboard_ui.py` had no operational archive adapter, no data-source selector (`Güncel Piyasa Arşivi` vs `Sabit Bilimsel Araştırma Arşivi`), no dynamic per-timeframe year/month selector, no automatic chart refresh, and no shared current BTCUSDT spot ticker.

---

## 2. Sprint 49.2 Remediation (Staging Verified)

- Implemented `src/coin_behavior_engine/product/operational_market_adapter.py` (`OperationalMarketDataAdapter` + `CurrentBtcPriceAdapter`) strictly isolating operational display data from immutable scientific datasets (`cbe-manifest-v2-73a6212acca3` and `cbe_btcusdt_spot_v2026_12_s39`).
- Wired read-only endpoints `/api/v1/product/operational-market/status`, `/api/v1/product/operational-market/candles`, and `/api/v1/product/operational-market/ticker` in `dashboard_api.py`.
- Implemented `src/coin_behavior_engine/product/operational_market_ui.py` and injected it into `#module-overview` in `dashboard_ui.py` with dynamic year/month rollover, per-timeframe status badges (`TAM DOĞRULANMIŞ`, `KISMİ DOĞRULANMIŞ`, `VERİ EKSİĞİ VAR`, `VERİ MEVCUT DEĞİL`), `"Güncel Veriye Git"`, bounded 15s auto-refresh that preserves older user selections, and explicit `"Rejim bilgisi mevcut değil"` safety labeling.
