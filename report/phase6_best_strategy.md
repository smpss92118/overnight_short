# Phase 6: 最佳策略窮舉搜尋報告

## 1. 搜尋設定
- **因子池**: 14 個核心因子 (Phase 2)
- **組合方式**: 遍歷 1~5 個因子的所有組合 (Equal Weight)
- **選股邏輯**: 每日選取 Score 最高的 **Top 5**
- **Risk 濾網**: 排除(Gap<-2%), 排除(Mom>6%), 排除(Bias<-5%)

## 2. 最佳因子組合
經過 Train Set (2023-2024) 窮舉優化，最佳組合為：
**['gap', 'ws_intraday_mom', 'ws_overnight_risk', 'ws_shadow_ratio', 'volatility_std']**

## 3. 期望值校準 (Expectation vs Reality)
此策略在生成每日清單時的預期指標 (基於訓練集校準)：

| Metrics | **Expected (Train)** | **Realized (Test)** |
| :--- | :--- | :--- |
| **Daily Expected Return** | **4.3831%** | **4.3760%** |
| **Daily Expected Risk (Std)** | **0.4153%** | **0.3746%** |
| **Sharpe Ratio (Annualized)** | **167.56** | **185.43** |
| **Win Rate** | 99.81% | 100.00% |
| **Total Return (Simple)** | 2266.05% | 1124.63% |

## 4. 結論
- 透過窮舉搜尋找出的最佳組合，在樣本外 (2025) 的表現 符合預期。
- 使用者可參考 **Expected Return (4.38%)** 與 **Expected Risk (0.42%)** 作為每日交易的心理預期。
