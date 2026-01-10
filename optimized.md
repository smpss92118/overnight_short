# 優化狀態（繁體中文）

## 目前採用策略設定
- 設定檔：`config/phase5_runtime_short_top15_profit_bias.yaml`
- 訊號方向：`top`（取前 15% 做空）
- Profit bias：
  - `momentum_momentum_5d` +0.15
  - `ranking_gap_percentile` +0.06
- 資金模式：`total_capital`
- 分配邏輯：`equal_budget_greedy`（分數高到低、回填剩餘資金）
- 流動性門檻：`turnover >= 10M`
- 處置過濾：啟用
- 交易成本：來回 0.2%
- 漲停：
  - 當日訊號排除：`limit_up_pct=0.09`
  - 回測延後回補：`traditional_limit_up_pct=0.097`

## 歷史最佳結果（研究期內）
以下為過往研究的最佳組合摘要（請視需要重跑回測以確認）：
- 組合：`ic_top_n=5` + gap 0.06（profit bias 0.15 / 0.06）
- 區間：2025-07-04 ~ 2026-01-02
- 年化報酬：~153%
- Sharpe：~2.53
- MDD：~-20.65%
- 來源：`docs/RESEARCH_SUMMARY_TW.md`

## 目前風險與限制
- 動態因子 + 短視窗在 OOS 期容易過度追逐噪音
- 訊號量與資金上限存在 trade-off（高分訊號少、資金利用率下降）
- 排除當日漲停對訊號品質有正面影響，但會壓縮樣本

## 下一步建議
1) 用固定因子池 + 適度 IC 門檻，避免過度頻繁更新
2) 探索高分段訊號（例如 top 10% 或 score >= 3）
3) 資金分配優化（score_weighted / rank_weighted）並比對 Sharpe
