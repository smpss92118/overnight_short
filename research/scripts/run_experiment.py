#!/usr/bin/env python3
"""
實驗執行腳本 - 運行回測並生成結果

使用方式:
    python run_experiment.py --exp exp_000 --save

輸出:
    logs/results/exp_XXX/
    ├── metrics.json
    ├── trades.parquet
    ├── daily_returns.parquet
    └── diagnostics.json
"""

import sys
import os
from pathlib import Path
import argparse
import json
import logging

# 加入 src 路徑
# 腳本位置: research/scripts/run_experiment.py
# 項目根目錄: overnight/
# 所以往上 3 級: overnight/
project_root = Path(__file__).parent.parent.parent  # overnight/
src_path = project_root / "src"
sys.path.insert(0, str(src_path))

import pandas as pd
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)

logger.info(f"Project root: {project_root}")
logger.info(f"Src path: {src_path}")

from backtest import Backtester, CostModel, create_default_cost_model
from utils import DataLoader, prepare_backtest_data


class ExperimentRunner:
    """實驗執行器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.data_dir = project_root / "data"
        self.results_dir = project_root / "logs" / "results"

    def run_baseline_experiment(self, exp_name: str = "exp_000"):
        """
        執行 Baseline 實驗

        Baseline 策略:
        - T日成交值 > 2000萬元 (20M)
        - T+1日開盤做空，當日收盤平倉
        - 交易成本: 0.2% (0.1% 進 + 0.1% 出)
        """
        logger.info(f"Running {exp_name} - Baseline experiment")
        logger.info("Strategy: T day turnover > 20M → T+1 short at open, close at close")
        logger.info("Cost: 0.2%")

        # 1. 加載數據
        logger.info("Loading data...")
        loader = DataLoader(str(self.data_dir))
        data = prepare_backtest_data(str(self.data_dir), start_date="2023-01-01", end_date="2025-12-31")

        logger.info(f"Data loaded: {len(data)} records, {data['sid'].nunique()} stocks")
        logger.info(f"Date range: {data['date'].min().date()} to {data['date'].max().date()}")

        # 2. 初始化回測引擎
        cost_model = create_default_cost_model()
        backtester = Backtester(data, cost_model=cost_model)

        # 3. 執行回測
        logger.info("Running backtest...")
        trades_df, daily_returns_df = backtester.run(turnover_threshold=20.0)

        logger.info(f"Trades executed: {len(trades_df)}")
        logger.info(f"Trading days: {len(daily_returns_df)}")

        # 4. 計算績效指標
        metrics = backtester.get_performance_metrics(trades_df, daily_returns_df)
        metrics.print_summary()

        # 5. 保存結果
        self._save_results(exp_name, trades_df, daily_returns_df, metrics)

        return trades_df, daily_returns_df, metrics

    def _save_results(self, exp_name: str, trades_df: pd.DataFrame, daily_returns_df: pd.DataFrame, metrics):
        """保存實驗結果"""
        result_dir = self.results_dir / exp_name
        result_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"Saving results to {result_dir}")

        # 保存 metrics
        metrics_json = result_dir / "metrics.json"
        with open(metrics_json, 'w', encoding='utf-8') as f:
            json.dump(metrics.to_json(), f, indent=2, default=str)
        logger.info(f"Saved metrics to {metrics_json}")

        # 保存 trades
        trades_parquet = result_dir / "trades.parquet"
        trades_df.to_parquet(trades_parquet)
        logger.info(f"Saved trades to {trades_parquet}")

        # 保存 daily returns
        daily_returns_parquet = result_dir / "daily_returns.parquet"
        daily_returns_df.to_parquet(daily_returns_parquet)
        logger.info(f"Saved daily returns to {daily_returns_parquet}")

        logger.info(f"Results saved to {result_dir}")


def main():
    parser = argparse.ArgumentParser(description='Run trading strategy backtest experiment')
    parser.add_argument('--exp', type=str, default='exp_000', help='Experiment name')
    parser.add_argument('--save', action='store_true', default=True, help='Save results')
    parser.add_argument('--verbose', action='store_true', help='Verbose logging')

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    runner = ExperimentRunner(project_root)

    # 執行實驗
    trades_df, daily_returns_df, metrics = runner.run_baseline_experiment(args.exp)

    logger.info(f"Experiment {args.exp} completed successfully")


if __name__ == "__main__":
    main()
