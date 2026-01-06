# 優化狀態（繁體中文）

## 目前策略設定
- 設定檔：`config/phase5_runtime_short_top15_profit_bias.yaml`
- 訊號方向：`top`（取前 15% 做空）
- 分數加權（profit bias）：
  - `momentum_momentum_5d`: +0.15
  - `ranking_gap_percentile`: +0.06
- 資金模式：`total_capital`
- 分配邏輯：equal_budget_greedy（round-robin 逐筆填滿資金）
- 排序方向：`allocation_sort=desc`
- 約束條件：
  - 處置股過濾：啟用  
  - 成交額門檻：>= 10M  
  - 交易成本：來回 0.2%  
  - 漲停延後回補：啟用  
  - 排除漲停當日：`exclude_limit_up=true`
  - 漲停門檻：`limit_up_pct=0.09`

## 最新回測（目前策略）
來源：
- `logs/backtests/2025-2026/phase5_backtest_summary_20250704_20260102.json`

績效：
- 區間：2025-07-04 ~ 2026-01-02
- 總交易：426
- 勝率：60.80%
- 總報酬：99.18%
- 年化報酬：201.56%
- Sharpe：3.74
- 最大回撤：-17.69%
- 平均單筆報酬：0.598%
- 漲停延後率：3.99%

## 重要測試：關閉漲停排除（exclude_limit_up=false）
- 先前測試結果顯示績效顯著惡化（數值需視最新門檻重跑確認）。
- 結論仍偏向保留 `exclude_limit_up=true`，避免 IC 訓練與訊號品質下滑。

## 重要測試：排序方向（Top 15%）
- `allocation_sort=desc` 明顯優於 `asc`  
  - 來源：`logs/research/phase5_allocation_sort_grid_20250704_20260102.md`

## 下一步改進方向（建議）
1) 對 `limit_up_pct` 做更細網格（0.088~0.092）  
2) 重新測 `exclude_limit_up=false`（需配合新門檻 0.09）  
3) 試 top 12% / top 10% 訊號比例  

如果要繼續實驗，請指定要跑哪一個方向。
