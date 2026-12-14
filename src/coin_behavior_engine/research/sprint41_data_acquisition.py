"""Sprint 41 Efficient 1h Public Binance Spot Data Acquisition for ETHUSDT, SOLUSDT, BNBUSDT.

Downloads ONLY 1h candles (2022-01-01T00:00:00Z through Sprint 40 cutoff 2026-12-14T19:00:00Z)
from public Binance Spot REST API (https://data-api.binance.vision), validates UTC alignment,
OHLCV invariants, completeness, and writes versioned parquet files into gitignored
data/versioned_datasets/sprint41_cross_asset_1h/ plus compact manifest to
research_outputs/sprint41_cross_asset_validity/CBE_Sprint_41_Dataset_Manifest.json.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from coin_behavior_engine.research.historical.sprint39_market_data_recovery import (
    BinanceSpotPublicClient,
    EXCHANGE,
    MARKET_TYPE,
    QUOTE_CURRENCY,
    atomic_write_parquet,
    iso_from_ms,
    klines_to_dataframe,
    ms_from_iso,
    sha256_file,
    validate_ohlcv_dataframe,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_OUT_DIR = REPO_ROOT / "data" / "versioned_datasets" / "sprint41_cross_asset_1h"
RESEARCH_OUT_DIR = REPO_ROOT / "research_outputs" / "sprint41_cross_asset_validity"

NEW_ASSETS = ["ETHUSDT", "SOLUSDT", "BNBUSDT"]
START_1H_UTC = "2022-01-01T00:00:00Z"
END_1H_UTC = "2026-12-14T19:00:00Z"


def acquire_cross_asset_1h_datasets() -> Dict[str, Any]:
    DATA_OUT_DIR.mkdir(parents=True, exist_ok=True)
    RESEARCH_OUT_DIR.mkdir(parents=True, exist_ok=True)

    client = BinanceSpotPublicClient(rate_limit_pause_sec=0.06)
    server_time_ms = client.get_server_time_ms()
    start_ms = ms_from_iso(START_1H_UTC)
    end_ms = ms_from_iso(END_1H_UTC)

    assets_manifest: Dict[str, Any] = {}

    for symbol in NEW_ASSETS:
        target_pq = DATA_OUT_DIR / f"{symbol}-1h-2022-01_to_2026-12.parquet"
        if target_pq.exists():
            df = pd.read_parquet(target_pq)
        else:
            klines = client.fetch_klines_range(
                symbol=symbol,
                interval="1h",
                start_ms=start_ms,
                end_ms=end_ms,
                server_time_ms=server_time_ms,
            )
            df = klines_to_dataframe(klines)
            df = df.sort_values("open_time").drop_duplicates(subset=["open_time"], keep="first").reset_index(drop=True)
            atomic_write_parquet(df, target_pq)

        val = validate_ohlcv_dataframe(df, "1h", server_time_ms)
        fsha = sha256_file(target_pq)
        assets_manifest[symbol] = {
            "symbol": symbol,
            "exchange": EXCHANGE,
            "market_type": MARKET_TYPE,
            "quote_currency": QUOTE_CURRENCY,
            "interval": "1h",
            "local_file": str(target_pq.relative_to(REPO_ROOT)),
            "sha256": fsha,
            "size_bytes": target_pq.stat().st_size,
            "row_count": val["row_count"],
            "first_timestamp_utc": val["first_timestamp_utc"],
            "last_timestamp_utc": val["last_timestamp_utc"],
            "duplicate_count": val["duplicate_count"],
            "misaligned_count": val["misaligned_count"],
            "incomplete_count": val["incomplete_count"],
            "synthetic_candles": 0,
            "gap_count": val["gap_count"],
            "total_missing_bars": val["total_missing_bars"],
            "gaps": val["gaps"],
            "ohlcv_checks": val["ohlcv_checks"],
            "validation_passed": val["valid"],
        }
        print(
            f"{symbol}: rows={val['row_count']}, first={val['first_timestamp_utc']}, "
            f"last={val['last_timestamp_utc']}, gaps={val['total_missing_bars']}, valid={val['valid']}",
            flush=True,
        )

    manifest = {
        "sprint_id": "CBE_SPRINT_41_CROSS_ASSET_VALIDITY",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_provider": client.active_base_url,
        "provider_server_time_utc": iso_from_ms(server_time_ms),
        "requested_interval": "1h",
        "requested_coverage_utc": [START_1H_UTC, END_1H_UTC],
        "reference_asset_btc": {
            "dataset_id": "cbe_btcusdt_spot_v2026_12_s39",
            "checksum_sha256": "a3e6cc8837689e507f31a81e9b2b0c6e723eaeb0327d0db8586afafbea51c778",
            "reused_without_redownload": True,
        },
        "assets": assets_manifest,
        "all_assets_valid": all(a["validation_passed"] for a in assets_manifest.values()),
    }

    manifest_path = RESEARCH_OUT_DIR / "CBE_Sprint_41_Dataset_Manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    acquire_cross_asset_1h_datasets()
