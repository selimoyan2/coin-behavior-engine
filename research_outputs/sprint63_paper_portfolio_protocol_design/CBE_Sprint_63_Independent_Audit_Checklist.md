# CBE Sprint 64 — Independent Economic Architecture Audit Checklist

1. Accounting integrity (Decimal conservation, no double-counted fees, no negative cash/oversell).
2. Execution causality (t -> t+1 open, no stale fills, gap cancellation).
3. Cross-asset data alignment (42,717 common bars, 1 preserved gap, zero synthetic repair).
4. Strategy implementation parity (`P0 == R50 == B5`; `P4` exact inverse-vol verification).
5. Portfolio & evidence registry integrity (`CBE-ECONOMIC-EVIDENCE-REGISTRY-1.0.0`, 18 entries).
6. Retrospective vs prospective evidence classification truthfulness.
7. Statistical validity & 180-day power limitations.
8. Draft observation protocol completeness (`CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V1`).
9. Protected scientific data isolation & cross-protocol contamination review.
10. Append-only event persistence, idempotency, hash-chain & restart recovery.
11. Real trading prohibition & fail-closed 11-condition activation gate.
12. Multi-asset operational collector readiness (`ETHUSDT`, `SOLUSDT`, `BNBUSDT` currently missing).
13. Dashboard V17 TR contract truthfulness (pre-start nulls, no backtest-as-live confusion).
14. Governance backup dependency (`CBE_GOV_BACKUP_DEST`, `CBE_GOV_BACKUP_KEY_ID`) & storage durability.
