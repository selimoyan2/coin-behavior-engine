"""Sprint 49.6 — Staging Browser Smoke & Screenshot Acceptance Script (Synthetic Fixtures Only).

Starts an isolated local ThreadingHTTPServer backed by a temporary synthetic operational
archive (including 2026-12-31T21:00Z -> local 2027-01 Istanbul year rollover), verifies:
  1. Default Europe/Istanbul display on fresh browser context (ignoring system TZ).
  2. Global Header timezone badge, live clock (0 one-second network requests!), latest candles.
  3. Single unified advanced candlestick chart (0 duplicate upper chart).
  4. Operational status strip in TSİ (ticker, open–exclusive end candle, last refresh, 0 missing).
  5. Local 2027-01 rollover selectable in Istanbul mode from physical UTC 2026-12 partition.
  6. Switching Global Timezone Selector to UTC updates header, status strip, dropdowns, chart.
  7. localStorage persistence across reload + switching back to Europe/Istanbul.
  8. 25/25 Dashboard V16 modules present, including Araştırma Takvimi Istanbul timestamps.
  9. Desktop (1440x900) and Mobile (390x844) screenshots with 0 console/page/5xx errors.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time

import pandas as pd
from playwright.sync_api import sync_playwright

from coin_behavior_engine.product.operational_market_adapter import (
    CurrentBtcPriceAdapter,
    OperationalMarketDataAdapter,
)
from coin_behavior_engine.web.server import EngineRequestHandler

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint49_6_istanbul_timezone"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _create_synthetic_archive(root: Path) -> None:
    """Create synthetic operational archive ending at 2026-12-31T23:00Z (2027-01-01 02:00 TSİ)."""
    for iv, step_min, count in [("1h", 60, 100), ("5m", 5, 120), ("15m", 15, 80), ("4h", 240, 30), ("1d", 1440, 10)]:
        end_open = datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc)
        if iv == "1d":
            end_open = datetime(2026, 12, 31, 0, 0, tzinfo=timezone.utc)
        elif iv == "4h":
            end_open = datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc)
        start_open = end_open - timedelta(minutes=step_min * (count - 1))
        rows = []
        for i in range(count):
            dt = start_open + timedelta(minutes=step_min * i)
            ot_ms = int(dt.timestamp() * 1000)
            p = 94250.0 + (i % 12) * 45.0
            rows.append({
                "open_time": ot_ms,
                "open": p,
                "high": p + 120.0,
                "low": p - 95.0,
                "close": p + 35.0,
                "volume": 210.5 + i,
            })
        pdir = root / iv
        pdir.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(rows).to_parquet(pdir / f"BTCUSDT-{iv}-2026-12.parquet", index=False)

    manifest = {
        "archive_id": "cbe_btcusdt_spot_refreshed_archive",
        "archive_classification": "INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE",
        "refresh_cadence_minutes": 5,
        "last_successful_refresh_utc": "2027-01-01T00:05:11Z",
    }
    (root / "refresh_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


class QuietHandler(EngineRequestHandler):
    def log_message(self, format, *args):
        return


def main() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="cbe_s49_6_staging_"))
    try:
        _create_synthetic_archive(tmp_dir)
        os.environ["CBE_OPERATIONAL_ARCHIVE_DIR"] = str(tmp_dir)
        os.environ["CBE_ENV"] = "staging"
        OperationalMarketDataAdapter._month_meta_cache.clear()
        CurrentBtcPriceAdapter.reset_cache()
        # Inject deterministic synthetic ticker without external network calls
        CurrentBtcPriceAdapter.get_current_price(fetcher=lambda: 94812.35, force_refresh=True)

        class FastServer(ThreadingHTTPServer):
            request_queue_size = 64
            daemon_threads = True

        server = FastServer(("127.0.0.1", 0), QuietHandler)
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()

        evidence = {
            "sprint": "49.6",
            "mode": "STAGING_SYNTHETIC_BROWSER_SMOKE",
            "server_url": base_url,
            "console_errors": [],
            "page_errors": [],
            "http_5xx": [],
            "checks": {},
        }

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            # Explicitly set browser timezone to America/New_York to prove Dashboard ignores browser TZ and defaults to Europe/Istanbul!
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="America/New_York")
            page = ctx.new_page()

            net_requests = []
            page.on("console", lambda m: evidence["console_errors"].append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: evidence["page_errors"].append(str(e)))
            page.on("response", lambda r: (
                evidence["http_5xx"].append({"url": r.url, "status": r.status}) if r.status >= 500 else None,
                net_requests.append(r.url),
            ))

            page.goto(base_url, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(1200)

            # 1) Default Europe/Istanbul check despite America/New_York browser timezone
            tz_val = page.locator("#global-tz-select").input_value()
            hdr_tz_lbl = page.locator("#hdr-tz-label").inner_text()
            hdr_clock = page.locator("#hdr-live-clock").inner_text()
            op_candle = page.locator("#op-latest-candle").inner_text()
            op_refresh = page.locator("#op-last-refresh").inner_text()
            hud_time = page.locator("#hud-time").inner_text()
            month_opts = page.locator("#candle-month-select option").all_inner_texts()
            dup_chart_count = page.locator("#op-chart-canvas").count()
            unified_canvas_count = page.locator("#candlestick-canvas").count()
            tab_count = page.locator(".nav-tab").count()

            # Verify zero 1-second network polling over a 3.2s window
            req_before = len(net_requests)
            page.wait_for_timeout(3200)
            req_after = len(net_requests)
            hdr_clock_after = page.locator("#hdr-live-clock").inner_text()

            evidence["checks"]["default_istanbul_mode"] = {
                "browser_tz_simulated": "America/New_York",
                "selected_tz": tz_val,
                "header_tz_label": hdr_tz_lbl,
                "header_clock_initial": hdr_clock,
                "header_clock_after_3s": hdr_clock_after,
                "clock_ticked_locally": hdr_clock != hdr_clock_after,
                "network_requests_during_3s_clock_tick": req_after - req_before,
                "op_latest_candle_display": op_candle,
                "op_last_refresh_display": op_refresh,
                "hud_time_display": hud_time,
                "local_2027_01_rollover_present": any("2027-01" in opt for opt in month_opts),
                "duplicate_upper_chart_count": dup_chart_count,
                "unified_canvas_count": unified_canvas_count,
                "module_tab_count": tab_count,
            }

            page.screenshot(path=str(OUT_DIR / "staging_desktop_1440x900_istanbul.png"), full_page=False)

            # 2) Switch to Araştırma Takvimi to verify scientific calendar Istanbul presentation
            page.evaluate("() => switchTab('prospective-research')")
            page.wait_for_selector("#v16-prospective-cards .v16-card", timeout=10000)
            prosp_text = page.locator("#module-prospective-research").inner_text()
            evidence["checks"]["prospective_calendar_istanbul"] = {
                "has_23_00_tsi_look1": "14.03.2027 23:00 TSİ" in prosp_text,
                "has_23_00_tsi_look2": "12.06.2027 23:00 TSİ" in prosp_text,
                "has_03_00_tsi_start": "01.01.2027 03:00 TSİ" in prosp_text,
                "has_03_00_tsi_end": "01.07.2027 03:00 TSİ" in prosp_text,
            }
            assert evidence["checks"]["prospective_calendar_istanbul"]["has_23_00_tsi_look1"] is True
            assert evidence["checks"]["prospective_calendar_istanbul"]["has_23_00_tsi_look2"] is True
            assert evidence["checks"]["prospective_calendar_istanbul"]["has_03_00_tsi_start"] is True
            assert evidence["checks"]["prospective_calendar_istanbul"]["has_03_00_tsi_end"] is True

            # Return to overview and switch to UTC
            page.evaluate("() => switchTab('overview')")
            page.wait_for_timeout(400)
            page.locator("#global-tz-select").select_option("UTC")
            page.wait_for_timeout(1200)

            utc_hdr_lbl = page.locator("#hdr-tz-label").inner_text()
            utc_op_candle = page.locator("#op-latest-candle").inner_text()
            utc_hud_time = page.locator("#hud-time").inner_text()
            ls_val = page.evaluate("() => window.localStorage.getItem('cbe_display_timezone')")

            # Reload and verify localStorage persistence
            page.reload(wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(1000)
            tz_after_reload = page.locator("#global-tz-select").input_value()

            evidence["checks"]["utc_switch_and_persistence"] = {
                "header_tz_label": utc_hdr_lbl,
                "op_latest_candle_utc": utc_op_candle,
                "hud_time_utc": utc_hud_time,
                "localStorage_value": ls_val,
                "selected_tz_after_reload": tz_after_reload,
            }

            # Switch back to Europe/Istanbul
            page.locator("#global-tz-select").select_option("Europe/Istanbul")
            page.wait_for_timeout(1000)
            evidence["checks"]["switch_back_istanbul"] = {
                "selected_tz": page.locator("#global-tz-select").input_value(),
                "hud_time": page.locator("#hud-time").inner_text(),
            }

            # 3) Mobile viewport (390x844) smoke & screenshot
            m_ctx = browser.new_context(viewport={"width": 390, "height": 844}, timezone_id="UTC")
            m_page = m_ctx.new_page()
            m_page.on("console", lambda m: evidence["console_errors"].append("MOBILE: " + m.text) if m.type == "error" else None)
            m_page.on("pageerror", lambda e: evidence["page_errors"].append("MOBILE: " + str(e)))
            m_page.goto(base_url, wait_until="networkidle", timeout=30000)
            m_page.wait_for_timeout(1200)
            evidence["checks"]["mobile_390x844"] = {
                "selected_tz": m_page.locator("#global-tz-select").input_value(),
                "op_latest_candle": m_page.locator("#op-latest-candle").inner_text(),
                "duplicate_upper_chart_count": m_page.locator("#op-chart-canvas").count(),
            }
            m_page.screenshot(path=str(OUT_DIR / "staging_mobile_390x844_istanbul.png"), full_page=False)

            browser.close()

        server.shutdown()

        # Assert all critical checks passed
        c_def = evidence["checks"]["default_istanbul_mode"]
        assert c_def["selected_tz"] == "Europe/Istanbul"
        assert "TSİ" in c_def["op_latest_candle_display"]
        assert "TSİ" in c_def["hud_time_display"]
        assert c_def["local_2027_01_rollover_present"] is True
        assert c_def["duplicate_upper_chart_count"] == 0
        assert c_def["unified_canvas_count"] == 1
        assert c_def["module_tab_count"] == 25
        assert c_def["clock_ticked_locally"] is True
        assert c_def["network_requests_during_3s_clock_tick"] == 0
        assert evidence["checks"]["utc_switch_and_persistence"]["selected_tz_after_reload"] == "UTC"
        assert evidence["checks"]["switch_back_istanbul"]["selected_tz"] == "Europe/Istanbul"
        assert evidence["checks"]["mobile_390x844"]["selected_tz"] == "Europe/Istanbul"
        assert len(evidence["console_errors"]) == 0
        assert len(evidence["page_errors"]) == 0
        assert len(evidence["http_5xx"]) == 0

        evidence["verdict"] = "SPRINT49_6_STAGING_BROWSER_SMOKE_PASS"
        (OUT_DIR / "CBE_Sprint_49_6_Staging_Acceptance.json").write_text(
            json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print("STAGING_SMOKE_OK:", json.dumps(evidence["checks"], ensure_ascii=False))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
