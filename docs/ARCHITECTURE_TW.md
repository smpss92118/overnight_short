# Phase 5 專案架構與流程（繁體中文版）

## 1. 專案目標
本專案為 Phase 5 日內/隔日做空訊號系統，核心特點：
- 使用多因子 + 動態 IC 權重
- 每日生成做空清單
- 以 T+1 開盤做空、收盤回補的執行模型

## 2. 資料來源
- **主資料路徑**：`/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet`
- 讀取函式：`src/utils/data_loader.py` → `prepare_backtest_data()`
- 資料欄位含：`sid, name, date, open, high, low, close, volume, turnover, is_limit_up`

## 3. 核心流程（每日）
執行入口：`src/pipeline/phase5_daily_signal.py`

### 過濾條件與數值（現行設定）
以下皆來自 `config/phase5_runtime.yaml`：
- 股票代碼：`sid_regex = "^[1-9][0-9]{3}$"`（只保留 1~9 開頭的 4 位數）
- 處置股過濾：`disposition_filter.enabled = true`
  - 來源資料夾：`/Users/sony/ml_stock/stock/data/raw/disposition`
- 漲停排除：`exclude_limit_up = true`
- 流動性門檻：`min_turnover_millions = 10`
- 訊號篩選：`bottom_percentile = 20`（取最低 20%）
- 交易成本：`execution.transaction_cost_pct = 0.002`（來回各 0.1%）
- 漲停延後回補：`execution.limit_up_delay_enabled = true`
- IC 門檻：`ic_weighting.top_n = 0` / `ic_weighting.min_abs = 0.0`（0 = 不啟用）

### 步驟 A. 載入與前處理
- 由 `prepare_backtest_data()` 載入指定時間窗資料
- 依 `sid_regex` 過濾股票（預設為 1~9 開頭的 4 位數）

### 步驟 B. 因子計算（Polars）
- 引擎：`src/analysis/factor_engine_polars.py`
- 計算 Phase 5 的 56 因子（與 config 對齊）

### 步驟 C. 因子快取
- 快取路徑：`logs/factor_cache/`
- 每個交易日一份 parquet（`factors_YYYYMMDD.parquet`）
- 初次計算較慢、後續每日更新只需增量計算

### 步驟 D. IC 權重
- 訓練窗：`train_window_days`（預設 180 交易日）
- 計算每個因子與 T+1 報酬的 IC，轉為動態權重
- 可選 IC 門檻：`top_n` / `min_abs`（用於只保留最有效因子）

### 步驟 E. 生成訊號
- 每檔股票計算加權分數
- 取 bottom_percentile（預設 20%）作為做空清單
- 依 `min_turnover_millions` 做流動性過濾

### 步驟 F. 資金配置
- 預設資金 50 萬
- 每檔最小 1 張（1000 股）
- 依分數由低到高配置

## 4. 輸出檔案
每日輸出到 `logs/daily_signals/YYYY/`，包含：
- `YYYYMMDD_signals.csv`
- `YYYYMMDD_stats.json`
- `YYYYMMDD_execution.json`
- `YYYYMMDD_report.txt`

## 5. 排程
- launchd：`com.sony.mlstock.overnight-signals.plist`
- 執行內容：`python src/pipeline/phase5_daily_signal.py`

## 6. 回測執行方式
回測入口：`src/pipeline/phase5_backtest.py`

範例：
```
python src/pipeline/phase5_backtest.py --start-date 2025-01-02 --end-date 2025-12-31
```

輸出位置：
- `logs/backtests/YYYY-YYYY/phase5_backtest_summary_YYYYMMDD_YYYYMMDD.json`
- `logs/backtests/YYYY-YYYY/phase5_backtest_daily_YYYYMMDD_YYYYMMDD.csv`

## 7. 參數搜尋（策略再挖掘）
入口：`src/pipeline/phase5_optimize.py`

範例：
```
python src/pipeline/phase5_optimize.py --config config/phase5_optimize.yaml
```

輸出位置：
- `logs/research/phase5_optimize_results_YYYYMMDD_YYYYMMDD.json`
- `logs/research/phase5_optimize_report_YYYYMMDD_YYYYMMDD.md`
- `logs/research/phase5_optimize_top_YYYYMMDD_YYYYMMDD.csv`

## 8. 主要設定檔
- `config/phase5_runtime.yaml`
  - 資料來源
  - 因子清單
  - IC 窗口
  - 流動性與訊號門檻
  - 資金與輸出路徑
- `config/phase5_optimize.yaml`
  - 搜尋區間
  - 參數格點
  - 目標門檻
  - 報告輸出路徑
