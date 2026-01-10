# Phase 5 專案架構與流程（精簡版）

## 1. 目標
Phase 5 是隔日做空訊號系統，核心重點：
- 多因子 + 動態 IC 權重
- 每日產生做空清單
- T 日選股、T+1 開盤放空、收盤回補（含漲停延後）

## 2. 資料來源
- 日行情：`/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet`
- 處置股：`/Users/sony/ml_stock/stock/data/raw/disposition`

## 3. 核心流程（每日）
入口：`src/pipeline/phase5_daily_signal.py`

### A. Universe 與過濾
- `sid_regex = ^[1-9][0-9]{3}$`
- `turnover >= 10M`
- 排除當日漲停（`limit_up_pct=0.09`）
- 排除處置股

### B. 因子計算（Polars）
- 引擎：`src/analysis/factor_engine_polars.py`
- 快取：`logs/factor_cache/factors_YYYYMMDD.parquet`
- 因子設計補充：`docs/FACTOR_DESIGN_TW.md`

### C. 動態 IC 權重
- 訓練窗：`train_window_days=180`
- 更新頻率：`update_frequency_days=20`
- 目標：`short_return`（含成本 + 漲停延後）
- 篩選：`ic_top_n=5`

### D. 訊號與分數
- `signal_score` = 因子 z-score × IC 權重
- Profit bias：
  - `momentum_momentum_5d` +0.15
  - `ranking_gap_percentile` +0.06
- 取前 15%（`signal_side=top`）作為做空清單

## 4. 回測流程
入口：`src/pipeline/phase5_backtest.py`
- T 日收盤選股
- T+1 開盤放空、收盤回補
- 若 T+1 漲停（`traditional_limit_up_pct=0.097`）則延後回補

## 5. 輸出與排程
- 每日輸出：`logs/daily_signals/YYYY/`
- 排程設定：`com.sony.mlstock.overnight-signals.plist`
