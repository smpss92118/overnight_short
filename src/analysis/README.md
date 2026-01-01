# Analysis 模块 - 因子计算和 IC 分析

**模块路径**: `/Users/sony/ml_stock/dilsy_short/overnight/src/analysis/`
**核心类**: `FactorEngine` (factor_engine.py), `IcAnalysis` (ic_analysis.py)
**职责**: 50+ 候选因子生成和信息系数分析
**状态**: ✅ Production Ready

---

## 模块概述

Analysis 模块负责从原始的 OHLCV 数据生成 50+ 个候选因子，并通过信息系数（IC）分析判断各因子的预测能力。基于 IC 分析，系统筛选出 Top 5 最有效的因子用于信号生成。

```
原始行情数据 [1533 × 1 day]
  (sid, date, open, high, low, close, volume, turnover)
    ↓
[FactorEngine] 计算基础指标
  - 滚动均值 (5日、20日)
  - 波动率 (日内、5日、20日)
  - 价格位置和缺口
    ↓
[FactorEngine] 按族群生成因子
  - 成交量族 (volume_*)
  - 成交额族 (turnover_*)
  - 波动率族 (volatility_*)
  - 价格位置族 (position_*)
  - 动量族 (momentum_*)
  - 排名族 (rank_*)
  - 混合族 (hybrid_*)
    ↓
50+ 候选因子 DataFrame
    ↓
[IcAnalysis] 计算 IC (与 T+1 日收益的相关性)
    ↓
Top 5 IC 排名因子
  - volume_vol_ratio_1d/5d
  - volume_vol_change_pct_1d
  - turnover_turnover_ratio_1d/5d
  - (参考 logs/PHASE_1_SUMMARY.md)
```

---

## 入口点

### 主类: `FactorEngine`

**位置**: `src/analysis/factor_engine.py`

**初始化**:
```python
from analysis.factor_engine import FactorEngine
import pandas as pd

# data_df 应包含列: [sid, name, date, open, high, low, close, volume, turnover, prev_close, is_limit_up]
engine = FactorEngine(data_df)
```

**核心方法**:

#### `generate_all_factors()` - 生成所有因子
```python
factors_df = engine.generate_all_factors()

# 返回 DataFrame:
# - 行: 等同于输入数据
# - 列: [sid, name, date, close, is_limit_up] + 50+ 个因子列
# - 因子按族群命名: volume_*, turnover_*, volatility_*, 等
```

#### 因子族群详解

**1. 成交量族 (Volume)**
- `volume_1d`: 当日成交量
- `volume_5d_ma`: 5 日成交量均值
- `volume_20d_ma`: 20 日成交量均值
- `volume_vol_ratio_1d_5d`: 1 日 vs 5 日成交量比
- `volume_vol_change_pct_1d`: 1 日成交量环比变化
- ...

**2. 成交额族 (Turnover)**
- `turnover_1d`: 当日成交额
- `turnover_5d_ma`: 5 日成交额均值
- `turnover_20d_ma`: 20 日成交额均值
- `turnover_ratio_1d_5d`: 1 日 vs 5 日成交额比
- `turnover_change_pct_1d`: 1 日成交额环比变化
- ...

**3. 波动率族 (Volatility)**
- `volatility_1d`: 日内波动率 (high - low) / close
- `volatility_5d`: 5 日波动率 (std of daily_pct_change)
- `volatility_20d`: 20 日波动率
- ...

**4. 价格位置族 (Position)**
- `close_position`: 收盘在日内范围的位置 (0-1)
- `intraday_volatility`: 日内波动 (high - low) / close
- `gap`: 开盘缺口 (open - prev_close) / prev_close
- ...

**5. 动量族 (Momentum)**
- `momentum_1d`: 1 日收益率 (close - prev_close) / prev_close
- `momentum_5d`: 5 日累计收益率
- `momentum_acceleration_1d`: 动量加速度
- ...

**6. 排名族 (Ranking)**
- `rank_volume_1d`: 成交量百分位排名
- `rank_turnover_1d`: 成交额百分位排名
- ...

**7. 混合族 (Hybrid)**
- 多个因子的组合或交互项
- 例: `hybrid_volume_momentum`: 成交量 × 动量

---

## 依赖关系

### 内部依赖

无。Analysis 模块是独立的，不依赖其他 src 模块。

### 外部依赖

```python
import pandas as pd           # 数据处理
import numpy as np            # 数值计算
import logging                # 日志记录
```

### 数据依赖

**输入**: 原始日频 OHLCV 数据
- 数据源: `/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet/`
- 股票数: 1533
- 列: [sid, name, date, open, high, low, close, volume, turnover, is_limit_up, prev_close]

**输出**: 50+ 个候选因子 DataFrame

---

## 关键决策

### 为什么选择 Top 5 因子？

**见**: ADR-001-signal-generation-strategy.md

**简要**:
- Exp_001 验证显示 Top 5 因子组合获得 Sharpe 3.02
- Exp_002 (扩展到 Top 10, 70% 阈值) 反而降低 Sharpe 到 1.69
- **结论**: 品质优于数量，Top 5 是最优选择 ✅

### Top 5 IC 排名因子是哪 5 个？

**参考**: logs/PHASE_1_SUMMARY.md

基于 2023-2025 年 3 年回测数据，IC (信息系数) 最高的 5 个因子是：
1. volume_vol_ratio_1d/5d
2. volume_vol_change_pct_1d
3. turnover_turnover_ratio_1d/5d
4. ... (详见 PHASE_1_SUMMARY.md)

---

## IC 分析工具

### `IcAnalysis` 类 (ic_analysis.py)

**用途**: 计算因子的信息系数（IC），判断因子有效性

```python
from analysis.ic_analysis import IcAnalysis

# 初始化
ic = IcAnalysis(factors_df, returns_df)

# 计算 IC
ic_values = ic.compute_ic()  # Dict: {factor_name: ic_value}

# 排序因子
top_factors = ic.get_top_factors(k=5)  # 返回 Top 5 因子名称
```

**IC 的含义**:
- IC = Correlation(因子值, T+1日收益)
- IC > 0.1: 强信号 ✅
- 0.05 < IC < 0.1: 中等信号
- IC < 0.05: 弱信号 ❌

---

## 因子验证

### `FactorValidator` 类 (factor_validator.py)

**用途**: 验证因子的统计特性和有效性

```python
from analysis.factor_validator import FactorValidator

validator = FactorValidator(factors_df)

# 检查因子的基本统计
stats = validator.check_basic_stats()
# 返回: {
#   "mean": ...,
#   "std": ...,
#   "min": ...,
#   "max": ...,
#   "skewness": ...,
#   "kurtosis": ...
# }

# 检查因子的分布
validator.plot_factor_distribution(factor_name)

# 检查因子间的相关性
correlation = validator.compute_correlation()
```

---

## 计算细节

### 基础指标计算

```python
# 滚动均值（按股票分组计算）
data['vol_ma5'] = data.groupby('sid')['volume'].transform(
    lambda x: x.rolling(5, min_periods=1).mean()
)

# 波动率（日内）
data['intraday_volatility'] = (data['high'] - data['low']) / data['close']

# 收益率
data['daily_pct_change'] = (data['close'] - data['open']) / data['open']

# 波动率（5日）
data['volatility_5d'] = data.groupby('sid')['daily_pct_change'].transform(
    lambda x: x.rolling(5, min_periods=1).std()
)
```

### 因子生成

**百分位排名**:
```python
# 对每个因子，计算全市场百分位排名（0-100）
factors_df['rank_volume_1d'] = factors_df['volume_1d'].rank(pct=True) * 100
```

**相对比值**:
```python
# 1日 vs 5日的比值因子
factors_df['volume_vol_ratio_1d_5d'] = factors_df['volume_1d'] / (factors_df['volume_5d_ma'] + 1e-8)
```

---

## 特性和限制

### 特性

✅ **多维度因子**: 50+ 个因子涵盖价量的各个维度
✅ **按族群组织**: 便于理解和调试
✅ **可扩展**: 易于添加新的因子
✅ **高效计算**: 全市场 1533 支股票约 2-5 秒

### 限制

⚠️ **基于历史数据**: IC 分析基于过去 3 年数据，无法保证未来有效性
⚠️ **无极值处理**: 极端值（涨停、跌停）会影响某些因子
⚠️ **无缺失值填充**: 若某支股票数据缺失，会影响滚动均值计算

---

## 使用示例

### 场景 1: 计算因子并输出到 CSV

```python
from analysis.factor_engine import FactorEngine
import pandas as pd

# 加载数据
data = pd.read_csv("stock_data.csv")

# 生成因子
engine = FactorEngine(data)
factors = engine.generate_all_factors()

# 保存到 CSV
factors.to_csv("factors_output.csv", index=False)
```

### 场景 2: 计算 IC 并找出 Top 因子

```python
from analysis.ic_analysis import IcAnalysis

# 计算 IC
ic = IcAnalysis(factors_df, returns_df)
ic_values = ic.compute_ic()

# 排序
top_factors = sorted(ic_values.items(), key=lambda x: x[1], reverse=True)[:5]
print(f"Top 5 factors: {[f[0] for f in top_factors]}")
```

### 场景 3: 验证因子质量

```python
from analysis.factor_validator import FactorValidator

validator = FactorValidator(factors_df)

# 检查基本统计
for factor in ['volume_1d', 'turnover_1d']:
    stats = validator.check_basic_stats(factor)
    print(f"{factor}: mean={stats['mean']:.2f}, std={stats['std']:.2f}")
```

---

## 输出文件

### factors.csv (完整因子数据)

**生成方式**: Pipeline.\_generate\_signals() 输出的 signals.csv

**列**:
- 基础信息: sid, name, date, open, high, low, close, volume, turnover, is_limit_up
- 50+ 个因子列: volume_*, turnover_*, volatility_*, momentum_*, 等
- 信号列: base_signal, combined_score, high_score_signal, final_signal

**行**: 所有 1533 支股票 × 所有交易日

**用途**: 事后分析、因子调试、回测验证

---

## 相关 ADR

- **ADR-001**: Signal Generation Strategy (为什么选 Top 5 因子)

---

## 故障排除

### 问题 1: 因子包含 NaN 值

**原因**:
- 某支股票数据缺失（新股）
- 滚动均值的初始 min_periods=1 处理不足

**解决**:
```python
# 检查 NaN
print(factors_df.isna().sum())

# 填充 NaN (前向填充或填充均值)
factors_df = factors_df.fillna(method='ffill').fillna(factors_df.mean())
```

### 问题 2: 某个因子全为相同值

**原因**: 因子计算逻辑错误或数据异常

**诊断**:
```python
# 检查因子的方差
print(factors_df['factor_name'].var())

# 若为 0，说明因子无差异
```

### 问题 3: 计算速度很慢

**原因**: 数据量过大或 groupby 操作低效

**优化**:
```python
# 使用 Polars 替代 Pandas (更快)
import polars as pl
data_pl = pl.from_pandas(data)
```

---

**版本**: 1.0
**最后更新**: 2026-01-01
**状态**: ✅ Production Ready
