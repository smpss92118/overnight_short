#!/usr/bin/env python3
"""
Exp_001 執行腳本 - 資本約束版本

用真實交易約束運行 Exp_001：
- 資本上限：50/80/100/200 萬
- 最小購買單位：1張 (1000股)
- 0.2% 交易成本
- 2000 萬流動性過濾
- T+1 執行
- 不複利

使用方式:
    python run_exp_001_with_capital_constraints.py --save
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
from analysis.factor_engine import FactorEngine
from strategy.signal_generator import SignalGenerator


class Exp001ConstrainedRunner:
    """Exp_001 資本約束版執行器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.data_dir = Path("/Users/sony/ml_stock/stock/data")
        self.results_dir = project_root / "logs" / "results"
        self.config_dir = project_root / "research" / "configs"

        # 加載配置
        self.config = self._load_config()
        self.constraints = self._load_constraints()

        logger.info(f"Configuration loaded: {self.config['experiment_id']}")
        logger.info(f"Constraints version: {self.constraints.get('version', 'unknown')}")

    def _load_config(self) -> dict:
        """加載 exp_001 配置"""
        config_file = self.config_dir / "exp_001.yaml"
        with open(config_file, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

    def _load_constraints(self) -> dict:
        """加載約束配置"""
        constraints_file = self.config_dir / "exp_001_constraints.yaml"
        with open(constraints_file, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

    def run(self, save: bool = True):
        """執行 Exp_001 資本約束版本"""
        logger.info("=" * 80)
        logger.info("Running Exp_001 with Capital Constraints")
        logger.info("=" * 80)

        # 1. 加載數據
        logger.info("\n【Step 1】加載數據...")
        data = prepare_backtest_data(
            str(self.data_dir),
            start_date="2023-01-01",
            end_date="2025-12-31"
        )
        logger.info(f"✓ 加載 {len(data):,} 筆記錄, {data['sid'].nunique()} 支股票")

        # 2. 生成因子
        logger.info("\n【Step 2】計算因子...")
        factor_engine = FactorEngine(data)
        factors_df = factor_engine.generate_all_factors()
        logger.info(f"✓ 生成 {factors_df.shape[1]} 個因子")

        # 3. 生成信號
        logger.info("\n【Step 3】生成信號...")
        top_factors = self.config['top_factors']
        signal_strategy = self.config['signal_strategy']
        turnover_threshold = self.config['turnover_threshold']

        signal_gen = SignalGenerator(data, factors_df)
        signals_df, signal_stats = signal_gen.generate_percentile_ranking_signal(
            factor_names=top_factors,
            factor_weights=signal_strategy['factor_weights'],
            combined_threshold=signal_strategy['combined_score_threshold'],
            max_positions_per_day=signal_strategy['max_positions_per_day'],
            turnover_threshold=turnover_threshold
        )
        logger.info(f"✓ 信號統計: {signal_stats}")

        # 4. 對各個資本規模運行回測
        capital_scenarios = self.constraints['constraints']['capital']['scenarios']

        all_results = {}

        for scenario in capital_scenarios:
            capital = scenario['amount']
            name = scenario['name']

            logger.info(f"\n【Step 4.{scenario['name'].split('萬')[0]}】回測 {name} (¥{capital:,})...")

            result = self._run_backtest_with_capital(
                data=data,
                signals_df=signals_df,
                capital_limit=capital,
                scenario_name=name
            )

            all_results[name] = result

            # 顯示績效
            metrics = result['metrics']
            logger.info(f"  交易數: {metrics.to_json().get('total_trades', 'N/A')}")
            logger.info(f"  勝率: {metrics.to_json().get('win_rate_pct', 0):.2f}%")
            logger.info(f"  Sharpe: {metrics.to_json().get('sharpe_ratio', 0):.4f}")
            logger.info(f"  年化報酬: {metrics.to_json().get('annualized_return_pct', 0):.2f}%")
            logger.info(f"  最大回撤: {metrics.to_json().get('max_drawdown_pct', 0):.2f}%")

        # 5. 比較四個場景
        logger.info("\n【Step 5】比較四個資本規模...")
        self._compare_scenarios(all_results)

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

    def _compare_scenarios(self, all_results: Dict):
        """比較四個資本規模"""
        logger.info("\n" + "=" * 80)
        logger.info("【四個資本規模比較】")
        logger.info("=" * 80)

        comparison_data = []

        for scenario_name, result in all_results.items():
            metrics_json = result['metrics'].to_json()

            comparison_data.append({
                '資本規模': scenario_name,
                '資本 (萬)': int(result['capital_limit'] / 100000),
                '交易數': metrics_json.get('total_trades', 0),
                '勝率 %': metrics_json.get('win_rate_pct', 0),
                'Sharpe': metrics_json.get('sharpe_ratio', 0),
                '年化 %': metrics_json.get('annualized_return_pct', 0),
                '回撤 %': metrics_json.get('max_drawdown_pct', 0),
                '累計 %': metrics_json.get('cumulative_return_pct', 0),
            })

        comparison_df = pd.DataFrame(comparison_data)
        logger.info(comparison_df.to_string())

        # 分析
        logger.info("\n【觀察】")
        sharpes = [r['metrics'].to_json().get('sharpe_ratio', 0) for r in all_results.values()]
        best_scenario = list(all_results.keys())[sharpes.index(max(sharpes))]
        logger.info(f"✓ 最優方案: {best_scenario} (Sharpe {max(sharpes):.4f})")

    def _save_results(self, all_results: Dict):
        """保存所有結果"""
        result_dir = self.results_dir / "exp_001_constrained"
        result_dir.mkdir(parents=True, exist_ok=True)

        # 保存每個場景的結果
        for scenario_name, result in all_results.items():
            scenario_dir = result_dir / scenario_name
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
    parser = argparse.ArgumentParser(description="Exp_001 with Capital Constraints")
    parser.add_argument('--save', action='store_true', help="Save results")
    args = parser.parse_args()

    runner = Exp001ConstrainedRunner(project_root)
    results = runner.run(save=args.save or True)

    return results


if __name__ == "__main__":
    main()
