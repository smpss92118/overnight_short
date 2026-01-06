# Phase 5 交易診斷報告

區間：2024-10-04 ~ 2025-12-31

## 因子對單筆報酬影響（Top 10 by top-minus-bottom）
- volatility_volatility_intraday: corr=0.1426, top30_z=3.128, bottom30_z=2.439, diff=0.689
- volatility_volatility_parkinson: corr=0.1371, top30_z=3.175, bottom30_z=2.501, diff=0.674
- volatility_volatility_intraday_log: corr=0.1385, top30_z=3.072, bottom30_z=2.434, diff=0.638
- volatility_volatility_5d: corr=0.0296, top30_z=2.940, bottom30_z=2.457, diff=0.484
- momentum_momentum_5d: corr=0.0667, top30_z=5.852, bottom30_z=5.597, diff=0.254
- hybrid_turnover_momentum_interaction: corr=0.0420, top30_z=2.096, bottom30_z=1.971, diff=0.125
- ranking_momentum_rank_cross_section: corr=0.0326, top30_z=1.154, bottom30_z=1.069, diff=0.085
- volatility_volatility_rank_cross_section: corr=0.0524, top30_z=1.535, bottom30_z=1.457, diff=0.077
- ranking_volatility_percentile: corr=0.0524, top30_z=1.535, bottom30_z=1.457, diff=0.077
- hybrid_turnover_volatility_interaction: corr=0.0442, top30_z=2.065, bottom30_z=1.993, diff=0.072

## 訊號分位績效（5 buckets）
- bucket 0: n=209, mean=0.428%, median=0.663%
- bucket 1: n=208, mean=-0.105%, median=0.342%
- bucket 2: n=208, mean=0.998%, median=1.457%
- bucket 3: n=416, mean=0.443%, median=0.882%

## 市場短線分位績效（4 buckets）
- bucket 0: n=76, mean_daily=-0.854%, median_daily=-1.102%
- bucket 1: n=76, mean_daily=0.577%, median_daily=0.691%
- bucket 2: n=75, mean_daily=0.638%, median_daily=1.012%
- bucket 3: n=76, mean_daily=2.127%, median_daily=1.751%
