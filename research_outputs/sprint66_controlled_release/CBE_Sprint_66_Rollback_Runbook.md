# CBE Sprint 66 — Production Rollback Runbook (V17 -> V16)

- **Verified Rollback Target SHA:** `f1c9f4cf224753caf157761b573745aed36ab3e8` (Dashboard V16 — Istanbul Timezone Standardized)
- **Coolify Application UUID:** `6t63aehpaw0cw1bbt4zcm09g`
- **Production URL:** `https://coin.ozelweb.com.tr`

## Immediate Rollback Triggers
- Canonical freeze verification failure (`freeze_verified != true`)
- Unexpected worker activation (`worker_status != DISABLED`)
- Unexpected paper campaign initialization or real trading interface exposure
- Critical V16 OHLC chart, Istanbul timezone, or BTC collector disruption

## Exact Rollback Procedure
1. In Coolify (`6t63aehpaw0cw1bbt4zcm09g`), redeploy previous V16 deployment/image pinned to `f1c9f4cf224753caf157761b573745aed36ab3e8` (or `git revert` on `main` and redeploy).
2. Verify `GET https://coin.ozelweb.com.tr/health` -> `status=healthy`, `freeze_verified=true`, `worker_status=DISABLED`.
3. Verify `GET https://coin.ozelweb.com.tr/api/v1/product/runtime-build` -> `actual_runtime_source_commit == f1c9f4cf224753caf157761b573745aed36ab3e8`.
4. Confirm existing BTC operational archive scheduler (`/etc/cron.d/cbe_market_data_refresh`) and read-only mount remain completely undisturbed.
