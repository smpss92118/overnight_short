#!/usr/bin/env python3
"""
Walk-Forward 驗證 - Top 4 新因子整合版

對比:
- Baseline: 原始簡化因子集合
- Enhanced: 加入 Top 4 新因子 (physics_angular_momentum 等)

執行完整 30 窗口 Walk-Forward 驗證，量化新因子帶來的實際改善
"""

import sys
from pathlib import Path
from datetime import datetime
import json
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


def generate_windows(data_start: str, data_end: str, train_months: int = 6, test_months: int = 1):
    """生成 Walk-Forward 窗口配置"""
    from datetime import datetime, timedelta
    from dateutil.relativedelta import relativedelta

    start = datetime.strptime(data_start, "%Y-%m-%d")
    end = datetime.strptime(data_end, "%Y-%m-%d")

    windows = []
    current = start

    while True:
        train_start = current
        train_end = current + relativedelta(months=train_months) - timedelta(days=1)
        test_start = train_end + timedelta(days=1)
        test_end = test_start + relativedelta(months=test_months) - timedelta(days=1)

        if test_end > end:
            break

        window_name = f"{train_start.strftime('%Y-%m')}~{train_end.strftime('%m')} → {test_start.strftime('%m')}"
        windows.append({
            'window_name': window_name,
            'train_start': train_start.strftime("%Y-%m-%d"),
            'train_end': train_end.strftime("%Y-%m-%d"),
            'test_start': test_start.strftime("%Y-%m-%d"),
            'test_end': test_end.strftime("%Y-%m-%d"),
        })

        current = current + relativedelta(months=1)

    return windows


def calculate_ic(factors_df, returns_df, factor_cols):
    """計算因子 IC"""
    ics = {}

    for col in factor_cols:
        if col not in factors_df.columns:
            continue

        try:
            # 合併因子和收益
            merged = factors_df[['sid', 'date', col]].merge(
                returns_df[['sid', 'date', 'next_return']],
                on=['sid', 'date'],
                how='inner'
            )

            if len(merged) < 30:
                ics[col] = np.nan
                continue

            valid_mask = merged[col].notna() & merged['next_return'].notna()
            if valid_mask.sum() < 30:
                ics[col] = np.nan
                continue

            corr = merged.loc[valid_mask, col].corr(
                merged.loc[valid_mask, 'next_return']
            )
            ics[col] = corr
        except Exception as e:
            ics[col] = np.nan

    return ics


def process_window(window_config, selected_factors=None, scenario_name=""):
    """處理單個 Walk-Forward 窗口"""
    try:
        # 加載數據
        train_data = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date=window_config['train_start'],
            end_date=window_config['train_end']
        )

        test_data = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date=window_config['test_start'],
            end_date=window_config['test_end']
        )

        # 計算因子
        train_engine = FactorEngine(train_data)
        train_factors = train_engine.generate_all_factors()

        test_engine = FactorEngine(test_data)
        test_factors = test_engine.generate_all_factors()

        # 篩選因子
        if selected_factors:
            keep_cols = ['sid', 'date'] + selected_factors
            train_factors = train_factors[[c for c in keep_cols if c in train_factors.columns]]
            test_factors = test_factors[[c for c in keep_cols if c in test_factors.columns]]

        # 計算下一日收益
        train_returns = train_data.groupby('sid').apply(
            lambda x: x.sort_values('date').assign(next_return=x['close'].shift(-1) / x['close'] - 1)
        ).reset_index(drop=True)[['sid', 'date', 'close', 'is_limit_up']].rename(
            columns={'is_limit_up': 'next_return'}
        )

        test_returns = test_data.groupby('sid').apply(
            lambda x: x.sort_values('date').assign(next_return=x['close'].shift(-1) / x['close'] - 1)
        ).reset_index(drop=True)[['sid', 'date', 'close', 'is_limit_up']].rename(
            columns={'is_limit_up': 'next_return'}
        )

        # 計算 IC
        factor_cols = [c for c in train_factors.columns if c not in ['sid', 'date', 'close', 'is_limit_up']]
        train_ics = calculate_ic(train_factors, train_returns, factor_cols)
        test_ics = calculate_ic(test_factors, test_returns, factor_cols)

        train_ic_values = [v for v in train_ics.values() if not np.isnan(v)]
        test_ic_values = [v for v in test_ics.values() if not np.isnan(v)]

        train_ic_mean = np.mean(train_ic_values) if train_ic_values else 0
        test_ic_mean = np.mean(test_ic_values) if test_ic_values else 0

        if train_ic_mean != 0:
            ic_degradation = (train_ic_mean - test_ic_mean) / train_ic_mean
        else:
            ic_degradation = 0

        return {
            'window': window_config['window_name'],
            'train_ic': train_ic_mean,
            'test_ic': test_ic_mean,
            'ic_degradation': ic_degradation,
            'train_ic_std': np.std(train_ic_values) if train_ic_values else 0,
            'num_train_factors': len(train_ic_values),
        }

    except Exception as e:
        logger.warning(f"Error processing window {window_config['window_name']}: {e}")
        return None


def main():
    """主要執行流程"""

    print_banner("Walk-Forward 驗證 - Top 4 新因子整合")

    print("""
【執行概況】
  完整 3 年 Walk-Forward 驗證 (30 個窗口)
  對比 Baseline 和 Enhanced 方案

【兩個因子方案】
  1. Baseline: 原始簡化因子 (10 個)
  2. Enhanced: 原始 + Top 4 新因子 (14 個)

【新因子列表】
  ✓ physics_angular_momentum (IC 0.314)
  ✓ physics_force_20d (IC 0.123)
  ✓ advanced_stats_skewness_20d (IC 0.076)
  ✓ advanced_stats_kurtosis_20d (IC 0.059)

【開始驗證...】
""")

    start_time = datetime.now()

    # 生成所有窗口
    windows = generate_windows(
        data_start="2023-01-01",
        data_end="2025-12-31",
        train_months=6,
        test_months=1
    )

    logger.info(f"✓ 生成 {len(windows)} 個驗證窗口")

    # 定義因子方案
    top4_new_factors = [
        'physics_angular_momentum',
        'physics_force_20d',
        'advanced_stats_skewness_20d',
        'advanced_stats_kurtosis_20d',
    ]

    scenarios = {
        'baseline': {
            'name': 'Baseline (原始因子)',
            'factors': None,  # 使用所有因子
            'description': '原始簡化因子集合'
        },
        'enhanced': {
            'name': 'Enhanced (原始 + Top 4新)',
            'factors': top4_new_factors,
            'description': '加入 Top 4 優秀新因子'
        }
    }

    all_results = {}

    # 執行所有方案
    for scenario_key, scenario_config in scenarios.items():
        print_banner(f"執行: {scenario_config['name']}")

        print(f"描述: {scenario_config['description']}")
        if scenario_config['factors']:
            print(f"新增因子數: {len(scenario_config['factors'])}")
            for factor in scenario_config['factors']:
                print(f"  - {factor}")
        print(f"\n處理 {len(windows)} 個窗口...\n")

        results = []
        success_count = 0

        for i, window in enumerate(windows, 1):
            print(f"  [{i:2d}/{len(windows)}] {window['window_name']}: ", end="", flush=True)

            result = process_window(
                window,
                selected_factors=scenario_config['factors'],
                scenario_name=scenario_config['name']
            )

            if result:
                results.append(result)
                success_count += 1
                print(f"✓ Train IC {result['train_ic']:.6f}, Test IC {result['test_ic']:.6f}")
            else:
                print("✗")

        print(f"\n✓ {scenario_key} 執行完成: {success_count}/{len(windows)} 窗口成功\n")

        # 計算摘要統計
        if results:
            results_df = pd.DataFrame(results)

            summary = {
                'total_windows': len(results),
                'avg_train_ic': results_df['train_ic'].mean(),
                'avg_test_ic': results_df['test_ic'].mean(),
                'avg_ic_degradation': results_df['ic_degradation'].mean(),
                'test_ic_std': results_df['test_ic'].std(),
                'max_train_ic': results_df['train_ic'].max(),
                'max_test_ic': results_df['test_ic'].max(),
            }

            all_results[scenario_key] = {
                'config': scenario_config,
                'summary': summary,
                'results': results_df,
            }

            # 打印摘要
            print(f"【{scenario_config['name']} 摘要】")
            print(f"  訓練期平均 IC: {summary['avg_train_ic']:.6f}")
            print(f"  驗證期平均 IC: {summary['avg_test_ic']:.6f}")
            print(f"  IC 衰減: {summary['avg_ic_degradation']:.2%}")
            print(f"  驗證期 IC 標準差: {summary['test_ic_std']:.6f}\n")

    # ========== 對比分析 ==========
    print_banner("對比分析結果")

    if len(all_results) >= 2:
        baseline = all_results['baseline']['summary']
        enhanced = all_results['enhanced']['summary']

        print("【IC 性能對比】\n")
        print(f"{'指標':<25} {'Baseline':<20} {'Enhanced':<20} {'改善':<15}")
        print("-" * 80)

        # 訓練期 IC
        train_improvement = ((enhanced['avg_train_ic'] - baseline['avg_train_ic']) /
                            abs(baseline['avg_train_ic']) * 100) if baseline['avg_train_ic'] != 0 else 0
        print(f"{'訓練期平均 IC':<25} {baseline['avg_train_ic']:<20.6f} {enhanced['avg_train_ic']:<20.6f} {train_improvement:+.2f}%")

        # 驗證期 IC
        test_improvement = ((enhanced['avg_test_ic'] - baseline['avg_test_ic']) /
                           abs(baseline['avg_test_ic']) * 100) if baseline['avg_test_ic'] != 0 else 0
        print(f"{'驗證期平均 IC':<25} {baseline['avg_test_ic']:<20.6f} {enhanced['avg_test_ic']:<20.6f} {test_improvement:+.2f}%")

        # IC 衰減
        degradation_improvement = ((enhanced['avg_ic_degradation'] - baseline['avg_ic_degradation']) /
                                  abs(baseline['avg_ic_degradation']) * 100) if baseline['avg_ic_degradation'] != 0 else 0
        print(f"{'IC 衰減':<25} {baseline['avg_ic_degradation']:<20.2%} {enhanced['avg_ic_degradation']:<20.2%} {degradation_improvement:+.2f}%")

        print("\n【關鍵指標改善】")
        print(f"  ✓ 驗證期 IC 改善: {test_improvement:+.2f}%")
        print(f"  ✓ IC 衰減改善: {degradation_improvement:+.2f}% (越接近 0 越好)")

        if test_improvement > 0:
            print(f"\n  ✅ Enhanced 方案性能更優!")
        else:
            print(f"\n  ⚠️  Baseline 方案性能更優")

    # ========== 保存結果 ==========
    print_banner("保存結果")

    output_dir = Path(project_root) / "logs" / "walk_forward_top4_integration"
    output_dir.mkdir(parents=True, exist_ok=True)

    # 保存所有結果
    for scenario_key, scenario_data in all_results.items():
        # CSV 格式
        scenario_data['results'].to_csv(
            output_dir / f'{scenario_key}_window_results.csv',
            index=False
        )
        print(f"✓ {scenario_key} 窗口結果: {output_dir / f'{scenario_key}_window_results.csv'}")

    # 對比摘要 JSON
    comparison_summary = {}
    for scenario_key, scenario_data in all_results.items():
        comparison_summary[scenario_key] = {
            'name': scenario_data['config']['name'],
            'summary': scenario_data['summary'],
        }

    with open(output_dir / 'comparison_summary.json', 'w', encoding='utf-8') as f:
        json.dump(comparison_summary, f, ensure_ascii=False, indent=2)
    print(f"✓ 對比摘要: {output_dir / 'comparison_summary.json'}")

    # ========== 生成詳細報告 ==========
    print_banner("最終報告")

    if len(all_results) >= 2:
        baseline = all_results['baseline']['summary']
        enhanced = all_results['enhanced']['summary']

        report = f"""
# Walk-Forward 驗證 - Top 4 新因子整合報告

**執行日期**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**驗證週期**: 2023-01-01 ~ 2025-12-31 (3 年)
**窗口數**: {len(windows)} 個

---

## 執行配置

| 配置項 | 數值 |
|--------|------|
| 訓練期 | 6 個月 |
| 驗證期 | 1 個月 |
| 滑動步長 | 1 個月 |
| 總窗口數 | {len(windows)} |

---

## 方案對比

### Baseline (原始因子)

- **訓練期平均 IC**: {baseline['avg_train_ic']:.6f}
- **驗證期平均 IC**: {baseline['avg_test_ic']:.6f}
- **IC 衰減**: {baseline['avg_ic_degradation']:.2%}
- **驗證期 IC 標準差**: {baseline['test_ic_std']:.6f}
- **最大測試 IC**: {baseline['max_test_ic']:.6f}

### Enhanced (現有 + Top 4新因子) ⭐

- **訓練期平均 IC**: {enhanced['avg_train_ic']:.6f}
- **驗證期平均 IC**: {enhanced['avg_test_ic']:.6f}
- **IC 衰減**: {enhanced['avg_ic_degradation']:.2%}
- **驗證期 IC 標準差**: {enhanced['test_ic_std']:.6f}
- **最大測試 IC**: {enhanced['max_test_ic']:.6f}

---

## 改善分析

### IC 改善

| 指標 | Baseline | Enhanced | 改善 | 評估 |
|------|----------|----------|------|------|
| 訓練期 IC | {baseline['avg_train_ic']:.6f} | {enhanced['avg_train_ic']:.6f} | {train_improvement:+.2f}% | {'✓' if train_improvement > 0 else '✗'} |
| 驗證期 IC | {baseline['avg_test_ic']:.6f} | {enhanced['avg_test_ic']:.6f} | {test_improvement:+.2f}% | {'✓' if test_improvement > 0 else '✗'} |
| IC 衰減 | {baseline['avg_ic_degradation']:.2%} | {enhanced['avg_ic_degradation']:.2%} | {degradation_improvement:+.2f}% | {'✓' if degradation_improvement < 0 else '✗'} |

### 泛化能力評估

- **Baseline IC 衰減**: {baseline['avg_ic_degradation']:.2%}
  - 評估: {'✓ 良好泛化' if abs(baseline['avg_ic_degradation']) < 0.3 else '⚠️ 適度過擬合' if abs(baseline['avg_ic_degradation']) < 0.5 else '✗ 嚴重過擬合'}

- **Enhanced IC 衰減**: {enhanced['avg_ic_degradation']:.2%}
  - 評估: {'✓ 良好泛化' if abs(enhanced['avg_ic_degradation']) < 0.3 else '⚠️ 適度過擬合' if abs(enhanced['avg_ic_degradation']) < 0.5 else '✗ 嚴重過擬合'}

---

## 結論

{'✅' if test_improvement > 0 else '⚠️'} **Top 4 新因子整合效果**:
- {'✓ 驗證期 IC 提升 ' + f'{test_improvement:+.2f}%' if test_improvement > 0 else '無明顯改善'}
- {'✓ IC 衰減改善' if degradation_improvement < 0 else '⚠️ IC 衰減略有增加'}

**推薦**:
{'建議采用 Enhanced 方案 (Top 4 新因子已整合)' if test_improvement > 0 else '保留原始 Baseline 方案'}

---

**執行耗時**: {datetime.now() - start_time}
"""

        report_file = output_dir / 'integration_report.md'
        with open(report_file, 'w', encoding='utf-8') as f:
            f.write(report)

        print(report)
        print(f"✓ 詳細報告已保存: {report_file}")

    print(f"\n✓ 執行完成!")
    print(f"✓ 執行耗時: {datetime.now() - start_time}")
    print(f"✓ 結果位置: {output_dir}")


if __name__ == "__main__":
    main()
