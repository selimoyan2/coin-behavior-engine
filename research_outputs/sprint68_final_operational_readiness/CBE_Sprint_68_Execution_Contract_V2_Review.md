# CBE Sprint 68 — Prospective Execution Contract V2 Technical & Governance Review

## 1. Existing Accepted Draft Parameters (Preserved)
- Post-decision bid/ask quote requirement (BUY at `ask`, SELL at `bid`; zero `t+1` open or mid-price fill fallback).
- Explicit separation of observed spread vs additional modeled slippage (`SCENARIO_BASE_COST`: 10 bps commission, 5 bps modeled slippage).
- Causal warmup requirement for Portfolio F (`>= 169` contiguous closed 1h candles = 168 valid hourly returns).

## 2. Identified Substantive Review Items Requiring Operator Approval Before Lock
1. **Exchange Event Timestamp Limitation:** Binance public REST `bookTicker` returns `bidPrice`, `bidQty`, `askPrice`, `askQty` without an exchange event timestamp (`exchange_event_timestamp: null`, `timestamp_quality: LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS`). Operator must approve whether local monotonic receipt timing with bounded clock uncertainty is acceptable or whether a timestamped stream is required.
2. **Additional Slippage vs Observed Spread:** Operator must formally confirm whether the 5 bps modeled slippage in `SCENARIO_BASE_COST` is applied *on top of* observed bid/ask spread (conservative) or replaced by observed spread (`0` bps extra).
3. **Top-of-Book Liquidity Cap (`TOP_OF_BOOK_LIQUIDITY_LIMITATION`):** Current readiness implementation fails closed (`INSUFFICIENT_DISPLAYED_LIQUIDITY`) when requested quantity exceeds displayed top-of-book quantity. Operator must approve fail-closed cancellation vs partial-fill rules.
4. **New Module Binding:** `CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.1.0` (`public_spot_quote_adapter.py`) must be bound in a future approved protocol revision before locking (`PAPER_PROTOCOL_REVISION_REQUIRED`).
