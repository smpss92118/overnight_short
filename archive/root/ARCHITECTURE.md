# 隔日做空信号生成系统 - 架构总览

**项目**: 隔日做空信号生成管道 (Overnight Short Signal Generator)
**状态**: ✅ 生产就绪 (Production Ready)
**最后更新**: 2026-01-01
**路径**: `/Users/sony/ml_stock/dilsy_short/overnight/`

---

## 系统简介

完全自动化的隔日做空信号生成系统，每个交易日晚上 7:30 通过 macOS LaunchD 自动执行，生成次日开盘的交易信号清单。系统扫描 1500+ 支股票，计算 50 个候选因子，基于 Top 5 IC 排名因子的多因子组合生成信号，经流动性验证后输出执行清单，供交易员次日开盘时做空。

---

## 四层管道架构

```
数据层 (Data Layer)          因子层 (Factor Layer)       信号层 (Signal Layer)        执行层 (Execution Layer)
┌─────────────────────┐      ┌─────────────────────┐    ┌─────────────────────┐    ┌─────────────────────┐
│ 1533支股票          │      │ 50个候选因子         │    │ 百分位排名组合       │    │ 资产配置和清单      │
│ /Users/sony/ml...   │      │ - 成交量族           │    │ - 综合分数 >= 80%   │    │ - 最多 20 档        │
│ stock/data/raw/     │      │ - 成交额族           │    │ - 流动性检查        │    │ - 投资额上限 50 万  │
│ daily_quotes_...    │      │ - 波动率族           │    │ - 位置限制          │    │ - 输出格式:         │
│                     │      │ - 价格位置族         │    │                     │    │   - execution.json  │
│ src/utils/          │      │ - 动量族             │    │ src/strategy/       │    │   - report.txt      │
│ DataLoader          │      │ - 混合族             │    │ SignalGenerator     │    │   - stats.json      │
│                     │      │                     │    │                     │    │   - signals.csv     │
│                     │      │ src/analysis/       │    │                     │    │                     │
│                     │      │ FactorEngine        │    │                     │    │ src/pipeline/       │
│                     │      │ IC分析工具          │    │                     │    │ 输出生成            │
└─────────────────────┘      └─────────────────────┘    └─────────────────────┘    └─────────────────────┘
        ↓ load_daily_quotes          ↓ generate_all_factors    ↓ generate_percentile_ranking_signal
      DataFrame                    DataFrame + 50 列           signals_df + 统计数据
[1533 × 1 day]             [1533 × 50+ columns]            [5-20 rows × signal fields]
```

---

## 模块导航

### 1. **数据加载模块** (`src/utils/`)
**职责**: 统一的数据加载和准备接口

- **核心类**: `DataLoader` (data_loader.py)
- **数据源**: `/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet/`
- **覆盖范围**: 1533 支股票，日频数据 (2023-2026)
- **输出**: 标准化 DataFrame [sid, name, date, open, high, low, close, volume, turnover, ...]
- **详细文档**: [src/utils/README.md](src/utils/README.md)

### 2. **因子计算模块** (`src/analysis/`)
**职责**: 50+ 候选因子生成和 IC 有效性分析

- **核心类**: `FactorEngine` (factor_engine.py)
- **因子族群**:
  - 成交量族: volume_vol_ratio_1d/5d, volume_vol_change_pct_1d, ...
  - 成交额族: turnover_turnover_ratio_1d/5d, ...
  - 波动率族: volatility_1d, volatility_5d, volatility_20d, ...
  - 价格位置族: close_position, intraday_volatility, ...
  - 动量族: momentum_1d, momentum_5d, ...
  - 混合族: 多个因子的组合
- **Top 5 IC 排名因子** (Exp_001 验证):
  1. volume_vol_ratio_1d/5d
  2. volume_vol_change_pct_1d
  3. turnover_turnover_ratio_1d/5d
  4. (参考 logs/PHASE_1_SUMMARY.md 获取完整列表)
- **工具**: IC分析, 因子验证
- **详细文档**: [src/analysis/README.md](src/analysis/README.md)

### 3. **信号生成模块** (`src/strategy/`)
**职责**: 多因子信号生成和流动性验证

- **核心类**: `SignalGenerator` (signal_generator.py)
- **算法**: 百分位排名组合 (Percentile Ranking Ensemble)
- **流程**:
  1. 选择 Top 5 IC 排名因子
  2. 计算各因子的百分位排名 (0-100)
  3. 均等加权组合 (各 20%)
  4. 阈值过滤 (综合分数 >= 80 百分位)
  5. 流动性检查 (成交额 >= 20M)
  6. 位置限制 (最多 20 档/天)
- **关键决策**: 见 [ADR-001-signal-generation-strategy.md](docs/adr/ADR-001-signal-generation-strategy.md)
- **详细文档**: [src/strategy/README.md](src/strategy/README.md)

### 4. **管道编排模块** (`src/pipeline/`)
**职责**: 每日执行流程管理和输出生成

- **核心类**: `DailySignalPipeline` (daily_signal_generator.py)
- **执行流程**:
  ```
  1. 加载前一个交易日的数据
  2. 计算所有因子
  3. 生成交易信号
  4. 验证流动性要求
  5. 执行资产配置
  6. 生成输出报告 (JSON + CSV + TXT)
  ```
- **输出文件** (logs/daily_signals/{date}_*):
  - `execution.json`: 交易员执行清单 (JSON, 包含张数、股数、成本)
  - `report.txt`: 人类可读清单
  - `stats.json`: 统计和流动性报告
  - `signals.csv`: 完整信号数据
- **资产配置**:
  - 最大投资额: 500,000 元
  - 每个位置: 1000 股/张
  - 配置方式: 均衡分配 (每个信号分配 max_value / N)
  - 见 [ADR-002-portfolio-allocation.md](docs/adr/ADR-002-portfolio-allocation.md)
- **详细文档**: [src/pipeline/README.md](src/pipeline/README.md)

### 5. **回测模块** (`src/backtest/`) [可选]
**职责**: 离线验证和性能评估

- **包含工具**: 回测框架, 成本模型, 性能指标
- **用途**: 验证信号有效性 (Exp_001 结果: Sharpe 3.02, 年化收益 101%)
- **参考**: logs/PHASE_1_SUMMARY.md, logs/WALKFORWARD_ANALYSIS.md

---

## 核心参数速查表

| 参数 | 值 | 说明 | 相关 ADR |
|------|-----|------|---------|
| **因子选择** | Top 5 IC 排名 | 百分位排名最优 | ADR-001 |
| **综合分数阈值** | >= 80 百分位 | 品质与数量的平衡 | ADR-001 |
| **位置限制** | 最多 20 档/天 | 风险管理 | ADR-002 |
| **投资额上限** | 500,000 元 | 资金利用率 ~70% | ADR-002 |
| **流动性硬约束** | >= 20M 成交额 | 执行可行性 | ADR-001 |
| **调度时间** | 每交易日 19:30 | 数据就绪 + 3.5 小时缓冲 | ADR-003 |
| **调度工具** | macOS LaunchD | 替代 cron, 故障自动重启 | ADR-003 |
| **因子加权** | 均等加权 (各20%) | IC 加权无差异 | logs/PHASE_1_SUMMARY.md |

---

## 数据流和依赖关系

### 数据流概览

```
数据源                    处理流程                      输出
─────────────────────────────────────────────────────────────────

1. 原始行情数据           1. DataLoader.load_daily_quotes()
   (parquet)              ↓
   1533支股票             DataFrame: [sid, date, OHLCV, ...]
   1500+ 交易日
                          2. FactorEngine.generate_all_factors()
                          ↓
                          DataFrame + 50个因子

                          3. SignalGenerator.generate_percentile_ranking_signal()
                          ↓
                          信号数据 (5-20 个/天)
                          + 统计指标

                          4. 资产配置计算
                          ↓
                          执行清单:
                          - execution.json
                          - report.txt
                          - stats.json
                          - signals.csv

2. 配置文件 (YAML)        使用:
   research/configs/      - pipeline_config.yaml: 因子、权重、阈值
   pipeline_config.yaml   - 各 exp_*.yaml: 实验配置
```

### 模块依赖图

```
DataLoader (utils/)
    ↓ 输出: 原始数据 DataFrame
FactorEngine (analysis/)
    ↓ 输出: 因子数据 DataFrame
SignalGenerator (strategy/)
    ↓ 输出: 信号 DataFrame + 统计
DailySignalPipeline (pipeline/)
    ↓ 输出: JSON/CSV/TXT 文件
logs/daily_signals/
```

**无反向依赖** - 数据严格从高层到低层流动，便于调试。

---

## 关键决策和为什么

### 1. 为什么选择 Top 5 IC 排名因子？
**见**: [ADR-001-signal-generation-strategy.md](docs/adr/ADR-001-signal-generation-strategy.md)
- Exp_001 通过系统的 IC 分析发现 Top 5 因子已获得 Sharpe 3.02
- Exp_002 (70% 阈值) 扩展到 Top 10 反而降低 Sharpe 到 1.69
- Exp_003 (Z-score) 生成信号过少，不可用
- **结论**: 品质优于数量

### 2. 为什么使用百分位排名而非 Z-score？
**见**: [ADR-001-signal-generation-strategy.md](docs/adr/ADR-001-signal-generation-strategy.md)
- Z-score 对 Top 5 因子组合分布不适合 (Exp_003 失败)
- 百分位排名更直观、易解释、对分布假设无要求
- 80% 百分位阈值在 Exp_001 验证中表现最优

### 3. 为什么限制 20 档/天？
**见**: [ADR-002-portfolio-allocation.md](docs/adr/ADR-002-portfolio-allocation.md)
- 资金上限 (500K) + 平均股价决定实际可配置的头寸数
- 20 档是历史数据上的最大限制数，超过时直接丢弃低分信号
- 风险管理: 避免过度分散或过度集中

### 4. 为什么是 500 万元上限？
**见**: [ADR-002-portfolio-allocation.md](docs/adr/ADR-002-portfolio-allocation.md)
- 历史回测中资产利用率约 70% (361K/500K)
- 目标是保持适度风险敞口，不过度杠杆
- 可根据实际交易容量调整

### 5. 为什么选择 LaunchD？
**见**: [ADR-003-deployment-automation.md](docs/adr/ADR-003-deployment-automation.md)
- 替代 cron: 故障自动重启，无需用户干预
- 完整的 plist 配置，版本控制友好
- macOS 原生，无第三方依赖

### 6. 为什么是 19:30 (晚上 7:30) 执行？
**见**: [ADR-003-deployment-automation.md](docs/adr/ADR-003-deployment-automation.md)
```
16:00  股市收盘，数据就绪
16:00-19:30  数据处理、因子计算 (~3.5 小时缓冲)
19:30  信号生成完成，可供交易员检查
隔日 09:00  交易员执行做空
```

---

## 快速导航

### 了解系统
- 🎯 **系统概览**: [docs/SYSTEM_OVERVIEW.md](docs/SYSTEM_OVERVIEW.md) - 业务目标、特性、成功指标
- 📊 **数据流**: [docs/DATA_FLOW.md](docs/DATA_FLOW.md) - 从输入到输出的完整映射
- 🔑 **关键决策**: [docs/adr/](docs/adr/) - 所有架构决策的 ADR 记录

### 日常操作
- 🚀 **使用指南**: [docs/PIPELINE_GUIDE.md](docs/PIPELINE_GUIDE.md) - 如何运行和测试管道
- ⚙️ **部署指南**: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) - LaunchD 配置和故障排除
- 📋 **运维检查**: [docs/OPERATIONS.md](docs/OPERATIONS.md) - 日常监控和告警

### 代码模块
- 📦 **src/pipeline/**: [src/pipeline/README.md](src/pipeline/README.md)
- 📦 **src/analysis/**: [src/analysis/README.md](src/analysis/README.md)
- 📦 **src/strategy/**: [src/strategy/README.md](src/strategy/README.md)
- 📦 **src/utils/**: [src/utils/README.md](src/utils/README.md)

### 研究文档
- 📈 **Phase 1 成果**: logs/PHASE_1_SUMMARY.md - Exp_001-004 的完整分析
- 🔄 **Walk-Forward 验证**: logs/WALKFORWARD_ANALYSIS.md - 跨时间段的性能评估

---

## 执行流程 (每日 19:30)

```
LaunchD (macOS)
    ↓ 触发 /usr/bin/python3 src/pipeline/daily_signal_generator.py
DailySignalPipeline.run()
    ├─ Step 1: 加载前一日数据
    │  └─ DataLoader.load_daily_quotes(date=yesterday)
    │     → 1533 支股票 OHLCV
    │
    ├─ Step 2: 计算因子
    │  └─ FactorEngine.generate_all_factors()
    │     → 50 个候选因子
    │
    ├─ Step 3: 生成信号
    │  └─ SignalGenerator.generate_percentile_ranking_signal()
    │     → 基于 Top 5 IC 因子的多因子组合
    │     → 综合分数 >= 80 百分位的信号
    │     → 流动性检查 >= 20M
    │     → 最多 20 档
    │
    ├─ Step 4: 资产配置
    │  └─ 分配 500K 预算给各信号
    │     → 计算每个信号的张数、股数、成本
    │
    └─ Step 5: 输出报告
       ├─ logs/daily_signals/{date}_execution.json  ← 交易员用
       ├─ logs/daily_signals/{date}_report.txt
       ├─ logs/daily_signals/{date}_stats.json
       └─ logs/daily_signals/{date}_signals.csv

       同时: logs/daily_signals.log 记录执行过程

隔日 09:00: 交易员查看 execution.json，执行做空
```

---

## 成功指标

**历史性能** (Exp_001 验证, 回测数据 2023-2025):
| 指标 | 值 | 评价 |
|------|-----|------|
| Sharpe 比率 | 3.02 | 🏆 优异 |
| 年化收益 | 101.00% | 🚀 远超预期 |
| 胜率 | 54.77% | ✅ 略高于 50% |
| 最大回撤 | -16.51% | ✅ 风险可控 |
| 流动性合规 | 100% | ✅ 全部符合 >= 20M |
| 利润因子 | 1.63 | ✅ 盈利交易占比 |

**日常监控指标**:
- 信号数量: 目标 5-20 档/天 (受投资额限制)
- 流动性合规: 目标 100% 符合 >= 20M
- 平均成交额: 目标 > 30M
- 综合分数: 目标 > 50 百分位

见 [docs/OPERATIONS.md](docs/OPERATIONS.md) 获取监控清单。

---

## 文件结构

```
/Users/sony/ml_stock/dilsy_short/overnight/
├── ARCHITECTURE.md                    ← 你在这里
├── README.md                          (项目快速入门)
├── com.sony.mlstock.overnight-signals.plist  (LaunchD 配置)
│
├── src/
│   ├── pipeline/
│   │   ├── __init__.py
│   │   ├── daily_signal_generator.py   (主入口)
│   │   └── README.md                   (模块文档)
│   ├── analysis/
│   │   ├── factor_engine.py            (因子计算)
│   │   ├── factor_validator.py
│   │   ├── ic_analysis.py
│   │   └── README.md                   (模块文档)
│   ├── strategy/
│   │   ├── signal_generator.py         (信号生成)
│   │   └── README.md                   (模块文档)
│   ├── utils/
│   │   ├── data_loader.py              (数据加载)
│   │   ├── __init__.py
│   │   └── README.md                   (模块文档)
│   └── backtest/
│       ├── backtester.py
│       ├── cost_model.py
│       ├── metrics.py
│       └── __init__.py
│
├── docs/
│   ├── SYSTEM_OVERVIEW.md              (业务目标)
│   ├── DATA_FLOW.md                    (数据流详解)
│   ├── PIPELINE_GUIDE.md               (使用指南)
│   ├── DEPLOYMENT.md                   (部署和运维)
│   ├── OPERATIONS.md                   (日常监控)
│   ├── adr/                            (架构决策记录)
│   │   ├── ADR-001-signal-generation-strategy.md
│   │   ├── ADR-002-portfolio-allocation.md
│   │   └── ADR-003-deployment-automation.md
│   ├── PHASE_1_SUMMARY.md              (研究成果)
│   ├── IMPROVEMENTS.md
│   └── RESEARCH_PROGRESS.md
│
├── research/
│   └── configs/
│       ├── pipeline_config.yaml        (生产配置)
│       ├── exp_001.yaml                (Exp_001 最优配置)
│       └── exp_*.yaml                  (其他实验)
│
├── logs/
│   ├── daily_signals.log               (执行日志)
│   ├── daily_signals/
│   │   ├── 20260102_execution.json     (交易清单)
│   │   ├── 20260102_report.txt
│   │   ├── 20260102_stats.json
│   │   ├── 20260102_signals.csv
│   │   └── ... (历史数据)
│   └── ... (其他日志)
│
├── data/
│   └── (备份数据)
│
└── scripts/
    ├── setup_launchd.sh                (自动部署脚本)
    └── setup_daily_pipeline.sh
```

---

## 常见问题

**Q: 如何手动运行管道?**
A: `python3 src/pipeline/daily_signal_generator.py` 或指定日期 `--date 2026-01-02`

**Q: 为什么没有生成信号?**
A: 检查 logs/daily_signals.log，常见原因包括：数据缺失、流动性不足、市场状态差

**Q: 如何修改因子或阈值?**
A: 编辑 research/configs/pipeline_config.yaml，然后重新加载 LaunchD (见 docs/DEPLOYMENT.md)

**Q: 信号数量异常少/多?**
A: 检查日志并参考 docs/OPERATIONS.md 的告警部分

**Q: 如何验证系统工作正常?**
A: 见 docs/OPERATIONS.md 的"日常检查清单"

---

## 联系和支持

如有问题，按以下顺序排查：

1. **查看日志**: `tail -f logs/daily_signals.log`
2. **检查部署**: `launchctl list | grep com.sony.mlstock`
3. **手动测试**: `python3 src/pipeline/daily_signal_generator.py`
4. **查看文档**: 相关的 README.md 或 docs/*.md

---

**版本**: 1.0
**架构维护**: Architecture & Documentation Maintainer
**最后更新**: 2026-01-01
**状态**: ✅ Production Ready
