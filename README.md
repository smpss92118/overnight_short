# Overnight Phase 5 (繁體中文)

此專案提供 Phase 5 的每日做空訊號與回測流程，並套用真實交易條件（處置過濾、流動性門檻、交易成本、漲停延後回補等）。

## 目前策略設定（重要）
- Runtime 設定檔：`config/phase5_runtime_short_top15_profit_bias.yaml`
- 核心邏輯：`src/phase5/engine.py`
- 回測引擎：`src/phase5/backtest.py`
- 因子計算：`src/analysis/factor_engine_polars.py`
- 做空報酬計算：`src/utils/short_returns.py`
- 每日訊號流程：`src/pipeline/phase5_daily_signal.py`
- 回測流程：`src/pipeline/phase5_backtest.py`

## 策略邏輯詳解（依程式碼）
### 1) 資料載入與 Universe
- 每次執行會載入 `lookback_calendar_days=900` 日資料（`prepare_backtest_data`）。  
- 股票代碼限制：`^[1-9][0-9]{3}$`（四位數、1~9 開頭）。  
- 日行情欄位包含 `open/close/turnover/is_limit_up` 等，用於篩選與報酬計算。

### 2) 因子計算與快取（rolling）
- 因子由 `PolarsFactorEngine.generate_all_factors()` 計算。  
- 每日快取到 `logs/factor_cache/factors_YYYYMMDD.parquet`。  
- 若快取缺失，會用 `lookback_trading_days=60` 的區間重新計算並補齊。

### 3) 因子清單與「可用因子」選擇
- 目前設定檔中的 15 個因子（`phase5.factors.names`）：  
  - `hybrid_turnover_volatility_interaction`  
  - `price_position_gap_log`  
  - `price_position_gap_abs`  
  - `volatility_volatility_parkinson`  
  - `volatility_volatility_intraday`  
  - `volatility_volatility_intraday_log`  
  - `volatility_volatility_rank_cross_section`  
  - `ranking_volatility_percentile`  
  - `volatility_volatility_5d`  
  - `momentum_momentum_5d`  
  - `hybrid_turnover_momentum_interaction`  
  - `price_position_gap`  
  - `ranking_gap_percentile`  
  - `momentum_momentum_1d`  
  - `ranking_momentum_rank_cross_section`  
- 實際使用因子 = 設定清單 ∩ 因子快取可用欄位。  
- 若缺失會被跳過並記錄 warning。

### 4) Rolling IC 權重計算
- 使用 `train_window_days=180` 交易日滾動計算 IC。  
- 權重更新頻率：`update_frequency_days=20`（約每 20 個交易日更新一次）。  
- 權重日期的計算方式：  
  - `weight_date = target_date - (target_idx % 20)`  
  - 因此權重不一定每天重算，但每個交易日都會使用「最近一次更新的權重」。  
- IC 目標：`short_return`（做空報酬），由 `compute_short_returns` 計算：  
  - 進場：T+1 開盤價  
  - 回補：T+1 收盤價  
  - 若遇漲停，延後到非漲停日回補  
  - 交易成本：來回 0.2%（`transaction_cost_pct=0.002`）  
- IC 篩選條件：  
  - `min_ic_samples=30`（樣本不足不納入）  
  - `ic_min_abs=0`、`ic_top_n=0`（目前未啟用額外 gating）  
  - `use_absolute_ic=false`（保留 IC 正負號）  
- 權重計算：  
  - 以 IC 值正負號加權、以 |IC| 總和正規化  
  - 若全部無效，退回等權重

### 5) 訊號分數計算與權重調整
- 每個因子先做當日橫斷面 z-score。  
- 以 IC 權重加總得到 `signal_score`。  
- 另外再加上 profit bias（同樣用 z-score）：  
  - `momentum_momentum_5d` +0.15  
  - `ranking_gap_percentile` +0.03  

### 6) 訊號篩選（每日）
- 排除漲停當日訊號（`exclude_limit_up=true`）。  
  - 已測試關閉後績效顯著惡化（詳見 `optimized.md`），目前必須維持啟用。  
- 排除處置股（`disposition_filter_enabled=true`）。  
- 成交額門檻：`turnover >= 10M`。  
- 依 `signal_rank_pct` 排名取 top 15% 做空訊號（`signal_side=top`）。  
- 其他篩選功能（`selected_rank_pct_*`、`delay_risk_filters`）目前未啟用。

### 7) 每日更新是否 rolling？
- 是。每天都會計算當日因子並更新訊號清單。  
- 權重使用 rolling 180 交易日資料，但只在每 20 日更新一次。  
- 因此每日清單會變動，但權重不一定每天重新估計。

### 8) 資金分配（回測 vs 每日清單）
- 回測使用 full allocation（round-robin 填滿 50 萬）邏輯。  
- 每日訊號報告使用 `engine._calculate_position_sizing` 的等額分配邏輯。  
  - 若要兩者一致，可調整每日清單的配置方法。

## 資料來源
- 日行情（parquet）：`/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet`
- 處置股（parquet）：`/Users/sony/ml_stock/stock/data/raw/disposition`

## 每日訊號產出（正式）
輸出路徑：`logs/daily_signals/YYYY/`
- `YYYYMMDD_report.txt`：人類可讀清單  
- `YYYYMMDD_execution.json`：執行清單  
- `YYYYMMDD_signals.csv`：完整訊號  
- `YYYYMMDD_stats.json`：統計資訊  

範例：`logs/daily_signals/2026/20260102_report.txt`

## 回測輸出
回測結果固定輸出為：
- `logs/backtests/2024-2026/phase5_backtest_summary_20241004_20260102.json`
- `logs/backtests/2024-2026/phase5_backtest_daily_20241004_20260102.csv`
- `logs/backtests/2024-2026/phase5_backtest_trades_20241004_20260102.csv`

## 排程（每日晚間）
Launchd plist：`com.sony.mlstock.overnight-signals.plist`  
目前執行命令：  
`python src/pipeline/phase5_daily_signal.py --config config/phase5_runtime_short_top15_profit_bias.yaml`

若需重新載入：
```
launchctl unload /Users/sony/ml_stock/dilsy_short/overnight/com.sony.mlstock.overnight-signals.plist
launchctl load /Users/sony/ml_stock/dilsy_short/overnight/com.sony.mlstock.overnight-signals.plist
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

回測（固定區間）：
```
python src/pipeline/phase5_backtest.py --start-date 2024-01-03 --end-date 2026-01-02 --config config/phase5_runtime_short_top15_profit_bias.yaml
```
