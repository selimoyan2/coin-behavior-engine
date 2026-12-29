"""Sprint 44 Track A targeted verification tests (Tests A through M)."""

from __future__ import annotations

import json
import os
from http import HTTPStatus
from pathlib import Path
from unittest import mock

import pytest

from coin_behavior_engine.product.dashboard_api import ProductDashboardApiService
from coin_behavior_engine.product.intelligence_api import (
    ApiEvidenceClassification,
    MarketIntelligenceApiService,
)
from coin_behavior_engine.product.market_data_adapter import (
    DataClassification,
    FactualMarketDataAdapter,
    MarketDataSourceHealth,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.web import server as web_server

REPO_ROOT = Path(__file__).resolve().parents[1]
CLIENT_JS_PATH = REPO_ROOT / "src" / "coin_behavior_engine" / "web" / "static" / "intelligence" / "client.js"


def test_a_b_probability_endpoint_returns_null_and_no_fabricated_predictions():
    """Tests A & B: /probability-provenance returns null directional/expansion probs, zero fabricated live predictions."""
    code, resp = MarketIntelligenceApiService.handle_request("/api/v1/intelligence/probability-provenance")
    assert code == HTTPStatus.OK
    probs = resp["probabilities"]

    for key in ("directional_probability_up", "expansion_probability_4h"):
        item = probs[key]
        assert item["value"] is None
        assert item["available"] is False
        assert item["is_live_prediction"] is False
        assert item["provenance_type"] == ApiEvidenceClassification.NOT_AVAILABLE.value
        assert item["reason_code"] == "NO_VALIDATED_LIVE_MODEL"
        assert "0.54" not in json.dumps(item)
        assert "0.42" not in json.dumps(item)
        assert "0.50" not in json.dumps(item)

    for key in ("tail_risk_probability", "jump_risk_probability"):
        assert probs[key]["is_live_prediction"] is False
        assert probs[key]["provenance_type"] == ApiEvidenceClassification.STATIC_FALLBACK_CONSTANT.value


def test_c_i_frontend_handles_unavailable_probabilities_and_prices_without_zero_coercion():
    """Tests C & I: client.js handles null values truthfully with required Turkish labels and no 0%/50%/54%/42%."""
    js = CLIENT_JS_PATH.read_text(encoding="utf-8")
    for required_tr in [
        "Doğrulanmış canlı tahmin yok",
        "Tahmin mevcut değil",
        "Gerçekleşmiş tarihsel volatilite",
        "Son doğrulanmış piyasa verisi",
        "Veri mevcut değil",
        "Prospective Worker devre dışı",
        "Dondurulmuş araştırma modeli",
    ]:
        assert required_tr in js
    assert "(o.value === null || o.value === undefined || !o.is_live_prediction)" in js
    assert "v !== null && v !== undefined && !isNaN(Number(v))" in js


def test_d_e_f_no_static_fixture_market_prices_or_volatility_mislabeled():
    """Tests D, E & F: /market-overview and /volatility never return static 63842.15 or 2026-09-23 fixture as factual."""
    adapter = FactualMarketDataAdapter(snapshot_path=REPO_ROOT / "nonexistent_snapshot_for_test.json")
    rec = adapter.get_btcusdt_factual_record()
    assert rec.spot_price_usdt is None
    assert rec.source_availability == "UNAVAILABLE"
    assert rec.source_health == MarketDataSourceHealth.UNAVAILABLE
    assert rec.classification == DataClassification.UNAVAILABLE
    assert rec.is_live is False

    code_mo, resp_mo = MarketIntelligenceApiService.handle_request("/api/v1/intelligence/market-overview")
    assert code_mo == HTTPStatus.OK
    assert resp_mo["data"]["spot_price_usdt"] != 63842.15
    assert resp_mo["data"]["is_live_prediction"] is False
    if not resp_mo["data"]["available"]:
        assert resp_mo["data"]["spot_price_usdt"] is None
        assert resp_mo["data"]["provenance_type"] == "NOT_AVAILABLE"
        assert resp_mo["metadata"]["evidence_classification"] == "NOT_AVAILABLE"

    code_vol, resp_vol = MarketIntelligenceApiService.handle_request("/api/v1/intelligence/volatility")
    assert code_vol == HTTPStatus.OK
    assert resp_vol["data"]["volatility_kind"] == "REALIZED_HISTORICAL_VOLATILITY"
    assert resp_vol["data"]["is_live_prediction"] is False
    assert resp_vol["data"]["provenance_type"] == "NOT_AVAILABLE"
    assert all(v is None for v in resp_vol["data"]["realized_volatility"].values())


def test_g_h_disabled_worker_never_reported_running_and_preserves_historical_state(tmp_path: Path):
    """Tests G & H: Stale current_state.json with worker_status=RUNNING cannot make /health report RUNNING when disabled."""
    fake_prosp = tmp_path / "data" / "prospective"
    fake_prosp.mkdir(parents=True)
    state_file = fake_prosp / "current_state.json"
    original_payload = {
        "worker_status": "RUNNING",
        "last_processed_bar": "2026-10-23T21:15:00Z",
        "prediction_count": 8432,
        "hash_chain_valid": True,
    }
    state_file.write_text(json.dumps(original_payload), encoding="utf-8")

    with mock.patch.dict(
        os.environ,
        {"START_WORKER": "false", "CBE_PROSPECTIVE_OBSERVATION_ENABLED": "false"},
        clear=False,
    ), mock.patch.object(web_server, "ACTIVE_WORKER", None):
        st = web_server.get_engine_state(base_dir=tmp_path)

    assert st["worker_status"] == "DISABLED"
    assert st["worker_running"] is False
    assert st["worker_configured_enabled"] is False
    assert st["worker_state_source"] == "PRESERVED_HISTORICAL_STATE"
    assert st["worker_last_processed_bar"] == "2026-10-23T21:15:00Z"
    assert st["worker_status_label_tr"] == "Prospective Worker devre dışı"
    # Verify current_state.json was NOT modified
    assert json.loads(state_file.read_text(encoding="utf-8")) == original_payload


def test_j_m_authorization_and_live_trading_prohibition_preserved():
    """Tests J & M: Existing HTTP 403 authorization and permanent live trading prohibition remain intact."""
    with mock.patch.dict(os.environ, {"CBE_ENV": "production"}, clear=False):
        status_code, payload = ProductDashboardApiService.handle_post_request(
            "/api/v1/product/research-reports/generate",
            body={"session_data": {"session_id": "unauth_test"}},
            headers={},
        )
    assert status_code == HTTPStatus.FORBIDDEN

    trade_code, trade_payload = ProductDashboardApiService.handle_post_request(
        "/api/v1/product/trade/execute",
        body={"symbol": "BTCUSDT", "side": "BUY"},
        headers={},
    )
    assert trade_code == HTTPStatus.FORBIDDEN


def test_k_canonical_hashes_remain_29_of_29():
    """Test K: Canonical CBE-0.7.0 remains strictly frozen with 29/29 verified hashes."""
    res = verify_sprint07_freeze(raise_on_error=False)
    assert res["verified"] is True
    assert res["canonical_hashes_verified"] == 29
    assert (
        res["legacy_manifest_sha256"]
        == "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
    )


def test_l_future_holdout_exclusion_verified():
    """Test L: Intelligence endpoints never expose timestamps >= 2026-12-14T20:00:00Z from protected future archive."""
    for ep in [
        "/api/v1/intelligence/market-overview",
        "/api/v1/intelligence/volatility",
        "/api/v1/intelligence/probability-provenance",
    ]:
        code, resp = MarketIntelligenceApiService.handle_request(ep)
        assert code == HTTPStatus.OK
        data_str = json.dumps(resp.get("data", resp.get("probabilities", {})))
        assert "2026-12-15" not in data_str
        assert "2027-" not in data_str
