# Phase 5 策略報告（繁體中文版）

## 1. 策略摘要
Phase 5 為動態 IC 權重做空策略，透過 56 因子每天重新評估預測能力，並選取「分數最低的一段」做空，以降低噪音並提升訊號品質。

## 2. 核心邏輯
1. 使用 180 交易日作為 IC 訓練窗口
2. 計算各因子與 T+1 報酬的 IC
3. 以 IC 作為因子權重，生成加權分數
4. 取 bottom_percentile 作為做空訊號
5. T+1 開盤做空、收盤回補

## 3. 因子與權重
- 因子清單定義於 `config/phase5_runtime.yaml`
- 權重為每日動態 IC（非固定權重）

## 4. 風險控制
- 流動性門檻：`min_turnover_millions`
- 排除漲停：`exclude_limit_up`
- 資金限制：`max_portfolio_value`

## 5. 每日輸出報告
輸出路徑：`logs/daily_signals/`
- `YYYYMMDD_signals.csv`：完整訊號
- `YYYYMMDD_execution.json`：交易清單與部位配置
- `YYYYMMDD_stats.json`：統計摘要
- `YYYYMMDD_report.txt`：人類可讀報告（繁體中文）

## 6. 回測結果位置
- 舊版/研究回測結果已移入 `archive/`，若需查看：
  - `archive/root/`：階段性總結
  - `archive/research/`：研究回測腳本與輸出
- 現行回測成果仍保留於 `logs/results/`（若你想保留或整理，我可另行彙整）
