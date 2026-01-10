# Overnight Phase 5（繁體中文）

此專案是「Phase 5 隔日做空訊號系統」，專注於每日訊號產出與可重現的回測流程，並套用真實交易限制（處置過濾、流動性門檻、交易成本、漲停延後回補）。目前已精簡專案，只保留日常必須的程式與文件。

## 目前採用設定
- 主要設定檔：`config/phase5_runtime_short_top15_profit_bias.yaml`
- 預設設定檔：`config/phase5_runtime.yaml`（與主要設定內容一致）
- 核心引擎：`src/phase5/engine.py`
- 回測引擎：`src/phase5/backtest.py`
- 因子引擎：`src/analysis/factor_engine_polars.py`
- 日常入口：`src/pipeline/phase5_daily_signal.py`
- 回測入口：`src/pipeline/phase5_backtest.py`

## 資料來源
- 日行情資料：`/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet`
- 處置股票：`/Users/sony/ml_stock/stock/data/raw/disposition`

## 專案精簡後的結構
- `src/phase5/`：策略核心（引擎、回測、資金配置、設定）
- `src/analysis/`：因子計算（Polars 引擎）
- `src/utils/`：資料讀取與 short_return 計算
- `src/pipeline/`：僅保留日常與回測入口
- `docs/`：架構與研究摘要文件
- `config/`：策略設定（僅保留必要檔案）
- `logs/`：每日訊號與因子快取（其餘歷史研究輸出已清理）

## 策略邏輯（依程式碼）
### 1) Universe 與過濾
- 股票代碼：`^[1-9][0-9]{3}$`（四位數、1~9 開頭）
- 處置股過濾：啟用
- 成交額門檻：`turnover >= 10M`
- 排除當日漲停訊號：`exclude_limit_up=true`

### 2) 因子計算與快取
- 由 `PolarsFactorEngine.generate_all_factors()` 計算全量因子。
- 快取寫入 `logs/factor_cache/factors_YYYYMMDD.parquet`。
- 缺失快取時會用 `lookback_trading_days=60` 補齊。

### 3) IC 權重（rolling）
- 使用 `train_window_days=180` 計算因子 IC。
- 權重更新頻率：`update_frequency_days=20`（每 20 交易日重算）。
- 目標：`short_return`（含成本 + 漲停延後）。
- IC 篩選：`ic_top_n=5`、`ic_min_abs=0`。

### 4) 分數與訊號
- 每日橫斷面 z-score 後加權求和 → `signal_score`。
- Profit bias：
  - `momentum_momentum_5d` +0.15
  - `ranking_gap_percentile` +0.06
- 依 `signal_rank_pct` 取前 15%（`signal_side=top`）作為做空清單。

### 5) 回測執行邏輯（T+1）
- T 日收盤選股 → T+1 開盤放空 → 收盤回補。
- 若 T+1 漲停（傳統 9.7%）則延後回補至非漲停日。
- 交易成本：來回 0.2%（`transaction_cost_pct=0.002`）。

## 設定說明
- `lookback_calendar_days=0`：載入可用的完整資料區間（不限制 900 天）。

## 每日訊號輸出
輸出路徑：`logs/daily_signals/YYYY/`
- `YYYYMMDD_report.txt`：人類可讀清單
- `YYYYMMDD_execution.json`：執行清單
- `YYYYMMDD_signals.csv`：完整訊號
- `YYYYMMDD_stats.json`：統計資訊

## 回測輸出
回測輸出位置（執行時產生）：
- `logs/backtests/YYYY-YYYY/phase5_backtest_summary_YYYYMMDD_YYYYMMDD.json`
- `logs/backtests/YYYY-YYYY/phase5_backtest_daily_YYYYMMDD_YYYYMMDD.csv`
- `logs/backtests/YYYY-YYYY/phase5_backtest_trades_YYYYMMDD_YYYYMMDD.csv`

## 排程（每日晚間）
Launchd plist：`com.sony.mlstock.overnight-signals.plist`
目前執行命令：
```
python src/pipeline/phase5_daily_signal.py --config config/phase5_runtime_short_top15_profit_bias.yaml
```

## 執行方式
每日訊號（今日）：
```
python src/pipeline/phase5_daily_signal.py --config config/phase5_runtime_short_top15_profit_bias.yaml
```

每日訊號（指定日期）：
```
python src/pipeline/phase5_daily_signal.py --date 2026-01-02 --config config/phase5_runtime_short_top15_profit_bias.yaml
```

回測：
```
python src/pipeline/phase5_backtest.py --start-date 2025-01-07 --end-date 2026-01-02 --config config/phase5_runtime_short_top15_profit_bias.yaml
```

## 文件索引
- 架構與流程：`docs/ARCHITECTURE_TW.md`
- 研究摘要：`docs/RESEARCH_SUMMARY_TW.md`
- 供需因子設計：`docs/FACTOR_DESIGN_TW.md`
- 現況最佳設定與建議：`optimized.md`
