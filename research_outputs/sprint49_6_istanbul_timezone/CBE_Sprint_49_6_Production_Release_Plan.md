# COIN BEHAVIOR ENGINE — BOUNDED PRODUCTION RELEASE PLAN (SPRINT 49.7 — PENDING OPERATOR APPROVAL)

> **Status:** `NOT_AUTHORIZED / STRICTLY_NOT_DEPLOYED`  
> This document outlines the controlled release steps for Sprint 49.7 only after explicit operator authorization.

## 1. Pre-Deployment Gates
1. Verify `origin/main` remains `992a85ab8f80d0334c83589901493d9673f541a7` and `feature/sprint49-6-istanbul-timezone` fast-forwards cleanly.
2. Verify `CBE-0.7.0` canonical freeze (`29/29`), `START_WORKER=false`, `CBE_PROSPECTIVE_OBSERVATION_ENABLED=false`, and `:ro` operational archive mount.
3. Verify Linux container includes system `tzdata` for `zoneinfo.ZoneInfo("Europe/Istanbul")`.

## 2. Deployment & Post-Deployment Acceptance
1. Merge `feature/sprint49-6-istanbul-timezone` into `main` (fast-forward) and trigger one controlled Coolify deployment (`6t63aehpaw0cw1bbt4zcm09g`).
2. Verify `https://coin.ozelweb.com.tr` live runtime build SHA, default `Europe/Istanbul` display, live clock without 1s polling, operational status strip in `TSİ`, `UTC` switch + persistence, `0` duplicate charts, `25/25` modules, and `0` console/5xx errors.
3. Rollback plan: redeploy previous verified image (`992a85ab`) if any critical acceptance gate fails.
