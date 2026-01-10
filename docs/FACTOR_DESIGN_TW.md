# 價量供需因子設計（短視窗 / 日頻 OHLCV）

目標：
- 只用 OHLCV（日頻）
- 視窗短（0~5 日），避免依賴長期資料
- 各因子涵蓋不同維度，避免高度同質

## 資料欄位來源
- 原始欄位：`open, high, low, close, volume`
- 衍生欄位：`turnover`（成交額）, `prev_close`, `gap`（開盤與前收差）

## 因子矩陣（互補設計）

### A. 價格形態 / 供需壓力（單日）
1. `supply_demand_body_ratio`
   - `(close - open) / (high - low)`
   - 方向性與有效做功強度
2. `supply_demand_clv`
   - `(close - low) / (high - low)`
   - 收盤落點偏好（買盤/賣盤主導）
3. `supply_demand_upper_wick_ratio`
   - `(high - max(open, close)) / (high - low)`
   - 上方供給壓力強度
4. `supply_demand_lower_wick_ratio`
   - `(min(open, close) - low) / (high - low)`
   - 下方需求支撐強度

### B. 盤中效率 / 熵（單日）
5. `supply_demand_efficiency`
   - `abs(close-open) / (high-low)`
   - 越高越趨勢、越低越混亂
6. `supply_demand_entropy`
   - `(high-low) / (abs(close-open)+1e-8)`
   - 路徑長度 vs 位移（高熵）

### C. 隔夜跳空 / 供需失衡（1~5 日）
7. `supply_demand_gap_pct`
   - `(open - prev_close) / prev_close`
8. `supply_demand_gap_reversal`
   - `gap * daily_pct_change`
   - 跳空後是否被吃回
9. `supply_demand_gap_zscore_5d`
   - `gap / rolling_std(gap, 5)`
   - 異常跳空指標（短窗）

### D. 量能衝擊 / 資金密度（3~5 日）
10. `supply_demand_volume_ratio_3d`
    - `volume / ma(volume,3)`
11. `supply_demand_volume_ratio_5d`
    - `volume / ma(volume,5)`
12. `supply_demand_turnover_ratio_3d`
    - `turnover / ma(turnover,3)`
13. `supply_demand_turnover_ratio_5d`
    - `turnover / ma(turnover,5)`

### E. 價量衝突 / 反轉風險（3 日）
14. `supply_demand_volume_price_divergence`
    - `sign(daily_pct_change) * volume_ratio_3d`
    - 價上量縮 / 價下量縮的訊號

### F. 物理量化（短窗）
15. `supply_demand_residual_impulse`
    - `sign(daily_pct_change) * efficiency * volume_ratio_3d`
    - 動能殘留
16. `supply_demand_hooke_compression`
    - `(1 - clv) * entropy * volume_ratio_3d`
    - 壓縮到極限、易反彈

## 設計原則（避免同質）
- 形態（A）與 熵（B）互補：同一根 K 線但不同物理面向
- Gap（C）與 量能（D）互補：隔夜衝擊 vs 當日資金密度
- 物理量化（F）不是重複因子，而是 A/B/D 的非線性結合

## 使用提醒
- 這些因子已在 `src/analysis/factor_engine_polars.py` 內實作
- 預設策略目前未啟用，需在設定檔內加入因子名稱
- 若要做 OOS 或 walk-forward，請先切分訓練/測試以避免偷看
