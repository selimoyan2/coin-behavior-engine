# CBE Sprint 69 — Timestamped Public Spot Quote Source Investigation

- **Selected Same-Venue Public Source:** Binance Spot Official Market-Data-Only WebSocket Diff. Depth Stream (`wss://data-stream.binance.vision/ws/<symbol>@depth@100ms`) synchronized with REST Depth Snapshot (`https://data-api.binance.vision/api/v3/depth?symbol=<SYM>&limit=20`) and REST Server Time (`https://data-api.binance.vision/api/v3/time`).
- **Official Documentation:** https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams#diff-depth-stream (accessed `2026-12-29`).
- **Why Eligible:** `data-stream.binance.vision` is public market-data-only (no user data streams, no private auth, no trading). Every `depthUpdate` event includes matching-engine Event Time `E` (int64 ms), first/final update IDs (`U`, `u`) for strict sequence-gap rejection, and displayed bid/ask prices & quantities (`b`, `a`).
- **Rejected Alternatives:** REST `bookTicker` (no exchange event timestamp `E`), trade streams (trade prices are not bid/ask quotes), futures/perpetual endpoints (wrong market type).
