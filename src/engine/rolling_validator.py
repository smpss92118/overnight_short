import polars as pl
import numpy as np
import logging
from typing import Dict, List, Tuple, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

logger = logging.getLogger("RollingValidator")


@dataclass
class WindowConfig:
    """Rolling Window 配置"""
    train_months: int = 6      # 訓練期 6 個月
    test_months: int = 1       # 測試期 1 個月
    step_months: int = 1       # 滾動步長 1 個月
    min_train_days: int = 100  # 最少訓練樣本


class RollingValidator:
    """
    Rolling Window 驗證引擎
    實現 Walk-Forward Analysis，避免過擬合特定時段
    """

    def __init__(self, df: pl.DataFrame, config: WindowConfig = None):
        self.df = df.sort("date")
        self.config = config or WindowConfig()
        self.windows = self._generate_windows()

    def _generate_windows(self) -> List[Tuple[str, str, str, str]]:
        """
        生成時間窗口列表

        Returns:
            [(train_start, train_end, test_start, test_end), ...]
        """
        all_dates = sorted(self.df["date"].unique().to_list())
        min_date = all_dates[0]
        max_date = all_dates[-1]

        windows = []
        current_train_start = min_date

        while True:
            # 計算訓練期結束日期
            train_end = current_train_start + timedelta(
                days=self.config.train_months * 30
            )

            # 計算測試期
            test_start = train_end + timedelta(days=1)
            test_end = test_start + timedelta(
                days=self.config.test_months * 30
            )

            # 檢查是否超出數據範圍
            if test_end > max_date:
                break

            # 檢查訓練樣本數
            train_samples = len(self.df.filter(
                (pl.col("date") >= current_train_start) &
                (pl.col("date") <= train_end)
            ))

            if train_samples >= self.config.min_train_days:
                windows.append((
                    current_train_start.strftime("%Y-%m-%d"),
                    train_end.strftime("%Y-%m-%d"),
                    test_start.strftime("%Y-%m-%d"),
                    test_end.strftime("%Y-%m-%d"),
                ))

            # 滾動到下一個窗口
            current_train_start += timedelta(
                days=self.config.step_months * 30
            )

        logger.info(f"生成 {len(windows)} 個 Rolling Windows")
        return windows

    def run_walk_forward(
        self,
        strategy_func: Callable,
        factors: List[str],
        directions: Dict[str, int]
    ) -> pl.DataFrame:
        """
        執行 Walk-Forward 驗證

        Args:
            strategy_func: 策略執行函數
                signature: (train_df, test_df, factors, directions) -> metrics_dict
            factors: 使用的因子列表
            directions: 因子方向字典

        Returns:
            每個窗口的績效 DataFrame
        """
        results = []

        for i, (train_start, train_end, test_start, test_end) in enumerate(self.windows):
            logger.info(f"Window {i+1}/{len(self.windows)}: "
                       f"Train [{train_start} to {train_end}], "
                       f"Test [{test_start} to {test_end}]")

            # 切分數據
            train_df = self.df.filter(
                (pl.col("date") >= pl.lit(train_start).str.to_date()) &
                (pl.col("date") <= pl.lit(train_end).str.to_date())
            )

            test_df = self.df.filter(
                (pl.col("date") >= pl.lit(test_start).str.to_date()) &
                (pl.col("date") <= pl.lit(test_end).str.to_date())
            )

            # 執行策略
            try:
                metrics = strategy_func(train_df, test_df, factors, directions)

                results.append({
                    "window_id": i,
                    "train_start": train_start,
                    "train_end": train_end,
                    "test_start": test_start,
                    "test_end": test_end,
                    **metrics
                })

                logger.info(f"  → Sharpe: {metrics.get('test_sharpe', 0):.2f}")

            except Exception as e:
                logger.error(f"Window {i} 執行失敗: {e}")
                continue

        return pl.DataFrame(results)


if __name__ == "__main__":
    pass
