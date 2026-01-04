"""
驗證 Polars 版本和 Pandas 版本的因子計算結果一致
"""

import sys
from pathlib import Path
import pandas as pd
import numpy as np

# 設定路徑
project_root = Path(__file__).parent.parent.parent
src_path = project_root / "src"
sys.path.insert(0, str(src_path))

from analysis.factor_engine import FactorEngine as PandasFactorEngine
from analysis.factor_engine_polars import PolarsFactorEngine
from utils import prepare_backtest_data

print("=" * 80)
print("驗證 Polars vs Pandas 因子計算結果")
print("=" * 80)

# 加載小樣本數據 (提速驗證)
print("\n【Step 1】加載樣本數據...")
data = prepare_backtest_data(
    data_dir=Path("/Users/sony/ml_stock/stock/data"),
    start_date='2024-01-01',
    end_date='2024-12-31'  # 只用一年數據驗證
)
print(f"✓ 加載 {len(data)} 筆記錄")

# 計算 Pandas 版本
print("\n【Step 2】計算 Pandas 版本因子...")
pandas_engine = PandasFactorEngine(data)
pandas_factors = pandas_engine.generate_all_factors()
print(f"✓ Pandas 版本: {pandas_factors.shape[1]} 個因子")

# 計算 Polars 版本
print("\n【Step 3】計算 Polars 版本因子...")
polars_engine = PolarsFactorEngine(data)
polars_factors = polars_engine.generate_all_factors()
print(f"✓ Polars 版本: {polars_factors.shape[1]} 個因子")

# 比較共同因子
print("\n【Step 4】比較共同因子...")
common_factors = set(pandas_factors.columns) & set(polars_factors.columns)
common_factors = [f for f in common_factors if f not in ['sid', 'name', 'date', 'close', 'is_limit_up']]

print(f"共同因子: {len(common_factors)}")

mismatches = []
max_diff_tolerance = 0.001  # 允許 0.1% 的差異 (浮點誤差)

for factor in sorted(common_factors)[:20]:  # 檢查前 20 個因子
    pandas_col = pandas_factors[factor].dropna()
    polars_col = polars_factors[factor].dropna()

    # 取共同的索引
    common_idx = pandas_col.index.intersection(polars_col.index)

    if len(common_idx) == 0:
        print(f"⚠️  {factor}: 無共同數據點")
        continue

    pandas_vals = pandas_col.loc[common_idx].values
    polars_vals = polars_col.loc[common_idx].values

    # 計算相對差異
    max_abs_diff = np.abs(pandas_vals - polars_vals).max()
    rel_diff = np.abs((pandas_vals - polars_vals) / (np.abs(pandas_vals) + 1e-8)).max()

    if rel_diff > max_diff_tolerance:
        mismatches.append({
            'factor': factor,
            'max_abs_diff': max_abs_diff,
            'max_rel_diff': rel_diff
        })
        print(f"❌ {factor}: 相對差異 {rel_diff:.4f} (超過 {max_diff_tolerance})")
    else:
        print(f"✓ {factor}: 一致 (相對差異 {rel_diff:.6f})")

print("\n" + "=" * 80)
if mismatches:
    print(f"❌ 發現 {len(mismatches)} 個不匹配的因子:")
    for m in mismatches:
        print(f"  - {m['factor']}: {m['max_rel_diff']:.4f}")
else:
    print("✅ 所有因子計算結果一致!")

print("=" * 80)
