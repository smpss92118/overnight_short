#!/usr/bin/env python3
"""
因子發現主程式 - IC 分析完整流程

執行步驟:
1. 加載數據和回測結果
2. 生成 100+ 候選因子
3. 計算每個因子的 IC (Information Coefficient)
4. 進行分層分析 (Quintile Analysis)
5. 生成驗證報告
6. 篩選 Top 有效因子
"""

import sys
from pathlib import Path
import argparse
import logging

# 設定路徑
project_root = Path(__file__).parent.parent.parent
src_path = project_root / "src"
sys.path.insert(0, str(src_path))

import pandas as pd
import numpy as np
import json

from utils import DataLoader, prepare_backtest_data
from backtest import Backtester, create_default_cost_model
from analysis.factor_engine import FactorEngine
from analysis.ic_analysis import ICAnalyzer
from analysis.factor_validator import FactorValidator

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)


class FactorDiscovery:
    """因子發現執行器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.data_dir = project_root / "data"
        self.results_dir = project_root / "logs" / "results" / "factor_discovery"
        self.results_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"FactorDiscovery initialized. Results will be saved to {self.results_dir}")

    def run_complete_discovery(self):
        """運行完整的因子發現流程"""
        logger.info("=" * 80)
        logger.info("Starting Factor Discovery Process")
        logger.info("=" * 80)

        # 步驟 1: 加載數據
        logger.info("\n【步驟 1】加載數據...")
        data = self._load_data()

        # 步驟 2: 運行回測獲取 T+1 報酬
        logger.info("\n【步驟 2】運行回測以獲取 T+1 日報酬...")
        trades_df = self._run_backtest(data)

        # 步驟 3: 生成候選因子
        logger.info("\n【步驟 3】生成 100+ 候選因子...")
        factors_df = self._generate_factors(data)

        # 步驟 4: 計算 IC
        logger.info("\n【步驟 4】計算 IC 和分層分析...")
        ic_report = self._calculate_ic(factors_df, trades_df)

        # 步驟 5: 生成驗證報告
        logger.info("\n【步驟 5】生成驗證報告...")
        self._generate_reports(ic_report, factors_df)

        # 步驟 6: 總結和建議
        logger.info("\n【步驟 6】總結與建議...")
        self._print_summary(ic_report)

        logger.info("\n" + "=" * 80)
        logger.info("Factor Discovery Process Completed!")
        logger.info(f"Results saved to {self.results_dir}")
        logger.info("=" * 80)

    def _load_data(self) -> pd.DataFrame:
        """加載和準備數據"""
        loader = DataLoader(str(self.data_dir))
        data = prepare_backtest_data(str(self.data_dir), start_date="2023-01-01", end_date="2025-12-31")

        logger.info(f"Loaded {len(data)} records")
        logger.info(f"Date range: {data['date'].min().date()} to {data['date'].max().date()}")
        logger.info(f"Unique stocks: {data['sid'].nunique()}")

        return data

    def _run_backtest(self, data: pd.DataFrame) -> pd.DataFrame:
        """運行回測以獲取 T+1 報酬"""
        cost_model = create_default_cost_model()
        backtester = Backtester(data, cost_model=cost_model)

        logger.info("Running backtest with turnover threshold 20M...")
        trades_df, daily_returns_df = backtester.run(turnover_threshold=20.0)

        logger.info(f"Backtest completed: {len(trades_df)} trades")

        # 保存交易結果
        trades_path = self.results_dir / "baseline_trades.parquet"
        trades_df.to_parquet(trades_path)
        logger.info(f"Trades saved to {trades_path}")

        return trades_df

    def _generate_factors(self, data: pd.DataFrame) -> pd.DataFrame:
        """生成候選因子"""
        factor_engine = FactorEngine(data)
        factors_df = factor_engine.generate_all_factors()

        # 清洗因子
        factors_df = factor_engine.clean_factors()

        logger.info(f"Generated {len(factors_df.columns) - 5} factors")

        # 保存因子
        factors_path = self.results_dir / "candidate_factors.parquet"
        factors_df.to_parquet(factors_path)
        logger.info(f"Factors saved to {factors_path}")

        # 因子信息
        factor_info = factor_engine.get_factor_info()
        logger.info(f"\nFactor Info:\n{factor_info.head(10)}")

        return factors_df

    def _calculate_ic(self, factors_df: pd.DataFrame, trades_df: pd.DataFrame) -> pd.DataFrame:
        """計算 IC"""
        analyzer = ICAnalyzer(factors_df, trades_df)

        logger.info("Calculating IC for all factors...")
        ic_report = analyzer.generate_ic_report()

        logger.info(f"\nIC Report Summary:")
        logger.info(f"  Total factors: {len(ic_report)}")
        logger.info(f"  Positive IC: {(ic_report['ic'] > 0).sum()}")
        logger.info(f"  Negative IC: {(ic_report['ic'] < 0).sum()}")
        logger.info(f"  Significant (p<0.05): {(ic_report['pvalue'] < 0.05).sum()}")

        # 保存 IC 報告
        ic_path = self.results_dir / "ic_report.parquet"
        ic_report.to_parquet(ic_path)
        logger.info(f"IC report saved to {ic_path}")

        return ic_report

    def _generate_reports(self, ic_report: pd.DataFrame, factors_df: pd.DataFrame):
        """生成詳細報告"""
        validator = FactorValidator(ic_report)

        # 生成驗證報告
        report = validator.generate_validation_report(top_n=20)

        # 保存 JSON 報告
        json_path = self.results_dir / "validation_report.json"
        validator.save_json_report(report, str(json_path))

        # 生成 Markdown 報告
        md_path = self.results_dir / "factor_discovery_report.md"
        validator.generate_markdown_report(report, str(md_path))

        logger.info(f"Reports generated:")
        logger.info(f"  - {json_path}")
        logger.info(f"  - {md_path}")

        # 保存 Top 20 因子清單
        top_factors = validator.filter_by_significance()
        top_20 = top_factors.head(20)

        top_20_path = self.results_dir / "top_20_factors.csv"
        top_20.to_csv(top_20_path, index=False)
        logger.info(f"Top 20 factors saved to {top_20_path}")

    def _print_summary(self, ic_report: pd.DataFrame):
        """打印摘要"""
        logger.info("\n【因子發現摘要】")
        logger.info("-" * 80)

        # Top 10 因子
        top_10 = ic_report.head(10)
        logger.info("\nTop 10 Factors by IC:")
        for idx, row in top_10.iterrows():
            logger.info(f"  {row['factor']:40s} | IC: {row['ic']:8.6f} | P-value: {row['pvalue']:.4f}")

        # IC 統計
        logger.info(f"\nIC Statistics:")
        logger.info(f"  Mean IC: {ic_report['ic'].mean():.6f}")
        logger.info(f"  Median IC: {ic_report['ic'].median():.6f}")
        logger.info(f"  Std Dev: {ic_report['ic'].std():.6f}")
        logger.info(f"  Min: {ic_report['ic'].min():.6f}")
        logger.info(f"  Max: {ic_report['ic'].max():.6f}")

        # 顯著因子
        sig_factors = ic_report[ic_report['pvalue'] < 0.05]
        logger.info(f"\nSignificant Factors (p < 0.05): {len(sig_factors)} / {len(ic_report)}")

        # 按族群統計
        ic_report['group'] = ic_report['factor'].str.split('_').str[0]
        group_stats = ic_report.groupby('group').agg({
            'ic': ['count', 'mean', 'max'],
            'pvalue': lambda x: (x < 0.05).sum(),
        }).round(6)

        logger.info(f"\nFactors by Group:")
        for group in sorted(ic_report['group'].unique()):
            group_data = ic_report[ic_report['group'] == group]
            sig_count = (group_data['pvalue'] < 0.05).sum()
            logger.info(f"  {group:20s}: {len(group_data):3d} factors, "
                       f"Avg IC: {group_data['ic'].mean():.6f}, "
                       f"Significant: {sig_count}")

        logger.info("\n" + "-" * 80)


def main():
    parser = argparse.ArgumentParser(description='Run factor discovery process')
    parser.add_argument('--verbose', action='store_true', help='Verbose logging')
    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    discovery = FactorDiscovery(project_root)
    discovery.run_complete_discovery()


if __name__ == "__main__":
    main()
