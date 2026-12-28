"""Isolated local staging browser acceptance & safety smoke runner for Sprint 49 (Dashboard V16)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

os.environ["CBE_ENV"] = "staging"
os.environ["START_WORKER"] = "false"
os.environ["CBE_PROSPECTIVE_OBSERVATION_ENABLED"] = "false"
os.environ["CBE_OPERATOR_API_KEY"] = "sprint49-staging-auth-gate-test"

from coin_behavior_engine.product.navigation_v2 import get_module_registry
from coin_behavior_engine.web.server import EngineRequestHandler, ThreadingHTTPServer

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint49_dashboard_v16"
SHOT_DIR = OUT_DIR / "screenshots"
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def _http_status(url: str, method: str = "GET", body: bytes | None = None) -> int:
    req = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


def run_staging_smoke() -> dict:
    server = ThreadingHTTPServer(("127.0.0.1", 0), EngineRequestHandler)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.3)

    console_errors: list[str] = []
    page_errors: list[str] = []
    network_5xx: list[str] = []
    verified_modules: list[str] = []

    try:
        # 1. Verify all 5 established prohibited live trading routes return HTTP 403
        trading_routes = [
            "/api/v1/product/place-order",
            "/api/v1/product/live-trade",
            "/api/v1/product/order/execute",
            "/api/v1/product/execution/submit",
            "/api/v1/product/btc-timing/order",
        ]
        trading_403 = {r: _http_status(base_url + r, method="POST", body=b"") for r in trading_routes}

        # 2. Verify unauthorized report generation returns HTTP 403 (production mutation guard)
        prev_env = os.environ.get("CBE_ENV", "staging")
        os.environ["CBE_ENV"] = "production"
        try:
            unauth_report = _http_status(
                base_url + "/api/v1/product/research-reports/generate",
                method="POST",
                body=b'{"title":"unauth-test"}',
            )
        finally:
            os.environ["CBE_ENV"] = prev_env

        # 3. Verify read-only research APIs return 200 on GET and 405 on POST
        research_endpoints = [
            "/api/v1/research/model-registry",
            "/api/v1/research/historical-evidence",
            "/api/v1/research/audit-findings",
            "/api/v1/research/prospective-status",
        ]
        research_get = {ep: _http_status(base_url + ep, method="GET") for ep in research_endpoints}
        research_post = {ep: _http_status(base_url + ep, method="POST", body=b"{}") for ep in research_endpoints}

        # 4. Playwright Desktop (1440x900) & Mobile (390x844) smoke across all 25 modules
        reg = get_module_registry()
        module_ids = [m["id"] for m in reg]

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            # Desktop context
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "response",
                lambda resp: network_5xx.append(f"{resp.status} {resp.url}") if resp.status >= 500 else None,
            )

            # 4a. Hydrate & capture Desktop V16 Model Research Center on clean page first
            page.goto(base_url + "/product#model-research-center", wait_until="domcontentloaded", timeout=20000)
            page.evaluate("window.switchTab && window.switchTab('model-research-center')")
            page.wait_for_selector("#v16-ci-panel svg", timeout=15000)
            page.wait_for_selector("#v16-audit-findings-list .v16-badge", timeout=15000)
            mrc_text = page.locator("#module-model-research-center").inner_text()
            page.screenshot(path=str(SHOT_DIR / "v16_desktop_model_research_center.png"), full_page=True)

            # 4b. Capture Desktop V16 Prospective Calendar
            page.evaluate("window.switchTab('prospective-research')")
            page.wait_for_selector("#v16-prospective-cards .v16-card", timeout=15000)
            prosp_text = page.locator("#module-prospective-research").inner_text()
            page.screenshot(path=str(SHOT_DIR / "v16_desktop_prospective_calendar.png"), full_page=False)

            # 4c. Verify all 25 registered modules (23 V15 + 2 V16) switch cleanly
            for mid in module_ids:
                page.evaluate(f"window.switchTab && window.switchTab('{mid}')")
                page.wait_for_timeout(80)
                vis = page.evaluate(
                    f"(() => {{ const el = document.getElementById('module-{mid}'); return !!el && el.classList.contains('active'); }})()"
                )
                if vis:
                    verified_modules.append(mid)
            ctx.close()

            # Mobile context (fresh page straight to V16 deep link)
            mctx = browser.new_context(viewport={"width": 390, "height": 844})
            mpage = mctx.new_page()
            mpage.on("console", lambda msg: console_errors.append(f"[mobile] {msg.text}") if msg.type == "error" else None)
            mpage.on("pageerror", lambda err: page_errors.append(f"[mobile] {err}"))
            mpage.on(
                "response",
                lambda resp: network_5xx.append(f"[mobile] {resp.status} {resp.url}") if resp.status >= 500 else None,
            )
            mpage.goto(base_url + "/product#model-research-center", wait_until="domcontentloaded", timeout=20000)
            mpage.wait_for_selector("#v16-model-registry-grid .v16-model-box", timeout=15000)
            mobile_visible = mpage.locator("#module-model-research-center").is_visible()
            mpage.screenshot(path=str(SHOT_DIR / "v16_mobile_model_research_center.png"), full_page=False)
            mctx.close()
            browser.close()

        result = {
            "staging_url": base_url,
            "total_registered_modules": len(module_ids),
            "verified_modules_count": len(verified_modules),
            "verified_modules": verified_modules,
            "desktop_model_research_has_har_not_established": "HAR_RV_SUPERIORITY_NOT_ESTABLISHED" in mrc_text,
            "desktop_model_research_has_findings": ("S48-F01" in mrc_text and "S48-F02" in mrc_text and "S48-F03" in mrc_text),
            "desktop_prospective_has_draft_label": "Taslak - Başlangıç onayı bekleniyor" in prosp_text,
            "mobile_model_research_visible": mobile_visible,
            "console_errors": console_errors,
            "page_errors": page_errors,
            "network_5xx": network_5xx,
            "live_trading_403": trading_403,
            "all_trading_routes_403": all(v == 403 for v in trading_403.values()),
            "unauthorized_report_generation_status": unauth_report,
            "research_api_get_200": all(v == 200 for v in research_get.values()),
            "research_api_post_405": all(v == 405 for v in research_post.values()),
            "screenshots": [
                "research_outputs/sprint49_dashboard_v16/screenshots/v16_desktop_model_research_center.png",
                "research_outputs/sprint49_dashboard_v16/screenshots/v16_desktop_prospective_calendar.png",
                "research_outputs/sprint49_dashboard_v16/screenshots/v16_mobile_model_research_center.png",
            ],
        }
        return result
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    res = run_staging_smoke()
    (OUT_DIR / "CBE_Sprint_49_Acceptance_Evidence.json").write_text(
        json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
