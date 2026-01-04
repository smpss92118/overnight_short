# Phase 5 因子強度分析報告（繁體中文版）

分析區間：2024-01-03 ~ 2026-01-02
實際資料範圍：2023-09-05 ~ 2026-01-02
流動性門檻：10.0M
處置過濾：啟用
交易成本：來回 0.20%
Universe：^[1-9][0-9]{3}$

IC 權重更新頻率（設定值）：20 交易日

分析樣本：496789
每日樣本中位數：1023.00

## 因子強度（Top 15）
- hybrid_turnover_volatility_interaction: IC均值=0.0416, IR=0.30, 偏好=top, 短線邊際=0.0020
- price_position_gap_log: IC均值=0.0387, IR=0.39, 偏好=top, 短線邊際=0.0019
- price_position_gap_abs: IC均值=0.0385, IR=0.39, 偏好=top, 短線邊際=0.0019
- volatility_volatility_parkinson: IC均值=0.0428, IR=0.33, 偏好=top, 短線邊際=0.0018
- volatility_volatility_intraday: IC均值=0.0417, IR=0.32, 偏好=top, 短線邊際=0.0018
- volatility_volatility_intraday_log: IC均值=0.0413, IR=0.32, 偏好=top, 短線邊際=0.0018
- volatility_volatility_rank_cross_section: IC均值=0.0409, IR=0.32, 偏好=top, 短線邊際=0.0018
- ranking_volatility_percentile: IC均值=0.0409, IR=0.32, 偏好=top, 短線邊際=0.0018
- volatility_volatility_5d: IC均值=0.0316, IR=0.24, 偏好=top, 短線邊際=0.0018
- momentum_momentum_5d: IC均值=0.0366, IR=0.35, 偏好=top, 短線邊際=0.0018
- hybrid_turnover_momentum_interaction: IC均值=0.0221, IR=0.27, 偏好=top, 短線邊際=0.0017
- price_position_gap: IC均值=0.0315, IR=0.32, 偏好=top, 短線邊際=0.0016
- ranking_gap_percentile: IC均值=0.0302, IR=0.32, 偏好=top, 短線邊際=0.0016
- momentum_momentum_1d: IC均值=0.0238, IR=0.26, 偏好=top, 短線邊際=0.0016
- ranking_momentum_rank_cross_section: IC均值=0.0151, IR=0.18, 偏好=top, 短線邊際=0.0016

## 因子強度（Top 15 依 IC 絕對值）
- volatility_volatility_parkinson: IC均值=0.0428, IC正向比=67.1%, 短線邊際=0.0018
- volatility_volatility_intraday: IC均值=0.0417, IC正向比=67.5%, 短線邊際=0.0018
- hybrid_turnover_volatility_interaction: IC均值=0.0416, IC正向比=65.0%, 短線邊際=0.0020
- volatility_volatility_intraday_log: IC均值=0.0413, IC正向比=67.5%, 短線邊際=0.0018
- volatility_volatility_rank_cross_section: IC均值=0.0409, IC正向比=68.3%, 短線邊際=0.0018
- ranking_volatility_percentile: IC均值=0.0409, IC正向比=68.3%, 短線邊際=0.0018
- price_position_gap_log: IC均值=0.0387, IC正向比=68.5%, 短線邊際=0.0019
- price_position_gap_abs: IC均值=0.0385, IC正向比=68.9%, 短線邊際=0.0019
- momentum_momentum_5d: IC均值=0.0366, IC正向比=64.8%, 短線邊際=0.0018
- volatility_volatility_5d: IC均值=0.0316, IC正向比=62.9%, 短線邊際=0.0018
- price_position_gap: IC均值=0.0315, IC正向比=69.7%, 短線邊際=0.0016
- volatility_volatility_20d: IC均值=0.0308, IC正向比=56.7%, 短線邊際=0.0014
- ranking_gap_percentile: IC均值=0.0302, IC正向比=71.4%, 短線邊際=0.0016
- hybrid_vol_momentum_combined: IC均值=0.0298, IC正向比=63.9%, 短線邊際=0.0016
- momentum_momentum_1d: IC均值=0.0238, IC正向比=59.3%, 短線邊際=0.0016

## 因子強度（Top 15 依 pooled IC）
- price_position_gap_log: pooled_IC=0.0337, 短線邊際=0.0019
- price_position_gap_abs: pooled_IC=0.0334, 短線邊際=0.0019
- volatility_volatility_rank_cross_section: pooled_IC=0.0314, 短線邊際=0.0018
- ranking_volatility_percentile: pooled_IC=0.0314, 短線邊際=0.0018
- volatility_volatility_parkinson: pooled_IC=0.0307, 短線邊際=0.0018
- volatility_volatility_intraday: pooled_IC=0.0303, 短線邊際=0.0018
- volatility_volatility_intraday_log: pooled_IC=0.0300, 短線邊際=0.0018
- hybrid_turnover_volatility_interaction: pooled_IC=0.0300, 短線邊際=0.0020
- ranking_gap_percentile: pooled_IC=0.0268, 短線邊際=0.0016
- price_position_gap: pooled_IC=0.0265, 短線邊際=0.0016
- momentum_momentum_5d: pooled_IC=0.0264, 短線邊際=0.0018
- volatility_volatility_5d: pooled_IC=0.0225, 短線邊際=0.0018
- hybrid_vol_momentum_combined: pooled_IC=0.0201, 短線邊際=0.0016
- volatility_volatility_20d: pooled_IC=0.0193, 短線邊際=0.0014
- turnover_turnover_ratio_20d: pooled_IC=0.0171, 短線邊際=0.0013
