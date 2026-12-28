# CBE SPRINT 49.3 — CONTROLLED PRODUCTION RELEASE PLAN
## Operational Live Market Data Mount, 5-Minute Incremental Refresh & Acceptance Procedure

**Target Application:** Coolify `6t63aehpaw0cw1bbt4zcm09g` (`https://coin.ozelweb.com.tr`)  
**Source Branch:** `feature/sprint49-2-live-market-data` (staging accepted in Sprint 49.2)  
**Deployment Authorization Status:** `PENDING_EXPLICIT_OPERATOR_APPROVAL` (NOT deployed in Sprint 49.2)

---

## 1. Required Read-Only Archive Mount & Environment Variables

Add one **read-only (`:ro`)** bind mount to Coolify application `6t63aehpaw0cw1bbt4zcm09g`:

- **Host Path:** `/var/lib/cbe_datasets/refreshed_archive/cbe_btcusdt_spot_refreshed_archive`
- **Container Path:** `/app/data/refreshed_archive/cbe_btcusdt_spot_refreshed_archive`
- **Mode:** `:ro` (strictly read-only; web container can NEVER mutate operational archive)

Add environment variable:
- `CBE_OPERATIONAL_ARCHIVE_DIR=/app/data/refreshed_archive/cbe_btcusdt_spot_refreshed_archive`

Preserve unchanged:
- `CBE_ENV=production`
- `START_WORKER=false`
- `CBE_PROSPECTIVE_OBSERVATION_ENABLED=false`
- Existing `/app/data/prospective` persistent volume mount

---

## 2. Five-Minute Incremental Scheduler Migration (`*/5 * * * *`)

Current verified production cron (`/etc/cron.d/cbe_market_data_refresh`): `5 * * * *` (hourly).  
Prepared Sprint 49.3 staging-ready 5-minute configuration (DO NOT install before Sprint 49.3 authorization):

```cron
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/sbin:/bin:/usr/sbin:/usr/bin
*/5 * * * * root timeout 240 env CBE_REFRESH_CADENCE_MINUTES=5 /usr/local/bin/cbe_market_data_refresh.sh >> /var/log/cbe_market_data_refresh.log 2>&1
```

- **Overlap Prevention:** `RefreshExecutionLock` PID-checked file lock + `timeout 240` (< 300s 5-minute interval) guarantees zero overlapping runs.
- **Incremental Only:** Fetches only newly closed or missing candles across `5m`, `15m`, `1h`, `4h`, `1d`; atomic Parquet + manifest writes; zero duplicates or synthetic candles.
- **Rollback Cron:** Preserve backup copy `/etc/cron.d/cbe_market_data_refresh.bak-hourly` prior to migration.

---

## 3. Atomic Rollback Procedure

1. Tag pre-release production image: `cbe-rollback:sprint49_3-pre-5bac17e0`.
2. If any health, provenance, module, or safety gate fails:
   - Restore previous container image tag (`5bac17e0a62ee7fb682187607e56665d09a652c9`) via Coolify rollback.
   - Restore hourly cron backup if modified.
   - Verify `/health`, `5/5` live-trading HTTP `403`, and `29/29` canonical hashes.

---

## 4. Mandatory Sprint 49.3 Browser & Runtime Acceptance Criteria

1. `GET /api/v1/product/operational-market/status?source=operational&interval=1h` returns `availability_status: AVAILABLE`, `freshness_status: CURRENT`, and actual December 2026+ closed candle timestamps (no `2026-11-15` stale cutoff).
2. `GET /api/v1/product/operational-market/ticker` returns live Binance Spot BTCUSDT price (`freshness_status: LIVE`).
3. Dashboard V16 `#module-overview` defaults to `Güncel Piyasa Arşivi (Otomatik Güncellenir)`, displays December 2026 (and January 2027 upon rollover) in the dynamic month selector, shows `"Rejim bilgisi mevcut değil"` on new operational candles, and allows clean switching to `Sabit Bilimsel Araştırma Arşivi`.
4. All `25/25` modules pass Playwright smoke with `0` console/page/5xx errors, `5/5` live-trading HTTP `403`, and `29/29` canonical hashes preserved.
