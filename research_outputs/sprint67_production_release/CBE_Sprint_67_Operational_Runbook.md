# CBE Master Sprint 67 — Production Operational & Rollback Runbook

- **Production URL:** `https://coin.ozelweb.com.tr`
- **Coolify App UUID:** `6t63aehpaw0cw1bbt4zcm09g`
- **Deployed Commit:** `eb5690ef3066748bd7926e66a3754b5fdfe9d089` (Dashboard V17 — Inactive Simulation-Only)
- **Rollback Tag:** `cbe-rollback:sprint67-pre-f1c9f4cf` (Dashboard V16 — `f1c9f4cf224753caf157761b573745aed36ab3e8`)
- **Multi-Asset Collector Script:** `/usr/local/bin/cbe_multi_asset_collector.sh`
- **Multi-Asset Cron:** `/etc/cron.d/cbe_multi_asset_collector` (`*/5 * * * *`, 240s timeout, incremental closed 1h candles)
- **BTC Cron (Untouched):** `/etc/cron.d/cbe_market_data_refresh`
