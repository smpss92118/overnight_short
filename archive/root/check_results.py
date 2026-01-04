#!/usr/bin/env python3
"""
检查 Phase 5 验证结果
"""

import json
from pathlib import Path
import pandas as pd

def check_phase5_results():
    """检查 Phase 5 验证结果是否完成"""

    result_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling')

    print("\n" + "=" * 100)
    print("Phase 5 日度 Rolling 验证 - 结果检查")
    print("=" * 100)

    # 检查文件是否存在
    print("\n【文件检查】")

    daily_csv = result_dir / 'daily_results.csv'
    monthly_csv = result_dir / 'monthly_results.csv'
    summary_json = result_dir / 'annual_summary.json'
    report_txt = result_dir / 'report.txt'

    print(f"  Daily results:  {'✓' if daily_csv.exists() else '✗'} {daily_csv}")
    print(f"  Monthly results: {'✓' if monthly_csv.exists() else '✗'} {monthly_csv}")
    print(f"  Annual summary:  {'✓' if summary_json.exists() else '✗'} {summary_json}")
    print(f"  Report:          {'✓' if report_txt.exists() else '✗'} {report_txt}")

    # 如果文件存在，显示结果
    if summary_json.exists():
        print("\n【年度摘要】")

        with open(summary_json) as f:
            summary = json.load(f)

        print(f"  验证期间: {summary['start_date']} ~ {summary['end_date']}")
        print(f"  验证天数: {summary['total_days']}")
        print(f"  总交易数: {summary['total_trades']}")
        print(f"  获利交易: {summary['winning_trades']} ({summary['win_rate']:.1f}%)")
        print(f"  虧损交易: {summary['losing_trades']}")
        print(f"  总报酬率: {summary['total_pnl_pct']:.2f}%")
        print(f"  年化报酬: {summary['annual_return_pct']:.2f}%")
        print(f"  Sharpe 比率: {summary['sharpe_ratio']:.2f}")

        # 对比 Phase 5 Walk-Forward
        print("\n【对比 Phase 5 Walk-Forward】")
        phase5_wf = {
            'annual_return': 122.68,
            'sharpe': 2.17,
            'win_rate': 54.0,
        }

        print(f"  Walk-Forward 年化报酬: {phase5_wf['annual_return']:.2f}%")
        print(f"  Daily Rolling 年化报酬: {summary['annual_return_pct']:.2f}%")
        if summary['annual_return_pct'] >= 0:
            print(f"  ✅ 验证成功！Daily Rolling 方案可行")
        else:
            print(f"  ⚠️  Daily Rolling 需要进一步优化")

    if monthly_csv.exists():
        print("\n【月度統計 (前 5 月)】")
        monthly = pd.read_csv(monthly_csv)
        print(monthly.head().to_string(index=False))

    print("\n" + "=" * 100)

    # 返回状态
    return summary_json.exists() and daily_csv.exists()

if __name__ == '__main__':
    is_complete = check_phase5_results()
    if not is_complete:
        print("⏳ 验证仍在进行中，请稍候...")
    exit(0 if is_complete else 1)
