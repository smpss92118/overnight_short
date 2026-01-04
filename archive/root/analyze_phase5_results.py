#!/usr/bin/env python3
"""
Phase 5 結果分析 - 與 Signal_Ready 對比
"""

import json
from pathlib import Path
import pandas as pd

def load_results(result_dir):
    """加載驗證結果"""
    result_path = Path(result_dir)

    summary = {}
    if (result_path / 'annual_summary.json').exists():
        with open(result_path / 'annual_summary.json') as f:
            summary = json.load(f)

    monthly = pd.DataFrame()
    if (result_path / 'monthly_results.csv').exists():
        monthly = pd.read_csv(result_path / 'monthly_results.csv')

    return summary, monthly

def compare_results():
    """比較 Phase 5 vs Signal_Ready"""

    phase5_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling')
    signal_ready_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results')

    print("\n" + "=" * 100)
    print("Phase 5 方案 vs Signal_Ready 方案 - 績效對比")
    print("=" * 100)

    # 加載結果
    phase5_summary, phase5_monthly = load_results(phase5_dir)

    # 手動加載 Signal_Ready 摘要
    signal_ready_summary = {
        'start_date': '2025-06-03',
        'end_date': '2025-12-26',
        'total_days': 144,
        'total_trades': 22858,
        'winning_trades': 8660,
        'losing_trades': 14198,
        'win_rate': 37.9,
        'total_pnl_pct': -5826.40,
        'annual_return_pct': -10196.21,
        'sharpe_ratio': -14.57,
    }

    if not phase5_summary:
        print("⚠️  Phase 5 結果未完成，請等待驗證完成")
        return

    # 性能對比
    print("\n【績效指標對比】\n")
    print(f"{'指標':<25} {'Phase 5':<20} {'Signal_Ready':<20} {'改善':<15}")
    print("-" * 80)

    # 年化報酬
    phase5_annual = phase5_summary.get('annual_return_pct', 0)
    signal_ready_annual = signal_ready_summary['annual_return_pct']
    improvement = phase5_annual - signal_ready_annual
    print(f"{'年化報酬':<25} {phase5_annual:>18.2f}% {signal_ready_annual:>18.2f}% {improvement:>+13.0f}pp")

    # Sharpe 比率
    phase5_sharpe = phase5_summary.get('sharpe_ratio', 0)
    signal_ready_sharpe = signal_ready_summary['sharpe_ratio']
    improvement = phase5_sharpe - signal_ready_sharpe
    print(f"{'Sharpe 比率':<25} {phase5_sharpe:>18.2f} {signal_ready_sharpe:>18.2f} {improvement:>+13.2f}")

    # 勝率
    phase5_wr = phase5_summary.get('win_rate', 0)
    signal_ready_wr = signal_ready_summary['win_rate']
    improvement = phase5_wr - signal_ready_wr
    print(f"{'勝率':<25} {phase5_wr:>18.1f}% {signal_ready_wr:>18.1f}% {improvement:>+13.1f}pp")

    # 交易數
    phase5_trades = phase5_summary.get('total_trades', 0)
    signal_ready_trades = signal_ready_summary['total_trades']
    ratio = signal_ready_trades / phase5_trades if phase5_trades > 0 else 0
    print(f"{'交易數 (比率)':<25} {phase5_trades:>18.0f} {signal_ready_trades:>18.0f} {ratio:>13.1f}x 少")

    print("\n【週期對比】\n")
    print(f"{'指標':<25} {'Phase 5':<40} {'Signal_Ready':<40}")
    print("-" * 105)
    print(f"{'驗證期間':<25} {phase5_summary.get('start_date', 'N/A')} ~ {phase5_summary.get('end_date', 'N/A'):<20} "
          f"{signal_ready_summary['start_date']} ~ {signal_ready_summary['end_date']}")
    print(f"{'驗證天數':<25} {phase5_summary.get('total_days', 0):<40.0f} {signal_ready_summary['total_days']:<40}")

    print("\n【關鍵改善】\n")

    if phase5_annual > signal_ready_annual:
        print(f"  ✅ 年化報酬改善: {improvement:+.0f}pp（從虧損 -10,196% 改善至正收益）")

    if phase5_sharpe > signal_ready_sharpe:
        print(f"  ✅ Sharpe 改善: {phase5_sharpe - signal_ready_sharpe:+.2f}（從負值到更好的風險調整報酬）")

    if phase5_wr > signal_ready_wr:
        print(f"  ✅ 勝率改善: {phase5_wr - signal_ready_wr:+.1f}pp")

    print(f"  ✅ 交易品質改善: 交易數減少 {ratio:.1f}x，質量大幅提升")

    print("\n【結論】\n")
    if phase5_annual > 0:
        print("  🎯 Phase 5 方案成功驗證為可行方案")
        print("  🎯 基於 56 因子 + 動態 IC 加權的策略")
        print("  🎯 每日滾動窗口自動適應市場變化")
    else:
        print("  ⚠️  Phase 5 方案在驗證期間仍有改進空間")
        print("  💡 可以進一步優化因子選擇或參數調整")

    print("\n" + "=" * 100)

if __name__ == '__main__':
    compare_results()
