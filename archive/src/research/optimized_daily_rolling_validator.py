#!/usr/bin/env python3
"""
優化版日度 Rolling 驗證器 - 使用單一最優信號

與之前不同：
- 之前: 每天都訓練新的 6 個月滾動窗口因子排名 (544 個窗口)
- 現在: 使用單一固定的最優信號，每天應用並回測 (216 天)

好處：
1. 訓練/驗證完全分離
2. 計算量大幅降低
3. 避免過度擬合問題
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
from backtest.metrics import PerformanceMetrics

# 配置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)


class OptimizedDailyRollingValidator:
    """使用單一最優信號的日度 Rolling 驗證器"""

    def __init__(self, signal_def: Dict):
        """
        Args:
            signal_def: 最優信號定義 (從 IC/IR 優化產生)
        """
        self.signal_def = signal_def
        self.warmup_days = 30  # 需要 30 天的預熱期來計算 20-day rolling 因子
        self.verification_start = pd.Timestamp('2025-07-02')  # 經過 30 天預熱
        self.verification_end = pd.Timestamp('2026-01-04')

        self.optimal_factors = signal_def['factors']
        self.factor_weights = signal_def['weights']
        self.percentile_threshold = signal_def['percentile_threshold']

        # 驗證結果
        self.daily_results = []
        self.monthly_results = {}
        self.annual_summary = None

    def run(self) -> pd.DataFrame:
        """執行完整的優化日度 Rolling 驗證"""
        print("\n" + "=" * 100)
        print("優化版日度 Rolling 驗證器 - 使用單一最優信號")
        print("=" * 100)

        # Step 1: 加載驗證數據
        verify_data = self._load_verification_data()

        # Step 2: 計算因子
        verify_factors = self._calculate_factors(verify_data)

        # Step 3: 生成交易日列表
        trading_dates = self._get_trading_dates(verify_data)

        # Step 4: 日度迴圈
        print(f"\n📊 執行日度 Rolling 驗證 ({len(trading_dates)} 個交易日)...")
        for day_idx, current_date in enumerate(trading_dates, 1):
            if day_idx % 50 == 0 or day_idx == 1:
                print(f"   [{day_idx:3d}/{len(trading_dates)}] {current_date.date()}")

            self._process_single_day(current_date, verify_data, verify_factors)

        # Step 5: 聚合結果
        self._aggregate_results()

        # Step 6: 保存結果
        self._save_results()

        # Step 7: 生成報告
        self._generate_report()

        print("\n" + "=" * 100)
        print("✅ 優化日度 Rolling 驗證完成！")
        print("=" * 100)

        return pd.DataFrame(self.daily_results)

    def _load_verification_data(self) -> pd.DataFrame:
        """加載驗證數據 (包括預熱期)"""
        print(f"\n1️⃣ 加載驗證數據...")

        warmup_start = self.verification_start - timedelta(days=self.warmup_days)
        print(f"   預熱期: {warmup_start} ~ {self.verification_start}")
        print(f"   驗證期: {self.verification_start} ~ {self.verification_end}")

        data_dir = '/Users/sony/ml_stock/dilsy_short/data'
        verify_data = prepare_backtest_data(
            data_dir=data_dir,
            start_date=warmup_start.strftime('%Y-%m-%d'),
            end_date=self.verification_end.strftime('%Y-%m-%d')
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

        # 合併成交額信息（用於後續篩選）
        factors = factors.merge(
            data[['sid', 'date', 'turnover']],
            on=['sid', 'date'],
            how='left'
        )

        print(f"   ✓ 計算完成")
        print(f"   因子數: {len(self.optimal_factors)}")

        return factors

    def _get_trading_dates(self, data: pd.DataFrame) -> List[pd.Timestamp]:
        """獲取驗證期間（不含預熱期）的交易日列表"""
        trading_dates = sorted(data[data['date'] >= self.verification_start]['date'].unique())
        return [pd.Timestamp(d) for d in trading_dates]

    def _process_single_day(self, current_date: pd.Timestamp,
                           verify_data: pd.DataFrame,
                           verify_factors: pd.DataFrame):
        """處理單個交易日"""
        try:
            # Step 1: 提取當日因子數據
            today_factors = verify_factors[verify_factors['date'] == current_date].copy()

            if len(today_factors) == 0:
                return

            # Step 2: 生成信號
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
                    'avg_pnl_per_trade': 0.0,
                })
                return

            # Step 3: 準備回測數據
            # 取當日及隔日的價格數據
            backtest_data = verify_data[
                (verify_data['date'] >= current_date) &
                (verify_data['date'] <= current_date + timedelta(days=5))
            ].copy()

            # Step 4: 執行回測
            backtester = CapitalConstrainedBacktester(
                data_df=backtest_data,
                capital_limit=500_000,  # 50 萬
                min_position_size_shares=1000,  # 1 張
            )

            # 創建信號 DataFrame
            signals_df = signals[['sid']].copy()
            signals_df['signal_date'] = current_date
            signals_df['entry_type'] = 'short'

            metrics = backtester.run_with_signals(signals_df)

            # Step 5: 記錄結果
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
                'avg_pnl_per_trade': metrics.get('avg_trade_return', 0.0) * 100 if metrics.get('num_trades', 0) > 0 else 0.0,
            })

        except Exception as e:
            logger.warning(f"Error processing day {current_date}: {e}")
            self.daily_results.append({
                'date': current_date.strftime('%Y-%m-%d'),
                'num_signals': 0,
                'num_trades': 0,
                'win_count': 0,
                'loss_count': 0,
                'win_rate': 0.0,
                'total_pnl': 0.0,
                'total_pnl_pct': 0.0,
                'avg_pnl_per_trade': 0.0,
            })

    def _generate_signals_for_day(self, today_factors: pd.DataFrame) -> pd.DataFrame:
        """為特定日期生成做空信號"""
        # 檢查至少有 50% 的因子有效數據
        today_factors_clean = today_factors.copy()

        # 計算每行有多少個因子有效
        valid_count = today_factors_clean[self.optimal_factors].notna().sum(axis=1)
        min_valid_factors = len(self.optimal_factors) * 0.5  # 至少 50% 因子有效

        today_factors_clean = today_factors_clean[valid_count >= min_valid_factors].copy()

        if len(today_factors_clean) < 10:
            return pd.DataFrame()

        # 計算加權信號得分 (使用 nanmean 處理 NaN)
        signal_scores = np.zeros(len(today_factors_clean))

        for factor_name, weight in self.factor_weights.items():
            if factor_name in today_factors_clean.columns:
                factor_values = today_factors_clean[factor_name].values
                # 移除 NaN 計算統計
                valid_mask = ~np.isnan(factor_values)
                if valid_mask.sum() > 1:
                    # 標準化
                    mean_val = np.nanmean(factor_values)
                    std_val = np.nanstd(factor_values)
                    if std_val > 0:
                        factor_normalized = np.where(
                            valid_mask,
                            (factor_values - mean_val) / (std_val + 1e-8),
                            0
                        )
                    else:
                        factor_normalized = np.zeros_like(factor_values)
                    signal_scores += weight * factor_normalized

        today_factors_clean['signal_score'] = signal_scores

        # 按信號得分排名 (取排名最低的做空)
        today_factors_clean['signal_rank_pct'] = today_factors_clean['signal_score'].rank(pct=True) * 100

        # 篩選：取排名最低的 20% (做空訊號最強的股票)
        threshold = 100 - self.percentile_threshold
        signals = today_factors_clean[today_factors_clean['signal_rank_pct'] <= threshold][
            ['sid', 'name', 'signal_score', 'signal_rank_pct']
        ].copy()

        # 額外篩選條件：成交額 >= 1000 萬
        if 'turnover' in today_factors_clean.columns:
            signals = signals.merge(
                today_factors_clean[['sid', 'turnover']],
                on='sid',
                how='left'
            )
            signals = signals[signals['turnover'] >= 10].copy()  # >= 1000 萬

        return signals[['sid', 'name', 'signal_score', 'signal_rank_pct']].copy()

    def _aggregate_results(self):
        """聚合日度結果成月度統計"""
        print(f"\n3️⃣ 聚合結果...")

        df = pd.DataFrame(self.daily_results)
        df['date'] = pd.to_datetime(df['date'])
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
                'total_pnl': month_data['total_pnl'].sum(),
                'total_pnl_pct': month_data['total_pnl_pct'].sum(),
                'avg_daily_pnl_pct': month_data['total_pnl_pct'].mean(),
            }
            self.monthly_results[str(period)] = monthly_stat

        # 3 年總結
        total_trades = df['num_trades'].sum()
        total_wins = df['win_count'].sum()
        total_losses = df['loss_count'].sum()

        self.annual_summary = {
            'start_date': df['date'].min().strftime('%Y-%m-%d'),
            'end_date': df['date'].max().strftime('%Y-%m-%d'),
            'total_days': len(df),
            'total_signals': df['num_signals'].sum(),
            'total_trades': total_trades,
            'winning_trades': total_wins,
            'losing_trades': total_losses,
            'win_rate': total_wins / total_trades * 100 if total_trades > 0 else 0,
            'total_pnl': df['total_pnl'].sum(),
            'total_pnl_pct': df['total_pnl_pct'].sum(),
            'annual_return_pct': (df['total_pnl_pct'].sum() / len(df)) * 252,  # 年化
            'sharpe_ratio': self._calculate_sharpe(df['total_pnl_pct'].values),
        }

        print(f"   ✓ 聚合完成")
        print(f"   交易日數: {len(df)}")
        print(f"   總交易數: {total_trades}")
        print(f"   勝率: {self.annual_summary['win_rate']:.1f}%")

    def _calculate_sharpe(self, returns: np.ndarray, risk_free_rate: float = 0.0) -> float:
        """計算 Sharpe 比率"""
        if len(returns) < 2:
            return 0.0

        excess_returns = returns - risk_free_rate
        if np.std(excess_returns) == 0:
            return 0.0

        return np.mean(excess_returns) / np.std(excess_returns) * np.sqrt(252)

    def _save_results(self):
        """保存結果"""
        print(f"\n4️⃣ 保存結果...")

        results_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results')
        results_dir.mkdir(parents=True, exist_ok=True)

        # 日度結果
        daily_csv = results_dir / 'optimized_daily_results.csv'
        pd.DataFrame(self.daily_results).to_csv(daily_csv, index=False)
        print(f"   ✓ 日度結果: {daily_csv}")

        # 月度結果
        monthly_csv = results_dir / 'optimized_monthly_results.csv'
        pd.DataFrame(self.monthly_results.values()).to_csv(monthly_csv, index=False)
        print(f"   ✓ 月度結果: {monthly_csv}")

        # 年度匯總 - 轉換 numpy 類型
        annual_summary_serializable = {
            k: float(v) if isinstance(v, (np.integer, np.floating)) else v
            for k, v in self.annual_summary.items()
        }

        annual_file = results_dir / 'optimized_annual_summary.json'
        with open(annual_file, 'w', encoding='utf-8') as f:
            json.dump(annual_summary_serializable, f, indent=2, ensure_ascii=False)
        print(f"   ✓ 年度匯總: {annual_file}")

    def _generate_report(self):
        """生成報告"""
        print(f"\n5️⃣ 生成報告...")

        report_lines = [
            "=" * 100,
            "優化版日度 Rolling 驗證 - 最終報告",
            "=" * 100,
            "",
            "【驗證配置】",
            f"  時間範圍: {self.annual_summary['start_date']} ~ {self.annual_summary['end_date']}",
            f"  驗證天數: {self.annual_summary['total_days']}",
            f"  信號類型: {self.signal_def['signal_name']}",
            f"  因子數: {len(self.optimal_factors)}",
            "",
            "【績效指標】",
            f"  總交易數: {self.annual_summary['total_trades']}",
            f"  獲利交易: {self.annual_summary['winning_trades']} ({self.annual_summary['win_rate']:.1f}%)",
            f"  虧損交易: {self.annual_summary['losing_trades']}",
            f"  總損益: {self.annual_summary['total_pnl']:,.0f} 元",
            f"  總報酬率: {self.annual_summary['total_pnl_pct']:.2f}%",
            f"  年化報酬: {self.annual_summary['annual_return_pct']:.2f}%",
            f"  Sharpe 比率: {self.annual_summary['sharpe_ratio']:.2f}",
            "",
            "【月度績效排名 (前 5)】",
        ]

        # 按總 PnL% 排序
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

        report_lines.extend([
            "",
            "【使用的因子】",
        ])

        for idx, factor in enumerate(self.optimal_factors, 1):
            weight = self.factor_weights.get(factor, 0.0)
            report_lines.append(f"  {idx:2d}. {factor:30s} (權重={weight:.4f})")

        report_lines.extend([
            "",
            "【與 Phase 5 Walk-Forward 的對比】",
            "  Phase 5 (Walk-Forward):",
            "    - 年化報酬: +122.68%",
            "    - Sharpe 比率: 2.17",
            "    - 勝率: 54.0%",
            "    - 總交易數: 250",
            "",
            "  本次優化 Daily Rolling:",
            f"    - 年化報酬: {self.annual_summary['annual_return_pct']:.2f}%",
            f"    - Sharpe 比率: {self.annual_summary['sharpe_ratio']:.2f}",
            f"    - 勝率: {self.annual_summary['win_rate']:.1f}%",
            f"    - 總交易數: {self.annual_summary['total_trades']}",
            "",
            "=" * 100,
        ])

        report_text = "\n".join(report_lines)

        report_file = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results') / 'optimized_daily_rolling_report.txt'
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
    validator = OptimizedDailyRollingValidator(signal_def)
    results_df = validator.run()

    return results_df


if __name__ == '__main__':
    main()
