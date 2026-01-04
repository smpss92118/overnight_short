#!/usr/bin/env python3
"""
通用實驗執行腳本 - 支持任何 exp_XXX 配置

使用方式:
    python run_experiment_generic.py --exp exp_002 --save
    python run_experiment_generic.py --exp exp_003 --verbose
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


class GenericExperimentRunner:
    """通用實驗執行器"""

    def __init__(self, project_root: Path, exp_name: str):
        self.project_root = project_root
        self.data_dir = project_root / "data"
        self.results_dir = project_root / "logs" / "results"
        self.config_dir = project_root / "research" / "configs"
        self.exp_name = exp_name

        # 加載配置
        self.config = self._load_config()
        logger.info(f"Configuration loaded: {self.config['experiment_id']}")

    def _load_config(self) -> dict:
        """加載實驗配置"""
        config_file = self.config_dir / f"{self.exp_name}.yaml"
        if not config_file.exists():
            raise FileNotFoundError(f"Config file not found: {config_file}")

        with open(config_file, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
        return config

    def run(self, save: bool = True, verbose: bool = False):
        """執行實驗"""
        if verbose:
            logging.getLogger().setLevel(logging.DEBUG)

        logger.info(f"\n{'='*75}")
        logger.info(f"Running {self.config['experiment_id']} - {self.config['description']}")
        logger.info(f"{'='*75}\n")

        # 1. 加載數據
        logger.info("Step 1: Loading data...")
        data = prepare_backtest_data(str(self.data_dir), start_date="2023-01-01", end_date="2025-12-31")
        logger.info(f"Data loaded: {len(data)} records, {data['sid'].nunique()} stocks")

        # 2. 生成因子
        logger.info("Step 2: Generating factors...")
        factor_engine = FactorEngine(data)
        factors_df = factor_engine.generate_all_factors()
        logger.info(f"Factors generated: {factors_df.shape[1]} columns")

        # 3. 生成信號
        logger.info("Step 3: Generating signals...")
        top_factors = self.config['top_factors']
        signal_strategy = self.config['signal_strategy']
        turnover_threshold = self.config['turnover_threshold']

        logger.info(f"Using factors: {top_factors}")
        logger.info(f"Strategy: {signal_strategy['type']}")
        logger.info(f"Max positions: {signal_strategy['max_positions_per_day']}")

        signal_gen = SignalGenerator(data, factors_df)

        # 根據策略類型選擇信號生成方法
        if signal_strategy['type'] == 'percentile_ranking':
            logger.info(f"Threshold: {signal_strategy['combined_score_threshold']} percentile")
            signals_df, signal_stats = signal_gen.generate_percentile_ranking_signal(
                factor_names=top_factors,
                factor_weights=signal_strategy['factor_weights'],
                combined_threshold=signal_strategy['combined_score_threshold'],
                max_positions_per_day=signal_strategy['max_positions_per_day'],
                turnover_threshold=turnover_threshold
            )
        elif signal_strategy['type'] == 'zscore':
            logger.info(f"Threshold: Z-score >= {signal_strategy['combined_zscore_threshold']}")
            signals_df, signal_stats = signal_gen.generate_zscore_signal(
                factor_names=top_factors,
                factor_weights=signal_strategy['factor_weights'],
                zscore_threshold=signal_strategy['combined_zscore_threshold'],
                max_positions_per_day=signal_strategy['max_positions_per_day'],
                turnover_threshold=turnover_threshold
            )
        else:
            raise ValueError(f"Unknown signal strategy type: {signal_strategy['type']}")

        logger.info(f"Signal statistics: {signal_stats}")

        # 4. 執行回測
        logger.info("Step 4: Running backtest...")
        trades_df, daily_returns_df, metrics = self._run_backtest_with_signals(data, signals_df)

        logger.info(f"Trades executed: {len(trades_df)}")
        logger.info(f"Trading days: {len(daily_returns_df)}")

        # 5. 流動性檢查
        logger.info("Step 5: Liquidity analysis...")
        liquidity_report = self._analyze_liquidity(signals_df)

        # 6. 績效指標
        logger.info("Step 6: Performance metrics")
        metrics.print_summary()

        # 7. 比較 vs Baseline (exp_000)
        logger.info("Step 7: Comparison with baseline (exp_000)")
        self._compare_with_baseline(metrics)

        # 8. 保存結果
        if save:
            logger.info("Step 8: Saving results...")
            self._save_results(
                trades_df, daily_returns_df, signals_df,
                metrics, signal_stats, liquidity_report
            )

        return trades_df, daily_returns_df, signals_df, metrics, liquidity_report

    def _run_backtest_with_signals(self, data_df: pd.DataFrame, signals_df: pd.DataFrame):
        """執行回測，使用預生成的信號"""
        data_with_signals = data_df.copy()

        # 合併信號
        signal_cols = ['sid', 'date', 'final_signal']
        signals_for_merge = signals_df[signal_cols].copy()

        data_with_signals = data_with_signals.merge(
            signals_for_merge,
            on=['sid', 'date'],
            how='left'
        )

        data_with_signals['final_signal'] = data_with_signals['final_signal'].fillna(False)

        # 執行回測
        cost_model = create_default_cost_model()

        # 提取停損參數 (如果存在)
        stop_loss_pct = None
        if 'stop_loss_params' in self.config:
            stop_loss_config = self.config['stop_loss_params']
            stop_loss_pct = stop_loss_config.get('stop_loss_pct', None)
            if stop_loss_pct:
                logger.info(f"Stop-loss enabled: {stop_loss_pct*100:.1f}%")

        backtester = Backtester(data_with_signals, cost_model=cost_model, stop_loss_pct=stop_loss_pct)
        trades_df, daily_returns_df = backtester.run_with_signals()

        # 計算績效指標
        metrics = backtester.get_performance_metrics(trades_df, daily_returns_df)

        return trades_df, daily_returns_df, metrics

    def _analyze_liquidity(self, signals_df: pd.DataFrame) -> dict:
        """分析流動性"""
        final_signals = signals_df[signals_df['final_signal'] == True]

        liquidity_config = self.config.get('liquidity_monitoring', {})
        min_turnover = liquidity_config.get('min_turnover', 20)
        target_avg = liquidity_config.get('target_avg_turnover', 30)
        alert_threshold = liquidity_config.get('alert_threshold', 25)

        if len(final_signals) == 0:
            return {'error': 'No signals generated'}

        avg_turnover = final_signals['turnover'].mean()
        min_turnover_signal = final_signals['turnover'].min()
        max_turnover_signal = final_signals['turnover'].max()
        below_threshold = (final_signals['turnover'] < alert_threshold).sum()

        liquidity_report = {
            'total_signals': len(final_signals),
            'avg_turnover': float(avg_turnover),
            'min_turnover': float(min_turnover_signal),
            'max_turnover': float(max_turnover_signal),
            'compliance_rate': float((final_signals['turnover'] >= min_turnover).sum() / len(final_signals) * 100),
            'below_alert_count': int(below_threshold),
            'below_alert_pct': float(below_threshold / len(final_signals) * 100),
        }

        logger.info(f"\nLiquidity Report:")
        logger.info(f"  Total signals: {liquidity_report['total_signals']}")
        logger.info(f"  Average turnover: {avg_turnover:.2f}M")
        logger.info(f"  Min turnover: {min_turnover_signal:.2f}M")
        logger.info(f"  Max turnover: {max_turnover_signal:.2f}M")
        logger.info(f"  Compliance rate (>{min_turnover}M): {liquidity_report['compliance_rate']:.1f}%")

        if below_threshold > 0:
            logger.warning(f"  ⚠️  {below_threshold} signals below alert threshold ({alert_threshold}M) = {liquidity_report['below_alert_pct']:.1f}%")

        return liquidity_report

    def _compare_with_baseline(self, metrics: dict):
        """比較與 baseline (exp_000)"""
        baseline_file = self.results_dir / "exp_000" / "metrics.json"

        if not baseline_file.exists():
            logger.warning(f"Baseline metrics not found at {baseline_file}")
            return

        with open(baseline_file, 'r', encoding='utf-8') as f:
            baseline = json.load(f)

        metrics_json = metrics.to_json()

        logger.info("\n" + "="*75)
        logger.info(f"COMPARISON: {self.exp_name} vs exp_000 (Baseline)")
        logger.info("="*75)

        key_metrics = [
            ('sharpe_ratio', 'Sharpe Ratio'),
            ('profit_factor', '利潤因子'),
            ('win_rate', '勝率'),
            ('annualized_return', '年化報酬'),
            ('max_drawdown', '最大回撤'),
            ('num_trades', '交易筆數'),
        ]

        for metric_key, metric_name in key_metrics:
            baseline_val = baseline.get(metric_key, None)
            exp_val = metrics_json.get(metric_key, None)

            if baseline_val is None or exp_val is None:
                continue

            if metric_key in ['win_rate', 'annualized_return', 'max_drawdown']:
                baseline_display = f"{baseline_val*100:.2f}%"
                exp_display = f"{exp_val*100:.2f}%"
                improvement = (exp_val - baseline_val) * 100
                improvement_str = f"({improvement:+.2f}pp)"
            else:
                baseline_display = f"{baseline_val:.4f}"
                exp_display = f"{exp_val:.4f}"
                improvement = exp_val - baseline_val
                improvement_str = f"({improvement:+.4f})" if metric_key != 'num_trades' else f"({improvement:+.0f})"

            arrow = "↑" if improvement > 0 else "↓" if improvement < 0 else "="
            logger.info(f"{metric_name:20s}: exp_000={baseline_display:>12s} → {self.exp_name}={exp_display:>12s} {arrow}{improvement_str:>12s}")

        logger.info("="*75 + "\n")

    def _save_results(self, trades_df: pd.DataFrame, daily_returns_df: pd.DataFrame,
                     signals_df: pd.DataFrame, metrics, signal_stats: dict, liquidity_report: dict):
        """保存實驗結果"""
        result_dir = self.results_dir / self.exp_name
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
            'liquidity_report': liquidity_report,
            'config': self.config,
        }
        diagnostics_json = result_dir / "diagnostics.json"
        with open(diagnostics_json, 'w', encoding='utf-8') as f:
            json.dump(diagnostics, f, indent=2, default=str, ensure_ascii=False)
        logger.info(f"✓ Saved diagnostics to {diagnostics_json}")

        logger.info(f"\nAll results saved to {result_dir}")


def main():
    parser = argparse.ArgumentParser(description='Run trading experiment with config file')
    parser.add_argument('--exp', type=str, required=True, help='Experiment name (e.g., exp_002)')
    parser.add_argument('--save', action='store_true', default=True, help='Save results')
    parser.add_argument('--verbose', action='store_true', help='Verbose logging')

    args = parser.parse_args()

    runner = GenericExperimentRunner(project_root, args.exp)
    trades_df, daily_returns_df, signals_df, metrics, liquidity_report = runner.run(
        save=args.save,
        verbose=args.verbose
    )

    logger.info(f"\n{args.exp} completed successfully!")
    logger.info(f"Results saved to {runner.results_dir / args.exp}")


if __name__ == "__main__":
    main()
