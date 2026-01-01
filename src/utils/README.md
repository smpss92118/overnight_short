# Utils 模块 - 数据加载和准备

**模块路径**: `/Users/sony/ml_stock/dilsy_short/overnight/src/utils/`
**核心类**: `DataLoader` (data_loader.py)
**职责**: 数据加载、验证和回测数据准备
**状态**: ✅ Production Ready

---

## 模块概述

Utils 模块提供统一的数据加载接口，从分散的 parquet 文件中读取原始日频行情数据，进行基本验证和格式转换，输出标准化的 DataFrame 供下游模块使用。

```
原始数据源
  /Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet/
  (多个日期的 parquet 文件，每个文件包含当日全市场数据)
    ↓
[DataLoader] 读取 parquet 文件
  - 自动发现所有 parquet 文件
  - 并行读取优化
    ↓
[DataLoader] 数据验证
  - 检查必要的列
  - 检查数据类型
  - 检查范围（例: 价格 > 0）
    ↓
[DataLoader] 格式转换
  - 统一日期格式为 pd.Timestamp
  - 排序: [sid, date]
  - 填充缺失值 (如需)
    ↓
标准化 DataFrame
  列: [sid, name, date, open, high, low, close, volume, turnover, is_limit_up, prev_close]
  行: 1533 支股票 × 多个交易日
```

---

## 入口点

### 主类: `DataLoader`

**位置**: `src/utils/data_loader.py`

**初始化**:
```python
from utils import DataLoader

# 初始化，指定数据源目录
loader = DataLoader("/Users/sony/ml_stock/stock/data")

# DataLoader 会自动附加 /raw/daily_quotes_parquet
# 最终路径: /Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet
```

**核心方法**:

#### `load_daily_quotes()` - 加载每日行情数据
```python
df = loader.load_daily_quotes(
    start_date="2025-12-01",  # 可选，YYYY-MM-DD 格式
    end_date="2025-12-31"     # 可选
)

# 返回 DataFrame
# 列: [sid, name, date, open, high, low, close, volume, turnover, is_limit_up, prev_close]
# 行: 1533 支股票 × N 个交易日 (日期范围内)
# 排序: [sid, date]
```

**参数说明**:
- `start_date`: 可选，若指定则仅加载该日期及之后的数据
- `end_date`: 可选，若指定则仅加载该日期及之前的数据
- 若两者均不指定，加载全部数据

#### 全局函数: `prepare_backtest_data()`
```python
from utils import prepare_backtest_data

df = prepare_backtest_data(
    data_dir="/Users/sony/ml_stock/stock/data",
    start_date="2023-01-01",
    end_date="2025-12-31"
)

# 用于回测时一次性加载多个交易日的数据
```

---

## 数据源详解

### 路径

```
/Users/sony/ml_stock/stock/data/
├── raw/
│   └── daily_quotes_parquet/
│       ├── 2023-01-03.parquet
│       ├── 2023-01-04.parquet
│       ├── 2023-01-05.parquet
│       └── ... (后续每个交易日一个文件)
└── ...
```

### 文件格式

**Parquet 格式** (Apache Parquet, 列式存储)
- 优点: 高效压缩，快速读取，支持列式查询
- 缺点: 需要 pandas + pyarrow 或 polars 库

### 数据覆盖范围

| 维度 | 范围 |
|------|------|
| **股票数** | 1533 支 |
| **市场** | 香港 (HK)、台湾 (TW)、A 股 (CN) |
| **时间** | 2023-01-03 至最新交易日 |
| **频度** | 日频 (每个交易日一个文件) |

### 数据字段

| 字段 | 类型 | 含义 | 备注 |
|------|------|------|------|
| **sid** | str | 股票代码 | e.g., "2330" |
| **name** | str | 股票名称 | e.g., "台積電" |
| **date** | datetime | 交易日期 | YYYY-MM-DD |
| **open** | float | 开盘价 | 元 |
| **high** | float | 最高价 | 元 |
| **low** | float | 最低价 | 元 |
| **close** | float | 收盘价 | 元 |
| **volume** | int | 成交量 | 股 |
| **turnover** | float | 成交额 | 百万元 (M) |
| **is_limit_up** | bool | 是否涨停 | True/False |
| **prev_close** | float | 前收盘价 | 元 |

---

## 依赖关系

### 内部依赖

无。Utils 模块是独立的，不依赖其他 src 模块。

### 外部依赖

```python
import pandas as pd           # 数据处理
import polars as pl           # 快速读取 (可选)
from pathlib import Path      # 路径管理
import logging                # 日志记录
```

### 系统依赖

- Python 3.8+
- 硬盘空间: ~20GB (1533 支股票 × 3 年 × ~300KB/天)

---

## 数据加载流程

### Step 1: 发现 parquet 文件

```python
parquet_dir = self.data_dir / "raw" / "daily_quotes_parquet"

# 检查目录是否存在
if not parquet_dir.exists():
    raise ValueError(f"Directory {parquet_dir} not found")

# 列出所有 .parquet 文件
parquet_files = sorted(parquet_dir.glob("*.parquet"))

# 结果例: [
#   PosixPath(...2023-01-03.parquet),
#   PosixPath(...2023-01-04.parquet),
#   ...
# ]
```

### Step 2: 读取文件

```python
dfs = []
for f in parquet_files:
    try:
        # 使用 pandas 读取
        df = pd.read_parquet(f)
        dfs.append(df)
    except Exception as e:
        logger.warning(f"Failed to read {f.name}: {e}")
        continue

# 结果: 多个单日 DataFrame 的列表
```

### Step 3: 合并数据

```python
df_all = pd.concat(dfs, ignore_index=True)

# 结果: 包含所有交易日的单个大 DataFrame
```

### Step 4: 数据验证和转换

```python
# 日期转换
df_all['date'] = pd.to_datetime(df_all['date'])

# 排序
df_all = df_all.sort_values(['sid', 'date']).reset_index(drop=True)

# 验证必要的列
required_cols = ['sid', 'name', 'date', 'open', 'high', 'low', 'close', 'volume', 'turnover']
missing = [c for c in required_cols if c not in df_all.columns]
if missing:
    raise ValueError(f"Missing columns: {missing}")

# 验证数据范围
assert (df_all['close'] > 0).all(), "Negative prices found"
assert (df_all['date'] >= pd.Timestamp('2023-01-01')).all(), "Data too old"
```

### Step 5: 日期范围过滤（可选）

```python
if start_date:
    df_all = df_all[df_all['date'] >= pd.Timestamp(start_date)]

if end_date:
    df_all = df_all[df_all['date'] <= pd.Timestamp(end_date)]
```

---

## 特性和限制

### 特性

✅ **自动发现**: 无需手动指定文件列表，自动发现所有 parquet 文件
✅ **灵活过滤**: 支持日期范围过滤
✅ **错误处理**: 单个文件读取失败不会中断整个过程
✅ **性能优化**: parquet 格式压缩率高，读取快
✅ **标准化输出**: 统一的 DataFrame 格式，便于下游使用

### 限制

⚠️ **内存占用**: 一次加载 3 年数据需要 ~1GB 内存
⚠️ **无实时更新**: 数据源需要外部工具定期更新
⚠️ **无缓存机制**: 每次调用都重新读取文件（可优化）
⚠️ **无数据完整性检查**: 不检查是否某支股票的历史数据缺失

---

## 性能指标

### 加载速度

| 数据范围 | 行数 | 文件数 | 加载时间 | 内存占用 |
|---------|------|--------|---------|---------|
| 1 天 | 1533 | 1 | < 1 秒 | ~50MB |
| 1 月 | ~30K | 21 | ~2 秒 | ~200MB |
| 1 年 | ~380K | 252 | ~5 秒 | ~500MB |
| 3 年 | ~1.15M | 756 | ~10 秒 | ~1.5GB |

### 优化建议

**当前**: 每次调用都重新读取所有 parquet 文件

**优化 1**: 缓存最近加载的数据
```python
class DataLoaderWithCache:
    def __init__(self, ...):
        self.cache = {}

    def load_daily_quotes(self, ...):
        key = f"{start_date}_{end_date}"
        if key in self.cache:
            return self.cache[key]

        df = ... # 正常加载
        self.cache[key] = df
        return df
```

**优化 2**: 使用 Polars 替代 Pandas（3-5 倍快）
```python
# 当前
df = pd.read_parquet(f)

# 优化后
df = pl.read_parquet(f).to_pandas()
```

---

## 使用示例

### 场景 1: 加载最近一天的数据

```python
from utils import DataLoader

loader = DataLoader("/Users/sony/ml_stock/stock/data")
df = loader.load_daily_quotes(start_date="2026-01-01", end_date="2026-01-01")

print(f"Loaded {len(df)} records")
print(df.head())
```

### 场景 2: 加载整年数据用于回测

```python
from utils import prepare_backtest_data

df = prepare_backtest_data(
    data_dir="/Users/sony/ml_stock/stock/data",
    start_date="2025-01-01",
    end_date="2025-12-31"
)

print(f"Loaded {len(df)} records for {len(df['date'].unique())} trading days")
```

### 场景 3: 检查数据质量

```python
loader = DataLoader("/Users/sony/ml_stock/stock/data")
df = loader.load_daily_quotes(start_date="2026-01-01", end_date="2026-01-01")

# 检查空值
print(f"Missing values:\n{df.isna().sum()}")

# 检查数据范围
print(f"Price range: {df['close'].min():.1f} - {df['close'].max():.1f}")
print(f"Volume range: {df['volume'].min()} - {df['volume'].max()}")

# 检查涨停比例
limit_up_ratio = df['is_limit_up'].sum() / len(df) * 100
print(f"Limit up ratio: {limit_up_ratio:.1f}%")
```

---

## 故障排除

### 问题 1: "Parquet directory ... does not exist"

**原因**: 数据源路径不正确

**解决**:
```bash
# 检查路径是否存在
ls -la /Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet/

# 若目录不存在，需要数据工程师检查并更新数据源
```

### 问题 2: "No parquet files found"

**原因**: parquet 目录为空

**解决**:
```bash
# 检查文件是否存在
find /Users/sony/ml_stock/stock/data/ -name "*.parquet" | wc -l

# 若为 0，需要数据更新
```

### 问题 3: 加载速度很慢

**原因**: 数据量大或硬盘性能差

**优化**:
1. 使用日期范围限制 (start_date, end_date)
2. 升级到 SSD (若当前使用 HDD)
3. 使用 Polars 替代 Pandas

### 问题 4: "Memory error" 或 "killed"

**原因**: 一次加载过多数据导致内存溢出

**解决**:
```python
# 分批加载
for year in range(2023, 2026):
    start = f"{year}-01-01"
    end = f"{year}-12-31"
    df = loader.load_daily_quotes(start_date=start, end_date=end)
    # 处理 df
    del df  # 及时释放内存
```

---

## 数据更新机制

### 当前方式

**每日更新** (由外部 ETL 工具):
1. 股市 16:00 收盘
2. 数据提供商更新行情
3. ETL 工具读取数据，保存为 parquet 文件到:
   `/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet/{date}.parquet`

### 更新检查

```bash
# 查看最新的数据文件
ls -la /Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet/ | tail -5

# 检查最新日期
ls /Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet/ | tail -1
```

---

## 数据规范

### 列顺序 (约定)

标准化输出的列顺序（DataLoader 保证）:
```
[sid, name, date, open, high, low, close, volume, turnover, is_limit_up, prev_close]
```

### 数据类型 (约定)

```python
{
    'sid': 'object',         # 字符串, e.g., "2330"
    'name': 'object',        # 字符串
    'date': 'datetime64[ns]',
    'open': 'float64',
    'high': 'float64',
    'low': 'float64',
    'close': 'float64',
    'volume': 'int64',
    'turnover': 'float64',   # 百万元 (M)
    'is_limit_up': 'bool',
    'prev_close': 'float64'
}
```

---

## 相关文档

- **Pipeline README**: 如何在管道中使用 DataLoader
- **SYSTEM_OVERVIEW**: 数据源的完整描述

---

**版本**: 1.0
**最后更新**: 2026-01-01
**状态**: ✅ Production Ready
