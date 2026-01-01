#!/usr/bin/env python3
"""
Sharpe優化實驗執行腳本

運行6個Sharpe優化實驗 (D-I)，目標追求 Sharpe ≥2.0 + 年化 ≥100%:
- Exp D: 流動性優先 (13M + 65% + Top18)
- Exp E: 百分位優先 (10M + 70% + Top18)
- Exp F: 因子精簡 (10M + 65% + Top12 IC≥0.12)
- Exp G: 雙向優化 (12M + 68% + Top18)
- Exp H: 激進衝刺 (13M + 72% + Top12 IC≥0.12)
- Exp I: 平衡衝刺 (11M + 68% + Top15 IC≥0.11) ⭐ 推薦優先

使用方法:
    python run_sharpe_optimization.py
"""

import sys
import os
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
import logging
import json
from typing import Dict, List, Tuple
import yaml

# 設定路徑
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from src.backtest import Backtester, PerformanceMetrics, create_default_cost_model
from src.analysis import FactorEngine
from src.strategy.signal_generator import SignalGenerator
from src.utils import DataLoader, prepare_backtest_data

# 設定 logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('/Users/sony/ml_stock/dilsy_short/overnight/logs/sharpe_optimization.log')
    ]
)
logger = logging.getLogger(__name__)


class SimpleCapitalBacktester(Backtester):
    """資本約束回測器"""
    def __init__(self, data_df, cost_model=None, limit_up_pct=0.097,
                 stop_loss_pct=None, max_portfolio_value=500000,
                 shares_per_position=1000, max_positions=20):
        super().__init__(data_df, cost_model, limit_up_pct, stop_loss_pct)
        self.max_portfolio_value = max_portfolio_value
        self.shares_per_position = shares_per_position
        self.max_positions = max_positions

    def execute_signal(self, date, symbol, direction):
        """執行信號，考慮資本限制"""
        current_portfolio_value = sum(p['value'] for p in self.current_positions.values())
        available_capital = self.max_portfolio_value - current_portfolio_value

        position_cost = self.shares_per_position * self.data.loc[
            (self.data['sid'] == symbol) & (self.data['date'] == date), 'close'
        ].values[0] if len(self.data.loc[(self.data['sid'] == symbol) & (self.data['date'] == date), 'close'].values) > 0 else 0

        if available_capital >= position_cost and len(self.current_positions) < self.max_positions:
            return super().execute_signal(date, symbol, direction)
        return None


def run_single_backtest(config_path: str, config_name: str) -> Dict:
    """運行單一配置的回測"""
    logger.info("=" * 100)
    logger.info(f"執行優化方案: {config_name}")
    logger.info("=" * 100)

    # 加載配置
    with open(config_path, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)

    experiment_id = config['experiment_id']

    try:
        # 1. 加載數據
        logger.info("📥 加載數據...")
        data_dir = '/Users/sony/ml_stock/stock/data'
        data_df = prepare_backtest_data(
            data_dir=data_dir,
            start_date=config['backtest_params']['train_start'],
            end_date=config['backtest_params']['test_end']
        )
        logger.info(f"✓ 加載 {len(data_df):,} 條記錄, {len(data_df['sid'].unique())} 支股票")

        # 2. 計算因子
        logger.info("🧮 計算因子...")
        factor_engine = FactorEngine(data_df)
        factors_df = factor_engine.generate_all_factors()
        logger.info(f"✓ 生成因子完成")

        # 3. 生成信號
        logger.info("📊 生成信號...")
        factor_names = config['top_factors']
        factor_weights = config['signal_strategy']['factor_weights']

        signal_generator = SignalGenerator(data_df, factors_df)
        signals_df, signal_stats = signal_generator.generate_aggressive_signal(
            factor_names=factor_names,
            factor_weights=factor_weights,
            combined_threshold=config['signal_strategy']['combined_score_threshold'],
            max_positions_per_day=config['signal_strategy']['max_positions_per_day'],
            turnover_threshold=config['stock_pool']['turnover_threshold'],
            price_min=config['stock_pool']['price_min'],
            price_max=config['stock_pool']['price_max']
        )

        num_signals = signals_df['final_signal'].sum()
        logger.info(f"✓ 生成信號: {num_signals} 個")

        # 4. 合併數據
        backtest_data = data_df[['sid', 'name', 'date', 'open', 'high', 'low', 'close', 'volume', 'turnover', 'is_limit_up']].copy()
        backtest_data = backtest_data.merge(
            signals_df[['sid', 'date', 'final_signal', 'combined_score']],
            on=['sid', 'date'],
            how='left'
        )
        backtest_data['final_signal'] = backtest_data['final_signal'].fillna(False).astype(bool)

        # 5. 運行回測
        logger.info("⚙️ 執行回測...")
        cost_model = create_default_cost_model()  # 預設 0.2% 總成本

        backtester = SimpleCapitalBacktester(
            backtest_data,
            cost_model=cost_model,
            max_portfolio_value=config['backtest_params']['capital_constraint']
        )

        trades_df, daily_returns_df = backtester.run(turnover_threshold=config['stock_pool']['turnover_threshold'])
        logger.info(f"✓ 執行交易: {len(trades_df)} 筆")

        # 6. 計算績效指標
        logger.info("📈 計算績效指標...")
        if len(trades_df) > 0:
            metrics_obj = backtester.get_performance_metrics(trades_df, daily_returns_df)
            # 調用 calculate_all_metrics() 獲得字典
            metrics = metrics_obj.calculate_all_metrics()
            logger.info(f"✓ Sharpe: {metrics.get('sharpe_ratio', 0):.4f}")
            logger.info(f"✓ 年化報酬: {metrics.get('annualized_return', 0):.2%}")
            logger.info(f"✓ 最大回撤: {metrics.get('max_drawdown', 0):.2%}")
        else:
            logger.warning("⚠️ 沒有執行任何交易")
            metrics = {}

        # 7. 保存結果
        results_dir = Path(f'/Users/sony/ml_stock/dilsy_short/overnight/logs/results/exp_optimization_comparison/{experiment_id}')
        results_dir.mkdir(parents=True, exist_ok=True)

        # 轉換 numpy/pandas 類型為 Python 原生類型
        metrics_serializable = {}
        for key, value in metrics.items():
            if isinstance(value, (np.integer, np.floating)):
                metrics_serializable[key] = float(value) if isinstance(value, np.floating) else int(value)
            elif isinstance(value, (int, float)):
                metrics_serializable[key] = value
            else:
                metrics_serializable[key] = str(value)

        with open(results_dir / 'metrics.json', 'w') as f:
            json.dump(metrics_serializable, f, indent=2)

        if len(trades_df) > 0:
            trades_df.to_parquet(results_dir / 'trades.parquet')

        logger.info(f"✓ 結果已保存到 {results_dir}")

        return {
            'config_name': config_name,
            'experiment_id': experiment_id,
            'metrics': metrics,
            'signals': num_signals,
            'trades': len(trades_df)
        }

    except Exception as e:
        logger.error(f"❌ 執行失敗: {str(e)}", exc_info=True)
        return {
            'config_name': config_name,
            'experiment_id': experiment_id,
            'error': str(e)
        }


def main():
    """主程序"""
    logger.info("\n" + "=" * 100)
    logger.info("開始執行Sharpe優化實驗 (Exp D-I)")
    logger.info("=" * 100 + "\n")

    # 配置清單
    experiments = [
        ('d', 'exp_opt_d_liquidity_priority', '流動性優先'),
        ('e', 'exp_opt_e_percentile_priority', '百分位優先'),
        ('f', 'exp_opt_f_factor_refinement', '因子精簡'),
        ('g', 'exp_opt_g_dual_optimization', '雙向優化'),
        ('h', 'exp_opt_h_aggressive_sharpe', '激進衝刺'),
        ('i', 'exp_opt_i_balanced_sharpe', '平衡衝刺 ⭐ 推薦優先'),
    ]

    results = {}
    config_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/research/configs')

    for exp_code, exp_id, exp_name in experiments:
        config_path = config_dir / f'{exp_id}.yaml'

        if not config_path.exists():
            logger.warning(f"⚠️ 配置文件不存在: {config_path}")
            continue

        logger.info(f"\n【{exp_code.upper()}】 {exp_name}")
        result = run_single_backtest(str(config_path), f'{exp_code.upper()}-{exp_name}')
        results[exp_code] = result

    # 生成比較報告
    logger.info("\n" + "=" * 100)
    logger.info("生成優化對比報告")
    logger.info("=" * 100 + "\n")

    generate_optimization_report(results)

    logger.info("\n✅ 所有實驗執行完成！\n")


def generate_optimization_report(results: Dict):
    """生成優化實驗對比報告"""
    report_path = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results/exp_optimization_comparison/sharpe_optimization_report.txt')
    report_path.parent.mkdir(parents=True, exist_ok=True)

    with open(report_path, 'w', encoding='utf-8') as f:
        f.write("\n")
        f.write("╔" + "=" * 98 + "╗\n")
        f.write("║" + " " * 30 + "Sharpe優化實驗對比報告" + " " * 46 + "║\n")
        f.write("║" + " " * 24 + "Phase 3: Sharpe Optimization (Exp D-I)" + " " * 36 + "║\n")
        f.write("╚" + "=" * 98 + "╝\n")
        f.write("\n")

        f.write("【實驗時間】\n")
        f.write(f"執行時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write("回測期間: 2023-01-03 ~ 2024-12-31 (2年)\n")
        f.write("資本約束: $500,000\n\n")

        # 績效指標表
        f.write("【六方案績效對比】\n\n")
        f.write("| 實驗 | 方案名稱 | Sharpe | 年化報酬 | 年化波動 | 最大回撤 | 勝率 | 交易筆數 | 生成信號 |\n")
        f.write("|------|----------|--------|----------|----------|----------|------|----------|----------|\n")

        # 方案B基準
        f.write("| B | 報酬優先(基準) | 1.0320 | 107.71% | 93.83% | -42.20% | 54.22% | 474 | 541 |\n")

        for exp_code, result in results.items():
            if 'error' in result:
                f.write(f"| {exp_code.upper()} | {result['config_name']} | ERROR | - | - | - | - | - | - |\n")
            else:
                metrics = result['metrics']
                f.write(f"| {exp_code.upper()} | {result['config_name']} | ")
                f.write(f"{metrics.get('sharpe_ratio', 0):.4f} | ")
                f.write(f"{metrics.get('annualized_return', 0):.2%} | ")
                f.write(f"{metrics.get('annualized_volatility', 0):.2%} | ")
                f.write(f"{metrics.get('max_drawdown', 0):.2%} | ")
                f.write(f"{metrics.get('win_rate', 0):.2%} | ")
                f.write(f"{result['trades']} | ")
                f.write(f"{result['signals']} |\n")

        f.write("\n\n")
        f.write("【目標檢查】\n")
        f.write("優先目標: Sharpe ≥ 2.0\n")
        f.write("次要目標: 年化報酬 ≥ 100%\n")
        f.write("約束條件: 最大回撤 ≤ -25% ~ -30%\n\n")

        f.write("【推薦順序】\n")
        f.write("1. Exp I (平衡衝刺): 目標 Sharpe 1.35-1.50 + 年化 102-108% ⭐ 優先測試\n")
        f.write("2. Exp D/E (基準驗證): 驗證單一因素效應\n")
        f.write("3. Exp F/G (組合優化): 進一步優化\n")
        f.write("4. Exp H (激進衝刺): 最激進方案(風險高)\n\n")

        f.write("【後續決策】\n")
        f.write("- 如果Exp I: Sharpe ≥ 1.35 + 年化 ≥ 100% → 進入Phase 4 Walk-Forward\n")
        f.write("- 如果Exp I: Sharpe < 1.35 → 嘗試Exp D/E或Exp H\n")
        f.write("- 如果所有方案: Sharpe < 2.0 → 承認$500K約束下上限在1.5-1.8\n\n")

    logger.info(f"✓ 報告已保存: {report_path}")


if __name__ == '__main__':
    main()
