"""Master Sprint 66 — Targeted 20-Point Release Preparation & Safety Regression Suite."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import tempfile

import pytest

from coin_behavior_engine.economic_engine.contracts import (
    LIVE_MODEL_INFERENCE_ENABLED,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    SIMULATION_ONLY,
)
from coin_behavior_engine.economic_engine.operational_collector import (
    ALLOWED_SYMBOLS,
    COLLECTOR_ENABLED,
    NETWORK_FETCH_ENABLED,
    CollectorAuthorizationError,
    CollectorConfig,
    MultiAssetOperationalCollector,
    validate_storage_root,
)
from coin_behavior_engine.economic_engine.paper_engine_v2 import (
    OBSERVATION_ACTIVE,
    PROTOCOL_LOCKED,
    REAL_EXECUTION_ALLOWED,
    compute_policy_hash_manifest,
    enforce_scientific_isolation_path,
    validate_portfolio_f_warmup,
)
from coin_behavior_engine.economic_engine.paper_event_store import PaperPortfolioEventStore
from coin_behavior_engine.product.economic_api import EconomicApiService

REPO_ROOT = Path(__file__).resolve().parents[1]
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S66_DIR = REPO_ROOT / "research_outputs" / "sprint66_controlled_release"


def test_01_to_06_draft_v2_integrity_policy_binding_and_api_read_only() -> None:
    # 1A. Historical DRAFT_V2 artifact byte integrity preserved
    p_v2 = S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json"
    sha_v2_lf = hashlib.sha256(p_v2.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert sha_v2_lf == "cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e"

    # 1B. Current effective API protocol display (DRAFT_V6_1) + preserved DRAFT_V2 in protocol_history
    st, proto = EconomicApiService.handle_request("/api/economic/v1/protocol", method="GET")
    assert st == 200
    assert proto["protocol_sha256"] == "032919f030389a6cc199d03a29766bfc9a8d0c8bb84345a4eda8b5ae8a639010"
    assert proto["protocol_locked"] is False
    hist_by_ver = {h["version"]: h["sha256"] for h in proto.get("protocol_history", [])}
    assert hist_by_ver.get("DRAFT_V2") == sha_v2_lf

    # 2. Policy hash binding
    ph = compute_policy_hash_manifest()
    assert len(ph) == 7
    assert all(re.match(r"^[0-9a-f]{64}$", v["sha256"]) for v in ph.values())

    # 3. Economic API read-only behavior (POST/PATCH/DELETE -> 403)
    for m in ("POST", "PATCH", "DELETE"):
        code, _ = EconomicApiService.handle_request("/api/economic/v1/status", method=m)
        assert code == 403

    # 4 & 5. Pre-start null fields & no actual balance initialization
    code, ports = EconomicApiService.handle_request("/api/economic/v1/portfolios", method="GET")
    assert code == 200 and len(ports["portfolios"]) == 6
    for p in ports["portfolios"]:
        assert p["current_equity_usdt"] is None
        assert p["net_return_pct"] is None

    # 6. No synthetic transaction leakage
    code, txs = EconomicApiService.handle_request("/api/economic/v1/transactions", method="GET")
    assert code == 200 and txs["transactions"] == []


def test_07_to_15_sqlite_collector_isolation_and_warmup() -> None:
    # 7 & 8. SQLite schema integrity & duplicate execution prevention
    with tempfile.TemporaryDirectory() as td:
        store = PaperPortfolioEventStore(Path(td) / "s66_check.sqlite3")
        assert store.get_journal_mode().lower() == "wal"
        assert store.verify_hash_chain()["valid"] is True
        assert store.list_fills() == []

        # 9 & 10. Collector disabled startup & unauthorized collector activation
        assert COLLECTOR_ENABLED is False
        assert NETWORK_FETCH_ENABLED is False
        assert PRODUCTION_APPROVED is False
        with tempfile.TemporaryDirectory() as td:
            col_disabled = MultiAssetOperationalCollector(
                config=CollectorConfig(storage_root=Path(td) / "ops_multi_asset")
            )
            now_ms = 1_700_000_000_000
            open_ms = (now_ms // 3_600_000) * 3_600_000 - 3_600_000
            rec = {
                "symbol": "ETHUSDT",
                "interval": "1h",
                "open_time_ms": open_ms,
                "close_time_ms": open_ms + 3_599_999,
                "open": 2000.0,
                "high": 2050.0,
                "low": 1990.0,
                "close": 2020.0,
                "volume": 100.0,
                "is_closed": True,
            }
            with pytest.raises(CollectorAuthorizationError):
                col_disabled.ingest_batch(symbol="ETHUSDT", raw_records=[rec], now_ms=now_ms)

            # 11. Public endpoint allowlist
            assert set(ALLOWED_SYMBOLS) == {"ETHUSDT", "SOLUSDT", "BNBUSDT"}
            assert col_disabled.config.public_endpoint.startswith("https://data-api.binance.vision/")

            # 12. Storage path isolation
            with pytest.raises(CollectorAuthorizationError):
                validate_storage_root(Path(td) / "prospective" / "lockbox")

            # 13 & 14. Closed candle validation & idempotent candle persistence (offline synthetic only)
            col_syn = MultiAssetOperationalCollector(
                config=CollectorConfig(
                    storage_root=Path(td) / "ops_multi_asset_syn",
                    collector_enabled=True,
                    network_fetch_enabled=False,
                )
            )
            res1 = col_syn.ingest_batch(symbol="ETHUSDT", raw_records=[rec], now_ms=now_ms)
            res2 = col_syn.ingest_batch(symbol="ETHUSDT", raw_records=[rec], now_ms=now_ms)
            assert res1["inserted"] == 1
            assert res2["inserted"] == 0 and res2["duplicates_ignored"] == 1

    # 15. Warmup validation (Portfolio F requires >= 169 contiguous 1h candles)
    short_rows = [{"open_time_ms": 1_700_000_000_000 + i * 3_600_000, "close": 100.0 + i * 0.1} for i in range(100)]
    w_fail = validate_portfolio_f_warmup({s: short_rows for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")})
    assert w_fail["ready"] is False
    full_rows = [{"open_time_ms": 1_700_000_000_000 + i * 3_600_000, "close": 100.0 + i * 0.1} for i in range(169)]
    w_ok = validate_portfolio_f_warmup({s: full_rows for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")})
    assert w_ok["ready"] is True


def test_16_to_20_scientific_isolation_safety_and_sprint66_deliverables() -> None:
    # 16. Scientific protected path rejection
    with pytest.raises(Exception):
        enforce_scientific_isolation_path("data/prospective/lockbox/predictions.parquet")

    # 17. Real execution prohibition & safety defaults
    assert SIMULATION_ONLY is True
    assert REAL_TRADING_ENABLED is False
    assert REAL_EXECUTION_ALLOWED is False
    assert LIVE_MODEL_INFERENCE_ENABLED is False
    assert OBSERVATION_ACTIVE is False
    assert PROTOCOL_LOCKED is False

    # 18-20 (Freeze V2 + V16 Istanbul timezone + V16 chart compatibility are also run in companion test files)
    # Verify all 21 Sprint 66 deliverables & self-excluding manifest
    manifest_path = S66_DIR / "CBE_Sprint_66_SHA256_Artifact_Manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["manifest_excludes_self"] is True
    assert "CBE_Sprint_66_SHA256_Artifact_Manifest.json" not in manifest["files"]
    assert manifest["file_count"] == 20  # 20 artifacts + manifest = 21 total deliverables
    for rel, expected_h in manifest["files"].items():
        fp = S66_DIR / rel
        assert fp.exists(), f"Missing Sprint 66 deliverable: {rel}"
        assert hashlib.sha256(fp.read_bytes()).hexdigest() == expected_h
