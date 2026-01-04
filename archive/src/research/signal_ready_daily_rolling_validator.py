#!/usr/bin/env python3
"""
訊號就緒日度 Rolling 驗證器 - 從開始有訊號的日期開始

特點：
- 不強制預熱期
- 從第一個有足夠訊號的日期開始計算績效
- 動態跳過無訊號的日期
- 使用最優的 10 因子加權組合
"""

import sys
import json
from pathlib import Path
from datetime import datetime, timedelta
import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import logging

sys.path.insert(0, '/Users/sony/ml_stock/dilsy_short/overnight/src')

from analysis.factor_engine_polars import PolarsFactorEngine
from utils.data_loader import prepare_backtest_data
from backtest.backtester_capital_constrained import CapitalConstrainedBacktester

# 配置日誌
logging.basicConfig(
    level=logging.WARNING,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)


class SignalReadyDailyRollingValidator:
    """從開始有訊號的日期開始的日度 Rolling 驗證器"""

    def __init__(self, signal_def: Dict):
        """
        Args:
            signal_def: 最優信號定義 (從 IC/IR 優化產生)
        """
        self.signal_def = signal_def
        self.start_date = pd.Timestamp('2025-06-02')
        self.end_date = pd.Timestamp('2026-01-04')

        self.optimal_factors = signal_def['factors']
        self.factor_weights = signal_def['weights']
        self.percentile_threshold = signal_def['percentile_threshold']

        # 驗證結果
        self.daily_results = []
        self.first_signal_date = None
        self.monthly_results = {}
        self.annual_summary = None

    def run(self) -> pd.DataFrame:
        """執行完整的日度 Rolling 驗證"""
        print("\n" + "=" * 100)
        print("訊號就緒日度 Rolling 驗證器 - 從開始有訊號的日期開始")
        print("=" * 100)

        # Step 1: 加載驗證數據
        verify_data = self._load_verification_data()

        # Step 2: 計算因子
        verify_factors = self._calculate_factors(verify_data)

        # Step 3: 生成交易日列表
        trading_dates = self._get_trading_dates(verify_data)

        # Step 4: 日度迴圈 - 從開始有訊號的日期開始
        print(f"\n📊 執行日度 Rolling 驗證...")
        signal_started = False
        start_idx = 0

        for day_idx, current_date in enumerate(trading_dates, 1):
            signals_count = self._get_signal_count_for_day(current_date, verify_factors)

            if signals_count > 0:
                if not signal_started:
                    self.first_signal_date = current_date
                    signal_started = True
                    start_idx = day_idx
                    print(f"   第一個有訊號日期: {current_date.date()} (交易日 {day_idx}/{len(trading_dates)})")

            if signal_started:
                if day_idx % 50 == 0 or day_idx == start_idx:
                    print(f"   [{day_idx:3d}/{len(trading_dates)}] {current_date.date()} ({signals_count:3d} 訊號)")

                self._process_single_day(current_date, verify_data, verify_factors)
            elif day_idx % 50 == 0:
                print(f"   [{day_idx:3d}/{len(trading_dates)}] {current_date.date()} (無訊號，跳過)")

        # Step 5: 聚合結果
        self._aggregate_results()

        # Step 6: 保存結果
        self._save_results()

        # Step 7: 生成報告
        self._generate_report()

        print("\n" + "=" * 100)
        print("✅ 訊號就緒日度 Rolling 驗證完成！")
        print("=" * 100)

        return pd.DataFrame(self.daily_results)

    def _load_verification_data(self) -> pd.DataFrame:
        """加載驗證數據"""
        print(f"\n1️⃣ 加載驗證數據...")
        print(f"   日期範圍: {self.start_date} ~ {self.end_date}")

        data_dir = '/Users/sony/ml_stock/dilsy_short/data'
        verify_data = prepare_backtest_data(
            data_dir=data_dir,
            start_date=self.start_date.strftime('%Y-%m-%d'),
            end_date=self.end_date.strftime('%Y-%m-%d')
        )

        print(f"   ✓ 已加載 {len(verify_data)} 筆記錄")
        print(f"   日期範圍: {verify_data['date'].min()} ~ {verify_data['date'].max()}")
        print(f"   股票數: {verify_data['sid'].nunique()}")

        return verify_data

    def _calculate_factors(self, data: pd.DataFrame) -> pd.DataFrame:
        """計算驗證期間的因子"""
        print(f"\n2️⃣ 計算驗證期間的因子...")

        engine = PolarsFactorEngine(data)
        factors = engine.generate_all_factors()

        # 合併成交額信息
        factors = factors.merge(
            data[['sid', 'date', 'turnover']],
            on=['sid', 'date'],
            how='left'
        )

        print(f"   ✓ 計算完成")
        print(f"   因子數: {len(self.optimal_factors)}")

        return factors

    def _get_trading_dates(self, data: pd.DataFrame) -> List[pd.Timestamp]:
        """獲取全部交易日列表"""
        trading_dates = sorted(data['date'].unique())
        return [pd.Timestamp(d) for d in trading_dates]

    def _get_signal_count_for_day(self, current_date: pd.Timestamp,
                                  verify_factors: pd.DataFrame) -> int:
        """快速檢查某日期有多少訊號"""
        today_factors = verify_factors[verify_factors['date'] == current_date].copy()

        if len(today_factors) == 0:
            return 0

        # 檢查至少有 50% 因子有效
        valid_count = today_factors[self.optimal_factors].notna().sum(axis=1)
        min_valid = len(self.optimal_factors) * 0.5

        today_factors = today_factors[valid_count >= min_valid]
        if len(today_factors) < 10:
            return 0

        # 計算信號
        signal_scores = np.zeros(len(today_factors))
        for factor_name, weight in self.factor_weights.items():
            if factor_name in today_factors.columns:
                factor_values = today_factors[factor_name].values
                valid_mask = ~np.isnan(factor_values)
                if valid_mask.sum() > 1:
                    mean_val = np.nanmean(factor_values)
                    std_val = np.nanstd(factor_values)
                    if std_val > 0:
                        factor_normalized = np.where(
                            valid_mask,
                            (factor_values - mean_val) / std_val,
                            0
                        )
                        signal_scores += weight * factor_normalized

        today_factors['signal_score'] = signal_scores
        today_factors['signal_rank_pct'] = today_factors['signal_score'].rank(pct=True) * 100

        threshold = 100 - self.percentile_threshold
        signals = today_factors[today_factors['signal_rank_pct'] <= threshold]

        return len(signals)

    def _process_single_day(self, current_date: pd.Timestamp,
                           verify_data: pd.DataFrame,
                           verify_factors: pd.DataFrame):
        """處理單個交易日"""
        try:
            # 提取當日因子數據
            today_factors = verify_factors[verify_factors['date'] == current_date].copy()

            if len(today_factors) == 0:
                return

            # 生成信號
            signals = self._generate_signals_for_day(today_factors)

            if len(signals) == 0:
                # 無有效信號
                self.daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': 0,
                    'num_trades': 0,
                    'win_count': 0,
                    'loss_count': 0,
                    'win_rate': 0.0,
                    'total_pnl': 0.0,
                    'total_pnl_pct': 0.0,
                })
                return

            # 準備回測數據
            backtest_data = verify_data[
                (verify_data['date'] >= current_date) &
                (verify_data['date'] <= current_date + timedelta(days=5))
            ].copy()

            if len(backtest_data) == 0:
                return

            # 執行回測
            backtester = CapitalConstrainedBacktester(
                data_df=backtest_data,
                capital_limit=500_000,  # 50 萬
                min_position_size_shares=1000,  # 1 張
            )

            # 將信號數據合併到回測數據
            signals_copy = signals[['sid']].copy()
            backtest_data = backtest_data.merge(
                signals_copy.assign(final_signal=1),
                on='sid',
                how='left'
            )
            backtest_data['final_signal'] = backtest_data['final_signal'].fillna(0)

            # 使用 run_with_signals 方法
            backtester.data = backtest_data
            backtester.run_with_signals()

            # 從回測器的交易紀錄計算指標
            if len(backtester.trades) == 0:
                metrics = {
                    'cumulative_return': 0.0,
                    'num_trades': 0,
                    'winning_trades': 0,
                    'losing_trades': 0,
                    'win_rate': 0.0,
                }
            else:
                # 從交易紀錄計算指標
                pnl_values = [t.net_return for t in backtester.trades]
                cumulative_return = sum(pnl_values)
                num_trades = len(backtester.trades)
                winning = sum(1 for t in backtester.trades if t.net_return > 0)
                losing = sum(1 for t in backtester.trades if t.net_return < 0)

                metrics = {
                    'cumulative_return': cumulative_return,
                    'num_trades': num_trades,
                    'winning_trades': winning,
                    'losing_trades': losing,
                    'win_rate': winning / num_trades * 100 if num_trades > 0 else 0.0,
                }

            # 記錄結果
            cumulative_return = metrics.get('cumulative_return', 0.0)
            total_pnl = cumulative_return * 500_000

            self.daily_results.append({
                'date': current_date.strftime('%Y-%m-%d'),
                'num_signals': len(signals),
                'num_trades': metrics.get('num_trades', 0),
                'win_count': metrics.get('winning_trades', 0),
                'loss_count': metrics.get('losing_trades', 0),
                'win_rate': metrics.get('win_rate', 0.0),
                'total_pnl': total_pnl,
                'total_pnl_pct': cumulative_return * 100,
            })

        except Exception as e:
            logger.warning(f"處理 {current_date} 時出錯: {e}")
            self.daily_results.append({
                'date': current_date.strftime('%Y-%m-%d'),
                'num_signals': 0,
                'num_trades': 0,
                'win_count': 0,
                'loss_count': 0,
                'win_rate': 0.0,
                'total_pnl': 0.0,
                'total_pnl_pct': 0.0,
            })

    def _generate_signals_for_day(self, today_factors: pd.DataFrame) -> pd.DataFrame:
        """為特定日期生成做空信號"""
        # 檢查至少有 50% 因子有效
        today_factors = today_factors.copy()
        valid_count = today_factors[self.optimal_factors].notna().sum(axis=1)
        min_valid = len(self.optimal_factors) * 0.5

        today_factors = today_factors[valid_count >= min_valid].copy()

        if len(today_factors) < 10:
            return pd.DataFrame()

        # 計算加權信號得分
        signal_scores = np.zeros(len(today_factors))

        for factor_name, weight in self.factor_weights.items():
            if factor_name in today_factors.columns:
                factor_values = today_factors[factor_name].values
                valid_mask = ~np.isnan(factor_values)
                if valid_mask.sum() > 1:
                    mean_val = np.nanmean(factor_values)
                    std_val = np.nanstd(factor_values)
                    if std_val > 0:
                        factor_normalized = np.where(
                            valid_mask,
                            (factor_values - mean_val) / std_val,
                            0
                        )
                        signal_scores += weight * factor_normalized

        today_factors.loc[:, 'signal_score'] = signal_scores
        today_factors['signal_rank_pct'] = today_factors['signal_score'].rank(pct=True) * 100

        threshold = 100 - self.percentile_threshold
        signals = today_factors[today_factors['signal_rank_pct'] <= threshold][
            ['sid', 'name']
        ].copy()

        return signals

    def _aggregate_results(self):
        """聚合日度結果"""
        print(f"\n3️⃣ 聚合結果...")

        df = pd.DataFrame(self.daily_results)
        df['date'] = pd.to_datetime(df['date'])
        df = df[df['num_signals'] > 0]  # 只看有訊號的日期

        if len(df) == 0:
            print(f"   ⚠️ 無有效交易數據")
            self.annual_summary = {
                'start_date': 'N/A',
                'end_date': 'N/A',
                'total_days': 0,
                'total_trades': 0,
                'winning_trades': 0,
                'losing_trades': 0,
                'win_rate': 0.0,
                'total_pnl': 0.0,
                'total_pnl_pct': 0.0,
                'annual_return_pct': 0.0,
                'sharpe_ratio': 0.0,
            }
            return

        df['year_month'] = df['date'].dt.to_period('M')

        # 月度統計
        for period in df['year_month'].unique():
            month_data = df[df['year_month'] == period]

            monthly_stat = {
                'period': str(period),
                'num_days': len(month_data),
                'total_signals': month_data['num_signals'].sum(),
                'total_trades': month_data['num_trades'].sum(),
                'total_wins': month_data['win_count'].sum(),
                'total_losses': month_data['loss_count'].sum(),
                'win_rate': month_data['win_count'].sum() / (month_data['win_count'].sum() + month_data['loss_count'].sum()) * 100
                           if (month_data['win_count'].sum() + month_data['loss_count'].sum()) > 0 else 0,
                'total_pnl_pct': month_data['total_pnl_pct'].sum(),
                'avg_daily_pnl_pct': month_data['total_pnl_pct'].mean(),
            }
            self.monthly_results[str(period)] = monthly_stat

        # 年度匯總
        total_trades = df['num_trades'].sum()
        total_wins = df['win_count'].sum()
        total_losses = df['loss_count'].sum()

        self.annual_summary = {
            'start_date': df['date'].min().strftime('%Y-%m-%d'),
            'end_date': df['date'].max().strftime('%Y-%m-%d'),
            'total_days': len(df),
            'total_trades': int(total_trades),
            'winning_trades': int(total_wins),
            'losing_trades': int(total_losses),
            'win_rate': float(total_wins / total_trades * 100) if total_trades > 0 else 0.0,
            'total_pnl_pct': float(df['total_pnl_pct'].sum()),
            'annual_return_pct': float((df['total_pnl_pct'].sum() / len(df)) * 252 if len(df) > 0 else 0.0),
            'sharpe_ratio': float(self._calculate_sharpe(df['total_pnl_pct'].values)),
        }

        print(f"   ✓ 聚合完成")
        print(f"   有訊號交易日數: {len(df)}")
        print(f"   總交易數: {total_trades}")
        print(f"   勝率: {self.annual_summary['win_rate']:.1f}%")
        print(f"   年化報酬: {self.annual_summary['annual_return_pct']:.2f}%")

    def _calculate_sharpe(self, returns: np.ndarray, risk_free_rate: float = 0.0) -> float:
        """計算 Sharpe 比率"""
        if len(returns) < 2 or np.std(returns) == 0:
            return 0.0

        excess_returns = returns - risk_free_rate
        return np.mean(excess_returns) / np.std(excess_returns) * np.sqrt(252)

    def _save_results(self):
        """保存結果"""
        print(f"\n4️⃣ 保存結果...")

        results_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results')
        results_dir.mkdir(parents=True, exist_ok=True)

        # 日度結果
        daily_csv = results_dir / 'signal_ready_daily_results.csv'
        pd.DataFrame(self.daily_results).to_csv(daily_csv, index=False)
        print(f"   ✓ 日度結果: {daily_csv}")

        # 月度結果
        if self.monthly_results:
            monthly_csv = results_dir / 'signal_ready_monthly_results.csv'
            pd.DataFrame(self.monthly_results.values()).to_csv(monthly_csv, index=False)
            print(f"   ✓ 月度結果: {monthly_csv}")

        # 年度匯總
        annual_file = results_dir / 'signal_ready_annual_summary.json'
        with open(annual_file, 'w', encoding='utf-8') as f:
            json.dump(self.annual_summary, f, indent=2, ensure_ascii=False)
        print(f"   ✓ 年度匯總: {annual_file}")

    def _generate_report(self):
        """生成報告"""
        print(f"\n5️⃣ 生成報告...")

        report_lines = [
            "=" * 100,
            "訊號就緒日度 Rolling 驗證 - 最終報告",
            "=" * 100,
            "",
            "【驗證配置】",
            f"  原始日期範圍: {self.start_date} ~ {self.end_date}",
            f"  第一個有訊號: {self.first_signal_date}",
            f"  信號類型: {self.signal_def['signal_name']}",
            f"  因子數: {len(self.optimal_factors)}",
            "",
            "【績效指標】",
            f"  驗證天數: {self.annual_summary.get('total_days', 0)}",
            f"  總交易數: {self.annual_summary.get('total_trades', 0)}",
            f"  獲利交易: {self.annual_summary.get('winning_trades', 0)} ({self.annual_summary.get('win_rate', 0):.1f}%)",
            f"  虧損交易: {self.annual_summary.get('losing_trades', 0)}",
            f"  總報酬率: {self.annual_summary.get('total_pnl_pct', 0):.2f}%",
            f"  年化報酬: {self.annual_summary.get('annual_return_pct', 0):.2f}%",
            f"  Sharpe 比率: {self.annual_summary.get('sharpe_ratio', 0):.2f}",
            "",
        ]

        # 月度績效排名
        if self.monthly_results:
            report_lines.append("【月度績效排名 (前 5)】")
            sorted_months = sorted(
                self.monthly_results.items(),
                key=lambda x: x[1]['total_pnl_pct'],
                reverse=True
            )
            for idx, (period, stat) in enumerate(sorted_months[:5], 1):
                report_lines.append(
                    f"  {idx}. {period:10s}: {stat['total_pnl_pct']:7.2f}% "
                    f"({stat['total_trades']:3d} 筆交易, 勝率 {stat['win_rate']:5.1f}%)"
                )
            report_lines.append("")

        report_lines.extend([
            "【使用的因子】",
        ])
        for idx, factor in enumerate(self.optimal_factors, 1):
            weight = self.factor_weights.get(factor, 0.0)
            report_lines.append(f"  {idx:2d}. {factor:40s} (權重={weight:.4f})")

        report_lines.extend([
            "",
            "【與 Phase 5 Walk-Forward 的對比】",
            "  Phase 5 (Walk-Forward):",
            "    - 年化報酬: +122.68%",
            "    - Sharpe 比率: 2.17",
            "    - 勝率: 54.0%",
            "    - 總交易數: 250",
            "",
            "  本次訊號就緒 Daily Rolling:",
            f"    - 年化報酬: {self.annual_summary.get('annual_return_pct', 0):.2f}%",
            f"    - Sharpe 比率: {self.annual_summary.get('sharpe_ratio', 0):.2f}",
            f"    - 勝率: {self.annual_summary.get('win_rate', 0):.1f}%",
            f"    - 總交易數: {self.annual_summary.get('total_trades', 0)}",
            "",
            "=" * 100,
        ])

        report_text = "\n".join(report_lines)

        report_file = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results') / 'signal_ready_daily_rolling_report.txt'
        with open(report_file, 'w', encoding='utf-8') as f:
            f.write(report_text)

        print(report_text)
        print(f"\n   ✓ 報告已保存: {report_file}")


def main():
    """主程式"""
    # 加載最優信號定義
    signal_file = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results') / 'optimal_signal_definition.json'

    with open(signal_file) as f:
        signal_def = json.load(f)

    # 執行驗證
    validator = SignalReadyDailyRollingValidator(signal_def)
    results_df = validator.run()

    return results_df


if __name__ == '__main__':
    main()
