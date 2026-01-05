# 優化狀態（繁體中文）

## 目前策略設定
- 設定檔：`config/phase5_runtime_short_top15_profit_bias.yaml`
- 訊號方向：`top`（取前 15% 做空）
- 分數加權（profit bias）：
  - `momentum_momentum_5d`: +0.15
  - `ranking_gap_percentile`: +0.03
- 資金模式：`total_capital`
- 分配邏輯：full allocation（round-robin 逐筆填滿資金）
- 約束條件：
  - 處置股過濾：啟用  
  - 成交額門檻：>= 10M  
  - 交易成本：來回 0.2%  
  - 漲停延後回補：啟用  
  - 排除漲停當日：`exclude_limit_up=true`

## 最新回測（目前策略）
來源：
- `logs/backtests/2024-2026/phase5_backtest_summary_20241004_20260102.json`

績效：
- 區間：2024-10-04 ~ 2026-01-02
- 總交易：1,041
- 勝率：56.10%
- 總報酬：187.22%
- 年化報酬：155.20%
- Sharpe：2.62
- 最大回撤：-37.81%
- 平均單筆報酬：0.441%
- 漲停延後率：4.03%

## 重要測試：關閉漲停排除（exclude_limit_up=false）
結果已確認嚴重惡化：
- 總報酬：-25.25%
- 年化報酬：-20.93%
- Sharpe：-0.29
- 最大回撤：-123.62%
- 漲停延後率：7.28%

結論：目前必須保留 `exclude_limit_up=true`，否則 IC 訓練與訊號品質會明顯劣化。

## 下一步改進方向（建議）
1) 降低訊號比例至 top 12%  
   - 調整 `signals.bottom_percentile` 由 15 → 12  
   - 目標：提高訊號品質、降低回撤  
2) 以 `price_position_gap` 取代 `ranking_gap_percentile`  
   - 保留動能 0.15  
   - 新增 `price_position_gap` 0.02  
   - 移除 `ranking_gap_percentile`  

如果要繼續實驗，請指定要跑哪一個方向。
