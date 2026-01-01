#!/usr/bin/env python3
"""
實驗 exp_001 執行腳本 - Top 5 因子組合信號

使用方式:
    python run_exp_001.py --save

實驗配置:
    - 因子: volume_vol_ratio_1d, volume_vol_ratio_5d, volume_vol_change_pct_1d,
            turnover_turnover_ratio_5d, turnover_turnover_ratio_1d
    - 策略: 百分位排名組合 (combined_score >= 80 percentile)
    - 最多位置: 20 檔股票/日

輸出:
    logs/results/exp_001/
    ├── metrics.json
    ├── trades.parquet
    ├── daily_returns.parquet
    ├── signals.parquet
    └── diagnostics.json
"""

import sys
import os
from pathlib import Path
import argparse
import json
import logging
import yaml

# 設定路徑
project_root = Path(__file__).parent.parent.parent  # overnight/
src_path = project_root / "src"
sys.path.insert(0, str(src_path))

import pandas as pd
import numpy as np
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)

logger.info(f"Project root: {project_root}")
logger.info(f"Src path: {src_path}")

from backtest import Backtester, create_default_cost_model
from utils import DataLoader, prepare_backtest_data
from analysis.factor_engine import FactorEngine
from strategy.signal_generator import SignalGenerator


class Exp001Runner:
    """Exp_001 執行器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.data_dir = project_root / "data"
        self.results_dir = project_root / "logs" / "results"
        self.config_dir = project_root / "research" / "configs"

        # 加載配置
        self.config = self._load_config()
        logger.info(f"Configuration loaded: {self.config['experiment_id']}")

    def _load_config(self) -> dict:
        """加載 exp_001 配置"""
        config_file = self.config_dir / "exp_001.yaml"
        with open(config_file, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
        return config

    def run(self, save: bool = True):
        """執行 exp_001 實驗"""
        logger.info(f"Running {self.config['experiment_id']} - Top 5 Factor Combined Signal")
        logger.info(f"Description: {self.config['description']}")

        # 1. 加載數據
        logger.info("Step 1: Loading data...")
        data = prepare_backtest_data(str(self.data_dir), start_date="2023-01-01", end_date="2025-12-31")
        logger.info(f"Data loaded: {len(data)} records, {data['sid'].nunique()} stocks")
        logger.info(f"Date range: {data['date'].min().date()} to {data['date'].max().date()}")

        # 2. 生成因子
        logger.info("Step 2: Generating factors...")
        factor_engine = FactorEngine(data)
        factors_df = factor_engine.generate_all_factors()
        logger.info(f"Factors generated: {factors_df.shape[1]} columns")

        # 3. 生成信號
        logger.info("Step 3: Generating signals from top 5 factors...")
        top_factors = self.config['top_factors']
        signal_strategy = self.config['signal_strategy']
        turnover_threshold = self.config['turnover_threshold']

        logger.info(f"Using factors: {top_factors}")
        logger.info(f"Strategy: {signal_strategy['type']}")
        logger.info(f"Threshold: {signal_strategy['combined_score_threshold']} percentile")
        logger.info(f"Max positions: {signal_strategy['max_positions_per_day']}")

        signal_gen = SignalGenerator(data, factors_df)
        signals_df, signal_stats = signal_gen.generate_percentile_ranking_signal(
            factor_names=top_factors,
            factor_weights=signal_strategy['factor_weights'],
            combined_threshold=signal_strategy['combined_score_threshold'],
            max_positions_per_day=signal_strategy['max_positions_per_day'],
            turnover_threshold=turnover_threshold
        )

        logger.info(f"Signal statistics: {signal_stats}")

        # 4. 執行回測 (使用生成的信號)
        logger.info("Step 4: Running backtest with generated signals...")
        trades_df, daily_returns_df, metrics = self._run_backtest_with_signals(
            data, signals_df
        )

        logger.info(f"Trades executed: {len(trades_df)}")
        logger.info(f"Trading days: {len(daily_returns_df)}")

        # 5. 顯示績效指標
        logger.info("Step 5: Performance metrics")
        metrics.print_summary()

        # 6. 比較 vs Baseline (exp_000)
        logger.info("Step 6: Comparison with baseline (exp_000)")
        self._compare_with_baseline(metrics)

        # 7. 保存結果
        if save:
            logger.info("Step 7: Saving results...")
            self._save_results(
                trades_df, daily_returns_df, signals_df,
                metrics, signal_stats
            )

        return trades_df, daily_returns_df, signals_df, metrics

    def _run_backtest_with_signals(self, data_df: pd.DataFrame, signals_df: pd.DataFrame):
        """
        執行回測，使用預生成的信號
        """
        # 合併信號到數據
        data_with_signals = data_df.copy()

        # 從 signals_df 提取 final_signal 並合併
        signal_cols = ['sid', 'date', 'final_signal']
        signals_for_merge = signals_df[signal_cols].copy()

        data_with_signals = data_with_signals.merge(
            signals_for_merge,
            on=['sid', 'date'],
            how='left'
        )

        # 填補缺失信號為 False
        data_with_signals['final_signal'] = data_with_signals['final_signal'].fillna(False)

        # 初始化回測引擎 (使用修改的 run_with_signals 方法)
        cost_model = create_default_cost_model()
        backtester = Backtester(data_with_signals, cost_model=cost_model)

        # 執行回測 (使用預生成的信號，不再用 turnover_threshold)
        trades_df, daily_returns_df = backtester.run_with_signals()

        # 計算績效指標
        metrics = backtester.get_performance_metrics(trades_df, daily_returns_df)

        return trades_df, daily_returns_df, metrics

    def _compare_with_baseline(self, metrics: dict):
        """比較與 baseline (exp_000)"""
        baseline_file = self.results_dir / "exp_000" / "metrics.json"

        if not baseline_file.exists():
            logger.warning(f"Baseline metrics not found at {baseline_file}")
            return

        with open(baseline_file, 'r', encoding='utf-8') as f:
            baseline = json.load(f)

        logger.info("\n" + "="*60)
        logger.info("COMPARISON: exp_001 vs exp_000 (Baseline)")
        logger.info("="*60)

        metrics_json = metrics.to_json()

        # 比較關鍵指標
        key_metrics = [
            ('annualized_return_pct', '年化報酬 %'),
            ('win_rate_pct', '勝率 %'),
            ('sharpe_ratio', 'Sharpe Ratio'),
            ('max_drawdown_pct', '最大回撤 %'),
            ('total_trades', '交易數'),
        ]

        for metric_key, metric_name in key_metrics:
            baseline_val = baseline.get(metric_key, 'N/A')
            exp001_val = metrics_json.get(metric_key, 'N/A')

            if isinstance(baseline_val, (int, float)) and isinstance(exp001_val, (int, float)):
                improvement = exp001_val - baseline_val
                improvement_str = f"({improvement:+.2f})" if isinstance(improvement, float) else f"({improvement:+d})"
                logger.info(f"{metric_name:20s}: exp_000={baseline_val:10.2f} → exp_001={exp001_val:10.2f} {improvement_str}")
            else:
                logger.info(f"{metric_name:20s}: exp_000={baseline_val} → exp_001={exp001_val}")

        logger.info("="*60 + "\n")

    def _save_results(self, trades_df: pd.DataFrame, daily_returns_df: pd.DataFrame,
                     signals_df: pd.DataFrame, metrics, signal_stats: dict):
        """保存實驗結果"""
        result_dir = self.results_dir / self.config['experiment_id']
        result_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"Saving results to {result_dir}")

        # 保存 metrics
        metrics_json = result_dir / "metrics.json"
        with open(metrics_json, 'w', encoding='utf-8') as f:
            json.dump(metrics.to_json(), f, indent=2, default=str)
        logger.info(f"✓ Saved metrics to {metrics_json}")

        # 保存 trades
        trades_parquet = result_dir / "trades.parquet"
        trades_df.to_parquet(trades_parquet)
        logger.info(f"✓ Saved {len(trades_df)} trades to {trades_parquet}")

        # 保存 daily returns
        daily_returns_parquet = result_dir / "daily_returns.parquet"
        daily_returns_df.to_parquet(daily_returns_parquet)
        logger.info(f"✓ Saved daily returns to {daily_returns_parquet}")

        # 保存信號
        signals_parquet = result_dir / "signals.parquet"
        signals_df.to_parquet(signals_parquet)
        logger.info(f"✓ Saved signals to {signals_parquet}")

        # 保存診斷信息
        diagnostics = {
            'experiment_id': self.config['experiment_id'],
            'description': self.config['description'],
            'timestamp': datetime.now().isoformat(),
            'signal_stats': signal_stats,
            'config': self.config,
        }
        diagnostics_json = result_dir / "diagnostics.json"
        with open(diagnostics_json, 'w', encoding='utf-8') as f:
            json.dump(diagnostics, f, indent=2, default=str, ensure_ascii=False)
        logger.info(f"✓ Saved diagnostics to {diagnostics_json}")

        logger.info(f"\nAll results saved to {result_dir}")


def main():
    parser = argparse.ArgumentParser(description='Run exp_001 backtest with top 5 factors')
    parser.add_argument('--save', action='store_true', default=True, help='Save results')
    parser.add_argument('--verbose', action='store_true', help='Verbose logging')

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    runner = Exp001Runner(project_root)
    trades_df, daily_returns_df, signals_df, metrics = runner.run(save=args.save)

    logger.info(f"\nExp_001 completed successfully!")
    logger.info(f"Results saved to {runner.results_dir / 'exp_001'}")


if __name__ == "__main__":
    main()
