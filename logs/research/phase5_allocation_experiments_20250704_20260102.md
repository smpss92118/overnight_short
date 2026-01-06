# Phase 5 資金分配實驗報告（繁體中文）

- 期間：2025-07-04 ~ 2026-01-02
- 基準設定檔：`config/phase5_runtime_short_top15_profit_bias.yaml`

| 模式 | max_positions | 年化報酬(%) | Sharpe | MDD(%) | 總交易 | 每日平均交易 |
| --- | --- | --- | --- | --- | --- | --- |
| equal_budget_greedy | None | 153.26 | 2.53 | -20.65 | 424 | 3.42 |
| equal_budget_greedy_top8 | 8 | 153.14 | 2.53 | -20.65 | 423 | 3.41 |
| equal_budget_greedy_top5 | 5 | 135.27 | 2.13 | -29.64 | 406 | 3.27 |
| score_weighted | None | -25.12 | -0.19 | -79.84 | 58 | 0.47 |
| rank_weighted | None | -75.81 | -1.37 | -51.63 | 15 | 0.12 |
