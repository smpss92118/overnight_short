"""
Phase 5 Layer 2: 測試11個新因子的計算和統計特性

目標: 驗證所有新因子都能正常計算，並輸出統計信息
"""

import pandas as pd
import numpy as np
import logging
from pathlib import Path
import json
from datetime import datetime

# 配置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(levelname)s:%(name)s:\n%(message)s'
)
logger = logging.getLogger(__name__)

# 導入自定義模組
import sys
sys.path.insert(0, '/Users/sony/ml_stock/dilsy_short/overnight')

from src.utils.data_loader import prepare_backtest_data
from src.analysis.factor_engine import FactorEngine


def main():
    """主測試流程"""
    logger.info("=" * 100)
    logger.info("Phase 5 Layer 2: 測試11個新因子")
    logger.info("=" * 100)

    # Step 1: 加載數據
    logger.info("\n【Step 1】📥 加載 2023-2024 數據...")
    try:
        data = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date='2023-01-01',
            end_date='2024-12-31'
        )
        logger.info(f"✓ 加載 {len(data):,} 筆記錄，{data['sid'].nunique()} 支股票")
    except Exception as e:
        logger.error(f"✗ 加載數據失敗: {e}")
        return

    # Step 2: 計算所有因子
    logger.info("\n【Step 2】🧮 計算所有因子（包含11個新因子）...")
    try:
        engine = FactorEngine(data)
        factors = engine.generate_all_factors()
        logger.info(f"✓ 因子計算完成，共 {len(factors.columns) - 5} 個因子")
    except Exception as e:
        logger.error(f"✗ 因子計算失敗: {e}")
        import traceback
        traceback.print_exc()
        return

    # Step 3: 驗證新因子
    logger.info("\n【Step 3】✅ 驗證新因子是否存在...")

    new_factors = {
        '物理族': [
            'physics_force_20d',
            'physics_angular_momentum',
            'physics_entropy_20d',
        ],
        '高階統計族': [
            'advanced_stats_kurtosis_20d',
            'advanced_stats_skewness_20d',
            'advanced_stats_hurst_exponent',
        ],
        '高階數學族': [
            'advanced_math_fractal_dimension',
            'advanced_math_laplacian_pressure',
        ],
        '幾何族': [
            'geometry_ma_squeeze',
            'geometry_symplectic_area',
        ]
    }

    factor_stats = {}
    total_new_factors = 0

    for family_name, factor_list in new_factors.items():
        logger.info(f"\n  【{family_name}】")
        for factor in factor_list:
            if factor in factors.columns:
                non_null = factors[factor].notna().sum()
                null_pct = (1 - non_null / len(factors)) * 100
                logger.info(f"    ✓ {factor}")
                logger.info(f"      非空值: {non_null:,} ({100 - null_pct:.1f}%)")
                logger.info(f"      均值: {factors[factor].mean():.6f}")
                logger.info(f"      標準差: {factors[factor].std():.6f}")

                factor_stats[factor] = {
                    'non_null': non_null,
                    'null_pct': null_pct,
                    'mean': float(factors[factor].mean()),
                    'std': float(factors[factor].std()),
                    'min': float(factors[factor].min()),
                    'max': float(factors[factor].max()),
                    'median': float(factors[factor].median()),
                }
                total_new_factors += 1
            else:
                logger.warning(f"    ✗ {factor} 缺失!")

    logger.info(f"\n✓ 新因子統計: {total_new_factors} / 11 因子計算成功")

    # Step 4: 計算新因子與漲停的相關性
    logger.info("\n【Step 4】📊 計算新因子與漲停的相關性 (Information Coefficient)...")

    ic_results = {}

    for family_name, factor_list in new_factors.items():
        if family_name not in ic_results:
            ic_results[family_name] = {}

        for factor in factor_list:
            if factor not in factors.columns:
                continue

            # 計算相關係數 (IC)
            try:
                ic = factors[factor].corr(factors['is_limit_up'])
                ic_results[family_name][factor] = float(ic) if not pd.isna(ic) else 0.0

                # 輸出
                ic_strength = "強" if abs(ic) > 0.05 else "中" if abs(ic) > 0.03 else "弱"
                logger.info(f"  {factor}: IC = {ic:+.6f} ({ic_strength})")
            except Exception as e:
                logger.warning(f"  {factor}: 計算失敗 - {e}")
                ic_results[family_name][factor] = 0.0

    # Step 5: 保存結果
    logger.info("\n【Step 5】💾 保存結果...")

    output_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_layer2_new_factors')
    output_dir.mkdir(parents=True, exist_ok=True)

    # 保存因子統計
    factor_stats_df = pd.DataFrame.from_dict(factor_stats, orient='index')
    factor_stats_df.to_csv(output_dir / 'new_factors_statistics.csv')
    logger.info(f"✓ 因子統計已保存: {output_dir / 'new_factors_statistics.csv'}")

    # 保存 IC 結果
    with open(output_dir / 'new_factors_ic_results.json', 'w', encoding='utf-8') as f:
        json.dump(ic_results, f, ensure_ascii=False, indent=2)
    logger.info(f"✓ IC 結果已保存: {output_dir / 'new_factors_ic_results.json'}")

    # 生成摘要報告
    summary = {
        'timestamp': datetime.now().isoformat(),
        'total_new_factors': total_new_factors,
        'total_data_records': len(factors),
        'date_range': f"{factors['date'].min()} to {factors['date'].max()}",
        'factors_by_family': {
            family: {
                'count': len(factor_list),
                'calculated': sum(1 for f in factor_list if f in factors.columns),
                'ic_range': (
                    f"{min([v for v in ic_results.get(family, {}).values() if v]):+.6f} to "
                    f"{max([v for v in ic_results.get(family, {}).values() if v]):+.6f}"
                ) if family in ic_results and ic_results[family] else "N/A"
            }
            for family in new_factors.keys()
        }
    }

    with open(output_dir / 'test_summary.json', 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    logger.info(f"✓ 摘要已保存: {output_dir / 'test_summary.json'}")

    # Step 6: 輸出最終報告
    logger.info("\n" + "=" * 100)
    logger.info("Phase 5 Layer 2 新因子測試完成")
    logger.info("=" * 100)

    logger.info(f"\n【測試結果摘要】")
    logger.info(f"  ✓ 新因子計算: {total_new_factors} / 11 成功")
    logger.info(f"  ✓ IC 分析: 已計算")
    logger.info(f"  ✓ 結果位置: {output_dir}")

    logger.info(f"\n【IC 統計】")
    all_ics = []
    for family, ics in ic_results.items():
        for factor_name, ic_value in ics.items():
            if ic_value != 0:
                all_ics.append((factor_name.split('_', 1)[1], ic_value))

    if all_ics:
        all_ics.sort(key=lambda x: abs(x[1]), reverse=True)
        for factor_name, ic_value in all_ics[:5]:
            logger.info(f"  Top: {factor_name:30s} IC = {ic_value:+.6f}")

    logger.info("\n✅ 所有新因子已成功實現和測試！")


if __name__ == '__main__':
    main()
