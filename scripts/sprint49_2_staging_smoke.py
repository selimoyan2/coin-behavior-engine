"""Isolated Sprint 49.2 staging smoke with synthetic Nov-Dec-Jan rollover fixture & 3 screenshots."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import time
import urllib.error
import urllib.request

import pandas as pd
from playwright.sync_api import sync_playwright

os.environ["CBE_ENV"] = "staging"
os.environ["START_WORKER"] = "false"
os.environ["CBE_PROSPECTIVE_OBSERVATION_ENABLED"] = "false"

from coin_behavior_engine.product.navigation_v2 import get_module_registry
from coin_behavior_engine.product.operational_market_adapter import CurrentBtcPriceAdapter
from coin_behavior_engine.web.server import EngineRequestHandler, ThreadingHTTPServer

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint49_2_live_market_integration"
SHOT_DIR = OUT_DIR / "screenshots"
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def _write_month(arch: Path, interval: str, ym: str, count: int, start_iso: str) -> None:
    step_ms = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}[interval]
    t0 = int(pd.Timestamp(start_iso).timestamp() * 1000)
    rows = []
    for i in range(count):
        p = 88500.0 + (i % 48) * 35.0 + (i * 2.5)
        rows.append({
            "open_time": t0 + i * step_ms,
            "open": p,
            "high": p + 40.0,
            "low": p - 35.0,
            "close": p + 12.0,
            "volume": 100.0 + (i % 30),
        })
    d = arch / interval
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(d / f"BTCUSDT-{interval}-{ym}.parquet", index=False)


def _http_status(url: str, method: str = "GET", body: bytes | None = None) -> int:
    req = urllib.request.Request(url, data=body, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def run_smoke() -> dict:
    with tempfile.TemporaryDirectory(prefix="cbe_s49_2_staging_") as td:
        arch = Path(td) / "cbe_btcusdt_spot_refreshed_archive"
        _write_month(arch, "1h", "2026-11", 720, "2026-11-01T00:00:00Z")
        _write_month(arch, "1h", "2026-12", 744, "2026-12-01T00:00:00Z")
        _write_month(arch, "1h", "2027-01", 36, "2027-01-01T00:00:00Z")
        _write_month(arch, "5m", "2027-01", 24, "2027-01-01T00:00:00Z")
        (arch / "archive_manifest.json").write_text(
            json.dumps({
                "archive_id": "cbe_btcusdt_spot_refreshed_archive",
                "cadence_minutes": 5,
                "last_successful_refresh_utc": "2027-01-02T11:05:00Z",
                "last_error": None,
                "archive_checksum_sha256": "staging-rollover-verified",
            }),
            encoding="utf-8",
        )
        os.environ["CBE_OPERATIONAL_ARCHIVE_DIR"] = str(arch)
        CurrentBtcPriceAdapter.reset_cache()

        class StagingServer(ThreadingHTTPServer):
            request_queue_size = 64
            daemon_threads = True

        server = StagingServer(("127.0.0.1", 0), EngineRequestHandler)
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        time.sleep(0.25)

        console_errors: list[str] = []
        page_errors: list[str] = []
        network_5xx: list[str] = []
        verified_modules: list[str] = []

        try:
            trading_routes = [
                "/api/v1/product/place-order",
                "/api/v1/product/live-trade",
                "/api/v1/product/order/execute",
                "/api/v1/product/execution/submit",
                "/api/v1/product/btc-timing/order",
            ]
            trading_403 = {r: _http_status(base_url + r, "POST", b"") for r in trading_routes}

            module_ids = [m["id"] for m in get_module_registry()]

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))
                page.on("response", lambda r: network_5xx.append(f"{r.status} {r.url}") if r.status >= 500 else None)

                page.goto(base_url + "/product", wait_until="domcontentloaded", timeout=25000)
                page.wait_for_selector("#op-chart-svg svg", timeout=15000)

                # 1. Operational Archive default (2027-01 selected, 2027 & 2026 years present)
                years_opts = page.locator("#op-year-select option").all_inner_texts()
                month_val_1 = page.locator("#op-month-select").input_value()
                chart_meta_1 = page.locator("#op-chart-meta").inner_text()
                page.screenshot(path=str(SHOT_DIR / "s49_2_operational_archive.png"), full_page=False)

                # 2. Switch year to 2026 and verify 2026-12 appears dynamically
                page.select_option("#op-year-select", "2026")
                page.wait_for_timeout(400)
                dec_opts = page.locator("#op-month-select option").all_inner_texts()
                dec_present = any("2026-12" in x for x in dec_opts)
                page.screenshot(path=str(SHOT_DIR / "s49_2_dynamic_year_month_rollover.png"), full_page=False)

                # 3. Click "Güncel Veriye Git" and simulate new candle arriving -> auto refresh updates chart
                page.click("#op-go-latest-btn")
                page.wait_for_timeout(400)
                _write_month(arch, "1h", "2027-01", 38, "2027-01-01T00:00:00Z")
                page.evaluate("window.opRefreshStatus && window.opRefreshStatus(true)")
                page.wait_for_timeout(500)
                chart_meta_after_auto = page.locator("#op-chart-meta").inner_text()
                auto_refresh_detected_new_candle = "2027-01-02T13:00:00Z" in chart_meta_after_auto

                # 4. Switch to Frozen Scientific Archive
                page.select_option("#op-data-source-select", "frozen")
                page.wait_for_timeout(700)
                frozen_ds_text = page.locator("#op-dataset-id").inner_text()
                page.screenshot(path=str(SHOT_DIR / "s49_2_frozen_scientific_archive.png"), full_page=False)

                # 5. Verify all 25 modules
                for mid in module_ids:
                    page.evaluate(f"window.switchTab && window.switchTab('{mid}')")
                    page.wait_for_timeout(80)
                    vis = page.evaluate(
                        f"(() => {{ const el = document.getElementById('module-{mid}'); return !!el && el.classList.contains('active'); }})()"
                    )
                    if vis:
                        verified_modules.append(mid)
                ctx.close()

                # 6. Mobile 390x844 chart visibility
                mctx = browser.new_context(viewport={"width": 390, "height": 844})
                mpage = mctx.new_page()
                mpage.on("console", lambda m: console_errors.append(f"[mobile] {m.text}") if m.type == "error" else None)
                mpage.on("pageerror", lambda e: page_errors.append(f"[mobile] {e}"))
                mpage.goto(base_url + "/product", wait_until="domcontentloaded", timeout=25000)
                mpage.wait_for_selector("#op-chart-svg svg", timeout=15000)
                mobile_chart_ok = mpage.locator("#op-chart-svg svg").is_visible()
                mctx.close()
                browser.close()

            return {
                "years_detected": years_opts,
                "default_latest_month": month_val_1,
                "december_2026_present": dec_present,
                "january_2027_rollover_present": "2027" in years_opts and month_val_1 == "2027-01",
                "auto_refresh_detected_new_candle": auto_refresh_detected_new_candle,
                "frozen_archive_dataset_displayed": "cbe-manifest-v2-73a6212acca3" in frozen_ds_text,
                "regime_safety_label_displayed": "Rejim bilgisi mevcut değil" in chart_meta_1,
                "verified_modules_count": len(verified_modules),
                "total_modules": len(module_ids),
                "mobile_chart_visible": mobile_chart_ok,
                "console_errors": console_errors,
                "page_errors": page_errors,
                "network_5xx": network_5xx,
                "live_trading_403": trading_403,
                "all_trading_routes_403": all(v == 403 for v in trading_403.values()),
                "screenshots": [
                    "research_outputs/sprint49_2_live_market_integration/screenshots/s49_2_operational_archive.png",
                    "research_outputs/sprint49_2_live_market_integration/screenshots/s49_2_dynamic_year_month_rollover.png",
                    "research_outputs/sprint49_2_live_market_integration/screenshots/s49_2_frozen_scientific_archive.png",
                ],
            }
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    res = run_smoke()
    (OUT_DIR / "CBE_Sprint_49_2_Acceptance_Evidence.json").write_text(
        json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
