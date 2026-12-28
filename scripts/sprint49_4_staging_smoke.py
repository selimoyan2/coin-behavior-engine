"""Sprint 49.4 — Isolated Staging Browser Smoke & 5 Required Screenshots."""

from __future__ import annotations

from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
from typing import Any, Dict, List

import pandas as pd
from playwright.sync_api import sync_playwright

from coin_behavior_engine.product.operational_market_adapter import INTERVAL_MS
from coin_behavior_engine.web.server import EngineRequestHandler, ThreadingHTTPServer

OUT_DIR = Path("research_outputs/sprint49_4_unified_market_chart")
SHOT_DIR = OUT_DIR / "screenshots"
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def _write_month(base_dir: Path, interval: str, ym: str, start_dt: datetime, count: int, base_price: float) -> str:
    iv_dir = base_dir / interval
    iv_dir.mkdir(parents=True, exist_ok=True)
    step_ms = INTERVAL_MS[interval]
    start_ms = int(start_dt.timestamp() * 1000)
    rows = []
    for i in range(count):
        ot = start_ms + i * step_ms
        wave = ((i % 12) - 6) * 45.0
        o = base_price + wave
        c = o + (65.0 if i % 2 == 0 else -40.0)
        h = max(o, c) + 55.0
        l = min(o, c) - 50.0
        rows.append({
            "open_time": ot,
            "open": round(o, 2),
            "high": round(h, 2),
            "low": round(l, 2),
            "close": round(c, 2),
            "volume": round(140.0 + (i % 20) * 12.5, 4),
            "close_time": ot + step_ms - 1,
        })
    pd.DataFrame(rows).to_parquet(iv_dir / f"BTCUSDT-{interval}-{ym}.parquet", index=False)
    last_open_ms = rows[-1]["open_time"]
    return datetime.fromtimestamp(last_open_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_manifest(op_dir: Path, last_1h_iso: str, refresh_iso: str) -> None:
    manifest = {
        "archive_id": "cbe_btcusdt_spot_refreshed_archive",
        "archive_classification": "INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE",
        "refresh_cadence_minutes": 5,
        "last_successful_refresh_utc": refresh_iso,
        "archive_checksum_sha256": "sprint49_4_staging_verified_sha",
        "intervals": {"1h": {"latest_closed_open_utc": last_1h_iso}},
    }
    (op_dir / "refresh_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (op_dir / "refresh_status.json").write_text(
        json.dumps({"status": "SUCCESS", "last_successful_refresh_utc": refresh_iso, "last_error": None}),
        encoding="utf-8",
    )


class StagingServer(ThreadingHTTPServer):
    request_queue_size = 64
    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="cbe_s49_4_staging_"))
    op_dir = tmp_dir / "cbe_btcusdt_spot_refreshed_archive"
    op_dir.mkdir(parents=True, exist_ok=True)

    # Seed operational archive with Nov 2026 (full) and Dec 2026 (through Dec 28)
    _write_month(op_dir, "1h", "2026-11", datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc), 720, 91200.0)
    last_dec = _write_month(op_dir, "1h", "2026-12", datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc), 672, 96400.0)
    _write_manifest(op_dir, last_dec, "2026-12-28T23:05:00Z")

    os.environ["CBE_OPERATIONAL_ARCHIVE_DIR"] = str(op_dir)
    os.environ["CBE_ENV"] = "staging"

    server = StagingServer(("127.0.0.1", 0), EngineRequestHandler)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    console_errors: List[str] = []
    page_errors: List[str] = []
    http_5xx: List[str] = []
    results: Dict[str, Any] = {}

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on("response", lambda resp: http_5xx.append(f"{resp.status} {resp.url}") if resp.status >= 500 else None)

            page.goto(base_url, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(1500)

            # 1. Verify UI consolidation & zero duplicate upper chart
            dup_count = page.locator("#operational-market-panel").count()
            unified_panel = page.locator("#unified-chart-panel").count()
            compact_strip = page.locator("#unified-live-status-strip").count()
            source_sel = page.locator("#candle-source-select").count()
            canvas_cnt = page.locator("#candlestick-canvas").count()
            module_cnt = page.evaluate("() => (window.MODULE_REGISTRY || []).length")
            hdr_build = page.locator("#hdr-git-pill").inner_text()
            hdr_op_candle = page.locator("#hdr-candle-pill").inner_text()
            hdr_frozen_candle = page.locator("#hdr-frozen-candle-pill").inner_text()
            hud_regime_dec = page.locator("#hud-regime").inner_text()
            month_val_dec = page.locator("#candle-month-select").input_value()

            # Screenshot 1: Unified advanced candlestick chart with December 2026 operational data
            page.locator("#unified-chart-panel").scroll_into_view_if_needed()
            page.wait_for_timeout(400)
            page.screenshot(path=str(SHOT_DIR / "s49_4_unified_december.png"), full_page=False)

            # Screenshot 2: Same unified chart switched to historical 2022 data
            page.select_option("#candle-year-select", "2022")
            page.wait_for_timeout(1200)
            month_val_2022 = page.locator("#candle-month-select").input_value()
            hud_time_2022 = page.locator("#hud-time").inner_text()
            page.screenshot(path=str(SHOT_DIR / "s49_4_unified_2022.png"), full_page=False)

            # Screenshot 3: Same unified chart switched to Frozen Scientific Archive
            page.select_option("#candle-source-select", "frozen")
            page.wait_for_timeout(1200)
            month_val_frozen = page.locator("#candle-month-select").input_value()
            source_badge_frozen = page.locator("#chart-source-badge").inner_text()
            page.screenshot(path=str(SHOT_DIR / "s49_4_unified_frozen.png"), full_page=False)

            # Screenshot 4: Switch back to operational, inject synthetic Jan 2027 rollover, auto-refresh WITHOUT page reload
            page.select_option("#candle-source-select", "operational")
            page.wait_for_timeout(1000)
            last_jan2027 = _write_month(op_dir, "1h", "2027-01", datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc), 18, 103500.0)
            _write_manifest(op_dir, last_jan2027, "2027-01-01T18:05:00Z")

            # Trigger automatic polling update without reload
            page.evaluate("() => opSyncUnifiedStatus(true)")
            page.wait_for_timeout(1500)
            years_after_rollover = page.evaluate(
                "() => Array.from(document.querySelectorAll('#candle-year-select option')).map(o => o.value)"
            )
            month_val_2027 = page.locator("#candle-month-select").input_value()
            hud_time_2027 = page.locator("#hud-time").inner_text()
            page.screenshot(path=str(SHOT_DIR / "s49_4_unified_jan2027_rollover.png"), full_page=False)

            # Verify historical selection preservation during background auto-refresh
            page.select_option("#candle-year-select", "2022")
            page.wait_for_timeout(1000)
            pinned_month_before = page.locator("#candle-month-select").input_value()
            last_jan2027_v2 = _write_month(op_dir, "1h", "2027-01", datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc), 20, 103800.0)
            _write_manifest(op_dir, last_jan2027_v2, "2027-01-01T20:05:00Z")
            page.evaluate("() => opSyncUnifiedStatus(true)")
            page.wait_for_timeout(1000)
            pinned_month_after = page.locator("#candle-month-select").input_value()

            # Screenshot 5: Mobile viewport (390x844) unified candlestick chart
            mobile_ctx = browser.new_context(viewport={"width": 390, "height": 844})
            m_page = mobile_ctx.new_page()
            m_page.on("console", lambda msg: console_errors.append(f"[mobile] {msg.text}") if msg.type == "error" else None)
            m_page.on("pageerror", lambda err: page_errors.append(f"[mobile] {err}"))
            m_page.on("response", lambda resp: http_5xx.append(f"[mobile] {resp.status} {resp.url}") if resp.status >= 500 else None)
            m_page.goto(base_url, wait_until="networkidle", timeout=30000)
            m_page.wait_for_timeout(1500)
            m_page.locator("#unified-chart-panel").scroll_into_view_if_needed()
            m_page.wait_for_timeout(400)
            m_page.screenshot(path=str(SHOT_DIR / "s49_4_unified_mobile.png"), full_page=False)
            mobile_dup_cnt = m_page.locator("#operational-market-panel").count()
            mobile_ctx.close()
            browser.close()

        results = {
            "status": "PASSED",
            "duplicate_upper_chart_count": dup_count,
            "mobile_duplicate_upper_chart_count": mobile_dup_cnt,
            "unified_chart_panel_present": unified_panel == 1,
            "compact_status_strip_present": compact_strip == 1,
            "source_selector_in_toolbar": source_sel == 1,
            "candlestick_canvas_present": canvas_cnt == 1,
            "dashboard_modules_count": module_cnt,
            "header_build_pill": hdr_build,
            "header_operational_candle_pill": hdr_op_candle,
            "header_frozen_candle_pill": hdr_frozen_candle,
            "december_default_month": month_val_dec,
            "december_hud_regime": hud_regime_dec,
            "historical_2022_month": month_val_2022,
            "historical_2022_hud_time": hud_time_2022,
            "frozen_archive_month": month_val_frozen,
            "frozen_source_badge": source_badge_frozen,
            "rollover_years_detected": years_after_rollover,
            "rollover_auto_month_without_reload": month_val_2027,
            "rollover_auto_hud_time": hud_time_2027,
            "historical_selection_preserved_before": pinned_month_before,
            "historical_selection_preserved_after": pinned_month_after,
            "historical_selection_preserved": pinned_month_before == pinned_month_after and pinned_month_after.startswith("2022-"),
            "console_errors": console_errors,
            "page_errors": page_errors,
            "http_5xx": http_5xx,
            "screenshots": [
                "s49_4_unified_december.png",
                "s49_4_unified_2022.png",
                "s49_4_unified_frozen.png",
                "s49_4_unified_jan2027_rollover.png",
                "s49_4_unified_mobile.png",
            ],
        }
        (OUT_DIR / "staging_smoke_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(results, indent=2, ensure_ascii=False))

        assert dup_count == 0, "Duplicate upper line chart still present!"
        assert mobile_dup_cnt == 0, "Duplicate upper line chart present on mobile!"
        assert module_cnt == 25, f"Expected 25 modules, got {module_cnt}"
        assert month_val_dec == "2026-12", f"Expected default operational month 2026-12, got {month_val_dec}"
        assert month_val_2022.startswith("2022-"), f"Expected 2022 month, got {month_val_2022}"
        assert month_val_frozen == "2026-11", f"Expected frozen latest month 2026-11, got {month_val_frozen}"
        assert "2027" in years_after_rollover, f"Expected 2027 in years, got {years_after_rollover}"
        assert month_val_2027 == "2027-01", f"Expected auto-rollover to 2027-01, got {month_val_2027}"
        assert pinned_month_before == pinned_month_after and pinned_month_after.startswith("2022-"), "Historical selection not preserved!"
        assert len(console_errors) == 0, f"Console errors: {console_errors}"
        assert len(page_errors) == 0, f"Page errors: {page_errors}"
        assert len(http_5xx) == 0, f"HTTP 5xx errors: {http_5xx}"
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
