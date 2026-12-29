# CBE Sprint 71 — Local Storage Capacity Estimate & Recovery Runbook

## 1. Capacity Estimate (180-Day Campaign + 730-Day Retention)
- **Measured Empty Schema v1 SQLite Size:** `159,744` bytes (~160 KiB).
- **Estimated Growth (6 portfolios, ~25 weekly rebalances + daily valuations/manifests):** ~1–5 MiB active DB; 730 daily SQLite backups + checkpoints + manifests = **~1.5 GB – 4.5 GB** expected range (minimum ~200 MB; recommended safety headroom >= 10 GB; current VPS `/` free space ~40+ GB).
- **Proposed Disk Thresholds (Pending Operator Approval):** Warning at 80% disk usage; Critical/Pause at 90% disk usage.

## 2. Isolated Local Recovery Runbook
1. Select target `backup_id` from `backups/` and matching `manifests/<id>.manifest.json` + `checkpoints/CP-<id>.json`.
2. Run `verify_and_restore_local_backup(...)` into isolated `recovery/` directory (NEVER overwrite live production DB automatically).
3. Verify `PRAGMA integrity_check == ok`, schema v1, event count, head hash, and protocol/binding identity.
4. Obtain explicit operator authorization before replacing any authoritative state.
