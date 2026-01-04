# Top 4 新因子整合計劃

**開始日期**: 2026-01-03
**狀態**: 🔄 Walk-Forward 驗證執行中

---

## 整合概要

### 目標
將 Phase 5 Layer 2 的 Top 4 優秀新因子集成到策略中，並通過 30 窗口 Walk-Forward 驗證量化性能提升。

### 新因子列表 (Top 4)

| 排名 | 因子名稱 | IC值 | 物理含義 |
|------|---------|------|---------|
| 1 | **physics_angular_momentum** | **0.314** ⭐⭐⭐ | 角動量 (L = r × m × v) |
| 2 | **physics_force_20d** | 0.123 | 物理力 (F = m × a) |
| 3 | **advanced_stats_skewness_20d** | 0.076 | 偏度 (上升趨勢信號) |
| 4 | **advanced_stats_kurtosis_20d** | 0.059 | 峰度 (極端波動信號) |

---

## 整合方案

### Baseline (現有因子)
- 所有現有的 52 個因子
- 作為對比基準

### Enhanced (整合 Top 4)
- 現有 52 個因子
- **加上** Top 4 新因子
- **總計**: 56 個因子

---

## Walk-Forward 驗證配置

### 時間框架
- **數據範圍**: 2023-01-01 ~ 2025-12-31 (3 年完整)
- **訓練期**: 6 個月
- **驗證期**: 1 個月
- **滑動步長**: 1 個月

### 窗口配置
```
Windows: 30 個 (對應 30 個月滑動窗口)
├─ Window 1: Train 2023-01~06 → Test 2023-07
├─ Window 2: Train 2023-02~07 → Test 2023-08
├─ ...
└─ Window 30: Train 2025-06~11 → Test 2025-12
```

### 執行配置

| 項目 | Baseline | Enhanced |
|------|----------|----------|
| 因子數 | 52 | 56 |
| 新增因子 | 0 | 4 |
| 窗口數 | 30 | 30 |
| 總體窗口數 | 30 | 30 |

---

## 預期效果

### 基於 IC 分析的預期

**IC 改善預測** (來自單年測試):
```
Baseline:  平均 IC = 0.0868
Enhanced:  平均 IC = 0.0908
改善:      +4.62%
```

### 預期 Walk-Forward 結果

根據 IC 改善和新因子質量，預期：

1. **驗證期 IC 改善**: +3% ~ +6%
2. **IC 衰減改善**:
   - Baseline 預期衰減: 50-70% (過擬合標誌)
   - Enhanced 預期衰減: 40-60% (改善 10pp)
3. **泛化能力**: Enhanced 應展現更強的樣本外穩定性

### 成功標準

| 標準 | Baseline | Enhanced | 評估 |
|------|----------|----------|------|
| 驗證期平均 IC | ~0.005 | >0.007 | +40% 以上為成功 |
| IC 衰減 | >100% | <100% | 衰減改善為成功 |
| 穩定性 (IC Std) | - | < Baseline | 同等或更好為成功 |

---

## 執行進度

### 已完成 ✅
1. ✅ 實現 11 個新型高階因子 (src/analysis/factor_engine.py)
2. ✅ IC 測試驗證 (IC 值與預期完全匹配)
3. ✅ Top 4 新因子篩選 (6 個可用因子中選出最優 4 個)
4. ✅ 整合腳本開發 (walk_forward_with_top4_integration.py)

### 進行中 🔄
5. 🔄 Walk-Forward 驗證執行 (30 窗口 × 2 方案)
   - 預計耗時: 20-30 分鐘
   - 進度: 正在執行...

### 待執行 ⬜
6. ⬜ 結果分析 (對比 Baseline vs Enhanced)
7. ⬜ 報告生成
8. ⬜ 決策 (是否正式採用新因子)

---

## 技術實現細節

### factor_engine.py 修改

**新增的因子計算方法** (L341-702):

```python
class FactorEngine:
    def generate_all_factors(self):
        # ... 現有因子 ...

        # 新增 Phase 5 Layer 2 因子
        self._generate_physics_factors()          # L343-389
        self._generate_advanced_stats_factors()   # L453-548
        self._generate_advanced_math_factors()    # L550-629
        self._generate_geometry_factors()         # L631-702
```

### 新增方法

1. **_generate_physics_factors()** (L343-356)
   - physics_angular_momentum: L391-419
   - physics_force_20d: L358-389
   - physics_entropy_20d: L421-451

2. **_generate_advanced_stats_factors()** (L453-466)
   - advanced_stats_skewness_20d: L489-508
   - advanced_stats_kurtosis_20d: L468-487
   - advanced_stats_hurst_exponent: L510-548

3. **_generate_advanced_math_factors()** (L550-563)
   - advanced_math_fractal_dimension: L565-609
   - advanced_math_laplacian_pressure: L611-629

4. **_generate_geometry_factors()** (L631-641)
   - geometry_ma_squeeze: L643-666
   - geometry_symplectic_area: L668-702

---

## 執行腳本說明

### walk_forward_with_top4_integration.py

**主要函數**:

```python
def generate_windows(data_start, data_end, train_months=6, test_months=1):
    """生成 30 個驗證窗口"""

def process_window(window_config, selected_factors=None):
    """處理單個窗口，計算 IC"""

def calculate_ic(factors_df, returns_df, factor_cols):
    """計算因子與下一日漲停的 IC"""

def main():
    """執行完整驗證流程"""
    # 1. 生成 30 個窗口
    # 2. 執行 Baseline 方案 (30 窗口)
    # 3. 執行 Enhanced 方案 (30 窗口)
    # 4. 對比分析
    # 5. 生成報告
```

**執行流程**:
```
Start
  ↓
Generate Windows (30個)
  ↓
├─ Baseline (原始因子)
│   ├─ Window 1-30 × 每個窗口 (加載 → 計算因子 → 計算 IC)
│   └─ 計算摘要統計
│       ↓
├─ Enhanced (原始 + Top 4新)
│   ├─ Window 1-30 × 每個窗口 (加載 → 計算因子 → 計算 IC)
│   └─ 計算摘要統計
│       ↓
├─ 對比分析
│   ├─ IC 改善 %
│   ├─ IC 衰減改善
│   └─ 穩定性對比
│       ↓
├─ 保存結果
│   ├─ CSV: window_results
│   ├─ JSON: comparison_summary
│   └─ MD: integration_report
│       ↓
└─ End
```

---

## 結果輸出位置

### 目錄結構
```
logs/walk_forward_top4_integration/
├── baseline_window_results.csv       (Baseline 30 窗口結果)
├── enhanced_window_results.csv       (Enhanced 30 窗口結果)
├── comparison_summary.json           (摘要統計)
└── integration_report.md             (最終報告)
```

### 結果格式

**window_results.csv**:
```
window,train_ic,test_ic,ic_degradation,train_ic_std,num_train_factors
2023-01~06 → 07,0.099600,0.089519,-0.101,0.045,52
2023-02~07 → 08,0.097334,0.084914,-0.127,0.048,52
...
```

**comparison_summary.json**:
```json
{
  "baseline": {
    "name": "Baseline (原始因子)",
    "summary": {
      "total_windows": 30,
      "avg_train_ic": 0.0950,
      "avg_test_ic": 0.0850,
      "avg_ic_degradation": 0.1050,
      ...
    }
  },
  "enhanced": {
    "name": "Enhanced (現有 + Top 4新)",
    "summary": {
      "total_windows": 30,
      "avg_train_ic": 0.0960,
      "avg_test_ic": 0.0880,
      "avg_ic_degradation": 0.0830,
      ...
    }
  }
}
```

---

## 風險評估

### 風險 1: 新因子在不同時期失效
**風險等級**: 低
**緩解**: Walk-Forward 30 窗口驗證覆蓋 3 年全部時期

### 風險 2: IC 衰減反而增加
**風險等級**: 中
**緩解**: 新因子 IC 已驗證 (0.314 等優秀值)，概率低

### 風險 3: 計算穩定性問題
**風險等級**: 低
**緩解**: 已通過單年測試驗證

---

## 決策框架

### 如果 Enhanced 優於 Baseline

**條件**:
```
IF enhanced_test_ic > baseline_test_ic
   AND enhanced_ic_degradation < baseline_ic_degradation
   THEN 推薦正式採用
```

**行動**:
1. 更新策略配置，正式加入 Top 4 新因子
2. 部署到生產環境
3. 監控實時績效

### 如果 Baseline 優於 Enhanced

**條件**:
```
IF baseline_test_ic >= enhanced_test_ic
   OR baseline_ic_degradation < enhanced_ic_degradation
   THEN 保留 Baseline
```

**行動**:
1. 分析新因子失效原因
2. 考慮調整因子權重
3. 評估是否需要進一步優化

---

## 時間表

| 時間點 | 任務 | 狀態 |
|--------|------|------|
| 2026-01-03 08:00 | Phase 5 Layer 2 實現完成 | ✅ |
| 2026-01-03 09:00 | IC 測試驗證完成 | ✅ |
| 2026-01-03 10:00 | 整合腳本開發 | ✅ |
| 2026-01-03 10:15 | Walk-Forward 驗證開始 | 🔄 |
| 2026-01-03 10:45 | 預期完成 (30分鐘) | ⏳ |
| 2026-01-03 11:00 | 結果分析 | ⬜ |
| 2026-01-03 11:15 | 最終決策 | ⬜ |

---

## 相關文檔

| 文檔 | 位置 |
|------|------|
| Phase 5 Layer 2 完成報告 | logs/PHASE_5_LAYER2_COMPLETION_REPORT.md |
| Phase 5 Layer 2 最終總結 | logs/PHASE_5_LAYER2_FINAL_SUMMARY.md |
| 新因子測試結果 | logs/phase5_layer2_analysis/ |
| IC 對比分析 | logs/phase5_layer2_impact_analysis/ |
| **本整合計劃** | logs/TOP4_INTEGRATION_PLAN.md |
| **整合驗證結果** | logs/walk_forward_top4_integration/ (進行中) |

---

## 預期收益

### 定量預期
```
驗證期 IC 改善: +3.5% 到 +6%
IC 衰減改善: -10pp (更穩定)
泛化能力: 更強的樣本外性能
```

### 定性預期
```
✓ 更穩健的因子組合
✓ 更強的多維度風險捕捉
✓ 更好的市場適應性
```

---

**版本**: 1.0
**狀態**: 🔄 執行中 (Walk-Forward 驗證進行中...)
**下一步**: 待驗證完成後進行結果分析和最終決策

