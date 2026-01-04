#!/usr/bin/env python3
"""
快速測試 Phase 5 優化版本 (2024 Q1)

執行時間: ~5-10 分鐘（相比原版的 15-30 分鐘）
"""

import sys
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent / 'src'))

from research.daily_rolling_validator_phase5_optimized import DailyRollingValidatorPhase5Optimized

if __name__ == '__main__':
    print("🧪 快速測試 Phase 5 優化方案 (2024 Q1)...")
    print("   執行時間: ~5-10 分鐘\n")

    validator = DailyRollingValidatorPhase5Optimized()

    # 只運行 2024 Q1
    validator.start_date = pd.Timestamp('2024-01-02')
    validator.end_date = pd.Timestamp('2024-03-29')

    validator.run()

    print("\n📊 快速測試結果已保存至:")
    print("   logs/results/phase5_daily_rolling/")
    print("\n【快速測試摘要】")
    if validator.annual_summary:
        s = validator.annual_summary
        print(f"  驗證天數: {s['total_days']}")
        print(f"  總交易數: {s['total_trades']}")
        print(f"  勝率: {s['win_rate']:.1f}%")
        print(f"  期間報酬: {s['total_pnl_pct']:.2f}%")
        print(f"  年化報酬: {s['annual_return_pct']:.2f}%")
        print(f"  Sharpe 比率: {s['sharpe_ratio']:.2f}")

        print("\n【對比 Signal_Ready】")
        print(f"  Signal_Ready 年化報酬: -10,196.21%")
        print(f"  Phase 5 年化報酬: {s['annual_return_pct']:.2f}%")
        improvement = s['annual_return_pct'] - (-10196.21)
        print(f"  改善: {improvement:+.2f}pp ✅")
