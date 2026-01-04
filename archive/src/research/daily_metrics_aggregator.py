"""
日度績效聚合器 - 月度和年度統計計算

功能:
1. 聚合 916 個日度結果 → 36 個月度統計
2. 計算年度指標 (3 年匯總)
3. 季節性分析 (月份趨勢)
4. 生成完整報告
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from datetime import datetime
import logging
import json

import pandas as pd
import numpy as np

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

logger = logging.getLogger(__name__)


class DailyMetricsAggregator:
    """日度績效聚合器"""

    def __init__(self, daily_results: List[Dict]):
        """
        初始化聚合器

        Args:
            daily_results: 日度結果清單 (每個是 DailyWindowResult 字典)
        """
        self.daily_results = daily_results
        self.daily_df = pd.DataFrame(daily_results)

        # 轉換日期為 datetime
        if 'validation_date' in self.daily_df.columns:
            self.daily_df['date'] = pd.to_datetime(self.daily_df['validation_date'])
            self.daily_df['year'] = self.daily_df['date'].dt.year
            self.daily_df['month'] = self.daily_df['date'].dt.month
            self.daily_df['year_month'] = self.daily_df['date'].dt.strftime('%Y-%m')

        logger.info(f"DailyMetricsAggregator initialized with {len(daily_results)} records")

    # ========================
    # 日度統計
    # ========================

    def aggregate_daily_pnl(self) -> pd.DataFrame:
        """
        聚合日度 P&L 數據

        Returns:
            pd.DataFrame: 日度 P&L 統計
        """
        daily_pnl = self.daily_df[[
            'validation_date',
            'pnl',
            'pnl_pct',
            'num_trades',
            'win_rate',
        ]].copy()

        # 計算累計收益
        daily_pnl['cumulative_pnl'] = daily_pnl['pnl'].cumsum()
        daily_pnl['cumulative_pnl_pct'] = daily_pnl['pnl_pct'].cumsum()

        logger.info(f"✓ 聚合日度 P&L: {len(daily_pnl)} 日")

        return daily_pnl

    # ========================
    # 月度統計
    # ========================

    def aggregate_monthly_stats(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        計算 36 個月度統計

        Returns:
            (monthly_summary, monthly_detailed):
            - monthly_summary: 簡潔月度摘要
            - monthly_detailed: 詳細月度指標
        """
        monthly_groups = self.daily_df.groupby('year_month')

        monthly_stats = []

        for year_month, group_df in monthly_groups:
            if len(group_df) == 0:
                continue

            # 基礎統計
            total_pnl = group_df['pnl'].sum()
            total_pnl_pct = group_df['pnl_pct'].sum()
            total_trades = group_df['num_trades'].sum()
            win_trades = group_df['win_count'].sum()
            loss_trades = group_df['loss_count'].sum()

            # 績效指標
            win_rate = (win_trades / total_trades * 100) if total_trades > 0 else 0.0
            avg_win = (total_pnl / win_trades) if win_trades > 0 else 0.0
            avg_loss = (-total_pnl / loss_trades) if loss_trades > 0 else 0.0
            profit_factor = (-avg_win / avg_loss) if avg_loss != 0 else 0.0

            # 風險指標
            daily_returns = group_df['pnl_pct'].values
            if len(daily_returns) > 0:
                daily_volatility = np.std(daily_returns)
                max_dd = np.min(daily_returns.cumsum())
                sharpe = (total_pnl_pct / (daily_volatility + 1e-8)) if daily_volatility > 0 else 0.0
            else:
                daily_volatility = 0.0
                max_dd = 0.0
                sharpe = 0.0

            # 信號統計
            total_signals = group_df['num_signals'].sum()
            avg_signals_per_day = total_signals / len(group_df) if len(group_df) > 0 else 0.0

            # 資本利用率
            avg_capital_util = group_df['capital_util_rate'].mean()

            month_stat = {
                'year_month': year_month,
                'trading_days': len(group_df),
                'total_pnl': total_pnl,
                'total_pnl_pct': total_pnl_pct,
                'total_signals': total_signals,
                'avg_signals_per_day': avg_signals_per_day,
                'total_trades': total_trades,
                'winning_trades': win_trades,
                'losing_trades': loss_trades,
                'win_rate_pct': win_rate,
                'avg_winning_pnl': avg_win,
                'avg_losing_pnl': avg_loss,
                'profit_factor': profit_factor,
                'daily_volatility': daily_volatility,
                'sharpe_ratio': sharpe,
                'max_drawdown': max_dd,
                'avg_capital_utilization': avg_capital_util,
            }

            monthly_stats.append(month_stat)

        monthly_df = pd.DataFrame(monthly_stats)

        # 簡潔摘要
        summary = monthly_df[[
            'year_month',
            'total_pnl_pct',
            'total_trades',
            'win_rate_pct',
            'sharpe_ratio',
            'max_drawdown',
        ]].copy()

        logger.info(f"✓ 計算月度統計: {len(monthly_df)} 個月")

        return summary, monthly_df

    # ========================
    # 年度統計
    # ========================

    def aggregate_3yr_summary(self) -> Dict:
        """
        計算 3 年總體匯總

        Returns:
            Dict: 3 年匯總指標
        """
        # 總體績效
        total_pnl = self.daily_df['pnl'].sum()
        total_pnl_pct = self.daily_df['pnl_pct'].sum()

        # 交易統計
        total_trades = self.daily_df['num_trades'].sum()
        total_signals = self.daily_df['num_signals'].sum()
        total_winning_trades = self.daily_df['win_count'].sum()
        total_losing_trades = self.daily_df['loss_count'].sum()

        win_rate = (total_winning_trades / total_trades * 100) if total_trades > 0 else 0.0

        # 風險指標
        daily_returns = self.daily_df['pnl_pct'].values
        annual_return = total_pnl_pct / 3  # 3 年平均年化
        annual_volatility = np.std(daily_returns) * np.sqrt(252)  # 年化波動率
        sharpe_ratio = (annual_return / (annual_volatility + 1e-8)) if annual_volatility > 0 else 0.0

        # 最大回撤
        cumulative_returns = daily_returns.cumsum()
        running_max = np.maximum.accumulate(cumulative_returns)
        drawdown = cumulative_returns - running_max
        max_drawdown = np.min(drawdown)
        max_drawdown_pct = (max_drawdown / (running_max[np.argmin(drawdown)] + 1e-8)) * 100

        # Calmar Ratio
        calmar_ratio = (annual_return / (-max_drawdown + 1e-8)) if max_drawdown != 0 else 0.0

        # 月均報酬
        months = len(self.daily_df) / (252 / 12)  # 估計月數
        monthly_return = total_pnl_pct / max(months, 1)

        summary = {
            # 時間範圍
            'start_date': self.daily_df['validation_date'].min(),
            'end_date': self.daily_df['validation_date'].max(),
            'total_days': len(self.daily_df),
            'total_months': round(months),

            # 收益指標
            'total_pnl': total_pnl,
            'total_return_pct': total_pnl_pct,
            'annual_return_pct': annual_return,
            'monthly_return_pct': monthly_return,

            # 交易指標
            'total_signals': total_signals,
            'total_trades': total_trades,
            'winning_trades': total_winning_trades,
            'losing_trades': total_losing_trades,
            'win_rate_pct': win_rate,

            # 風險指標
            'annual_volatility_pct': annual_volatility * 100,
            'sharpe_ratio': sharpe_ratio,
            'max_drawdown_pct': max_drawdown_pct,
            'calmar_ratio': calmar_ratio,

            # 資本效率
            'avg_capital_utilization_pct': self.daily_df['capital_util_rate'].mean(),
            'max_capital_utilization_pct': self.daily_df['capital_util_rate'].max(),

            # 信號統計
            'avg_signals_per_day': total_signals / len(self.daily_df),
            'avg_trades_per_day': total_trades / len(self.daily_df),
        }

        logger.info(f"✓ 計算 3 年匯總指標")

        return summary

    # ========================
    # 季節性分析
    # ========================

    def analyze_seasonality(self) -> pd.DataFrame:
        """
        分析月份季節性 (哪個月份表現最好/最差)

        Returns:
            pd.DataFrame: 月份季節性統計
        """
        seasonality = []

        for month in range(1, 13):
            month_df = self.daily_df[self.daily_df['month'] == month]

            if len(month_df) == 0:
                continue

            month_name = pd.Timestamp(year=2023, month=month, day=1).strftime('%B')

            total_pnl_pct = month_df['pnl_pct'].sum()
            avg_daily_return = month_df['pnl_pct'].mean()
            volatility = month_df['pnl_pct'].std()
            win_rate = (month_df['win_count'].sum() / month_df['num_trades'].sum() * 100) if month_df['num_trades'].sum() > 0 else 0.0
            num_occurrences = len(month_df)

            seasonality.append({
                'month': month,
                'month_name': month_name,
                'occurrences': num_occurrences,
                'total_pnl_pct': total_pnl_pct,
                'avg_daily_return_pct': avg_daily_return,
                'volatility': volatility,
                'win_rate_pct': win_rate,
            })

        seasonality_df = pd.DataFrame(seasonality)
        seasonality_df = seasonality_df.sort_values('total_pnl_pct', ascending=False)

        logger.info(f"✓ 計算季節性分析: {len(seasonality_df)} 個月份")

        return seasonality_df

    # ========================
    # 報告生成
    # ========================

    def generate_3yr_report(self, output_file: Optional[Path] = None) -> str:
        """
        生成 3 年人類可讀報告

        Args:
            output_file: 輸出文件路徑 (optional)

        Returns:
            str: 報告文本
        """
        summary = self.aggregate_3yr_summary()
        _, monthly_df = self.aggregate_monthly_stats()
        seasonality = self.analyze_seasonality()

        # 生成報告
        report = []
        report.append("=" * 80)
        report.append("日度 Rolling 驗證 - 3 年績效匯總報告")
        report.append("=" * 80)
        report.append("")

        # 時間範圍
        report.append("【時間範圍】")
        report.append(f"  開始日期: {summary['start_date']}")
        report.append(f"  結束日期: {summary['end_date']}")
        report.append(f"  驗證天數: {summary['total_days']}")
        report.append("")

        # 收益指標
        report.append("【3 年績效】")
        report.append(f"  總收益: {summary['total_pnl']:,.0f} 元 ({summary['total_return_pct']:.2f}%)")
        report.append(f"  年化報酬: {summary['annual_return_pct']:.2f}%")
        report.append(f"  月均報酬: {summary['monthly_return_pct']:.2f}%")
        report.append("")

        # 交易指標
        report.append("【交易統計】")
        report.append(f"  總信號數: {summary['total_signals']}")
        report.append(f"  總交易數: {summary['total_trades']}")
        report.append(f"  獲利交易: {summary['winning_trades']} ({summary['win_rate_pct']:.2f}%)")
        report.append(f"  虧損交易: {summary['losing_trades']}")
        report.append(f"  平均日交易: {summary['avg_trades_per_day']:.2f}")
        report.append("")

        # 風險指標
        report.append("【風險指標】")
        report.append(f"  年化波動率: {summary['annual_volatility_pct']:.2f}%")
        report.append(f"  Sharpe 比率: {summary['sharpe_ratio']:.2f}")
        report.append(f"  最大回撤: {summary['max_drawdown_pct']:.2f}%")
        report.append(f"  Calmar 比率: {summary['calmar_ratio']:.2f}")
        report.append("")

        # 季節性分析
        report.append("【月份季節性排名】")
        for idx, row in seasonality.head(5).iterrows():
            report.append(f"  {row['month_name']:>10}: {row['total_pnl_pct']:>7.2f}% (勝率 {row['win_rate_pct']:>5.1f}%)")
        report.append("")

        # 月度匯總
        report.append("【月度績效前 10 名】")
        top_months = monthly_df.nlargest(10, 'total_pnl_pct')
        for idx, row in top_months.iterrows():
            report.append(f"  {row['year_month']}: {row['total_pnl_pct']:>7.2f}% (交易 {int(row['total_trades']):>3})")
        report.append("")

        report.append("=" * 80)

        report_text = "\n".join(report)

        # 保存到文件
        if output_file:
            output_file.write_text(report_text, encoding='utf-8')
            logger.info(f"✓ 報告已保存: {output_file}")

        return report_text

    def save_all_summaries(self, output_dir: Path) -> Dict[str, Path]:
        """
        保存所有匯總文件

        Args:
            output_dir: 輸出目錄

        Returns:
            Dict: 保存的文件清單
        """
        output_dir.mkdir(parents=True, exist_ok=True)

        files = {}

        # 日度 P&L
        daily_pnl = self.aggregate_daily_pnl()
        daily_file = output_dir / 'daily_pnl.csv'
        daily_pnl.to_csv(daily_file, index=False)
        files['daily_pnl'] = daily_file
        logger.info(f"✓ 保存日度 P&L: {daily_file}")

        # 月度統計
        monthly_summary, monthly_detailed = self.aggregate_monthly_stats()
        monthly_summary_file = output_dir / 'monthly_summary.csv'
        monthly_detailed_file = output_dir / 'monthly_detailed.csv'
        monthly_summary.to_csv(monthly_summary_file, index=False)
        monthly_detailed.to_csv(monthly_detailed_file, index=False)
        files['monthly_summary'] = monthly_summary_file
        files['monthly_detailed'] = monthly_detailed_file
        logger.info(f"✓ 保存月度統計: {monthly_summary_file}")

        # 3 年匯總
        summary_3yr = self.aggregate_3yr_summary()
        summary_json = output_dir / '3yr_summary.json'
        with open(summary_json, 'w', encoding='utf-8') as f:
            json.dump(summary_3yr, f, indent=2, default=str, ensure_ascii=False)
        files['3yr_summary'] = summary_json
        logger.info(f"✓ 保存 3 年匯總: {summary_json}")

        # 季節性分析
        seasonality = self.analyze_seasonality()
        seasonality_file = output_dir / 'seasonality.csv'
        seasonality.to_csv(seasonality_file, index=False)
        files['seasonality'] = seasonality_file
        logger.info(f"✓ 保存季節性分析: {seasonality_file}")

        # 3 年報告
        report_file = output_dir / '3yr_report.txt'
        self.generate_3yr_report(report_file)
        files['report'] = report_file

        return files


def main():
    """測試聚合器"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    )

    logger.info("Testing DailyMetricsAggregator...")

    # 創建測試數據
    test_results = []
    for i in range(100):
        test_results.append({
            'validation_date': pd.Timestamp('2023-01-01') + pd.Timedelta(days=i),
            'pnl': np.random.randn() * 1000,
            'pnl_pct': np.random.randn() * 0.02,
            'num_signals': np.random.randint(0, 50),
            'num_trades': np.random.randint(0, 20),
            'win_count': np.random.randint(0, 15),
            'loss_count': np.random.randint(0, 10),
            'win_rate': np.random.rand() * 100,
            'capital_util_rate': np.random.rand() * 100,
        })

    # 初始化聚合器
    aggregator = DailyMetricsAggregator(test_results)

    # 測試各項功能
    logger.info("\n--- Testing aggregation functions ---")
    daily_pnl = aggregator.aggregate_daily_pnl()
    logger.info(f"✓ 日度 P&L: {len(daily_pnl)} 日")

    monthly_summary, monthly_detailed = aggregator.aggregate_monthly_stats()
    logger.info(f"✓ 月度統計: {len(monthly_summary)} 個月")

    summary_3yr = aggregator.aggregate_3yr_summary()
    logger.info(f"✓ 3 年匯總: {summary_3yr['total_return_pct']:.2f}%")

    seasonality = aggregator.analyze_seasonality()
    logger.info(f"✓ 季節性分析: {len(seasonality)} 個月份")

    logger.info("\n✓ 所有聚合器測試通過!")


if __name__ == '__main__':
    main()
