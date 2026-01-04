#!/usr/bin/env python3
"""
Phase 5 Layer 2 新因子測試與分析

目標:
1. 計算所有 11 個新因子
2. 分析新因子的 IC (Information Coefficient)
3. 對比原有因子和新因子的預測能力
4. 識別 Top 新因子
"""

import sys
from pathlib import Path
import pandas as pd
import numpy as np
import logging
from datetime import datetime, timedelta

# 設置路徑
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from utils.data_loader import prepare_backtest_data
from analysis.factor_engine import FactorEngine

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def print_banner(title):
    """打印漂亮的橫幅"""
    width = 100
    print("\n" + "=" * width)
    print("║" + " " * (width - 2) + "║")
    print("║" + title.center(width - 2) + "║")
    print("║" + " " * (width - 2) + "║")
    print("=" * width + "\n")


def calculate_ic_for_limit_up(factors_df):
    """
    計算因子與漲停預測的 Information Coefficient

    返回:
        Dict[str, float]: {factor_name: ic_value}
    """
    logger.info("計算因子 IC (Information Coefficient)...")

    ics = {}
    factor_cols = [col for col in factors_df.columns
                   if col not in ['sid', 'name', 'date', 'close', 'is_limit_up']]

    for col in factor_cols:
        try:
            # 計算相關係數 (IC)
            valid_mask = factors_df[col].notna() & factors_df['is_limit_up'].notna()

            if valid_mask.sum() < 30:
                ics[col] = np.nan
                continue

            corr = factors_df.loc[valid_mask, col].corr(
                factors_df.loc[valid_mask, 'is_limit_up']
            )
            ics[col] = corr

        except Exception as e:
            logger.warning(f"計算 {col} IC 失敗: {e}")
            ics[col] = np.nan

    return ics


def categorize_factors(factor_names):
    """對因子進行分類"""
    categorized = {
        'physics': [],
        'advanced_stats': [],
        'advanced_math': [],
        'geometry': [],
        'existing': []
    }

    for name in factor_names:
        if 'physics' in name or any(x in name for x in ['force', 'angular', 'entropy']):
            categorized['physics'].append(name)
        elif 'advanced_stats' in name or any(x in name for x in ['kurtosis', 'skewness', 'hurst']):
            categorized['advanced_stats'].append(name)
        elif 'advanced_math' in name or any(x in name for x in ['fractal', 'laplacian']):
            categorized['advanced_math'].append(name)
        elif 'geometry' in name or any(x in name for x in ['squeeze', 'symplectic']):
            categorized['geometry'].append(name)
        else:
            categorized['existing'].append(name)

    return categorized


def main():
    """主要執行流程"""

    print_banner("Phase 5 Layer 2 - 新因子測試與分析")

    print("""
【執行配置】
  數據範圍: 2024-01-01 ~ 2024-12-31 (1年測試)
  操作:
    1. 加載數據
    2. 計算所有因子 (包含 11 個新因子)
    3. 計算新因子的 IC
    4. 對比分析
""")

    # ========== Step 1: 加載數據 ==========
    print("【Step 1】加載數據...")
    start_time = datetime.now()

    try:
        data = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date='2024-01-01',
            end_date='2024-12-31'
        )
        logger.info(f"✓ 加載 {len(data)} 筆記錄")
    except Exception as e:
        logger.error(f"加載數據失敗: {e}")
        return

    # ========== Step 2: 計算因子 ==========
    print("【Step 2】計算因子 (包含 11 個新因子)...")

    try:
        engine = FactorEngine(data)
        factors = engine.generate_all_factors()
        logger.info(f"✓ 生成 {len(factors.columns) - 5} 個因子")
    except Exception as e:
        logger.error(f"計算因子失敗: {e}")
        return

    # ========== Step 3: 識別新因子 ==========
    print("【Step 3】識別新因子...")

    new_factor_keywords = [
        'force', 'angular', 'entropy',
        'kurtosis', 'skewness', 'hurst',
        'fractal', 'laplacian',
        'squeeze', 'symplectic'
    ]

    new_factors = [col for col in factors.columns
                   if any(kw in col for kw in new_factor_keywords)
                   and col not in ['sid', 'name', 'date', 'close', 'is_limit_up']]

    logger.info(f"✓ 識別 {len(new_factors)} 個新因子:")
    for i, factor in enumerate(new_factors, 1):
        non_null = factors[factor].notna().sum()
        logger.info(f"  {i}. {factor}: {non_null:,} 非空值")

    # ========== Step 4: 計算 IC ==========
    print("【Step 4】計算新因子的 IC...")

    ics = calculate_ic_for_limit_up(factors)

    # 只看新因子的 IC
    new_factor_ics = {k: v for k, v in ics.items() if k in new_factors}
    new_factor_ics_sorted = sorted(new_factor_ics.items(),
                                   key=lambda x: abs(x[1]) if not np.isnan(x[1]) else 0,
                                   reverse=True)

    logger.info(f"✓ 新因子 IC 結果:")
    for factor, ic in new_factor_ics_sorted[:15]:
        if not np.isnan(ic):
            print(f"  {factor:30s}: {ic:8.6f}")
        else:
            print(f"  {factor:30s}: NaN")

    # ========== Step 5: 對比分析 ==========
    print("【Step 5】對比分析...")

    # 現有因子的 IC
    existing_factor_ics = {k: v for k, v in ics.items() if k not in new_factors}
    existing_sorted = sorted(existing_factor_ics.items(),
                            key=lambda x: abs(x[1]) if not np.isnan(x[1]) else 0,
                            reverse=True)

    # 計算統計
    new_ics_valid = [v for v in new_factor_ics.values() if not np.isnan(v)]
    existing_ics_valid = [v for v in existing_factor_ics.values() if not np.isnan(v)]

    print_banner("分析結果")

    print(f"""
【新因子統計】
  總數: {len(new_factors)}
  有效 IC: {len(new_ics_valid)}
  平均 IC: {np.mean(np.abs(new_ics_valid)):.6f}
  最大 IC: {np.nanmax(list(new_factor_ics.values())):.6f}
  IC > 0.01 的因子: {sum(1 for v in new_ics_valid if abs(v) > 0.01)}
  IC > 0.03 的因子: {sum(1 for v in new_ics_valid if abs(v) > 0.03)}

【現有因子統計】
  總數: {len(existing_factor_ics)}
  有效 IC: {len(existing_ics_valid)}
  平均 IC: {np.mean(np.abs(existing_ics_valid)):.6f}
  最大 IC: {np.nanmax(list(existing_factor_ics.values())):.6f}

【Top 10 新因子】
""")

    for i, (factor, ic) in enumerate(new_factor_ics_sorted[:10], 1):
        if not np.isnan(ic):
            quality = "✓ 優秀" if abs(ic) > 0.05 else "△ 良好" if abs(ic) > 0.03 else "◇ 中等"
            print(f"  {i:2d}. {factor:30s}: {ic:8.6f} {quality}")

    print(f"\n【Top 10 現有因子】")
    for i, (factor, ic) in enumerate(existing_sorted[:10], 1):
        if not np.isnan(ic):
            quality = "✓ 優秀" if abs(ic) > 0.05 else "△ 良好" if abs(ic) > 0.03 else "◇ 中等"
            print(f"  {i:2d}. {factor:30s}: {ic:8.6f} {quality}")

    # ========== Step 6: 保存結果 ==========
    print("\n【Step 6】保存結果...")

    output_dir = project_root / "logs" / "phase5_layer2_analysis"
    output_dir.mkdir(parents=True, exist_ok=True)

    # 保存新因子 IC
    new_factor_df = pd.DataFrame(
        [(k, v, '新因子') for k, v in new_factor_ics_sorted],
        columns=['Factor', 'IC', 'Type']
    )
    new_factor_df.to_csv(output_dir / 'new_factors_ic.csv', index=False)
    logger.info(f"✓ 新因子 IC 已保存: {output_dir / 'new_factors_ic.csv'}")

    # 保存對比結果
    all_ics = pd.DataFrame(
        [(k, v, '新因子' if k in new_factors else '現有')
         for k, v in sorted(ics.items(), key=lambda x: abs(x[1]) if not np.isnan(x[1]) else 0, reverse=True)],
        columns=['Factor', 'IC', 'Type']
    )
    all_ics.to_csv(output_dir / 'all_factors_ic_comparison.csv', index=False)
    logger.info(f"✓ 全量因子對比已保存: {output_dir / 'all_factors_ic_comparison.csv'}")

    # 統計摘要
    summary = {
        'execution_time': str(datetime.now() - start_time),
        'data_records': len(data),
        'total_factors': len(factors.columns) - 5,
        'new_factors': len(new_factors),
        'new_factors_ic_mean': np.mean(np.abs(new_ics_valid)),
        'new_factors_ic_max': np.nanmax(list(new_factor_ics.values())),
        'existing_factors_ic_mean': np.mean(np.abs(existing_ics_valid)),
        'existing_factors_ic_max': np.nanmax(list(existing_factor_ics.values())),
        'high_quality_new_factors': sum(1 for v in new_ics_valid if abs(v) > 0.05),
    }

    import json
    with open(output_dir / 'summary.json', 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    logger.info(f"✓ 摘要已保存: {output_dir / 'summary.json'}")

    # ========== Step 7: 建議 ==========
    print_banner("建議與下一步")

    print(f"""
【IC 分析結果】
✓ 新因子平均 IC: {np.mean(np.abs(new_ics_valid)):.6f}
✓ 現有因子平均 IC: {np.mean(np.abs(existing_ics_valid)):.6f}

【高質量新因子】(IC > 0.05)
""")

    high_quality = [(k, v) for k, v in new_factor_ics_sorted if not np.isnan(v) and abs(v) > 0.05]
    if high_quality:
        for factor, ic in high_quality:
            print(f"  ✓ {factor:30s}: {ic:.6f}")
    else:
        print(f"  ⚠️  暫無 IC > 0.05 的新因子")

    print(f"""
【中等質量新因子】(IC > 0.03)
""")

    medium_quality = [(k, v) for k, v in new_factor_ics_sorted
                      if not np.isnan(v) and 0.03 < abs(v) <= 0.05]
    if medium_quality:
        for factor, ic in medium_quality[:5]:
            print(f"  △ {factor:30s}: {ic:.6f}")
    else:
        print(f"  ⚠️  暫無 IC 在 0.03-0.05 的新因子")

    print(f"""
【下一步行動】
1. 檢查新因子計算邏輯 (特別是 IC < 0 的因子)
2. 將 IC > 0.03 的新因子整合到策略中
3. 重新運行 Walk-Forward 驗證，對比性能提升
4. 評估新因子的穩定性 (在不同時期的 IC)

【詳細結果位置】
  {output_dir / 'new_factors_ic.csv'}
  {output_dir / 'all_factors_ic_comparison.csv'}
  {output_dir / 'summary.json'}
""")

    print(f"✓ Phase 5 Layer 2 新因子測試完成!")
    print(f"✓ 執行耗時: {datetime.now() - start_time}")


if __name__ == "__main__":
    main()
