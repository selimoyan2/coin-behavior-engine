"""Master Sprint 70 — Live Production Acceptance (HTTPS API + Option B Guard + Playwright 1440x900 & 390x844)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint70_final_inactive_release"
SHOT_DIR = OUT_DIR / "screenshots"
PROD_URL = "https://coin.ozelweb.com.tr"
EXPECTED_SHA = "8105a936274663c427f7f29005c19929e66c0ec5"


def _req(path: str, method: str = "GET") -> tuple[int, object]:
    data = b"{}" if method != "GET" else None
    headers = {"User-Agent": "CBE-Sprint70-ProdAcceptance/1.0"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(PROD_URL + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        return e.code, None


def main() -> None:
    t0 = time.perf_counter()
    SHOT_DIR.mkdir(parents=True, exist_ok=True)

    st_h, health = _req("/health")
    st_b, build = _req("/api/v1/product/runtime-build")
    assert st_h == 200 and health["status"] == "healthy" and health["freeze_verified"] is True and health["worker_status"] == "DISABLED"
    assert st_b == 200 and build["actual_runtime_source_commit"] == EXPECTED_SHA

    econ_eps = [
        "/api/economic/v1/status", "/api/economic/v1/portfolios",
        "/api/economic/v1/portfolios/PORTFOLIO_A_CASH_CONTROL", "/api/economic/v1/transactions",
        "/api/economic/v1/performance", "/api/economic/v1/risk", "/api/economic/v1/costs",
        "/api/economic/v1/evidence", "/api/economic/v1/protocol",
        "/api/economic/v1/data-readiness", "/api/economic/v1/activation-readiness",
    ]
    econ_data = {}
    for ep in econ_eps:
        code, body = _req(ep)
        assert code == 200, f"{ep} -> {code}"
        econ_data[ep] = body

    # Verify Option B server-side visibility enforcement & inactive state in live production
    st_ep = econ_data["/api/economic/v1/status"]
    pf_ep = econ_data["/api/economic/v1/performance"]
    assert st_ep["visibility_policy"] == "OPTION_B_OPERATIONAL_ONLY_PERFORMANCE_RESTRICTED"
    assert st_ep["restricted_performance_transmitted"] is False
    assert pf_ep["restricted_performance_transmitted"] is False
    assert st_ep["approved_execution_parameters_count"] == 17
    assert st_ep["p1_order_book_sync_remediated"] is True
    assert st_ep["observation_active"] is False and st_ep["protocol_locked"] is False
    assert all(p["current_equity_usdt"] is None for p in econ_data["/api/economic/v1/portfolios"]["portfolios"])
    assert econ_data["/api/economic/v1/transactions"]["transactions"] == []

    # Verify 403 mutations & 403 trading routes
    for m in ("POST", "PATCH", "DELETE"):
        assert _req("/api/economic/v1/status", method=m)[0] == 403
    for tp in ("/api/v1/product/place-order", "/api/v1/product/live-trade", "/api/v1/product/order/execute", "/api/v1/product/trade/live", "/api/v1/product/execution/submit"):
        assert _req(tp)[0] == 403

    # Targeted Playwright browser acceptance (1440x900 & 390x844)
    console_errors = []
    api_errors = []
    views_ok = []
    shots = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(str(e)))
        page.on("response", lambda r: api_errors.append((r.url, r.status)) if ("/api/economic/v1/" in r.url and r.status >= 400) else None)

        page.goto(f"{PROD_URL}/product#economic-platform", wait_until="networkidle", timeout=30000)
        page.wait_for_selector("#econ-v17-content .econ-kpi", timeout=15000)
        for vid in ("overview", "portfolios", "transactions", "allocation", "risk", "performance", "costs", "protocol", "evidence", "readiness"):
            page.click(f'button[data-econ-view="{vid}"]')
            page.wait_for_timeout(200)
            assert len(page.locator("#econ-v17-content").inner_text().strip()) > 30
            views_ok.append(vid)
            if vid in ("overview", "readiness"):
                fn = f"prod_s70_1440x900_{vid}.png"
                page.screenshot(path=str(SHOT_DIR / fn), full_page=False)
                shots.append(f"screenshots/{fn}")

        page.set_viewport_size({"width": 390, "height": 844})
        page.click('button[data-econ-view="overview"]')
        page.wait_for_selector("#econ-v17-content .econ-kpi", timeout=15000)
        fn_m = "prod_s70_390x844_overview.png"
        page.screenshot(path=str(SHOT_DIR / fn_m), full_page=False)
        shots.append(f"screenshots/{fn_m}")
        browser.close()

    assert len(views_ok) == 10 and len(console_errors) == 0 and len(api_errors) == 0

    dr = econ_data["/api/economic/v1/data-readiness"]
    report = {
        "verified_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "SPRINT70_CONTROLLED_INACTIVE_PRODUCTION_RELEASE_ACCEPTED",
        "production_url": PROD_URL,
        "coolify_application_uuid": "6t63aehpaw0cw1bbt4zcm09g",
        "coolify_deployment_uuid": "kxj9x52dqjpp3btb33d9ducr",
        "container_id": "05b87292ba6c",
        "deployed_sha": EXPECTED_SHA,
        "actual_runtime_sha": build["actual_runtime_source_commit"],
        "runtime_parity": build["actual_runtime_source_commit"] == EXPECTED_SHA,
        "health_status": health["status"],
        "freeze_verified": health["freeze_verified"],
        "worker_status": health["worker_status"],
        "option_b_production_visibility_policy": st_ep["visibility_policy"],
        "restricted_performance_transmitted": False,
        "economic_api_endpoints_passed": "11/11",
        "mutation_403_passed": "3/3",
        "trading_prohibition_403_passed": "5/5",
        "browser_views_verified": "10/10",
        "browser_viewports": ["1440x900", "390x844"],
        "console_errors": 0,
        "api_errors": 0,
        "screenshots": shots,
        "current_common_hourly_candles": dr.get("common_contiguous_candle_count"),
        "current_warmup_status": dr.get("warmup_status"),
        "rollback_identity": "cbe-rollback:sprint70-pre-eb5690ef",
        "rollback_executed": False,
    }
    (OUT_DIR / "CBE_Sprint_70_Production_Release_Report.json").write_bytes((json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    # Recompute self-excluding SHA-256 manifest
    manifest_files = {}
    for fp in sorted(OUT_DIR.rglob("*")):
        if fp.is_file() and fp.name != "CBE_Sprint_70_SHA256_Artifact_Manifest.json":
            manifest_files[fp.relative_to(OUT_DIR).as_posix()] = hashlib.sha256(fp.read_bytes()).hexdigest()
    man_p = OUT_DIR / "CBE_Sprint_70_SHA256_Artifact_Manifest.json"
    man_p.write_bytes((json.dumps({
        "sprint": "MASTER_SPRINT_70",
        "manifest_excludes_self": True,
        "generated_at_utc": report["verified_at_utc"],
        "file_count": len(manifest_files),
        "files": manifest_files,
    }, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    print(json.dumps({
        "status": report["status"],
        "runtime_sha": report["actual_runtime_sha"],
        "views_verified": 10,
        "console_errors": 0,
        "api_errors": 0,
        "screenshots": shots,
        "common_hourly_candles": report["current_common_hourly_candles"],
        "manifest_files": len(manifest_files),
        "manifest_sha256": hashlib.sha256(man_p.read_bytes()).hexdigest(),
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }, indent=2))


if __name__ == "__main__":
    main()
