# COIN BEHAVIOR ENGINE — GATE A / B / C OBSERVATION SNAPSHOT RUNBOOK (SPRINT 57.1)

> **Status:** `EXECUTABLE_DISABLED_UNTIL_AUTHORIZED_GATE_CLOSURE`  
> **Snapshot Creation Authorization != Scientific Evaluation Authorization**

## Locked Gate Boundaries (UTC Authoritative / Istanbul Display)
- **NextGen Start:** `2027-01-01T00:00:00Z` (`01.01.2027 03:00 TSİ`)
- **Gate A (Sprint 45 Look 1):** `2027-03-14T20:00:00Z` (`14.03.2027 23:00 TSİ`, raw grid `2160` 1h bars)
- **Gate B (Sprint 45 Look 2):** `2027-06-12T20:00:00Z` (`12.06.2027 23:00 TSİ`, raw grid `4320` 1h bars)
- **Gate C (NextGen 0.2.0 Final, Zero Interim Looks):** `2027-07-01T00:00:00Z` (`01.07.2027 03:00 TSİ`, raw grid `4344` 1h bars)

## 10-Step Future Execution Sequence
1. Verify actual trusted UTC clock >= gate exclusive end UTC.
2. Verify explicit operator snapshot creation authorization (separate from evaluation authorization).
3. Verify locked protocol identity and SHA-256 checksum (`155f116d...` or `754f970d...`).
4. Verify source operational archive generation consistency (`refresh_manifest.json`).
5. Verify required closed-candle completion without touching open candles.
6. Execute `ObservationRetentionStore.create_snapshot(...)` atomically into write-once content-addressed storage.
7. Verify file-level and manifest SHA-256 checksums.
8. Preserve all missing-hour and duplicate-check disclosures.
9. Copy immutable snapshot to authorized off-host durable backup (zero protected content in logs/dashboards).
10. Keep scientific evaluation blocked until separate explicit operator evaluation authorization passes `evaluate_authorization_gate(...)`.
