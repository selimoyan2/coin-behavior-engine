# CBE Sprint 66 — Controlled Inactive Dashboard V17 Deployment Runbook

> **Status:** `NOT_EXECUTED_AWAITING_OPERATOR_AUTHORIZATION` (`GATE_DEPLOY_V17 = NOT_GRANTED`)

## Mandatory Pre-Deployment Gates
1. Obtain explicit written operator authorization for `GATE_DEPLOY_V17` (and `main` branch merge if Coolify deploys from `main`).
2. Confirm rollback target `main` SHA `f1c9f4cf224753caf157761b573745aed36ab3e8` (Dashboard V16) and Coolify app `6t63aehpaw0cw1bbt4zcm09g`.
3. Verify all safety environment variables remain disabled in Coolify:
   - `START_WORKER=false`
   - `CBE_PROSPECTIVE_OBSERVATION_ENABLED=false`
   - Zero private exchange API keys or trading credentials.
4. Confirm `.dockerignore` excludes `tests/`, `research_outputs/*/screenshots/`, `*.sqlite*`, `*.db*`, and `data/prospective/`.

## Controlled Release Steps (Execute ONLY after `GATE_DEPLOY_V17` is granted)
1. Merge verified release candidate commit into `main` (explicitly authorized fast-forward or controlled merge).
2. Trigger one planned Coolify deployment for `6t63aehpaw0cw1bbt4zcm09g`.
3. Verify `GET https://coin.ozelweb.com.tr/health` -> `status=healthy`, `model_version=CBE-0.7.0`, `freeze_verified=true`, `worker_status=DISABLED`.
4. Verify all 11 `GET /api/economic/v1/*` endpoints return HTTP 200 with `observation_active=false`, `protocol_locked=false`, `actual_paper_transaction_count=0`, and all 6 portfolio balances `null`.
5. Verify `POST/PATCH/DELETE /api/economic/v1/status` return HTTP 403.
6. Perform live Playwright inspection of `https://coin.ozelweb.com.tr/product#economic-platform` across `1440x900`, `1280x800`, and `390x844`.
