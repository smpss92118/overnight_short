# Phase 3: 雙軌分析報告

## 1. 執行概況
- **Training Period**: 2023-01-01 ~ 2024-12-31
- **Baseline Big Loss Prob**: 9.95% (隨機做空踩雷機率)

## 2. Track A: Alpha 因子篩選 (IC/IR)
篩選標準：`Abs(IC) > 0.02` 且 `IR > 0.3`

| Factor | IC Mean | IC Std | IC IR | Win Rate | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| change | -0.8328 | 0.0337 | **-24.7397** | 0.00% |  |
| foreign_net | nan | nan | **nan** | 9.98% |  |
| trust_net | nan | nan | **nan** | 8.64% |  |
| dealer_net | nan | nan | **nan** | 13.24% |  |
| total_net | nan | nan | **nan** | 24.57% |  |
| gap | 0.6872 | 0.1395 | **4.9247** | 99.42% | Result: **PASS** |
| ws_position | -0.4468 | 0.1252 | **-3.5695** | 0.58% |  |
| bias_5d | 0.5867 | 0.1754 | **3.3453** | 99.23% | Result: **PASS** |
| ws_intraday_mom | -0.5609 | 0.1768 | **-3.1728** | 0.58% |  |
| ws_overnight_risk | 0.4256 | 0.1462 | **2.9106** | 98.27% | Result: **PASS** |
| ws_shadow_ratio | -0.1525 | 0.0629 | **-2.4267** | 1.54% |  |
| transaction | -0.0378 | 0.0447 | **-0.8449** | 16.12% |  |
| avg_price | 0.0178 | 0.0383 | **0.4649** | 70.25% |  |
| bias_20d | nan | nan | **nan** | 99.41% |  |
| volatility_std | nan | nan | **nan** | 53.79% |  |
| chip_foreign_impact | nan | nan | **nan** | 50.67% |  |
| chip_trust_impact | nan | nan | **nan** | 55.85% |  |
| chip_dealer_impact | nan | nan | **nan** | 54.70% |  |
| chip_divergence | nan | nan | **nan** | 47.60% |  |
| vol_ratio | nan | nan | **nan** | 51.83% |  |
| turnover_rate | 0.0252 | 0.0802 | **0.3149** | 68.14% | Result: **PASS** |

## 3. Track B: 風險濾網挖掘 (Risk Mining)
尋找導致大賠 (Ret Rank < 10%) 機率顯著提升的因子區間 (Lift > 1.5x)

| Factor | Baseline | High Risk Segment |
| :--- | :--- | :--- |
| change | Avg Loss Prob: 9.95% | Bucket 9: **51.20%** (Lift: 5.15x) |
| transaction | Avg Loss Prob: 9.95% | Bucket 9: **28.04%** (Lift: 2.82x) |
| trust_net | Avg Loss Prob: 9.95% | Bucket 9: **17.17%** (Lift: 1.73x) |
| gap | Avg Loss Prob: 9.95% | Bucket 0: **63.24%** (Lift: 6.36x) |
| ws_intraday_mom | Avg Loss Prob: 9.95% | Bucket 9: **59.56%** (Lift: 5.99x) |
| ws_overnight_risk | Avg Loss Prob: 9.95% | Bucket 0: **46.78%** (Lift: 4.70x) |
| ws_shadow_ratio | Avg Loss Prob: 9.95% | Bucket 3: **21.25%** (Lift: 2.14x) |
| ws_position | Avg Loss Prob: 9.95% | Bucket 9: **28.43%** (Lift: 2.86x) |
| bias_5d | Avg Loss Prob: 9.95% | Bucket 0: **51.31%** (Lift: 5.16x) |
| bias_20d | Avg Loss Prob: 9.95% | Bucket 1: **41.31%** (Lift: 4.15x) |
| volatility_std | Avg Loss Prob: 9.95% | Bucket 9: **15.48%** (Lift: 1.56x) |
| chip_foreign_impact | Avg Loss Prob: 9.95% | Bucket 5: **21.32%** (Lift: 2.14x) |
| chip_trust_impact | Avg Loss Prob: 9.95% | Bucket 6: **15.97%** (Lift: 1.61x) |
| chip_dealer_impact | Avg Loss Prob: 9.95% | Bucket 6: **18.74%** (Lift: 1.88x) |

## 4. 結論與策略建議
- **Alpha 因子**: 共選出 4 個合格因子，可用於 Phase 4 評分模型。
- **Filter 規則**: 建議針對 Risk Lift 最高的因子（如土洋對作或跳空）設定過濾門檻。
