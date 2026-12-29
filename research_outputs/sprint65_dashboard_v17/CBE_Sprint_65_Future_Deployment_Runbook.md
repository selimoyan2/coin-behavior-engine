# CBE Dashboard V17 — Future Inactive Deployment & Rollback Runbook

**Current Authorization:** `NOT_AUTHORIZED` (Local & staging review only).

- **Local Startup:** `$env:PYTHONPATH='src'; .venv\Scripts\python.exe -m coin_behavior_engine.web.server --host 127.0.0.1 --port 18065`
- **Health Check:** `GET http://127.0.0.1:18065/health`
- **Dashboard V17 Route:** `http://127.0.0.1:18065/product#economic-platform`
- **Rollback:** Revert `main` to `f1c9f4cf224753caf157761b573745aed36ab3e8` (Dashboard V16) — zero production DB migrations were introduced.
