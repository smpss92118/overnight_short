#!/usr/bin/env python3
"""
Phase 5 Layer 3 執行腳本 - 資本約束版本

用真實交易約束運行 Phase 5 Layer 3 因子融合策略：
- 資本上限：50/80/100/200 萬
- 最小購買單位：1張 (1000股)
- 0.2% 交易成本
- 2000 萬流動性過濾
- T+1 執行
- 不複利

3個因子融合方案:
- 方案A: 等權融合 (50% 基礎因子 + 50% 新因子)
- 方案B: IC加權 (數據驅動分配)
- 方案C: 分層融合 (70% 基礎因子 + 30% 新因子) - 推薦

使用方式:
    python run_phase5_layer3_with_capital_constraints.py --save
"""

import sys
import os
from pathlib import Path
import argparse
import json
import logging
import yaml
from typing import Dict, Tuple

project_root = Path(__file__).parent.parent.parent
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

from backtest import CapitalConstrainedBacktester, create_default_cost_model
from utils import DataLoader, prepare_backtest_data
from analysis.factor_engine_polars import PolarsFactorEngine
from strategy.signal_generator import SignalGenerator


class Phase5Layer3ConstrainedRunner:
    """Phase 5 Layer 3 資本約束版執行器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.data_dir = Path("/Users/sony/ml_stock/stock/data")
        self.results_dir = project_root / "logs" / "results"
        self.config_dir = project_root / "research" / "configs"

        # 加載配置
        self.config = self._load_config()
        self.constraints = self._load_constraints()

        logger.info(f"Configuration loaded: Phase 5 Layer 3")
        logger.info(f"Constraints version: {self.constraints.get('version', 'unknown')}")

    def _load_config(self) -> dict:
        """加載 Phase 5 Layer 3 配置"""
        config_file = self.config_dir / "phase5_layer3_config.yaml"
        with open(config_file, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

    def _load_constraints(self) -> dict:
        """加載約束配置"""
        constraints_file = self.config_dir / "backtest_constraints_template.yaml"
        with open(constraints_file, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

    def run(self, save: bool = True):
        """執行 Phase 5 Layer 3 資本約束版本"""
        logger.info("=" * 80)
        logger.info("Running Phase 5 Layer 3 with Capital Constraints")
        logger.info("=" * 80)

        # 1. 加載數據
        logger.info("\n【Step 1】加載數據...")
        data = prepare_backtest_data(
            str(self.data_dir),
            start_date="2023-01-01",
            end_date="2025-12-31"
        )
        logger.info(f"✓ 加載 {len(data):,} 筆記錄, {data['sid'].nunique()} 支股票")

        # 2. 生成因子 (使用 Polars 加速)
        logger.info("\n【Step 2】計算因子 (使用 Polars)...")
        factor_engine = PolarsFactorEngine(data)
        factors_df = factor_engine.generate_all_factors()
        logger.info(f"✓ 生成 {factors_df.shape[1]} 個因子")

        # 3. 生成三個方案的信號
        logger.info("\n【Step 3】生成三個方案的信號...")
        strategies = self.config['signal_strategies']
        all_signals = {}

        for strategy_name, strategy_config in strategies.items():
            logger.info(f"\n  生成 {strategy_config['name']} 信號...")

            # 提取因子名稱和權重
            factor_names = []
            factor_weights = {}

            for group_name, group_config in strategy_config.get('factor_groups', {}).items():
                weights = group_config.get('weights', {})
                for factor_name, weight in weights.items():
                    factor_names.append(factor_name)
                    factor_weights[factor_name] = weight

            logger.info(f"    因子數: {len(factor_names)}, 總權重: {sum(factor_weights.values()):.4f}")

            signal_gen = SignalGenerator(data, factors_df)
            signals_df, signal_stats = signal_gen.generate_percentile_ranking_signal(
                factor_names=factor_names,
                factor_weights=factor_weights,
                combined_threshold=self.config.get('signal_threshold', 50),
                max_positions_per_day=self.config.get('max_positions_per_day', 20),
                turnover_threshold=self.config.get('turnover_threshold', 20)  # 20 million CNY
            )

            all_signals[strategy_name] = {
                'signals_df': signals_df,
                'stats': signal_stats,
                'config': strategy_config
            }
            logger.info(f"  ✓ 信號統計: {signal_stats}")

        # 4. 對各資本規模和各方案運行回測
        capital_scenarios = self.constraints['capital_constraints']['capital_limits']
        all_results = {}

        for strategy_name, signal_info in all_signals.items():
            logger.info(f"\n【Step 4】回測 {signal_info['config']['name']}...")
            strategy_results = {}

            for scenario_key, scenario_config in capital_scenarios.items():
                capital = scenario_config['amount']
                name = scenario_config['name']

                logger.info(f"  【{name}】回測中... (¥{capital:,})")

                result = self._run_backtest_with_capital(
                    data=data,
                    signals_df=signal_info['signals_df'],
                    capital_limit=capital,
                    scenario_name=name
                )

                strategy_results[name] = result

                # 顯示績效
                metrics = result['metrics'].to_json()
                logger.info(
                    f"    交易數: {metrics.get('num_trades', 0)}, "
                    f"勝率: {metrics.get('win_rate', 0)*100:.2f}%, "
                    f"Sharpe: {metrics.get('sharpe_ratio', 0):.4f}, "
                    f"年化: {metrics.get('annualized_return', 0)*100:.2f}%"
                )

            all_results[strategy_name] = strategy_results

        # 5. 比較三個方案
        logger.info("\n【Step 5】比較三個方案...")
        self._compare_strategies(all_results)

        # 6. 保存結果
        if save:
            logger.info("\n【Step 6】保存結果...")
            self._save_results(all_results)

        return all_results

    def _run_backtest_with_capital(
        self,
        data: pd.DataFrame,
        signals_df: pd.DataFrame,
        capital_limit: float,
        scenario_name: str
    ) -> Dict:
        """運行單一資本規模的回測"""

        # 合併信號到數據
        data_with_signals = data.copy()
        signal_cols = ['sid', 'date', 'final_signal']
        signals_for_merge = signals_df[signal_cols].copy()

        data_with_signals = data_with_signals.merge(
            signals_for_merge,
            on=['sid', 'date'],
            how='left'
        )
        data_with_signals['final_signal'] = data_with_signals['final_signal'].fillna(False)

        # 創建資本約束回測器
        cost_model = create_default_cost_model()
        backtester = CapitalConstrainedBacktester(
            data_df=data_with_signals,
            capital_limit=capital_limit,
            min_position_size_shares=1000,
            use_compounding=False,
            cost_model=cost_model
        )

        # 執行回測
        trades_df, daily_returns_df = backtester.run_with_signals()

        # 計算績效
        metrics = backtester.get_performance_metrics(trades_df, daily_returns_df)

        # 取得資本使用報告
        capital_report = backtester.get_capital_usage_report()

        return {
            'capital_limit': capital_limit,
            'scenario_name': scenario_name,
            'trades_df': trades_df,
            'daily_returns_df': daily_returns_df,
            'metrics': metrics,
            'capital_report': capital_report,
        }

    def _compare_strategies(self, all_results: Dict):
        """比較三個方案在所有資本規模下的表現"""
        logger.info("\n" + "=" * 80)
        logger.info("【三個方案對比】")
        logger.info("=" * 80)

        for strategy_name, strategy_results in all_results.items():
            logger.info(f"\n### {strategy_name}")

            comparison_data = []
            for scenario_name, result in strategy_results.items():
                metrics_json = result['metrics'].to_json()
                comparison_data.append({
                    '資本規模': scenario_name,
                    '交易數': metrics_json.get('num_trades', 0),
                    '勝率 %': metrics_json.get('win_rate', 0) * 100,
                    'Sharpe': metrics_json.get('sharpe_ratio', 0),
                    '年化 %': metrics_json.get('annualized_return', 0) * 100,
                    '回撤 %': metrics_json.get('max_drawdown', 0) * 100,
                    '累計 %': metrics_json.get('cumulative_return', 0) * 100,
                })

            comparison_df = pd.DataFrame(comparison_data)
            logger.info("\n" + comparison_df.to_string(index=False))

            # 找出最佳場景
            sharpes = [r['metrics'].to_json().get('sharpe_ratio', 0) for r in strategy_results.values()]
            if sharpes and max(sharpes) > 0:
                best_scenario = list(strategy_results.keys())[sharpes.index(max(sharpes))]
                logger.info(f"✓ 最佳場景: {best_scenario} (Sharpe {max(sharpes):.4f})")

    def _save_results(self, all_results: Dict):
        """保存所有結果"""
        result_dir = self.results_dir / "phase5_layer3_constrained"
        result_dir.mkdir(parents=True, exist_ok=True)

        # 保存每個方案的結果
        for strategy_name, strategy_results in all_results.items():
            strategy_dir = result_dir / strategy_name
            strategy_dir.mkdir(parents=True, exist_ok=True)

            # 保存每個資本規模的結果
            for scenario_name, result in strategy_results.items():
                scenario_dir = strategy_dir / scenario_name
                scenario_dir.mkdir(parents=True, exist_ok=True)

                # 保存 metrics
                metrics_file = scenario_dir / "metrics.json"
                with open(metrics_file, 'w') as f:
                    json.dump(result['metrics'].to_json(), f, indent=2, default=str)

                # 保存交易記錄
                trades_file = scenario_dir / "trades.parquet"
                result['trades_df'].to_parquet(trades_file)

                # 保存每日報酬
                returns_file = scenario_dir / "daily_returns.parquet"
                result['daily_returns_df'].to_parquet(returns_file)

                # 保存資本使用報告
                capital_file = scenario_dir / "capital_usage.parquet"
                result['capital_report'].to_parquet(capital_file)

        logger.info(f"✓ 已保存結果到 {result_dir}")


def main():
    """主函數"""
    parser = argparse.ArgumentParser(description="Phase 5 Layer 3 with Capital Constraints")
    parser.add_argument('--save', action='store_true', help="Save results")
    args = parser.parse_args()

    runner = Phase5Layer3ConstrainedRunner(project_root)
    results = runner.run(save=args.save or True)

    return results


if __name__ == "__main__":
    main()
