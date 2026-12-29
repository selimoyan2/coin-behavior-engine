# CBE Sprint 68 — Observation Protocol Completeness & Statistical Power Review

- **180-Day Duration & Statistical Power Limitation:** Over 180 calendar days with a 168-hour (weekly) review cadence, there are only ~25 weekly rebalancing opportunities. Correlated hourly/daily observations MUST NOT be treated as independent trials. Therefore, 180 days provides an operational & out-of-sample sanity check, NOT guaranteed statistical power to detect small risk-adjusted return differences.
- **Substantive Pre-Lock Items (`PAPER_PROTOCOL_REVISION_REQUIRED`):**
  1. Formal operator ruling on `LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS` quote timestamp quality.
  2. Formal ruling on whether 5 bps modeled slippage is additive to observed bid/ask spread.
  3. Formal approval of fail-closed `INSUFFICIENT_DISPLAYED_LIQUIDITY` policy.
  4. Cryptographic binding of `public_spot_quote_adapter.py` and `multi_asset_collector_job.py` in a future `DRAFT_V3` / approved addendum before locking.
