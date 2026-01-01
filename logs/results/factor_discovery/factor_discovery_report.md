# 因子發現 IC 分析報告

## 摘要

- **總因子數**: 50
- **顯著因子數**: 32 (64.0%)

## IC 分佈統計

- **平均 IC**: 0.063775
- **中位數 IC**: 0.087169
- **標準差**: 0.080246
- **正向因子**: 39
- **負向因子**: 11

## 因子族群分佈

- **總族群數**: 7

  - **volume**: 9 個因子
  - **turnover**: 10 個因子
  - **price**: 9 個因子
  - **volatility**: 7 個因子
  - **ranking**: 5 個因子
  - **hybrid**: 4 個因子
  - **momentum**: 6 個因子

## Top 20 有效因子

| 排名 | 因子名稱 | IC | P-Value | Q5-Q1 Spread |
|------|--------|----|---------|--------------
| 1 | volume_vol_ratio_1d | 0.170530 | 0.0000 | 0.007672 |
| 2 | volume_vol_ratio_5d | 0.170530 | 0.0000 | 0.007672 |
| 3 | volume_vol_change_pct_1d | 0.162907 | 0.0001 | 0.008524 |
| 4 | turnover_turnover_ratio_5d | 0.161703 | 0.0001 | 0.007515 |
| 5 | turnover_turnover_ratio_1d | 0.161703 | 0.0001 | 0.007515 |
| 6 | turnover_turnover_change_pct_1d | 0.158350 | 0.0001 | 0.008653 |
| 7 | price_position_gap_log | 0.157852 | 0.0001 | 0.010505 |
| 8 | price_position_gap_abs | 0.157068 | 0.0001 | 0.010505 |
| 9 | volume_vol_change_1d | 0.150340 | 0.0002 | 0.012263 |
| 10 | volume_vol_change_pct_5d | 0.135644 | 0.0008 | 0.004594 |
| 11 | turnover_turnover_change_pct_5d | 0.125390 | 0.0020 | 0.004499 |
| 12 | volatility_volatility_rank_cross_section | 0.122402 | 0.0026 | 0.008209 |
| 13 | ranking_volatility_percentile | 0.122402 | 0.0026 | 0.008209 |
| 14 | hybrid_turnover_volatility_interaction | 0.122382 | 0.0026 | 0.008209 |
| 15 | volume_vol_ratio_20d | 0.122112 | 0.0026 | 0.006605 |
| 16 | turnover_turnover_ratio_20d | 0.111453 | 0.0061 | 0.006309 |
| 17 | volatility_volatility_20d | 0.110610 | 0.0065 | 0.004380 |
| 18 | turnover_turnover_change_1d | 0.110044 | 0.0068 | 0.005758 |
| 19 | volatility_volatility_intraday_log | 0.109431 | 0.0071 | 0.008345 |
| 20 | volume_vol_abs | 0.108627 | 0.0075 | 0.003924 |

## 各族群 Top 3 因子

**volume**:
  - volume_vol_ratio_1d (IC: 0.170530)
  - volume_vol_ratio_5d (IC: 0.170530)
  - volume_vol_change_pct_1d (IC: 0.162907)

**turnover**:
  - turnover_turnover_ratio_5d (IC: 0.161703)
  - turnover_turnover_ratio_1d (IC: 0.161703)
  - turnover_turnover_change_pct_1d (IC: 0.158350)

**price**:
  - price_position_gap_log (IC: 0.157852)
  - price_position_gap_abs (IC: 0.157068)

**volatility**:
  - volatility_volatility_rank_cross_section (IC: 0.122402)
  - volatility_volatility_20d (IC: 0.110610)
  - volatility_volatility_intraday_log (IC: 0.109431)

**ranking**:
  - ranking_volatility_percentile (IC: 0.122402)

**hybrid**:
  - hybrid_turnover_volatility_interaction (IC: 0.122382)

**momentum**:

## 正負因子分析

**正向因子** (與報酬正相關):
  - 數量: 29 (90.6%)
  - 平均 IC: 0.123439

**負向因子** (與報酬負相關):
  - 數量: 3 (9.4%)
  - 平均 IC: -0.091672

## 結論與建議

✅ **因子信號強度良好** - 有 30% 以上的因子在統計上顯著

### 下一步行動:
1. 選擇 Top 20 因子進行組合優化
2. 執行分層驗證 (按年度、按市場狀態)
3. 檢查因子相關性，設計非冗餘組合
4. 進行樣本外驗證 (Walk-forward)