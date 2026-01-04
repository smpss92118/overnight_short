#!/usr/bin/env python3
"""
快速測試 Phase 5 日度 Rolling 驗證器

只運行 2024 年第一季度的數據以快速驗證方案有效性
執行時間: ~15-30 分鐘
"""

import sys
from pathlib import Path
import pandas as pd
from datetime import timedelta

# 添加 src 到路徑
sys.path.insert(0, str(Path(__file__).parent / 'src'))

from research.daily_rolling_validator_phase5 import DailyRollingValidatorPhase5

if __name__ == '__main__':
    print("🧪 快速測試 Phase 5 方案 (2024 Q1)...")
    print("   這將執行 ~60 個交易日以驗證方案有效性")
    print("   預期執行時間: 15-30 分鐘\n")

    validator = DailyRollingValidatorPhase5()

    # 只運行 2024 Q1
    validator.start_date = pd.Timestamp('2024-01-02')
    validator.end_date = pd.Timestamp('2024-03-31')

    validator.run()

    print("\n📊 快速測試結果已保存至:")
    print("   logs/results/phase5_daily_rolling/")
    print("\n【快速測試摘要】")
    if validator.annual_summary:
        print(f"  驗證天數: {validator.annual_summary['total_days']}")
        print(f"  總交易數: {validator.annual_summary['total_trades']}")
        print(f"  勝率: {validator.annual_summary['win_rate']:.1f}%")
        print(f"  期間報酬: {validator.annual_summary['total_pnl_pct']:.2f}%")
        print(f"  年化報酬: {validator.annual_summary['annual_return_pct']:.2f}%")
        print(f"  Sharpe 比率: {validator.annual_summary['sharpe_ratio']:.2f}")
