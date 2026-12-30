# CBE Master Sprint 72.1 — Production Release & Activation Command Plan

## Candidate Identity
- **Branch:** `release/sprint72-1-paper-runtime-completion`
- **Runtime Entrypoint:** `python -m coin_behavior_engine.economic_engine.paper_observation_runtime`
- **Scheduler Entrypoint:** `python -m coin_behavior_engine.economic_engine.paper_observation_scheduler`
- **Implementation Manifest SHA-256:** `87ec5e238f9b9f818a48086701789a3f6952146c30caa185aea5ed32c5992ce5` (`20` bound files)
- **Binding-Only Amendment (`DRAFT_V6_1`) SHA-256:** `032919f030389a6cc199d03a29766bfc9a8d0c8bb84345a4eda8b5ae8a639010` (0 substantive rules changed)

## Production Startup & Volume Integration (Zero New Infrastructure)
- **Existing Persistent Volume:** `/app/data/prospective` (SQLite WAL path: `CBE_PAPER_EVENT_STORE_DB=/app/data/prospective/paper_observation.sqlite3`)
- **Default State on Deploy/Restart:** `PAPER_OBSERVATION_INACTIVE` (never auto-activates on container start)
- **Existing Predictive Worker:** `START_WORKER=false` (permanently disabled)
- **Dedicated Paper Scheduler:** Run independently on VPS via lightweight systemd unit or background entrypoint `python -m coin_behavior_engine.economic_engine.paper_observation_scheduler --db /app/data/prospective/paper_observation.sqlite3 --interval-sec 60` ONLY after formal lock & activation.
- **Rollback Target:** `8105a936274663c427f7f29005c19929e66c0ec5` (healthy V17 inactive image).

## Next Authorized Execution Sequence (Single Operator Authorization)
1. Approve `DRAFT_V6_1` (binding-only amendment) and new candidate commit.
2. Fast-forward/merge candidate into `main` and deploy via Coolify.
3. Verify inactive deployment health, Option B isolation, and SQLite WAL mount.
4. Generate formal lock artifact referencing `DRAFT_V6_1` (`032919f030389a6cc199d03a29766bfc9a8d0c8bb84345a4eda8b5ae8a639010`).
5. Run internal one-shot activation & initial allocation, then start dedicated paper scheduler.
6. Verify heartbeat, next 168h review timestamp, and Dashboard V17 active Turkish state.
