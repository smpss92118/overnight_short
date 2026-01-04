# Strategy 模块 - 信号生成和流动性验证

**模块路径**: `/Users/sony/ml_stock/dilsy_short/overnight/src/strategy/`
**核心类**: `SignalGenerator` (signal_generator.py)
**职责**: 多因子信号生成和流动性验证
**状态**: ✅ Production Ready

---

## 模块概述

Strategy 模块负责将计算好的因子组合成信号，经过流动性检验后输出最终的做空信号清单。核心算法是百分位排名组合，支持多种加权方式和阈值配置。

```
因子数据 DataFrame [1533 × 50+]
  (sid, date, 所有 50 个因子)
    ↓
[SignalGenerator] 选择 Top 5 IC 因子
  - volume_vol_ratio_1d/5d
  - volume_vol_change_pct_1d
  - turnover_turnover_ratio_1d/5d
  - ...
    ↓
[SignalGenerator] 计算百分位排名
  - 每个因子转换为 0-100 的排名值
    ↓
[SignalGenerator] 加权组合
  - 均等加权 (各 20%)
  - combined_score = (rank1 + rank2 + rank3 + rank4 + rank5) / 5
    ↓
[SignalGenerator] 阈值过滤
  - base_signal: turnover >= 20M
  - high_score_signal: combined_score >= 80 百分位
    ↓
[SignalGenerator] 流动性检验
  - 验证所有信号的成交额 >= 20M
    ↓
最终信号清单 (5-20 档/天)
```

---

## 入口点

### 主类: `SignalGenerator`

**位置**: `src/strategy/signal_generator.py`

**初始化**:
```python
from strategy.signal_generator import SignalGenerator
import pandas as pd

# data_df: 原始行情数据，包含 turnover 等
# factors_df: 计算好的因子数据，包含 50+ 个因子列
generator = SignalGenerator(data_df, factors_df)
```

**核心方法**:

#### `generate_percentile_ranking_signal()` - 生成百分位排名信号
```python
signals_df, stats_dict = generator.generate_percentile_ranking_signal(
    factor_names=['volume_vol_ratio_1d/5d', 'volume_vol_change_pct_1d', ...],  # Top 5 因子
    factor_weights={'volume_vol_ratio_1d/5d': 0.20, ...},  # 均等加权
    combined_threshold=80,      # 80 百分位
    max_positions_per_day=20,   # 最多 20 档
    turnover_threshold=20.0     # 流动性下限 (M)
)

# 返回:
# signals_df: 包含信号标记的 DataFrame
#   新增列: base_signal, combined_score, high_score_signal,
#          position_limit_signal, final_signal
# stats_dict: 统计数据
#   total_signals: 1533
#   base_signals: 200 (成交额 > 20M)
#   high_score_signals: 45 (分数 >= 80%)
#   final_signals: 15 (最终选中)
#   avg_combined_score: 50.2
#   ...
```

#### `validate_liquidity()` - 流动性验证
```python
passed, failed, compliance_rate = generator.validate_liquidity(
    signals_df,
    min_turnover=20.0
)

# 返回:
# passed: 符合流动性的信号数
# failed: 不符合的信号数
# compliance_rate: 合规率 (0-100%)
```

---

## 信号生成算法详解

### Step 1: 基础成交额过滤

```python
signals_df['base_signal'] = signals_df['turnover'] >= 20  # 20M

# 结果
base_signals = signals_df[signals_df['base_signal'] == True]
# 典型: 1533 → 200 (减少 ~87%)
```

**硬约束**: 所有后续信号必须满足此条件

### Step 2: 因子百分位排名

```python
# 对每个因子计算百分位排名（全市场，跨时间）
for factor in factor_names:
    signals_df[f'{factor}_percentile'] = signals_df[factor].rank(pct=True) * 100

# 示例
# volume_vol_ratio_1d/5d 原始值可能是 0.5-2.5
# 转换后: 0-100 的排名值
```

### Step 3: 加权组合

```python
# 均等加权（每个因子 20%）
combined_score = (
    signals_df['factor1_percentile'] * 0.20 +
    signals_df['factor2_percentile'] * 0.20 +
    signals_df['factor3_percentile'] * 0.20 +
    signals_df['factor4_percentile'] * 0.20 +
    signals_df['factor5_percentile'] * 0.20
)

signals_df['combined_score'] = combined_score  # 0-100 分

# 示例
# 若 5 个因子的百分位分别是 80, 85, 75, 90, 80
# 则 combined_score = (80 + 85 + 75 + 90 + 80) / 5 = 82
```

### Step 4: 综合分数阈值过滤

```python
# 计算综合分数的百分位阈值
percentile_80 = signals_df['combined_score'].quantile(0.80)

signals_df['high_score_signal'] = signals_df['combined_score'] >= percentile_80

# 结果
high_score_signals = signals_df[signals_df['high_score_signal'] == True]
# 典型: base_signals (200) → high_score_signals (45, 减少 ~77%)
```

**意义**: 挑选综合分数最高的 20% 的信号

### Step 5: 流动性验证

```python
# 对所有 high_score_signals 验证流动性
passed_signals = high_score_signals[high_score_signals['turnover'] >= 20]
failed_signals = high_score_signals[high_score_signals['turnover'] < 20]

compliance_rate = len(passed_signals) / len(high_score_signals) * 100

# 结果
# 典型: high_score_signals (45) → 全部通过 (compliance_rate = 100%)
# 原因: high_score_signals 本身来自于 base_signals (成交额 >= 20M)
```

### Step 6: 位置限制

```python
# 从通过验证的信号中，选择 top N（按综合分数排序）
final_signals = passed_signals.nlargest(max_positions_per_day, 'combined_score')

signals_df['position_limit_signal'] = signals_df.index.isin(final_signals.index)

# 结果
# 典型: passed_signals (45) → final_signals (top 20)
```

---

## 信号标记详解

在 signals_df 中，每支股票都会被标记以下信号列：

| 列名 | 类型 | 含义 |
|------|------|------|
| **base_signal** | bool | turnover >= 20M? |
| **combined_score** | float | 5 个因子的加权排名分数 (0-100) |
| **high_score_signal** | bool | combined_score >= 80 百分位? |
| **position_limit_signal** | bool | 在 top 20 档的范围内? |
| **final_signal** | bool | 同时满足所有条件? |

**逻辑**:
```python
final_signal = base_signal AND high_score_signal AND position_limit_signal
```

---

## 依赖关系

### 内部依赖

无。Strategy 模块不依赖其他 src 模块（只接收数据）。

### 外部依赖

```python
import pandas as pd           # 数据处理
import numpy as np            # 数值计算
import logging                # 日志记录
from typing import Dict, List, Tuple  # 类型提示
```

### 数据依赖

**输入**:
- data_df: 原始行情数据 [sid, date, turnover, ...]
- factors_df: 因子数据 [sid, date, factor1, factor2, ...]

**输出**:
- signals_df: 增强的信号数据（新增信号列）
- stats_dict: 统计数据

---

## 关键决策

### 为什么选择百分位排名而非 Z-score？

**见**: ADR-001-signal-generation-strategy.md

**对比**:
- **百分位排名**:
  - ✅ 无分布假设，对异常值鲁棒
  - ✅ 结果易于理解 ("前 20% 的股票")
  - ✅ 实验验证: Sharpe 3.02 ✅

- **Z-score**:
  - ❌ 假设正态分布，对台股不适用
  - ❌ 极值处理困难
  - ❌ 实验验证: Sharpe 0.00 ❌

### 为什么是均等加权而非 IC 加权？

**见**: ADR-001-signal-generation-strategy.md

**实验结果**:
- Exp_004: IC 加权 vs 均等加权 → 完全相同的结果
- 原因: Top 5 因子的 IC 值差异不大 (19.5% - 20.6%)
- 结论: 均等加权更简单，无额外成本

### 为什么 80% 百分位？

**见**: ADR-001-signal-generation-strategy.md

**对比**:
- 70%: Sharpe 1.69 (下降 44%) ❌
- 80%: Sharpe 3.02 ✅ (最优)
- 85%+: 推断过度严格（未测试）

### 为什么流动性硬约束是 20M？

**理由**:
1. **执行可行性**: 成交额 >= 20M 确保能快速成交
2. **市场标准**: 20M 是台股流动性的一般标准
3. **实验验证**: Exp_001 所有信号 100% 符合

---

## 特性和限制

### 特性

✅ **多种组合方法**: 支持百分位、Z-score、加权等不同算法
✅ **灵活配置**: 因子选择、权重、阈值都可配置
✅ **完整统计**: 输出详细的信号统计和流动性报告
✅ **可追溯**: 每支股票都有详细的信号标记和评分

### 限制

⚠️ **静态阈值**: 80% 百分位是固定的，不随市场变化调整
⚠️ **无时序特性**: 不考虑历史信号的延续性或反转性
⚠️ **无因子交互**: 因子组合是线性的，不考虑非线性交互

---

## 使用示例

### 场景 1: 生成标准信号（生产配置）

```python
from strategy.signal_generator import SignalGenerator

generator = SignalGenerator(data_df, factors_df)

signals_df, stats = generator.generate_percentile_ranking_signal(
    factor_names=[
        'volume_vol_ratio_1d/5d',
        'volume_vol_change_pct_1d',
        'turnover_turnover_ratio_1d/5d',
        'turnover_change_pct_1d',
        'momentum_1d'
    ],
    factor_weights=None,  # 使用均等加权
    combined_threshold=80,
    max_positions_per_day=20,
    turnover_threshold=20.0
)

print(f"Final signals: {len(signals_df[signals_df['final_signal']])}")
print(f"Compliance rate: {stats['liquidity']['compliance_rate']}")
```

### 场景 2: 尝试不同参数（研究）

```python
# 尝试 75% 阈值
signals_df_75, stats_75 = generator.generate_percentile_ranking_signal(
    ...,
    combined_threshold=75
)

# 尝试 Top 7 因子
signals_df_top7, stats_top7 = generator.generate_percentile_ranking_signal(
    factor_names=[...], # 7 个因子
    ...
)
```

### 场景 3: 手工流动性检验

```python
# 检查某个信号的流动性
signal_stock = signals_df[signals_df['sid'] == '2330'].iloc[0]
print(f"Stock: {signal_stock['name']}")
print(f"Turnover: {signal_stock['turnover']}M")
print(f"Base Signal: {signal_stock['base_signal']}")
print(f"Combined Score: {signal_stock['combined_score']:.1f}")
print(f"Final Signal: {signal_stock['final_signal']}")
```

---

## 输出统计说明

### stats_dict 详解

```python
{
    "total_signals": 1533,          # 全市场股票数
    "base_signals": 200,            # 成交额 > 20M
    "high_score_signals": 45,       # 综合分数 >= 80%
    "final_signals": 15,            # 最终选中 (top 20 档)
    "avg_combined_score": 50.2,     # 全市场平均分
    "avg_turnover": 36.53,          # 全市场平均成交额

    "liquidity": {
        "total_signals": 15,        # 最终信号数
        "passed": 15,               # 流动性通过
        "failed": 0,                # 流动性未通过
        "compliance_rate": 100.0,   # 合规率
        "avg_turnover": 36.53,      # 最终信号的平均成交额
        "min_turnover": 20.0,       # 最小成交额
        "max_turnover": 122.19      # 最大成交额
    }
}
```

---

## 故障排除

### 问题 1: "Missing factors: ..."

**原因**: factors_df 中不包含要求的因子列

**解决**:
```bash
# 检查 factors_df 有哪些列
print(factors_df.columns.tolist())

# 检查配置中要求的因子
cat research/configs/pipeline_config.yaml | grep "factors:"
```

### 问题 2: "No final signals generated"

**原因**: 市场状况不好，流动性差

**检查**:
```python
# 检查各阶段的信号数
print(f"Base: {signals_df['base_signal'].sum()}")
print(f"High score: {signals_df['high_score_signal'].sum()}")
print(f"Final: {signals_df['final_signal'].sum()}")

# 若 base 很少，说明市场流动性不足
# 若 final 为 0 但 high_score 不少，说明位置限制太严
```

### 问题 3: 综合分数分布异常（全是 50 或接近）

**原因**: 因子分布异常或输入数据有问题

**诊断**:
```python
# 检查原始因子的分布
for factor in factor_names:
    print(f"{factor}: mean={factors_df[factor].mean():.2f}, "
          f"std={factors_df[factor].std():.2f}")

# 若全为相同值，说明因子计算有问题
```

---

## 相关 ADR

- **ADR-001**: Signal Generation Strategy (百分位排名、Top 5、80%、均等加权)

---

**版本**: 1.0
**最后更新**: 2026-01-01
**状态**: ✅ Production Ready
