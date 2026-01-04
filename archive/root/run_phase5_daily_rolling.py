#!/usr/bin/env python3
"""
執行 Phase 5 日度 Rolling 驗證器

這是運行完整驗證的入口點。執行時間預期為 2-4 小時
（取決於機器效能和數據可用性）
"""

import sys
from pathlib import Path

# 添加 src 到路徑
sys.path.insert(0, str(Path(__file__).parent / 'src'))

from research.daily_rolling_validator_phase5 import DailyRollingValidatorPhase5

if __name__ == '__main__':
    print("🚀 啟動 Phase 5 日度 Rolling 驗證...")
    print("   這將執行 ~1000 個交易日的驗證")
    print("   預期執行時間: 2-4 小時\n")

    validator = DailyRollingValidatorPhase5()
    validator.run()

    print("\n📊 驗證結果已保存至:")
    print("   logs/results/phase5_daily_rolling/")
