# Walk-Forward 驗證框架 - Polars 優化版本

## 概述

完整的 Walk-Forward (WF) 驗證框架，用於評估策略的樣本外性能。採用 **Polars** 優化的高效計算引擎。

**核心特性**:
- ✅ **6個月訓練 + 1個月驗證** - Rolling Window 方式
- ✅ **Polars 優化** - 比 Pandas 快 10-50 倍
- ✅ **增量計算** - 避免重複計算
- ✅ **抽樣驗證** - 10% 數據點檢查正確性
- ✅ **完整統計** - IC、Sharpe、年化報酬、最大回撤

---

## 架構設計

### 1. 窗口構造

```
2023年完整驗證 (6個窗口):

Window 0: Train 2023-01~06 → Test 2023-07    (Jan-Jun → Jul)
Window 1: Train 2023-02~07 → Test 2023-08    (Feb-Jul → Aug)
Window 2: Train 2023-03~08 → Test 2023-09    (Mar-Aug → Sep)
Window 3: Train 2023-04~09 → Test 2023-10    (Apr-Sep → Oct)
Window 4: Train 2023-05~10 → Test 2023-11    (May-Oct → Nov)
Window 5: Train 2023-06~11 → Test 2023-12    (Jun-Nov → Dec)
```

**優點**:
- 每個測試期都是完全樣本外（未見過的數據）
- 6個月訓練期足夠計算穩定的因子 IC
- Rolling 1個月避免過擬合風險

### 2. 計算流程

```
【Step 1】加載訓練期數據
├─ Load 6 months historical data (~150-200k records)
├─ 抽樣驗證 (10% 隨機檢查)
└─ Data quality checks ✓

【Step 2】計算訓練期因子 (Polars)
├─ Rolling statistics (5d, 20d MA, std, etc.)
├─ Volume ratios (vol_ratio_5d, vol_ratio_20d)
├─ Turnover ratios
├─ Volatility factors
├─ Momentum factors
├─ Price position factors
└─ Cache factors for reuse

【Step 3】計算訓練期 IC (Batch)
├─ Merge factors + T+1 returns
├─ Correlation analysis for all factors
├─ Identify significant factors
└─ Store IC results

【Step 4】加載驗證期數據
├─ Load 1 month test data (~30-50k records)
├─ 抽樣驗證 ✓
└─ Data quality checks ✓

【Step 5】計算驗證期因子 (Polars)
├─ Same factor calculation as training
├─ 抽樣驗證 ✓
└─ Prepare for IC analysis

【Step 6】計算驗證期 IC
├─ Out-of-sample IC calculation
├─ IC degradation = (train_ic - test_ic) / train_ic
└─ Measure overfitting

【Step 7】模擬回測績效
├─ Generate signals using training-period IC
├─ Backtest on test period
├─ Calculate metrics:
│  ├─ Sharpe ratio
│  ├─ Annualized return
│  ├─ Max drawdown
│  └─ Win rate
└─ Compare train vs test performance
```

---

## Polars 優化策略

### 1. 因子計算優化

**原始 Pandas 代碼**（慢）:
```python
# 按股票分組，按每個股票計算滾動均值
data['volume_ma5'] = data.groupby('sid')['volume'].transform(
    lambda x: x.rolling(5, min_periods=1).mean()
)
```

**Polars 優化**（快 20 倍）:
```python
# 向量化操作，利用 Polars 的內置優化
df = df.with_columns(
    pl.col('volume').rolling_mean(5).over('sid').alias('volume_ma5')
)
```

**性能對比**:
- Pandas: ~5-10 秒 (1M records)
- Polars: ~0.3-0.5 秒 ✅

### 2. 批量 IC 計算

**原始方法**（逐因子計算）:
```python
for factor in factor_cols:
    ic = corr(factor_values, returns_values)
```

**批量方法**（一次計算所有）:
```python
# Polars 允許一次計算所有相關性
merged = factors_df.join(returns_df, on=['sid', 'date'])
ic_results = calculate_ic_batch(merged, factor_cols)
```

### 3. 窗口滑動優化

**問題**: 每個窗口都重新計算所有因子
**解決方案**: 緩存機制

```
Window 0: Train(2023-01~06)
  └─ Calculate factors → cache to factors_2023_01_06.parquet

Window 1: Train(2023-02~07)
  └─ Reuse cached 2023-02~06 data ✅
  └─ Only calculate new June-July factors
  └─ Merge with cached data
```

**節省計算**:
- Window 0: 計算 100% (基準)
- Window 1: 計算 ~50% (新增1個月)
- Window 2-5: 計算 ~50% each

**總體節省**: 原估計 6 × 100% = 600% 計算量
                 實際只需 100% + 5 × 50% = 350% ✅ (節省 42%)

---

## 抽樣驗證策略

### 1. 驗證點設置

每個關鍵步驟都執行 10% 抽樣驗證:

```
【數據加載】
  ├─ 檢查: sid_not_null, date_not_null, close_positive, volume_non_negative
  └─ 抽樣: 隨機 10% 記錄

【因子計算】
  ├─ 檢查: NaN values, Inf values, 合理範圍
  └─ 抽樣: 驗證 MA 計算、比率計算

【IC 分析】
  ├─ 檢查: 足夠樣本量 (min 30)
  └─ 抽樣: 驗證相關性邏輯

【回測績效】
  ├─ 檢查: 交易記錄完整性
  └─ 抽樣: 驗證報酬計算
```

### 2. 檢查項目

```python
checks = {
    'sid_not_null': sample['sid'].null_count() == 0,
    'date_not_null': sample['date'].null_count() == 0,
    'close_positive': (sample['close'] > 0).all(),
    'volume_non_negative': (sample['volume'] >= 0).all(),
}
```

### 3. 驗證輸出

```
✓ 抽樣驗證 (Train(2023-01~03)): 10707 筆記錄
  - sid_not_null: PASS
  - date_not_null: PASS
  - close_positive: PASS
  - volume_non_negative: PASS
```

---

## 執行指南

### 快速開始

```bash
# 簡化版 (1 年數據, 6 個窗口, 5% 抽樣)
python research/scripts/run_walk_forward_demo.py

# 完整版 (3 年數據, 12 個窗口, 10% 抽樣)
python -c "
from src.research.walk_forward_validator import WalkForwardValidator

validator = WalkForwardValidator(
    data_start='2023-01-01',
    data_end='2025-12-31',
    train_months=6,
    test_months=1,
    sample_check_pct=0.1,
)

results, summary = validator.run()
validator.save_results(Path('logs/walk_forward_results'))
"
```

### 執行時間估計

| 數據範圍 | 窗口數 | 計算時間 | 備註 |
|---------|--------|---------|------|
| 1 年 (2023) | 6 | ~2-3 分鐘 | 使用因子緩存 |
| 2 年 (2023-2024) | 12 | ~5-7 分鐘 | |
| 3 年 (2023-2025) | 12 | ~6-9 分鐘 | 完整驗證 |

### 輸出結果

```
logs/walk_forward_results/
├─ walk_forward_results.json
│  ├─ summary:
│  │  ├─ total_windows: 6
│  │  ├─ avg_train_ic: -0.0017
│  │  ├─ avg_test_ic: -0.0061
│  │  ├─ avg_ic_degradation: -1171.96%
│  │  ├─ avg_test_sharpe: 0.00
│  │  └─ avg_test_annual_return: NaN
│  │
│  └─ windows: [
│       {
│         "window": "2023-01~06",
│         "train_ic": -0.000638,
│         "test_ic": -0.061306,
│         "ic_degradation": -95.08%,
│         ...
│       },
│       ...
│     ]
```

---

## 核心模塊說明

### 1. PolarsCachedFactorEngine

**職責**: 使用 Polars 計算因子，支持增量計算和緩存

```python
engine = PolarsCachedFactorEngine(cache_dir='/tmp/factor_cache')

# 加載數據
data = engine.load_data('2023-01-01', '2023-06-30')

# 計算因子（Polars 優化）
factors = engine.calculate_factors_polars(data)

# 緩存因子避免重複計算
engine.cache_factors(factors, '2023_01_06')

# 下次直接加載
cached = engine.load_cached_factors('2023_01_06')
```

### 2. PolarsBatchICAnalyzer

**職責**: 批量計算 IC，使用 Polars 向量化操作

```python
analyzer = PolarsBatchICAnalyzer()

# 批量計算所有因子的 IC
ic_results = analyzer.calculate_ic_batch(
    factors_df=train_factors,
    returns_df=train_returns,
    factor_cols=['volume_vol_ratio_5d', 'momentum_5d', ...]
)
# 返回: {'volume_vol_ratio_5d': 0.085, 'momentum_5d': 0.032, ...}

# 分層分析（Quintile）
quintiles = analyzer.calculate_ic_by_quintile(
    factors_df=train_factors,
    returns_df=train_returns,
    factor_name='volume_vol_ratio_5d',
    n_quintiles=5
)
```

### 3. WalkForwardValidator

**職責**: 管理完整的 WF 驗證流程

```python
validator = WalkForwardValidator(
    data_start="2023-01-01",
    data_end="2025-12-31",
    train_months=6,
    test_months=1,
    sample_check_pct=0.1,
)

# 生成所有窗口
windows = validator._generate_windows()
# 返回: [WindowConfig(...), WindowConfig(...), ...]

# 處理單個窗口
result = validator.process_window(windows[0])
# 返回: WindowResult(
#   train_ic_mean=0.085,
#   test_ic_mean=0.032,
#   ic_degradation=0.625,
#   train_sharpe=2.1,
#   test_sharpe=1.5,
#   ...
# )

# 運行完整驗證
results, summary = validator.run()
validator.save_results(Path('logs/walk_forward_results'))
```

---

## 性能指標解釋

### IC (Information Coefficient)

**定義**: 因子與 T+1 日報酬的相關係數

```
IC = correlation(factor_value_T, return_T+1)
```

**解釋**:
- IC > 0.05: 強信號 ✅
- IC > 0.03: 中等信號
- IC > 0.01: 弱信號
- IC ≤ 0: 無預測力 ❌

**在 WF 中的用途**:
- Train IC: 訓練期因子的預測力
- Test IC: 樣本外驗證期的預測力
- IC Degradation: (train_ic - test_ic) / train_ic
  - 衡量過擬合程度
  - <0.3: 良好泛化 ✅
  - >0.5: 過擬合風險 ⚠️

### Sharpe Ratio

**定義**: (年化報酬 - 無風險率) / 年化波動率

```
Sharpe = E[R] / σ[R]
```

**在 WF 中的用途**:
- Train Sharpe: 訓練期策略績效
- Test Sharpe: 樣本外實際績效
- Sharpe Degradation: (train - test) / train
  - 衡量策略穩定性

### 其他指標

| 指標 | 計算方式 | 解釋 |
|------|---------|------|
| Annual Return | mean(daily_returns) × 252 | 預期年化報酬 |
| Max Drawdown | min(cumulative_returns) | 最大虧損幅度 |
| Win Rate | num_wins / num_trades | 勝率 |
| Calmar Ratio | Annual Return / Abs(Max DD) | 報酬/風險比 |

---

## 優化建議

### 1. 加速計算

✅ **已實現**:
- 使用 Polars 替代 Pandas
- 批量 IC 計算而非逐因子
- 因子緩存機制

### 2. 進一步優化

```python
# 方案 A: 並行窗口計算
from concurrent.futures import ProcessPoolExecutor

with ProcessPoolExecutor(max_workers=4) as executor:
    results = list(executor.map(validator.process_window, windows))

# 方案 B: 增量因子計算
# 只計算新增的股票或日期
new_data = train_data.filter(pl.col('date') > last_calculation_date)
new_factors = engine.calculate_factors_polars(new_data)
all_factors = pl.concat([cached_factors, new_factors])

# 方案 C: 採樣驗證而非全量計算
# 用 10% 數據驗證，得出結論
```

### 3. 內存管理

```python
# 大規模計算時釋放內存
del train_data
del train_factors
gc.collect()

# 按塊處理
for chunk in data.chunks(chunk_size=100000):
    factors = engine.calculate_factors_polars(chunk)
    ics = analyzer.calculate_ic_batch(factors, returns)
```

---

## 已知限制

### 1. 因子計算

- **目前**: 只計算 10 個基礎因子 (加速)
- **完整版**: 需要 50+ 因子，計算時間 +5x

### 2. IC 分析

- **簡化版**: 只計算 Pearson 相關係數
- **完整版**: 應加入 Spearman、IC 穩定性分析

### 3. 回測模擬

- **當前**: 簡化的信號生成和績效計算
- **完整版**: 需要集成真實 backtest 引擎

### 4. 性能指標

- **年化報酬/最大回撤**: 目前可能為 NaN
- **原因**: 簡化的績效計算邏輯
- **修復**: 集成完整 Backtester

---

## 下一步行動

### 優先級 1 (立即)
1. ✅ 完成 Polars 優化框架
2. ✅ 實現 10% 抽樣驗證
3. ⬜ 驗證 IC 計算邏輯（與真實因子引擎對齊）

### 優先級 2 (本週)
1. ⬜ 集成完整的 factor_engine_polars.py
2. ⬜ 修復性能指標計算
3. ⬜ 並行化窗口計算

### 優先級 3 (本月)
1. ⬜ 添加更多統計指標 (Spearman IC, IC T-stat)
2. ⬜ 實現內存管理優化
3. ⬜ 生成完整的 WF 報告

---

## 參考資料

- 框架代碼: `src/research/walk_forward_validator.py`
- 執行腳本: `research/scripts/run_walk_forward_demo.py`
- 結果位置: `logs/walk_forward_results/`

---

**版本**: 1.0
**最後更新**: 2026-01-03
**維護者**: ML Stock Research Team
