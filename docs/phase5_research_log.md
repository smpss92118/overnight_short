# Phase 5 研究紀錄（繁體中文）

## 研究目標
- 目標：年化報酬 ≥ 250%、Sharpe ≥ 2.5、MDD ≥ -20%
- 約束條件：
  - 資金上限 50 萬（非複利）
  - 交易成本來回 0.2%
  - 流動性門檻：成交額 ≥ 10M
  - Universe：`^[1-9][0-9]{3}$`（1~9 開頭的 4 位數股票）
  - 處置股過濾啟用
  - T 日收盤選股，T+1 開盤放空，收盤回補
  - 漲停延後回補

## 資料範圍
- 原始資料來源：`/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet`
- 本輪研究回測區間：2024-10-04 ~ 2026-01-02
- 重要說明：IC 訓練視窗 180 交易日，實際可回測起始日會自動往後推，候選回測以 2025-07-04 ~ 2026-01-02 為主。

## 主要實驗與結果

### 1) 基準組（IC 權重 + gap 0.03）
- 設定：`ic_top_n=0`、gap=0.03、momentum=0.15、top 15%
- 結果：年化 150.67%、Sharpe 2.37、MDD -24.19
- 來源：`logs/research/phase5_candidate_backtests_profit_bias_20250704_20260102.json`

### 2) gap 權重掃描
- 嘗試：gap=0.03/0.06/0.09/0.12
- 結果：gap=0.06 最高（年化 155.64%、Sharpe 2.42、MDD -25.25）
- 來源：`logs/research/phase5_candidate_backtests_weight_grid_20250704_20260102.json`

### 3) IC Top-N 篩選
- 嘗試：`ic_top_n=5`、`ic_top_n=8`、`ic_min_abs=0.02`
- 結果：`ic_top_n=5` 最佳（年化 148.83%、Sharpe 2.55、MDD -21.39）
- 來源：`logs/research/phase5_candidate_backtests_ic_gating_20250704_20260102.json`

### 4) 結合最佳設定（最終採用）
- 設定：`ic_top_n=5` + gap=0.06（momentum=0.15、top 15%）
- 結果：年化 153.26%、Sharpe 2.53、MDD -20.65
- 來源：`logs/research/phase5_candidate_backtests_ic5_gap006_20250704_20260102.json`

### 5) 回歸式權重（Regression / Ridge）
- 嘗試：lambda 0.0 / 0.1 / 1.0 / 5.0
- 結果：最佳 lambda 1.0 仍顯著弱於 IC 權重（年化 129.21%、Sharpe 2.00、MDD -37.50）
- 來源：`logs/research/phase5_candidate_backtests_regression_lambda_20250704_20260102.json`

### 6) 市場 Regime 門檻（模擬）
- 嘗試：只在市場較弱時進場（market_ret_1d <= p50）
- 結果：Sharpe 2.74、MDD -17.07，但年化降至 121.21%
- 來源：`logs/research/phase5_market_gating_sim_20241004_20260102.json`

## 結論與目前採用設定
- 目前最佳組合為：
  - `ic_top_n=5` + gap 0.06
  - 年化 153.26%、Sharpe 2.53、MDD -20.65
  - 回測檔案：`logs/research/phase5_candidate_backtests_ic5_gap006_20250704_20260102.json`
- 仍未達成終極目標（年化 ≥ 250%），後續若需提升年化，需引入新因子或新的訊號結構（單靠權重微調已接近天花板）。

## 現行執行設定
- 日常訊號設定檔：`config/phase5_runtime_short_top15_profit_bias.yaml`
  - `ic_top_n=5`
  - gap=0.06
  - momentum=0.15
  - top 15% 做空
