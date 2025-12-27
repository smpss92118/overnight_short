# 台股做空當沖研究路線圖 (scheduler.md)

本文件定義了專案的研究進度與開發規範。後續所有因子研究、策略開發與回測驗證皆須遵循此路線圖。

---

## 🚀 雙軌並進：研究核心邏輯

1. **因子海選 (Factor Generation)**：廣泛生成技術、籌碼、波動率因子。
2. **雙軌驗證 (Dual Validation)**：
    - **Track A (廣度)**：計算 IC/IR，篩選具長期預測力的打分因子 (Scoring)。
    - **Track B (深度)**：透過極端樣態挖掘，尋找進場濾網 (Filtering)。
3. **策略融合**：以 Track A 為核心訊號，Track B 為風險避雷針。

---

## Phase 1: 數據清洗與目標定義 (Infrastructure)

*確保數據嚴謹，嚴禁未來數據 (Look-ahead bias)。*

1. **基礎數據處理**
    - **對齊**：使用 `Polars` 進行 `Left Join` 行情表與法人表。
    - **Lag 處理**：所有因子計算僅能使用 **「昨天的數據」** + **「今天的開盤價 (Open)」**。
2. **建立 Label (預測目標)**
    - `Ret_Raw`：做空原始報酬。
    - `Ret_Net`：`Ret_Raw` - 0.0025 (扣除摩擦成本)。
    - `Target_Rank`：當日 `Ret_Net` 的橫截面排序 (0~1)，用於 IC 分析。
3. **股票池濾網 (Universe)**
    - 排除處置股、全額交割、開盤漲跌停。
    - 價格門檻：`Open_Price >= 10`。
    - 流動性門檻：`Prev_Trade_Value >= 1000萬`。

---

## Phase 2: 擴充因子庫 (Comprehensive Factor Zoo)

### A. 價格動能與型態 (Price & Pattern)

- **Gap (跳空)**：`(Open - Prev_Close) / Prev_Close`
- **Intraday_Momentum (昨日日內動能)**：`(Prev_Close - Prev_Open) / Prev_Open`
- **Shadow_Ratio (上影線比例)**：昨日高點留下的壓力。
- **High_Low_Position (收盤位置)**：收盤相對於全日區間的位置。

### B. 趨勢與乖離 (Trend & Mean Reversion)

- **Bias_5d / Bias_20d (乖離率)**：判斷股價是否過熱。
- **RSI_Trend (相對強弱)**：判斷強勢鈍化或反轉。
- **Volatility_ATR (波動率)**：確保做空有足夠的獲利空間。

### C. 籌碼因子 (Chip / Institutional Flows)

- **Foreign_Impact / Trust_Impact**：外資與投信的買賣超佔比。
- **Chip_Divergence (土洋對作)**：偵測法人多空對峙。
- **Dealer_Hedging (自營商避險)**：捕捉隔日沖特性。

### D. 量價結構 (Volume Structure)

- **Volume_Ratio (量比)**：昨日爆量狀況。
- **Turnover_Rate (週轉率)**：籌碼換手熱度。

---

## Phase 3: 雙軌分析流程 (Dual-Track Analysis)

*資料切分：Training (2021-2023.06) vs Testing (2023.07-Now)。分析僅在 Training Set 執行。*

### Track A: 全樣本統計 (IC / IR Analysis)

- **Spearman Rank Correlation**：計算各因子與 `Target_Rank` 的關聯度。
- **篩選標準**：IC 絕對值 > 0.03 且 IR > 0.5。

### Track B: 極端樣態挖掘 (Classification Mining)

- **分組分析**：將樣本分為 Big_Win (前10%), Big_Loss (後10%), Normal。
- **非線性特徵**：尋找在特定閾值下（如 Gap > 3%）表現突出的因子。
- **條件機率**：計算 `P(Big_Loss | Factor > X)` 作為避雷依據。

---

## Phase 4: 因子篩選與策略組裝 (Selection & Assembly)

1. **Alpha 因子 (得分)**：高 IC/IR 因子標準化加權，算出 `Short_Score`。
2. **Filter 因子 (開關)**：極端挖掘結論，用於剔除高風險標的。

---

## Phase 5: 嚴格回測與驗證 (Backtest)

1. **樣本內 (In-Sample)**：調整權重，觀察 Sharpe Ratio 與 MDD。
2. **樣本外 (Out-of-Sample)**：跑 2023.07 之後數據，檢查 IC 衰退與一致性。
3. **歸因檢查**：獲利是否過度集中於少數交易日。
