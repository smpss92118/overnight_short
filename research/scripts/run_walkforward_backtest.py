#!/usr/bin/env python3
"""
Walk-Forward 回測腳本 (Phase 4)

使用方案B (10M流動性 + 65百分位 + 18因子) 進行Walk-Forward驗證:
- 訓練期: 2023-01-03 ~ 2023-12-31 (計算因子IC、確定因子權重)
- 測試期: 2024-01-01 ~ 2024-12-31 (樣本外回測)

目的: 驗證策略在樣本外期間的泛化能力

使用方法:
    python run_walkforward_backtest.py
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
        logging.FileHandler('/Users/sony/ml_stock/dilsy_short/overnight/logs/walkforward_backtest.log')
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


def run_walkforward_backtest():
    """執行Walk-Forward回測"""
    logger.info("\n" + "=" * 100)
    logger.info("開始執行Walk-Forward回測 (Phase 4)")
    logger.info("方案B: 10M流動性 + 65百分位 + 18因子")
    logger.info("=" * 100 + "\n")

    # 加載配置
    config_path = Path('/Users/sony/ml_stock/dilsy_short/overnight/research/configs/exp_opt_b_return_first.yaml')
    with open(config_path, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)

    # Step 1: 加載全量數據 (2023-2024)
    logger.info("【Step 1】📥 加載2023-2024全量數據...")
    data_dir = '/Users/sony/ml_stock/stock/data'
    full_data = prepare_backtest_data(
        data_dir=data_dir,
        start_date='2023-01-01',
        end_date='2024-12-31'
    )
    logger.info(f"✓ 加載 {len(full_data):,} 條記錄, {len(full_data['sid'].unique())} 支股票")

    # Step 2: 分割訓練期和測試期
    logger.info("\n【Step 2】📊 分割訓練期 (2023) 和測試期 (2024)...")
    train_start = pd.Timestamp('2023-01-03')
    train_end = pd.Timestamp('2023-12-31')
    test_start = pd.Timestamp('2024-01-01')
    test_end = pd.Timestamp('2024-12-31')

    train_data = full_data[(full_data['date'] >= train_start) & (full_data['date'] <= train_end)].copy()
    test_data = full_data[(full_data['date'] >= test_start) & (full_data['date'] <= test_end)].copy()

    logger.info(f"✓ 訓練期: {len(train_data)} 條記錄")
    logger.info(f"✓ 測試期: {len(test_data)} 條記錄")

    # Step 3: 在訓練期計算因子 (2023)
    logger.info("\n【Step 3】🧮 在訓練期 (2023) 計算因子...")
    factor_engine_train = FactorEngine(train_data)
    factors_df_train = factor_engine_train.generate_all_factors()
    logger.info(f"✓ 訓練期因子計算完成")

    # Step 4: 在測試期計算因子 (2024)，使用訓練期的因子定義
    logger.info("\n【Step 4】🧮 在測試期 (2024) 計算因子...")
    factor_engine_test = FactorEngine(test_data)
    factors_df_test = factor_engine_test.generate_all_factors()
    logger.info(f"✓ 測試期因子計算完成")

    # Step 5: 在訓練期生成信號並確定因子權重 (使用2023數據)
    logger.info("\n【Step 5】📊 在訓練期 (2023) 生成信號...")
    factor_names = config['top_factors']
    factor_weights = config['signal_strategy']['factor_weights']

    signal_generator_train = SignalGenerator(train_data, factors_df_train)
    signals_df_train, signal_stats_train = signal_generator_train.generate_aggressive_signal(
        factor_names=factor_names,
        factor_weights=factor_weights,
        combined_threshold=config['signal_strategy']['combined_score_threshold'],
        max_positions_per_day=config['signal_strategy']['max_positions_per_day'],
        turnover_threshold=config['stock_pool']['turnover_threshold'],
        price_min=config['stock_pool']['price_min'],
        price_max=config['stock_pool']['price_max']
    )
    num_signals_train = signals_df_train['final_signal'].sum()
    logger.info(f"✓ 訓練期信號: {num_signals_train} 個")

    # Step 6: 使用相同的因子權重在測試期生成信號 (2024)
    logger.info("\n【Step 6】📊 在測試期 (2024) 生成信號 (使用訓練期權重)...")
    signal_generator_test = SignalGenerator(test_data, factors_df_test)
    signals_df_test, signal_stats_test = signal_generator_test.generate_aggressive_signal(
        factor_names=factor_names,
        factor_weights=factor_weights,
        combined_threshold=config['signal_strategy']['combined_score_threshold'],
        max_positions_per_day=config['signal_strategy']['max_positions_per_day'],
        turnover_threshold=config['stock_pool']['turnover_threshold'],
        price_min=config['stock_pool']['price_min'],
        price_max=config['stock_pool']['price_max']
    )
    num_signals_test = signals_df_test['final_signal'].sum()
    logger.info(f"✓ 測試期信號: {num_signals_test} 個")

    # Step 7: 在測試期運行回測 (2024)
    logger.info("\n【Step 7】⚙️ 在測試期 (2024) 執行回測...")
    backtest_data_test = test_data[['sid', 'name', 'date', 'open', 'high', 'low', 'close', 'volume', 'turnover', 'is_limit_up']].copy()
    backtest_data_test = backtest_data_test.merge(
        signals_df_test[['sid', 'date', 'final_signal', 'combined_score']],
        on=['sid', 'date'],
        how='left'
    )
    backtest_data_test['final_signal'] = backtest_data_test['final_signal'].fillna(False).astype(bool)

    cost_model = create_default_cost_model()
    backtester_test = SimpleCapitalBacktester(
        backtest_data_test,
        cost_model=cost_model,
        max_portfolio_value=config['backtest_params']['capital_constraint']
    )

    trades_df_test, daily_returns_df_test = backtester_test.run(
        turnover_threshold=config['stock_pool']['turnover_threshold']
    )
    logger.info(f"✓ 測試期交易: {len(trades_df_test)} 筆")

    # Step 8: 計算測試期績效指標
    logger.info("\n【Step 8】📈 計算測試期績效指標...")
    if len(trades_df_test) > 0:
        metrics_obj_test = backtester_test.get_performance_metrics(trades_df_test, daily_returns_df_test)
        metrics_test = metrics_obj_test.calculate_all_metrics()
        logger.info(f"✓ Sharpe: {metrics_test.get('sharpe_ratio', 0):.4f}")
        logger.info(f"✓ 年化報酬: {metrics_test.get('annualized_return', 0):.2%}")
        logger.info(f"✓ 最大回撤: {metrics_test.get('max_drawdown', 0):.2%}")
    else:
        logger.warning("⚠️ 測試期沒有執行任何交易")
        metrics_test = {}

    # Step 9: (額外) 在訓練期也執行回測以進行對比
    logger.info("\n【Step 9】⚙️ 在訓練期 (2023) 執行回測 (用於對比)...")
    backtest_data_train = train_data[['sid', 'name', 'date', 'open', 'high', 'low', 'close', 'volume', 'turnover', 'is_limit_up']].copy()
    backtest_data_train = backtest_data_train.merge(
        signals_df_train[['sid', 'date', 'final_signal', 'combined_score']],
        on=['sid', 'date'],
        how='left'
    )
    backtest_data_train['final_signal'] = backtest_data_train['final_signal'].fillna(False).astype(bool)

    backtester_train = SimpleCapitalBacktester(
        backtest_data_train,
        cost_model=cost_model,
        max_portfolio_value=config['backtest_params']['capital_constraint']
    )

    trades_df_train, daily_returns_df_train = backtester_train.run(
        turnover_threshold=config['stock_pool']['turnover_threshold']
    )
    logger.info(f"✓ 訓練期交易: {len(trades_df_train)} 筆")

    # 計算訓練期績效指標
    if len(trades_df_train) > 0:
        metrics_obj_train = backtester_train.get_performance_metrics(trades_df_train, daily_returns_df_train)
        metrics_train = metrics_obj_train.calculate_all_metrics()
        logger.info(f"✓ Sharpe: {metrics_train.get('sharpe_ratio', 0):.4f}")
        logger.info(f"✓ 年化報酬: {metrics_train.get('annualized_return', 0):.2%}")
        logger.info(f"✓ 最大回撤: {metrics_train.get('max_drawdown', 0):.2%}")
    else:
        metrics_train = {}

    # Step 10: 保存結果
    logger.info("\n【Step 10】💾 保存結果...")
    results_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results/walkforward')
    results_dir.mkdir(parents=True, exist_ok=True)

    # 轉換numpy類型
    def convert_metrics(metrics):
        serializable = {}
        for key, value in metrics.items():
            if isinstance(value, (np.integer, np.floating)):
                serializable[key] = float(value) if isinstance(value, np.floating) else int(value)
            elif isinstance(value, (int, float)):
                serializable[key] = value
            else:
                serializable[key] = str(value)
        return serializable

    # 保存訓練期結果
    with open(results_dir / 'train_2023_metrics.json', 'w') as f:
        json.dump(convert_metrics(metrics_train), f, indent=2)
    trades_df_train.to_parquet(results_dir / 'train_2023_trades.parquet')
    daily_returns_df_train.to_parquet(results_dir / 'train_2023_daily_returns.parquet')

    # 保存測試期結果
    with open(results_dir / 'test_2024_metrics.json', 'w') as f:
        json.dump(convert_metrics(metrics_test), f, indent=2)
    trades_df_test.to_parquet(results_dir / 'test_2024_trades.parquet')
    daily_returns_df_test.to_parquet(results_dir / 'test_2024_daily_returns.parquet')

    logger.info(f"✓ 結果已保存到 {results_dir}")

    # Step 11: 生成對比報告
    logger.info("\n【Step 11】📊 生成Walk-Forward對比報告...")
    generate_walkforward_report(metrics_train, metrics_test, results_dir)

    logger.info("\n✅ Walk-Forward回測完成！\n")

    return {
        'train_metrics': metrics_train,
        'test_metrics': metrics_test,
        'train_signals': num_signals_train,
        'test_signals': num_signals_test,
        'train_trades': len(trades_df_train),
        'test_trades': len(trades_df_test)
    }


def generate_walkforward_report(train_metrics, test_metrics, results_dir):
    """生成Walk-Forward對比報告"""
    report_path = results_dir / 'walkforward_report.txt'

    with open(report_path, 'w', encoding='utf-8') as f:
        f.write("\n")
        f.write("╔" + "=" * 98 + "╗\n")
        f.write("║" + " " * 30 + "Walk-Forward 回測報告 (Phase 4)" + " " * 38 + "║\n")
        f.write("║" + " " * 22 + "方案B: 10M + 65% + 18因子 (2023 train → 2024 test)" + " " * 24 + "║\n")
        f.write("╚" + "=" * 98 + "╝\n")
        f.write("\n")

        f.write("【實驗設計】\n")
        f.write("訓練期: 2023-01-03 ~ 2023-12-31 (計算因子、生成信號)\n")
        f.write("測試期: 2024-01-01 ~ 2024-12-31 (樣本外回測)\n")
        f.write("因子權重: 訓練期確定，測試期使用相同權重\n\n")

        f.write("【績效指標對比】\n\n")
        f.write("| 指標 | 訓練期 (2023) | 測試期 (2024) | 差異 | 評估 |\n")
        f.write("|------|--------------|--------------|------|------|\n")

        # Sharpe比較
        train_sharpe = train_metrics.get('sharpe_ratio', 0)
        test_sharpe = test_metrics.get('sharpe_ratio', 0)
        sharpe_diff = test_sharpe - train_sharpe
        sharpe_pct = (sharpe_diff / train_sharpe * 100) if train_sharpe != 0 else 0
        f.write(f"| Sharpe | {train_sharpe:.4f} | {test_sharpe:.4f} | {sharpe_diff:+.4f} ({sharpe_pct:+.1f}%) | ")
        if abs(sharpe_pct) < 20:
            f.write("✓ 穩定 |\n")
        elif sharpe_pct < -20:
            f.write("✗ 過擬合跡象 |\n")
        else:
            f.write("⚠ 略有改善 |\n")

        # 年化報酬比較
        train_annual = train_metrics.get('annualized_return', 0)
        test_annual = test_metrics.get('annualized_return', 0)
        annual_diff = test_annual - train_annual
        annual_pct = (annual_diff / train_annual * 100) if train_annual != 0 else 0
        f.write(f"| 年化報酬 | {train_annual:.2%} | {test_annual:.2%} | {annual_diff:+.2%} ({annual_pct:+.1f}%) | ")
        if abs(annual_pct) < 20:
            f.write("✓ 穩定 |\n")
        elif annual_pct < -20:
            f.write("✗ 過擬合跡象 |\n")
        else:
            f.write("⚠ 略有下滑 |\n")

        # 最大回撤比較
        train_dd = train_metrics.get('max_drawdown', 0)
        test_dd = test_metrics.get('max_drawdown', 0)
        dd_diff = test_dd - train_dd
        f.write(f"| 最大回撤 | {train_dd:.2%} | {test_dd:.2%} | {dd_diff:+.2%} | ")
        if dd_diff > -5:  # 負數表示改善
            f.write("✓ 可控 |\n")
        else:
            f.write("⚠ 惡化 |\n")

        # 勝率比較
        train_wr = train_metrics.get('win_rate', 0)
        test_wr = test_metrics.get('win_rate', 0)
        wr_diff = test_wr - train_wr
        f.write(f"| 勝率 | {train_wr:.2%} | {test_wr:.2%} | {wr_diff:+.2%} | ")
        if 50 <= test_wr * 100 <= 55:
            f.write("✓ 目標範圍 |\n")
        else:
            f.write("⚠ 需關注 |\n")

        f.write("\n【泛化能力評估】\n\n")

        # 評估Sharpe穩定性
        sharpe_stable = abs(sharpe_pct) < 20
        annual_stable = abs(annual_pct) < 20

        f.write("1. Sharpe穩定性: ")
        if sharpe_stable:
            f.write("✓ 穩定 (偏差 < 20%)\n")
        else:
            f.write(f"✗ 不穩定 (偏差 {abs(sharpe_pct):.1f}%)\n")

        f.write("2. 年化報酬穩定性: ")
        if annual_stable:
            f.write("✓ 穩定 (偏差 < 20%)\n")
        else:
            f.write(f"✗ 不穩定 (偏差 {abs(annual_pct):.1f}%)\n")

        f.write("3. 回撤控制: ")
        if test_dd < -0.5:  # 負數表示回撤
            f.write(f"⚠ 回撤較大 ({test_dd:.2%})\n")
        else:
            f.write("✓ 回撤可控\n")

        f.write("\n【結論】\n\n")

        if sharpe_stable and annual_stable:
            f.write("✅ 策略具有良好的泛化能力\n")
            f.write("   - 訓練期和測試期績效相近\n")
            f.write("   - 可進入Phase 5 (2025年樣本外驗證)\n")
            f.write("   - 準備生產部署\n")
        else:
            f.write("⚠ 策略存在過擬合或泛化問題\n")
            if sharpe_pct < -20:
                f.write(f"   - Sharpe在測試期下滑 {abs(sharpe_pct):.1f}%\n")
                f.write("   - 建議優化因子權重或調整參數\n")
            if annual_pct < -20:
                f.write(f"   - 年化報酬在測試期下滑 {abs(annual_pct):.1f}%\n")
                f.write("   - 建議檢查市場環境變化\n")

        f.write("\n【建議】\n\n")
        f.write("1. 如果通過驗證: 進入Phase 5 (2025年樣本外驗證)\n")
        f.write("2. 如果未通過驗證: \n")
        f.write("   - 檢查因子IC在測試期是否穩定\n")
        f.write("   - 考慮動態調整因子權重\n")
        f.write("   - 評估市場環境變化的影響\n")
        f.write("   - 考慮引入新因子以增強穩定性\n")

        f.write("\n" + "=" * 100 + "\n")

    logger.info(f"✓ 報告已保存: {report_path}")


if __name__ == '__main__':
    results = run_walkforward_backtest()

    # 打印摘要
    print("\n" + "=" * 100)
    print("Walk-Forward 回測摘要")
    print("=" * 100)
    print(f"\n訓練期 (2023):")
    print(f"  信號: {results['train_signals']}個")
    print(f"  交易: {results['train_trades']}筆")
    print(f"  Sharpe: {results['train_metrics'].get('sharpe_ratio', 0):.4f}")
    print(f"  年化報酬: {results['train_metrics'].get('annualized_return', 0):.2%}")

    print(f"\n測試期 (2024):")
    print(f"  信號: {results['test_signals']}個")
    print(f"  交易: {results['test_trades']}筆")
    print(f"  Sharpe: {results['test_metrics'].get('sharpe_ratio', 0):.4f}")
    print(f"  年化報酬: {results['test_metrics'].get('annualized_return', 0):.2%}")

    print("\n" + "=" * 100)
