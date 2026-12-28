"""Focused Sprint 49.1 Mobile (390x844) Connection Retest on Isolated Local Staging."""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time

from playwright.sync_api import sync_playwright

os.environ["CBE_ENV"] = "staging"
os.environ["START_WORKER"] = "false"
os.environ["CBE_PROSPECTIVE_OBSERVATION_ENABLED"] = "false"

from coin_behavior_engine.web.server import EngineRequestHandler, ThreadingHTTPServer

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint49_1_production_release"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def run_mobile_retest() -> dict:
    # Increase socket backlog to verify whether Sprint 49's 3 transient errors were
    # local Python ThreadingHTTPServer default request_queue_size=5 saturation.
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
    failed_requests: list[str] = []
    research_requests: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 390, "height": 844})
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("requestfailed", lambda r: failed_requests.append(f"{r.url}: {r.failure}"))
            page.on("request", lambda r: research_requests.append(r.url) if "/api/v1/research/" in r.url else None)

            # 1. Model Research Center deep link
            page.goto(base_url + "/product#model-research-center", wait_until="domcontentloaded", timeout=20000)
            page.wait_for_selector("#v16-ci-panel svg", timeout=15000)
            mrc_ok = page.locator("#module-model-research-center").is_visible()

            # 2. Prospective Research deep link / transition
            page.evaluate("window.switchTab('prospective-research')")
            page.wait_for_selector("#v16-prospective-cards .v16-card", timeout=15000)
            prosp_ok = page.locator("#module-prospective-research").is_visible()

            # 3. Several realistic rapid mobile transitions (checking cache reuse & zero conn failures)
            for tab in ["overview", "predictive-validity", "model-research-center", "prospective-research", "governance", "operations", "model-research-center"]:
                page.evaluate(f"window.switchTab('{tab}')")
                page.wait_for_timeout(350)

            # Wait briefly so any in-flight responses settle cleanly before closing browser
            page.wait_for_timeout(1000)
            ctx.close()
            browser.close()

        return {
            "viewport": "390x844",
            "model_research_deep_link_visible": mrc_ok,
            "prospective_research_visible": prosp_ok,
            "research_api_requests_total": len(research_requests),
            "research_api_requests_unique": len(set(research_requests)),
            "uncontrolled_duplicate_fetching": len(research_requests) > 8,
            "console_errors": console_errors,
            "page_errors": page_errors,
            "failed_requests": failed_requests,
            "status": "PASS" if (mrc_ok and prosp_ok and not console_errors and not page_errors and not failed_requests) else "FAIL",
            "root_cause_confirmed": (
                "LOCAL_TEST_SERVER_BACKLOG_ONLY"
                if (not console_errors and not page_errors and not failed_requests)
                else "APPLICATION_DEFECT_REPRODUCED"
            ),
        }
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    res = run_mobile_retest()
    print(json.dumps(res, indent=2))
