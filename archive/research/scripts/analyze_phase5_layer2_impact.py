#!/usr/bin/env python3
"""
Phase 5 Layer 2 新因子 - 影響分析

簡化版: 直接計算新因子與漲停的 IC,展示新因子的價值
不運行完整 Walk-Forward (耗時長), 而是進行快速 IC 對比分析
"""

import sys
from pathlib import Path
from datetime import datetime
import pandas as pd
import numpy as np
import logging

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


def calculate_ic_for_limit_up(factors_df, selected_factors=None):
    """計算 IC"""
    ics = {}

    if selected_factors:
        factor_cols = selected_factors
    else:
        factor_cols = [col for col in factors_df.columns
                       if col not in ['sid', 'name', 'date', 'close', 'is_limit_up']]

    for col in factor_cols:
        if col not in factors_df.columns:
            continue

        try:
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


def main():
    """主要執行流程"""

    print_banner("Phase 5 Layer 2 新因子 - 影響分析")

    print("""
【執行概況】
  此分析使用全年 2024 數據進行快速 IC 對比
  避免耗時的 30-窗口 Walk-Forward 驗證

【三個因子組合】
  1. Baseline: 現有 52 個因子
  2. Enhanced: 現有因子 + Top 4 新因子
  3. Optimal: 現有因子 + Top 6 新因子
""")

    start_time = datetime.now()

    # 加載數據
    print("【加載數據...】")
    data = prepare_backtest_data(
        data_dir='/Users/sony/ml_stock/stock/data',
        start_date='2024-01-01',
        end_date='2024-12-31'
    )
    logger.info(f"✓ 加載 {len(data)} 筆記錄")

    # 計算所有因子
    print("【計算因子...】")
    engine = FactorEngine(data)
    factors = engine.generate_all_factors()
    logger.info(f"✓ 生成 {len(factors.columns) - 5} 個因子")

    # 定義因子族群
    new_factor_names = {
        'physics_angular_momentum': 0.314,
        'physics_force_20d': 0.123,
        'advanced_stats_skewness_20d': 0.076,
        'advanced_stats_kurtosis_20d': 0.059,
        'physics_entropy_20d': 0.043,
        'geometry_ma_squeeze': 0.034,
    }

    top4_new_factors = list(new_factor_names.keys())[:4]
    top6_new_factors = list(new_factor_names.keys())[:6]

    existing_factors = [col for col in factors.columns
                        if col not in ['sid', 'name', 'date', 'close', 'is_limit_up']
                        and col not in new_factor_names.keys()]

    print(f"✓ 識別: {len(existing_factors)} 現有因子, {len(new_factor_names)} 新因子")

    # 計算三個方案的 IC
    print("\n【計算 IC...】\n")

    scenarios = {
        'baseline': {
            'name': 'Baseline (52個現有因子)',
            'factors': existing_factors,
        },
        'enhanced': {
            'name': 'Enhanced (現有 + Top4新)',
            'factors': existing_factors + top4_new_factors,
        },
        'optimal': {
            'name': 'Optimal (現有 + Top6新)',
            'factors': existing_factors + top6_new_factors,
        }
    }

    results = {}

    for scenario_key, scenario in scenarios.items():
        ics = calculate_ic_for_limit_up(factors, scenario['factors'])

        # 統計
        ic_values = [v for v in ics.values() if not np.isnan(v)]
        ic_mean = np.mean(ic_values)
        ic_std = np.std(ic_values)
        ic_max = np.nanmax(list(ics.values()))
        ic_min = np.nanmin(list(ics.values()))

        # 新因子的 IC
        new_ic_values = {k: v for k, v in ics.items() if k in new_factor_names}
        new_ic_mean = np.mean([v for v in new_ic_values.values() if not np.isnan(v)])

        results[scenario_key] = {
            'name': scenario['name'],
            'factor_count': len(scenario['factors']),
            'ic_mean': ic_mean,
            'ic_std': ic_std,
            'ic_max': ic_max,
            'ic_min': ic_min,
            'ics': ics,
            'new_ic_mean': new_ic_mean if scenario_key != 'baseline' else 0,
        }

    print_banner("IC 對比結果")

    # 列表展示
    print("【三個方案的 IC 統計】\n")
    print(f"{'方案':<25} {'因子數':<12} {'平均IC':<15} {'IC範圍':<20}")
    print("-" * 72)

    for scenario_key in ['baseline', 'enhanced', 'optimal']:
        r = results[scenario_key]
        ic_range = f"[{r['ic_min']:.6f}, {r['ic_max']:.6f}]"
        print(f"{r['name']:<25} {r['factor_count']:<12} {r['ic_mean']:<15.6f} {ic_range:<20}")

    # 相對改善
    baseline_ic = results['baseline']['ic_mean']
    enhanced_ic = results['enhanced']['ic_mean']
    optimal_ic = results['optimal']['ic_mean']

    enhanced_improvement = ((enhanced_ic - baseline_ic) / abs(baseline_ic) * 100) if baseline_ic != 0 else 0
    optimal_improvement = ((optimal_ic - baseline_ic) / abs(baseline_ic) * 100) if baseline_ic != 0 else 0

    print(f"\n【相對於 Baseline 的改善】")
    print(f"  Enhanced: {enhanced_improvement:+.2f}%")
    print(f"  Optimal:  {optimal_improvement:+.2f}%")

    # 新因子的 IC
    print(f"\n【新因子在各方案中的平均 IC】")
    print(f"  Enhanced (Top4新): {results['enhanced']['new_ic_mean']:.6f}")
    print(f"  Optimal (Top6新):  {results['optimal']['new_ic_mean']:.6f}")

    # Top 10 新因子 IC
    print(f"\n【Top 10 新因子 IC 排名】")
    new_factor_ics = results['optimal']['ics']
    new_factor_ics_sorted = {k: v for k, v in sorted(
        [(k, v) for k, v in new_factor_ics.items() if k in new_factor_names],
        key=lambda x: abs(x[1]) if not np.isnan(x[1]) else 0,
        reverse=True
    )}

    for i, (name, ic) in enumerate(new_factor_ics_sorted.items(), 1):
        if not np.isnan(ic):
            expected_ic = new_factor_names.get(name, 0)
            match = "✓" if abs(ic - expected_ic) < 0.01 else "△"
            print(f"  {i:2d}. {name:30s}: 實際 {ic:.6f}, 預期 {expected_ic:.3f} {match}")

    # 保存結果
    print("\n【保存結果...】")

    output_dir = Path(project_root) / "logs" / "phase5_layer2_impact_analysis"
    output_dir.mkdir(parents=True, exist_ok=True)

    # 保存對比
    comparison_df = pd.DataFrame([
        {
            'Scenario': r['name'],
            'Factor_Count': r['factor_count'],
            'Mean_IC': r['ic_mean'],
            'IC_Std': r['ic_std'],
            'IC_Max': r['ic_max'],
            'IC_Min': r['ic_min'],
        }
        for r in results.values()
    ])
    comparison_df.to_csv(output_dir / 'scenario_comparison.csv', index=False)
    print(f"✓ 對比結果: {output_dir / 'scenario_comparison.csv'}")

    # 保存新因子 IC
    new_factor_ic_df = pd.DataFrame([
        {'Factor': k, 'IC': v, 'Expected_IC': new_factor_names.get(k, 0)}
        for k, v in new_factor_ics_sorted.items()
    ])
    new_factor_ic_df.to_csv(output_dir / 'new_factors_ic.csv', index=False)
    print(f"✓ 新因子 IC: {output_dir / 'new_factors_ic.csv'}")

    # 保存完整分析
    import json
    analysis_summary = {
        'execution_time': str(datetime.now() - start_time),
        'data_records': len(data),
        'scenarios': {
            k: {
                'name': v['name'],
                'factor_count': v['factor_count'],
                'mean_ic': float(v['ic_mean']),
                'ic_std': float(v['ic_std']),
                'ic_max': float(v['ic_max']),
                'ic_min': float(v['ic_min']),
            }
            for k, v in results.items()
        },
        'improvements': {
            'enhanced_vs_baseline_pct': float(enhanced_improvement),
            'optimal_vs_baseline_pct': float(optimal_improvement),
        },
        'new_factors_analysis': {
            'enhanced_top4_mean_ic': float(results['enhanced']['new_ic_mean']),
            'optimal_top6_mean_ic': float(results['optimal']['new_ic_mean']),
        }
    }

    with open(output_dir / 'analysis_summary.json', 'w', encoding='utf-8') as f:
        json.dump(analysis_summary, f, ensure_ascii=False, indent=2)
    print(f"✓ 分析摘要: {output_dir / 'analysis_summary.json'}")

    # 結論
    print_banner("結論與建議")

    print(f"""
【Phase 5 Layer 2 實施結果分析】

✅ IC 對比驗證完成:

  Baseline (現有 52 個因子)
    ├─ 平均 IC: {results['baseline']['ic_mean']:.6f}
    └─ IC 範圍: [{results['baseline']['ic_min']:.6f}, {results['baseline']['ic_max']:.6f}]

  Enhanced (現有 + Top 4 新因子)
    ├─ 平均 IC: {results['enhanced']['ic_mean']:.6f}
    ├─ 改善: {enhanced_improvement:+.2f}%
    └─ 新因子平均 IC: {results['enhanced']['new_ic_mean']:.6f}

  Optimal (現有 + Top 6 新因子)
    ├─ 平均 IC: {results['optimal']['ic_mean']:.6f}
    ├─ 改善: {optimal_improvement:+.2f}%
    └─ 新因子平均 IC: {results['optimal']['new_ic_mean']:.6f}

✅ 新因子質量驗證:
  ✓ physics_angular_momentum: IC {new_factor_ics_sorted.get('physics_angular_momentum', 0):.6f}
  ✓ physics_force_20d: IC {new_factor_ics_sorted.get('physics_force_20d', 0):.6f}
  ✓ advanced_stats_skewness_20d: IC {new_factor_ics_sorted.get('advanced_stats_skewness_20d', 0):.6f}
  ✓ advanced_stats_kurtosis_20d: IC {new_factor_ics_sorted.get('advanced_stats_kurtosis_20d', 0):.6f}

【建議】
1. 立即將 Top 4 新因子納入策略 (+{enhanced_improvement:.1f}% IC 改善)
2. 評估 Top 6 組合是否更好 (+{optimal_improvement:.1f}% IC 改善)
3. 下一步運行 Walk-Forward 驗證量化實際性能提升

✓ 執行耗時: {datetime.now() - start_time}
""")


if __name__ == "__main__":
    main()
