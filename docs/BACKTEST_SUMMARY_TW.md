# 回測結果總結（繁體中文版）

本報告彙整目前保留於 `logs/results/` 的主要回測結果，並提供比較摘要。

## 1. 主要策略對比摘要

| 策略 | 年化報酬 | Sharpe | 勝率 | 交易數 | 最大回撤 |
| --- | --- | --- | --- | --- | --- |
| Phase 5 Layer3 (Strategy B, 50萬本金) | 122.68% | 2.17 | 54.0% | 250 | -20.86% |
| Exp_001 (Top 5, 80%) | 100.99% | 3.02 | 54.77% | 199 | -16.51% |
| Exp_002 (Top 5, 70%) | 102.09% | 1.69 | 50.70% | 357 | -31.90% |
| Signal_Ready | -10,196.21% | -14.57 | 37.89% | 22,858 | N/A |

來源檔案：
- Phase 5 Layer3：`logs/results/phase5_layer3_constrained/strategy_b/50萬本金/metrics.json`
- Exp_001：`logs/results/exp_001/metrics.json`
- Exp_002：`logs/results/exp_002/metrics.json`
- Signal_Ready：`logs/results/signal_ready_annual_summary.json`

## 2. 關鍵觀察
- **Phase 5 Layer3 (Strategy B)** 年化報酬最高，但 Sharpe 低於 Exp_001；適合追求收益而容忍較高波動。
- **Exp_001** Sharpe 最佳，回撤也較低，但年化略低於 Phase 5。
- **Exp_002** 放寬門檻後交易數增加，但 Sharpe 明顯下降且回撤變大。
- **Signal_Ready** 長期績效顯著為負，屬於已淘汰方案。

## 3. 其他回測結果位置
- `logs/results/exp_###/`：其他實驗版本
- `logs/results/exp_optimization_comparison/`：多版本優化比較
- `logs/results/walkforward/`：Walk-forward 結果
- `logs/results/daily_rolling_validation/`：日度 Rolling 結果

## 4. 舊版回測與研究資料
已移入 archive：
- `archive/research/`
- `archive/root/`

