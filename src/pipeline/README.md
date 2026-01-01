# Pipeline 模块 - 每日信号生成管道编排

**模块路径**: `/Users/sony/ml_stock/dilsy_short/overnight/src/pipeline/`
**核心类**: `DailySignalPipeline` (daily_signal_generator.py)
**职责**: 管道流程编排、数据处理协调、输出生成
**状态**: ✅ Production Ready

---

## 模块概述

Pipeline 模块是系统的中心枢纽，负责协调从数据加载到报告生成的整个流程。它不计算因子也不生成信号，而是**编排调度**其他模块的工作，确保数据在正确的时间经过正确的处理步骤。

```
输入: 上一个交易日期
  ↓
[Pipeline] 加载数据
  ↓ (调用 DataLoader)
原始数据 DataFrame
  ↓
[Pipeline] 计算因子
  ↓ (调用 FactorEngine)
因子数据 DataFrame
  ↓
[Pipeline] 生成信号
  ↓ (调用 SignalGenerator)
信号数据 DataFrame + 统计
  ↓
[Pipeline] 资产配置
  ↓ (自有逻辑)
执行清单
  ↓
[Pipeline] 输出报告
  ↓
JSON/CSV/TXT 文件
```

---

## 入口点

### 主类: `DailySignalPipeline`

**位置**: `src/pipeline/daily_signal_generator.py`

**初始化**:
```python
from pipeline import DailySignalPipeline
from pathlib import Path
from datetime import datetime

# 初始化，使用今天的日期
pipeline = DailySignalPipeline(
    project_root=Path("/Users/sony/ml_stock/dilsy_short/overnight"),
    target_date=None  # default: datetime.now()
)

# 或指定特定日期
pipeline = DailySignalPipeline(
    project_root=Path("/Users/sony/ml_stock/dilsy_short/overnight"),
    target_date=datetime(2026, 1, 2)
)
```

**核心方法**:

#### `run()` - 执行完整管道
```python
result = pipeline.run()

# 返回值: Dict 包含
{
    "status": "success" | "error",
    "date": "2026-01-01",
    "signals_count": 15,
    "execution_file": "logs/daily_signals/20260101_execution.json",
    "report_file": "logs/daily_signals/20260101_report.txt",
    "stats_file": "logs/daily_signals/20260101_stats.json",
    "signals_file": "logs/daily_signals/20260101_signals.csv",
    "error_message": None
}
```

#### `_load_data()` - 数据加载
```python
data = pipeline._load_data()
# 返回: DataFrame
# 列: [sid, name, date, open, high, low, close, volume, turnover, is_limit_up, prev_close]
# 行: 1533 支股票 × 1 个交易日
```

#### `_compute_factors()` - 因子计算
```python
factors_df = pipeline._compute_factors(data)
# 返回: DataFrame
# 列: [sid, name, date, close, is_limit_up] + 50 个因子列
# 行: 1533 支股票
```

#### `_generate_signals()` - 信号生成
```python
signals_df = pipeline._generate_signals(data, factors_df)
# 返回: DataFrame 包含最终信号和统计数据
```

#### `_allocate_portfolio()` - 资产配置
```python
execution = pipeline._allocate_portfolio(signals_df)
# 返回: Dict 包含持仓信息和成本计算
```

#### `_output_reports()` - 输出报告
```python
pipeline._output_reports(signals_df, execution, stats)
# 生成 4 个文件: execution.json, report.txt, stats.json, signals.csv
```

---

## 依赖关系

### 内部依赖

| 模块 | 文件 | 用途 | 调用点 |
|------|------|------|--------|
| **utils** | `utils/data_loader.py` | 数据加载 | `_load_data()` |
| **analysis** | `analysis/factor_engine.py` | 因子计算 | `_compute_factors()` |
| **strategy** | `strategy/signal_generator.py` | 信号生成 | `_generate_signals()` |

### 外部依赖

```python
import pandas as pd           # 数据处理
import numpy as np            # 数值计算
import json                   # JSON 序列化
import logging                # 日志记录
from pathlib import Path      # 路径管理
from datetime import datetime, timedelta  # 日期处理
```

### 配置文件依赖

| 文件 | 位置 | 用途 |
|------|------|------|
| **pipeline_config.yaml** | `research/configs/pipeline_config.yaml` | 信号参数 (因子、阈值等) |
| **exp_001.yaml** | `research/configs/exp_001.yaml` | 参考：最优实验配置 |

---

## 数据流

### 详细步骤

**Step 1: 数据加载**
```
调用: DataLoader.load_daily_quotes(start_date, end_date)
输入: 前一个交易日 (target_date - 1 day)
输出: DataFrame [1533 × 11 列]
  - sid: 股票代码
  - name: 股票名称
  - date: 日期
  - open, high, low, close: 价格
  - volume: 成交量
  - turnover: 成交额 (百万元)
  - is_limit_up: 是否涨停
  - prev_close: 前收价格
```

**Step 2: 因子计算**
```
调用: FactorEngine.generate_all_factors()
输入: 原始数据 DataFrame
输出: DataFrame [1533 × 50+ 列]
  - 原始列: [sid, name, date, close, is_limit_up]
  - 因子列: 50 个候选因子
    * volume_vol_ratio_1d/5d
    * volume_vol_change_pct_1d
    * turnover_turnover_ratio_1d/5d
    * volatility_*
    * 等等
处理时间: ~5 秒
```

**Step 3: 信号生成**
```
调用: SignalGenerator.generate_percentile_ranking_signal()
参数:
  - factor_names: Top 5 IC 排名因子
  - combined_threshold: 80 (百分位)
  - max_positions_per_day: 20
  - turnover_threshold: 20.0 (M)
输出: (signals_df, stats_dict)
  signals_df 列: [...所有因子...] + [
    base_signal: bool (成交额 > 20M)
    combined_score: float (0-100)
    high_score_signal: bool (分数 >= 80%)
    position_limit_signal: bool (在前 20 档)
    final_signal: bool (最终选中)
  ]
  stats_dict: {
    total_signals: 1533,
    base_signals: 200,
    high_score_signals: 45,
    final_signals: 15,
    avg_combined_score: 50.2,
    ...
  }
处理时间: ~10 秒
```

**Step 4: 资产配置**
```
输入: signals_df (final_signal=True 的行)
算法:
  for each signal (按 combined_score 从高到低):
    budget_i = max_portfolio_value / N
    num_positions_i = floor(budget_i / (price_i * 1000))
    if num_positions_i > 0:
      position_cost_i = num_positions_i * 1000 * price_i
      add to portfolio
输出: execution_dict = {
  portfolio: {max_value, total_cost, available_cash, num_positions},
  positions: [
    {rank, sid, name, price, combined_score, num_positions, total_shares, position_cost}
  ]
}
处理时间: < 1 秒
```

**Step 5: 输出报告**
```
生成文件:
  1. {date}_execution.json: 交易员执行清单 (execution_dict)
  2. {date}_report.txt: 易读报告
  3. {date}_stats.json: 统计数据 (stats_dict)
  4. {date}_signals.csv: 完整信号数据 (signals_df)

位置: logs/daily_signals/{date}_*
处理时间: < 5 秒
```

**总耗时**: ~20 秒

---

## 配置参数

### Pipeline 内部参数

```python
class DailySignalPipeline:
    def __init__(self, project_root, target_date):
        # 资产配置参数
        self.max_portfolio_value = 500000    # 最大投资额
        self.shares_per_position = 1000      # 每张股数 (台股标准)

        # 数据源配置
        self.data_dir = Path("/Users/sony/ml_stock/stock/data")  # 原始数据路径
        self.results_dir = project_root / "logs" / "daily_signals"  # 输出目录
```

### 信号参数 (pipeline_config.yaml)

```yaml
signal:
  # 因子选择
  factors:
    - volume_vol_ratio_1d/5d
    - volume_vol_change_pct_1d
    - turnover_turnover_ratio_1d/5d
    - turnover_change_pct_1d
    - momentum_1d

  # 因子权重 (均等加权)
  weights:
    - 0.20  # 各 20%
    - 0.20
    - 0.20
    - 0.20
    - 0.20

  # 信号阈值
  combined_threshold: 80        # 百分位
  max_positions_per_day: 20     # 最多持仓档数
  turnover_threshold: 20        # 流动性下限 (M)
```

### 调度参数 (LaunchD plist)

```xml
<!-- 执行时间 -->
<key>StartCalendarInterval</key>
<array>
  <dict>
    <key>Weekday</key>
    <integer>1</integer>        <!-- 周一-周五 (1-5) -->
    <key>Hour</key>
    <integer>19</integer>       <!-- 19:30 执行 -->
    <key>Minute</key>
    <integer>30</integer>
  </dict>
</array>

<!-- 失败重试 -->
<key>StartInterval</key>
<integer>300</integer>          <!-- 失败后 5 分钟重试 -->
```

---

## 关键决策

### 为什么单独的 Pipeline 模块？

**好处**:
1. **职责分离**: Pipeline 只负责编排，不计算因子也不生成信号
2. **易于维护**: 修改流程逻辑不需要改动各子模块
3. **易于测试**: 可以独立测试各个处理步骤
4. **易于扩展**: 添加新的处理步骤（如特征工程、风险检查）不需要改动子模块

### 为什么在这里做资产配置？

**理由**:
1. **逻辑完整性**: 资产配置是最后的处理步骤，属于 Pipeline 的职责
2. **信号独立性**: 因子计算和信号生成与资产配置无关
3. **易于调整**: 修改投资额上限或配置方式只需改动 Pipeline

### 为什么不在 Strategy 模块做信号过滤和位置限制？

**当前设计**:
- Strategy 模块生成所有高分信号 (成交额 > 20M 且分数 >= 80%)
- Pipeline 做最后的位置限制 (top 20)

**理由**:
- Strategy 关注信号质量，不关注持仓约束
- Pipeline 关注流程控制，包括所有约束

---

## 关键特性

### 1. 完整的日志记录

```python
# 使用 Python logging，记录每一步
logger.info(f"Starting daily signal generation for {self.target_date.date()}")
logger.info("Step 1: Loading data...")
logger.info(f"Loaded {len(data)} records")
logger.info("Step 2: Computing factors...")
logger.info("Step 3: Generating signals...")
logger.info(f"Generated {len(signals_df[signals_df['final_signal']])} final signals")
logger.info("✅ Daily signal generation completed successfully!")
```

**日志位置**: `logs/daily_signals.log`

### 2. 错误处理

```python
try:
    result = pipeline.run()
except Exception as e:
    logger.error(f"Pipeline execution failed: {e}")
    # 生成错误报告
    return {"status": "error", "error_message": str(e)}
```

### 3. 输出验证

```python
# 验证输出文件格式
- execution.json: 有效的 JSON, 包含必要字段
- report.txt: 纯文本, 可读格式
- stats.json: 有效的 JSON, 包含统计数据
- signals.csv: 有效的 CSV, 包含所有信息
```

---

## 使用方式

### 手动执行 (测试)

```bash
# 生成今日信号
cd /Users/sony/ml_stock/dilsy_short/overnight
python3 src/pipeline/daily_signal_generator.py

# 生成特定日期信号 (测试模式)
python3 src/pipeline/daily_signal_generator.py --date 2026-01-02

# 详细日誌输出
python3 src/pipeline/daily_signal_generator.py --verbose
```

### 自动执行 (生产)

```bash
# LaunchD 每日 19:30 自动执行
# 查看执行状态
launchctl list | grep com.sony.mlstock.overnight-signals

# 监控日誌
tail -f logs/daily_signals.log
```

### Python 代码中调用

```python
from pathlib import Path
from datetime import datetime
from src.pipeline.daily_signal_generator import DailySignalPipeline

pipeline = DailySignalPipeline(
    project_root=Path("/Users/sony/ml_stock/dilsy_short/overnight"),
    target_date=datetime(2026, 1, 2)
)

result = pipeline.run()

if result["status"] == "success":
    print(f"生成 {result['signals_count']} 个信号")
    print(f"执行清单: {result['execution_file']}")
else:
    print(f"错误: {result['error_message']}")
```

---

## 输出文件格式详解

### 1. execution.json (交易执行清单)

**用途**: 交易员用于下单

```json
{
  "date": "2026-01-01",
  "execution_date": "2026-01-02",
  "timestamp": "2026-01-02T19:30:00",
  "portfolio": {
    "max_value": 500000,
    "total_cost": 361900,
    "available_cash": 138100,
    "num_positions": 2
  },
  "positions": [
    {
      "rank": 1,
      "sid": "2344",
      "name": "股票名称",
      "price": 83.7,
      "combined_score": 88.2,
      "num_positions": 2,
      "total_shares": 2000,
      "position_cost": 167400
    }
  ]
}
```

**字段说明**:
- rank: 按综合分数的排名 (1 最高)
- num_positions: 要买的张数
- total_shares: num_positions × 1000
- position_cost: 该头寸的投资额

### 2. report.txt (易读清单)

**用途**: 快速审视、邮件转发

```
═══════════════════════════════════════════════════════
隔日做空訊號清單 - 2026-01-01 (執行日: 2026-01-02)
生成时间: 2026-01-02 19:30:00
═══════════════════════════════════════════════════════

【交易信號統計】
基礎信號: 200
高分信號: 45
最終信號: 2
平均綜合分數: 50.03
平均成交額: 31.76M

【流動性驗證】
通過驗證: 2
未通過驗證: 0
合規率: 100.0%

【資產配置】
最大投資額: $500,000
已分配: $361,900.00
可用現金: $138,100.00
配置持倉數: 2

【做空清單】(按綜合分數排序)
排名 代碼  名稱           價格      張數  股數   投資額      成交額  評分
-------------------------------------------------------------------------------------
 1   2344                  83.70    2   2000  $   167,400   33.93M   88.2
 2   2408                 194.50    1   1000  $   194,500   29.59M   87.2

═══════════════════════════════════════════════════════
清單結束 - 隔日開盤做空執行
═══════════════════════════════════════════════════════
```

### 3. stats.json (统计数据)

**用途**: 性能监控、告警检测

```json
{
  "timestamp": "2026-01-02T19:30:00",
  "stats": {
    "date": "2026-01-01",
    "total_signals": 1533,
    "final_signals": 2,
    "base_signals": 200,
    "high_score_signals": 45,
    "avg_combined_score": 50.03,
    "avg_turnover": 31.76
  },
  "liquidity": {
    "total_signals": 2,
    "passed": 2,
    "failed": 0,
    "compliance_rate": 100.0,
    "avg_turnover": 31.76,
    "min_turnover": 29.59,
    "max_turnover": 33.93
  }
}
```

### 4. signals.csv (完整信号数据)

**用途**: 详细分析、事后复盘

**列**:
- sid, name, date, open, high, low, close, volume, turnover
- 50 个因子列 (volume_*, turnover_*, volatility_*, 等)
- base_signal, combined_score, high_score_signal, position_limit_signal, final_signal

**行**: 所有 1533 支股票（包括未被选中的）

---

## 相关 ADR

- **ADR-001**: Signal Generation Strategy (为什么 Top 5、80%、均等加权)
- **ADR-002**: Portfolio Allocation (为什么 500K、20 档、均衡分配)
- **ADR-003**: Deployment Automation (为什么 LaunchD、19:30 执行)

---

## 故障排除

### 问题 1: "Parquet directory ... does not exist"

**原因**: 数据源路径不正确或不存在

**解决**:
```bash
# 检查数据是否存在
ls /Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet/ | head

# 若为空，需要更新数据源
```

### 问题 2: "Missing factors: ..."

**原因**: pipeline_config.yaml 中指定的因子在 FactorEngine 中不存在

**解决**:
```bash
# 检查配置中的因子名称是否正确
cat research/configs/pipeline_config.yaml | grep "factors:"

# 检查 FactorEngine 生成了哪些因子
python3 -c "from analysis.factor_engine import FactorEngine; print(FactorEngine.__doc__)"
```

### 问题 3: "No signals generated"

**原因**: 市场流动性差或因子信号弱

**检查**:
```bash
# 查看统计数据
cat logs/daily_signals/$(date +%Y%m%d)_stats.json | jq .stats

# 若 base_signals 或 high_score_signals 为 0，说明市场状况异常
```

---

**版本**: 1.0
**最后更新**: 2026-01-01
**状态**: ✅ Production Ready
