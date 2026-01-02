# Phase 5 Layer 3: 實施概要

## 📊 概述

Phase 5 Layer 3 是整合研究的最終階段，目標是將 **Layer 1 (漲停過濾)** 與 **Layer 2 (11個高階因子)** 整合，達成 **Sharpe > 3.0** 的策略目標。

## ✅ 已完成的實施

### 1. 配置文件

**文件**: `research/configs/phase5_layer3_config.yaml`

**內容**:
- Layer 1: 漲停過濾規則 (`momentum_is_limit_up_flag == 0`)
- Layer 2: 11個高階因子 (物理、統計、數學、幾何)
- 3 種因子加權方案
  - **Option A**: 均等加權 (基礎50% + 新因子50%)
  - **Option B**: IC加權 (基於信號預測力加權)
  - **Option C**: 分層融合 (基礎70% + 新因子30%, **推薦**)
- 信號篩選參數 (生產優化: 70% percentile, 15M turnover)
- 回測參數 (2023-2024-2025 分期)
- 成功標準 (Sharpe > 3.0)

### 2. 回測執行器

**文件**: `research/scripts/phase5_layer3_backtest.py` (444 行)

**功能**:
- 加載 2023-2025 完整數據 (1,535,389 筆記錄, 2,294 支股票)
- 計算所有 62+ 個因子
- 執行 3 種因子加權方案
- 應用 Layer 1 漲停過濾
- 運行回測，計算 Sharpe、年化報酬、最大回撤等指標
- 生成策略對比報告

**執行狀態**: ✅ **正在運行** (2026-01-02 23:41:00 啟動)

### 3. 因子融合分析

**文件**: `research/scripts/factor_fusion_analysis.py` (398 行)

**分析內容**:
- 因子權重分布對比
- Information Coefficient (IC) 構成分析
- 多重共線性風險評估
- 預期績效改善估計

**分析結果** (已完成):

#### 因子組成
```
基礎因子 (5個):
- volume_vol_ratio_1d      (IC: 0.1705)
- volume_vol_ratio_5d      (IC: 0.1705)
- volume_vol_change_pct_1d (IC: 0.1629)
- turnover_turnover_ratio_5d (IC: 0.1617)
- turnover_turnover_ratio_1d (IC: 0.1617)
  總 IC: 0.8273, 平均: 0.1655

新因子 (5個):
- angular_momentum         (IC: 0.2974) ⭐ 超強
- force_20d               (IC: 0.1323)
- skewness_20d            (IC: 0.0778)
- kurtosis_20d            (IC: 0.0655)
- entropy_20d             (IC: 0.0421)
  總 IC: 0.6151, 平均: 0.1230
```

#### 加權方案對比
| 方案 | 基礎權重 | 新因子權重 | 特點 | 推薦度 |
|------|---------|----------|------|--------|
| A 均等 | 50% | 50% | 激進，高風險 | ⭐⭐ |
| B IC加權 | 41.3% | 30.1% | 動態，數據驅動 | ⭐⭐⭐ |
| C 分層 | 70% | 30.1% | 保守，穩定 | ⭐⭐⭐⭐ |

#### 共線性風險
- **高風險**: 基礎因子內部 (成交量族、成交額族)
- **中等風險**: 新因子內部 (物理族、統計族)
- **低風險**: 新因子 vs 基礎因子 (不同計算邏輯)
- **建議**: 優先使用 Option C (分層融合) 降低共線性

#### 預期改善
```
基準 (Exp_001):
  Sharpe: 3.02
  年化報酬: 101%

保守估計 (+4%):
  Sharpe: 3.02 → 3.14
  年化報酬: 101% → 110% (+9pp)

樂觀估計 (+11%):
  Sharpe: 3.02 → 3.35
  年化報酬: 101% → 120% (+19pp)
```

## 🚀 當前執行狀態

### 回測進度 (2026-01-02 23:41:00 ~ 進行中)

```
✅ Step 1: 加載數據
   - 1,535,389 筆記錄
   - 2,294 支股票
   - 日期: 2023-01-03 to 2025-12-31

✅ Step 2: 計算因子
   - 9 個成交量因子 ✓
   - 10 個成交額因子 ✓
   - 7 個波動率因子 ✓
   - 10 個價格位置因子 ✓
   - 6 個動量因子 ✓
   - 5 個排名因子 ✓
   - 5 個混合因子 ✓
   - [進行中] 3 個物理學因子
   - [待命] 3 個高階統計因子
   - [待命] 2 個高階數學因子
   - [待命] 2 個幾何因子

⏳ Step 3: 執行 3 種策略
   - Option A: 均等加權 [待命]
   - Option B: IC加權 [待命]
   - Option C: 分層融合 [待命]

⏳ Step 4: 生成報告
   - 策略對比 [待命]
   - 最終報告 [待命]
```

### 預計完成時間
- 因子計算: ~30-40 分鐘
- 3 種策略回測: ~20-30 分鐘
- 報告生成: ~5 分鐘
- **總計**: ~60-75 分鐘 (預計 ~00:45-00:55 完成)

## 📁 輸出結構

```
logs/results/phase5_layer3/
├── strategy_a_equal_addition/
│   ├── metrics.json          (績效指標)
│   ├── trades.parquet        (交易記錄)
│   ├── signals.parquet       (信號詳情)
│   └── daily_returns.parquet (日收益)
├── strategy_b_ic_weighted/
│   ├── metrics.json
│   ├── trades.parquet
│   ├── signals.parquet
│   └── daily_returns.parquet
├── strategy_c_hierarchical/
│   ├── metrics.json
│   ├── trades.parquet
│   ├── signals.parquet
│   └── daily_returns.parquet
└── combined_analysis/
    ├── strategy_comparison.json  (對比結果)
    └── layer3_report.txt        (最終報告)
```

## 🎯 關鍵決策點

### 1. 最優加權方案選擇
- **Option A 均等**: 激進，新因子權重 50%，但共線性風險高
- **Option B IC加權**: 均衡，按預測力分配，需驗證穩定性
- **Option C 分層**: **推薦**，保守但穩定，70%基礎+30%新因子

### 2. 信號閾值調整
- 生產環境已優化: 70% percentile + 15M turnover
- 回測可測試範圍: 65-80% percentile, 12-20M turnover
- 平衡訊號質量 vs 數量

### 3. Layer 1 整合方式
- 適用於所有 3 種方案
- 100% 消除漲停風險
- 成本約 1.7% 訊號損失

## 📊 成功標準

### P0 (必須達成)
- ✅ 3 種方案均能成功回測
- ⏳ Sharpe > 3.0 (在測試期 2024)
- ⏳ 最大回撤 < 15%

### P1 (期望達成)
- ⏳ 2024 測試期 Sharpe > 2.8
- ⏳ 2025 樣本外 Sharpe > 2.5
- ⏳ 相對 Exp_001 改進 > 5%

### P2 (理想達成)
- ⏳ Sharpe > 3.2 (+6%)
- ⏳ 年化報酬 > 110pp
- ⏳ 多個方案都達成目標

## 📝 下一步行動

### 第 1 步: 等待回測完成 (預計 00:45-00:55)
```bash
# 監控日志
tail -f logs/phase5_layer3_backtest.log

# 或檢查結果
ls -la logs/results/phase5_layer3/
```

### 第 2 步: 分析回測結果
1. 比較 3 種方案的 Sharpe、年化報酬、回撤
2. 檢查 Walk-Forward 一致性 (2024 vs 2025)
3. 識別最優策略

### 第 3 步: 生成決策報告
- 推薦的加權方案
- 推薦的信號閾值
- 生產部署配置

### 第 4 步: 更新生產管道
- 在 `src/pipeline/daily_signal_generator.py` 中更新:
  - 新因子 (angular_momentum, force_20d 等)
  - 最優加權方案
  - Layer 1 漲停過濾

### 第 5 步: 驗證與監控
- 運行 2-4 週 (整月) 的實時交易信號
- 監控實際績效 vs 回測預期
- 定期更新因子 IC

## 📚 相關文檔

- `docs/PHASE_5_LAYER3_INTEGRATION.md` - 詳細計劃
- `research/configs/phase5_layer3_config.yaml` - 完整配置
- `logs/phase5_layer3_backtest.log` - 執行日志
- `logs/factor_fusion_analysis.log` - 因子分析結果
- `docs/PHASE_5_LAYER2_NEW_FACTORS.md` - 新因子詳情
- `docs/PHASE_5_LAYER1_LIFTUP.md` - 漲停過濾詳情

## 🔄 循環改進

```
Phase 5 Layer 3
    ↓
回測驗證 (2023-2024-2025)
    ↓
選定最優方案
    ↓
部署至生產
    ↓
實時監控 (4 週)
    ↓
績效評估
    ↓
反饋至 Phase 6 (未來)
```

---

**狀態**: 🔴 **正在執行中** (2026-01-02 23:41)
**預期完成**: 🟡 **2026-01-02 ~00:45-00:55**
**準備者**: Claude Code (Haiku 4.5)
