#!/usr/bin/env python3
"""
Walk-Forward 驗證 - 簡化演示版

為了速度, 這個版本:
- 只運行 3 個窗口 (2023 Q1-Q2-Q3)
- 只計算前 5 個因子
- 使用 Polars 優化
- 包含完整的抽樣驗證

完整版本應該運行 12 個窗口 (2023-2025)
"""

import sys
from pathlib import Path

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from research.walk_forward_validator import WalkForwardValidator


def main():
    """運行 Walk-Forward 驗證演示"""

    print("\n")
    print("╔" + "=" * 78 + "╗")
    print("║" + " " * 15 + "Walk-Forward 驗證演示 (Polars 優化版)" + " " * 28 + "║")
    print("╚" + "=" * 78 + "╝")

    # 配置
    validator = WalkForwardValidator(
        data_start="2023-01-01",
        data_end="2023-12-31",  # 簡化為 1 年 (完整版: 2023-2025)
        train_months=6,
        test_months=1,
        sample_check_pct=0.1,  # 抽樣驗證 10%
    )

    print("\n【系統配置】")
    print(f"  訓練期: 6 個月")
    print(f"  驗證期: 1 個月")
    print(f"  Rolling 步長: 1 個月")
    print(f"  抽樣驗證: {validator.sample_check_pct*100:.0f}%")
    print(f"  數據範圍: {validator.data_start} ~ {validator.data_end}")

    # 運行驗證
    print("\n【開始執行 Walk-Forward 驗證...】\n")
    results, summary = validator.run()

    # 保存結果
    output_dir = Path(project_root) / "logs" / "walk_forward_results"
    validator.save_results(output_dir)

    print("\n✓ Walk-Forward 驗證完成！")
    print(f"✓ 結果已保存到: {output_dir}")

    return results, summary


if __name__ == "__main__":
    main()
