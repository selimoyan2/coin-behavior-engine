# CBE Master Sprint 59 — Causal Economic Strategy Research Report

## Türkçe Yönetici Özeti

Master Sprint 59 kapsamında, Sprint 58'de doğrulanan `CBE-ECONOMIC-ENGINE-0.1.0-RESEARCH` çevrimdışı simülatörü üzerinde **5 yeni nedensel ekonomik strateji (`E1`–`E5`)** ve **1 statik kesirli referans (`B5_STATIC_50PCT_BTC`)** geliştirilmiş ve `B0`–`B4` referanslarıyla karşılaştırılmıştır.

- **Kanıt Sınıflandırması:** `RETROSPECTIVE_ADAPTIVE_RESEARCH_REUSE` (Tarihsel değerlendirme dönemi Sprint 58'de gözlemlenmiştir; bu sonuçlar bağımsız ileriye dönük doğrulama veya gelecek kârlılık kanıtı **değildir**).
- **Simülasyon Doğruluğu vs Ekonomik Performans:** Tüm stratejiler nedensellik, gelecek-verisi sızıntı denetimi, ondalık muhasebe mutabakatı ve bit-düzeyi tekrarlanabilirlik testlerinden eksiksiz geçmiştir.
- **En İyi Tanımlayıcı Net Getiri (`E1`–`E5`, Assessment BASE):** `E5_FORECAST_AWARE_EXPOSURE` (`6.64%`, B1 Buy&Hold: `+10.74%`).
- **En İyi Risk-Ayarlı Sonuç (`E1`–`E5`, Assessment BASE):** `E5_FORECAST_AWARE_EXPOSURE` (Sharpe `0.6316`, Max DD `-27.69%`).
- **En Düşük Performans (`E1`–`E5`, Assessment BASE):** `E3_MULTI_HORIZON_CONFIRMATION` (`-1.50%`).
- **Güvenlik:** Canlı işlem kalıcı olarak yasaktır (`REAL_TRADING_ENABLED = false`), üretim ortamı ve Dashboard V16 değiştirilmemiştir.

## Assessment Window Results (2026-07-01 to 2026-11-15T22:00Z, BASE COST)

| Strategy | Final Equity | Net Return | Max DD | Sharpe | Sortino | Calmar | Fills | Costs (USDT) | Avg Exp | Abstention | Class |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `B0_CASH` | 10000.00 | 0.00% | 0.00% | null | null | null | 0 | 0.00 | 0.0% | n/a | `CLASS_E` |
| `B1_BUY_AND_HOLD` | 11074.28 | 10.74% | -28.16% | 0.729 | 1.126 | 1.101 | 1 | 14.98 | 100.0% | n/a | `CLASS_C` |
| `B2_SMA_TREND` | 9673.51 | -3.26% | -18.40% | -0.144 | -0.203 | -0.457 | 34 | 532.27 | 45.6% | n/a | `CLASS_D` |
| `B3_MOMENTUM` | 9913.46 | -0.87% | -15.12% | 0.059 | 0.111 | -0.150 | 98 | 1500.43 | 48.8% | n/a | `CLASS_C` |
| `B4_VOLATILITY_CONTROL` | 10659.36 | 6.59% | -27.71% | 0.630 | 0.966 | 0.665 | 21 | 38.45 | 96.9% | n/a | `CLASS_C` |
| `B5_STATIC_50PCT_BTC` | 10683.75 | 6.84% | -14.80% | 0.821 | 1.315 | 1.293 | 2 | 8.77 | 51.3% | 99.9% | `CLASS_B` |
| `E1_TREND_HYSTERESIS` | 10300.92 | 3.01% | -17.67% | 0.411 | 0.610 | 0.462 | 14 | 228.80 | 54.2% | 99.6% | `CLASS_B` |
| `E2_TREND_VOLATILITY_EXPOSURE` | 10333.86 | 3.34% | -17.58% | 0.447 | 0.712 | 0.517 | 28 | 277.38 | 53.4% | 99.2% | `CLASS_B` |
| `E3_MULTI_HORIZON_CONFIRMATION` | 9849.84 | -1.50% | -16.41% | -0.025 | -0.035 | -0.239 | 101 | 831.82 | 37.6% | 97.1% | `CLASS_D` |
| `E4_SELECTIVE_PARTICIPATION` | 10500.59 | 5.01% | -15.31% | 0.596 | 0.790 | 0.902 | 26 | 362.95 | 43.0% | 99.3% | `CLASS_B` |
| `E5_FORECAST_AWARE_EXPOSURE` | 10663.65 | 6.64% | -27.69% | 0.632 | 0.962 | 0.670 | 18 | 66.28 | 98.0% | 99.5% | `CLASS_C` |

## Continuous Full History Descriptive Results (2022-01-01 to 2026-11-15T22:00Z, BASE COST)

| Strategy | Final Equity | Net Return | Max DD | Sharpe | Fills | Costs (USDT) | Avg Exp |
|---|---:|---:|---:|---:|---:|---:|---:|
| `B0_CASH` | 10000.00 | 0.00% | 0.00% | null | 0 | 0.00 | 0.0% |
| `B1_BUY_AND_HOLD` | 13903.57 | 39.04% | -67.38% | 0.378 | 1 | 14.98 | 100.0% |
| `B2_SMA_TREND` | 6958.14 | -30.42% | -58.90% | -0.055 | 414 | 5269.10 | 49.9% |
| `B3_MOMENTUM` | 2443.97 | -75.56% | -79.26% | -0.668 | 1426 | 11263.29 | 51.1% |
| `B4_VOLATILITY_CONTROL` | 12938.38 | 29.38% | -55.24% | 0.332 | 677 | 846.55 | 85.0% |
| `B5_STATIC_50PCT_BTC` | 13461.21 | 34.61% | -40.93% | 0.360 | 17 | 24.09 | 50.4% |
| `E1_TREND_HYSTERESIS` | 12529.44 | 25.29% | -45.32% | 0.304 | 176 | 3111.88 | 52.5% |
| `E2_TREND_VOLATILITY_EXPOSURE` | 11666.14 | 16.66% | -45.83% | 0.252 | 423 | 2949.28 | 50.4% |
| `E3_MULTI_HORIZON_CONFIRMATION` | 3549.52 | -64.50% | -66.02% | -0.628 | 1417 | 6507.01 | 38.9% |
| `E4_SELECTIVE_PARTICIPATION` | 9923.86 | -0.76% | -43.80% | 0.130 | 421 | 3816.49 | 42.5% |
| `E5_FORECAST_AWARE_EXPOSURE` | 11920.31 | 19.20% | -52.67% | 0.273 | 392 | 1428.63 | 55.7% |
