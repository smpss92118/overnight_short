#!/usr/bin/env python3
"""
Phase 5 Layer 3: Integration & Optimization Backtest

整合 Layer 1 (漲停過濾) + Layer 2 (11個高階因子) 的綜合回測。

執行 3 種因子加權方案，進行前向走測驗證，找到最優的多層策略配置。

使用方式:
    python phase5_layer3_backtest.py --all
    python phase5_layer3_backtest.py --strategy option_a
    python phase5_layer3_backtest.py --compare

輸出:
    logs/results/phase5_layer3/
    ├── strategy_a_equal_addition/
    │   ├── metrics.json
    │   ├── trades.parquet
    │   └── signals.parquet
    ├── strategy_b_ic_weighted/
    ├── strategy_c_hierarchical/
    └── combined_analysis/
        ├── strategy_comparison.json
        └── layer3_report.txt
"""

import sys
import os
from pathlib import Path
import argparse
import json
import logging
import yaml
from datetime import datetime
from typing import Dict, List, Tuple

# 設定路徑
project_root = Path(__file__).parent.parent.parent
src_path = project_root / "src"
sys.path.insert(0, str(src_path))

import pandas as pd
import numpy as np

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)

logger.info(f"Project root: {project_root}")
logger.info(f"Src path: {src_path}")

from backtest import Backtester, create_default_cost_model
from utils import DataLoader, prepare_backtest_data
from analysis.factor_engine_polars import PolarsFactorEngine
from strategy.signal_generator import SignalGenerator


class Phase5Layer3Backtester:
    """Phase 5 Layer 3 回測執行器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        # 數據目錄在 /Users/sony/ml_stock/stock/data
        self.data_dir = Path("/Users/sony/ml_stock/stock/data")
        self.results_dir = project_root / "logs" / "results"
        self.config_dir = project_root / "research" / "configs"

        # 加載配置
        self.config = self._load_config()
        logger.info(f"Configuration loaded: {self.config['experiment_id']}")

        # 結果保存目錄
        self.base_result_dir = self.results_dir / self.config['output']['base_dir']
        self.base_result_dir.mkdir(parents=True, exist_ok=True)

    def _load_config(self) -> dict:
        """加載 phase5_layer3 配置"""
        config_file = self.config_dir / "phase5_layer3_config.yaml"
        with open(config_file, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
        return config

    def run_all_strategies(self):
        """執行所有 3 種因子加權方案"""
        logger.info("=" * 80)
        logger.info("Phase 5 Layer 3: Integration & Optimization")
        logger.info("=" * 80)

        # 加載數據 (一次性，所有策略共用)
        logger.info("\n【Step 1】加載數據...")
        data = prepare_backtest_data(
            str(self.data_dir),
            start_date="2023-01-01",
            end_date="2025-12-31"
        )
        logger.info(f"✓ 已加載: {len(data)} 筆記錄, {data['sid'].nunique()} 支股票")
        logger.info(f"  日期範圍: {data['date'].min().date()} to {data['date'].max().date()}")

        # 生成所有因子 (一次性) - 使用 Polars 優化版本
        logger.info("\n【Step 2】計算所有因子 (Polars 優化)...")
        factor_engine = PolarsFactorEngine(data)
        factors_df = factor_engine.generate_all_factors()
        logger.info(f"✓ 因子計算完成: {factors_df.shape[1]} 個因子")

        # 執行 3 種策略
        results = {}

        strategies = [
            ('strategy_a', '方案 A: 均等加權'),
            ('strategy_b', '方案 B: IC加權'),
            ('strategy_c', '方案 C: 分層融合'),
        ]

        for strategy_key, strategy_name in strategies:
            logger.info(f"\n{'='*80}")
            logger.info(f"【執行策略】{strategy_name}")
            logger.info(f"{'='*80}")

            result = self._run_single_strategy(
                strategy_key, strategy_name, data, factors_df
            )
            results[strategy_key] = result

        # 比較分析
        logger.info(f"\n{'='*80}")
        logger.info("【比較分析】三種策略對比")
        logger.info(f"{'='*80}")
        self._compare_strategies(results)

        # 生成最終報告
        logger.info(f"\n{'='*80}")
        logger.info("【生成報告】")
        logger.info(f"{'='*80}")
        self._generate_final_report(results)

        return results

    def _run_single_strategy(
        self,
        strategy_key: str,
        strategy_name: str,
        data: pd.DataFrame,
        factors_df: pd.DataFrame
    ) -> Dict:
        """執行單一策略"""

        strategy_config = self.config['signal_strategies'][strategy_key]
        logger.info(f"描述: {strategy_config['description']}")

        # 建立結果目錄
        strategy_result_dir = self.base_result_dir / self.config['output']['subdirs'][strategy_key]
        strategy_result_dir.mkdir(parents=True, exist_ok=True)

        # Step 1: 構建因子權重
        logger.info(f"\nStep 1: 構建因子權重...")
        factor_weights = {}
        for group in ['factor_groups']:
            if group in strategy_config:
                for factor_group_name, factor_group in strategy_config['factor_groups'].items():
                    factor_weights.update(factor_group['weights'])

        logger.info(f"  使用 {len(factor_weights)} 個因子")
        for factor, weight in sorted(factor_weights.items(), key=lambda x: x[1], reverse=True):
            logger.info(f"    {factor:30s}: {weight:.4f}")

        # Step 2: 驗證所有因子存在
        logger.info(f"\nStep 2: 驗證因子...")
        missing_factors = [f for f in factor_weights.keys() if f not in factors_df.columns]
        if missing_factors:
            logger.error(f"❌ 缺少因子: {missing_factors}")
            return None

        logger.info(f"✓ 所有 {len(factor_weights)} 個因子已找到")

        # Step 3: 生成信號
        logger.info(f"\nStep 3: 生成信號...")
        signal_gen = SignalGenerator(data, factors_df)

        factor_list = list(factor_weights.keys())
        combined_threshold = self.config['signal_thresholds']['production']['combined_percentile']
        turnover_threshold = self.config['signal_thresholds']['production']['turnover_min']

        signals_df, signal_stats = signal_gen.generate_percentile_ranking_signal(
            factor_names=factor_list,
            factor_weights=factor_weights,
            combined_threshold=combined_threshold,
            max_positions_per_day=self.config['signal_thresholds']['max_positions_per_day'],
            turnover_threshold=turnover_threshold
        )

        logger.info(f"✓ 信號生成完成")
        logger.info(f"  基礎信號: {signal_stats['base_signals']}")
        logger.info(f"  高分信號: {signal_stats['high_score_signals']}")
        logger.info(f"  最終信號: {signal_stats['final_signals']}")

        # Step 4: 應用 Layer 1 漲停過濾
        logger.info(f"\nStep 4: 應用 Layer 1 漲停過濾...")
        signals_df_filtered = self._apply_layer1_filtering(signals_df)
        before_count = (signals_df['final_signal'] == True).sum()
        after_count = (signals_df_filtered['final_signal'] == True).sum()
        removed = before_count - after_count

        logger.info(f"✓ 漲停過濾完成")
        logger.info(f"  過濾前: {before_count} 個信號")
        logger.info(f"  過濾後: {after_count} 個信號")
        logger.info(f"  移除: {removed} 個信號 ({removed/before_count*100:.1f}%)" if before_count > 0 else "  N/A")

        # Step 5: 執行回測
        logger.info(f"\nStep 5: 執行回測...")
        trades_df, daily_returns_df, metrics = self._run_backtest_with_signals(
            data, signals_df_filtered
        )

        logger.info(f"✓ 回測完成")
        logger.info(f"  交易數: {len(trades_df)}")
        logger.info(f"  交易日: {len(daily_returns_df)}")

        # Step 6: 計算績效指標
        logger.info(f"\nStep 6: 績效指標")
        metrics.print_summary()

        # 保存結果
        logger.info(f"\nStep 7: 保存結果...")
        self._save_strategy_results(
            strategy_result_dir,
            strategy_key,
            strategy_name,
            trades_df,
            daily_returns_df,
            signals_df_filtered,
            metrics,
            signal_stats,
            factor_weights
        )

        return {
            'strategy_key': strategy_key,
            'strategy_name': strategy_name,
            'config': strategy_config,
            'metrics': metrics,
            'signal_stats': signal_stats,
            'trades_df': trades_df,
            'daily_returns_df': daily_returns_df,
            'signals_df': signals_df_filtered,
            'result_dir': strategy_result_dir,
            'factor_weights': factor_weights,
        }

    def _apply_layer1_filtering(self, signals_df: pd.DataFrame) -> pd.DataFrame:
        """應用 Layer 1 漲停過濾"""
        signals_df_copy = signals_df.copy()

        # 判斷是否有 momentum_is_limit_up_flag 列
        if 'momentum_is_limit_up_flag' in signals_df_copy.columns:
            # 只保留 momentum_is_limit_up_flag == 0 的信號
            signals_df_copy.loc[
                (signals_df_copy['momentum_is_limit_up_flag'] != 0) & (signals_df_copy['final_signal'] == True),
                'final_signal'
            ] = False
        else:
            logger.warning("⚠️  momentum_is_limit_up_flag 列不存在，跳過 Layer 1 過濾")

        return signals_df_copy

    def _run_backtest_with_signals(
        self,
        data_df: pd.DataFrame,
        signals_df: pd.DataFrame
    ) -> Tuple[pd.DataFrame, pd.DataFrame, object]:
        """執行回測，使用預生成的信號"""

        # 合併信號到數據
        data_with_signals = data_df.copy()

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
        backtester = Backtester(data_with_signals, cost_model=cost_model)
        trades_df, daily_returns_df = backtester.run_with_signals()

        # 計算績效指標
        metrics = backtester.get_performance_metrics(trades_df, daily_returns_df)

        return trades_df, daily_returns_df, metrics

    def _save_strategy_results(
        self,
        result_dir: Path,
        strategy_key: str,
        strategy_name: str,
        trades_df: pd.DataFrame,
        daily_returns_df: pd.DataFrame,
        signals_df: pd.DataFrame,
        metrics,
        signal_stats: dict,
        factor_weights: dict
    ):
        """保存單一策略的結果"""

        result_dir.mkdir(parents=True, exist_ok=True)

        # 保存 metrics
        metrics_json = result_dir / self.config['output']['files']['metrics']
        with open(metrics_json, 'w', encoding='utf-8') as f:
            json.dump(metrics.to_json(), f, indent=2, default=str)
        logger.info(f"✓ 已保存 metrics: {metrics_json}")

        # 保存 trades
        trades_parquet = result_dir / self.config['output']['files']['trades']
        trades_df.to_parquet(trades_parquet)
        logger.info(f"✓ 已保存 {len(trades_df)} 筆交易: {trades_parquet}")

        # 保存 daily returns
        daily_returns_parquet = result_dir / self.config['output']['files']['daily_returns']
        daily_returns_df.to_parquet(daily_returns_parquet)
        logger.info(f"✓ 已保存日收益: {daily_returns_parquet}")

        # 保存信號
        signals_parquet = result_dir / self.config['output']['files']['signals']
        signals_df.to_parquet(signals_parquet)
        logger.info(f"✓ 已保存信號: {signals_parquet}")

    def _compare_strategies(self, results: Dict):
        """比較三種策略"""

        comparison_data = {}
        key_metrics = [
            'annualized_return_pct',
            'sharpe_ratio',
            'max_drawdown_pct',
            'win_rate_pct',
            'total_trades',
        ]

        for strategy_key, result in results.items():
            if result is None:
                continue

            metrics_json = result['metrics'].to_json()
            comparison_data[result['strategy_name']] = {
                'strategy_key': strategy_key,
                'metrics': {k: metrics_json.get(k, 'N/A') for k in key_metrics}
            }

        # 顯示對比
        logger.info("\n【策略績效對比】")
        logger.info("=" * 100)

        for strategy_name, data in comparison_data.items():
            logger.info(f"\n{strategy_name} ({data['strategy_key']})")
            logger.info("-" * 100)
            for metric_key, value in data['metrics'].items():
                if isinstance(value, (int, float)):
                    logger.info(f"  {metric_key:30s}: {value:10.2f}")
                else:
                    logger.info(f"  {metric_key:30s}: {value}")

        # 尋找最優策略
        logger.info("\n【最優策略識別】")
        logger.info("-" * 100)

        sharpe_ranking = sorted(
            [(s, d['metrics'].get('sharpe_ratio', -999)) for s, d in comparison_data.items()],
            key=lambda x: x[1],
            reverse=True
        )

        for idx, (strategy_name, sharpe) in enumerate(sharpe_ranking, 1):
            logger.info(f"{idx}. {strategy_name:40s} Sharpe={sharpe:7.3f} {'⭐' if idx==1 else ''}")

        # 保存對比
        comparison_file = self.base_result_dir / self.config['output']['subdirs']['combined'] / "strategy_comparison.json"
        comparison_file.parent.mkdir(parents=True, exist_ok=True)

        with open(comparison_file, 'w', encoding='utf-8') as f:
            json.dump(comparison_data, f, indent=2, default=str)
        logger.info(f"\n✓ 已保存對比: {comparison_file}")

    def _generate_final_report(self, results: Dict):
        """生成最終報告"""

        report_file = self.base_result_dir / self.config['output']['subdirs']['combined'] / "layer3_report.txt"
        report_file.parent.mkdir(parents=True, exist_ok=True)

        with open(report_file, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write("Phase 5 Layer 3: Integration & Optimization Final Report\n")
            f.write("=" * 80 + "\n\n")

            f.write(f"生成時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"項目: {self.config['description']}\n\n")

            f.write("【實驗假設】\n")
            f.write(self.config['hypothesis'] + "\n\n")

            f.write("【策略結果總結】\n")
            f.write("-" * 80 + "\n")

            for strategy_key, result in results.items():
                if result is None:
                    continue

                f.write(f"\n{result['strategy_name']}\n")
                f.write(f"{'─' * 40}\n")

                metrics_json = result['metrics'].to_json()
                f.write(f"  Sharpe Ratio:        {metrics_json.get('sharpe_ratio', 'N/A')}\n")
                f.write(f"  年化報酬:           {metrics_json.get('annualized_return_pct', 'N/A')}%\n")
                f.write(f"  最大回撤:           {metrics_json.get('max_drawdown_pct', 'N/A')}%\n")
                f.write(f"  勝率:               {metrics_json.get('win_rate_pct', 'N/A')}%\n")
                f.write(f"  總交易數:           {metrics_json.get('total_trades', 'N/A')}\n")
                f.write(f"  信號統計:\n")
                f.write(f"    - 基礎: {result['signal_stats'].get('base_signals', 'N/A')}\n")
                f.write(f"    - 高分: {result['signal_stats'].get('high_score_signals', 'N/A')}\n")
                f.write(f"    - 最終: {result['signal_stats'].get('final_signals', 'N/A')}\n")

            f.write("\n" + "=" * 80 + "\n")
            f.write("【建議】\n")
            f.write("-" * 80 + "\n")
            f.write("1. 選擇 Sharpe 最高的策略作為生產配置\n")
            f.write("2. 在 2024-2025 年的樣本外數據上驗證穩定性\n")
            f.write("3. 定期監控因子 IC，確保有效性\n")

        logger.info(f"✓ 已保存最終報告: {report_file}")


def main():
    parser = argparse.ArgumentParser(
        description="Phase 5 Layer 3 Backtest Runner"
    )
    parser.add_argument('--all', action='store_true', help='執行所有策略')
    parser.add_argument('--compare', action='store_true', help='比較策略')

    args = parser.parse_args()

    project_root = Path(__file__).parent.parent.parent
    backtester = Phase5Layer3Backtester(project_root)

    if args.all or (not args.compare):
        results = backtester.run_all_strategies()
    else:
        logger.info("請使用 --all 或 --compare 參數")


if __name__ == "__main__":
    main()
