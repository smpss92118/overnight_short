#!/usr/bin/env python3
"""
日度 Rolling 驗證器 - 基於 Phase 5 成功方案

架構特點:
1. 56 個因子（52 基礎 + 4 Top 新因子）
2. 每日滾動窗口：6 個月訓練 + 1 日驗證
3. 動態 IC 加權（每個窗口重新計算）
4. 自動適應市場體制變化
5. 每日生成做空信號並回測

執行邏輯:
  初始化 (2023-01-03):
    ├─ 加載前 6 個月訓練數據 (2022-07-03 ~ 2023-01-02)
    ├─ 計算 56 因子 + IC 加權
    ├─ 為 2023-01-03 生成信號
    └─ 回測並記錄績效
       ↓
  日度滾動 (2023-01-04 ~ 2025-12-31, ~1000 日):
    ├─ 移除最舊 1 日，新增 1 日
    ├─ 重新計算 IC 和動態權重
    ├─ 為當日生成信號
    ├─ 執行當日回測
    └─ 記錄日度績效
       ↓
  聚合統計:
    ├─ 日度明細
    ├─ 月度統計
    └─ 年度匯總
"""

import sys
import json
from pathlib import Path
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta
import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
import logging

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.data_loader import prepare_backtest_data
from analysis.factor_engine import FactorEngine
from backtest.backtester_capital_constrained import CapitalConstrainedBacktester
from backtest.metrics import PerformanceMetrics

# 配置日誌
logging.basicConfig(
    level=logging.WARNING,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)


class DailyRollingValidatorPhase5:
    """基於 Phase 5 的日度 Rolling 驗證器"""

    def __init__(self):
        """初始化驗證器"""
        # Phase 5 的 Top 4 新因子
        self.top4_new_factors = [
            'physics_angular_momentum',
            'physics_force_20d',
            'advanced_stats_skewness_20d',
            'advanced_stats_kurtosis_20d',
        ]

        # 回測配置
        self.capital_limit = 500_000  # 50 萬
        self.min_position_size = 1000  # 1 張
        self.min_turnover = 10_000_000  # 成交值 >= 1000 萬
        self.percentile_threshold = 80  # 選擇 Bottom 20% 做空

        # 驗證期間
        self.train_days = 180  # 6 個月
        self.start_date = pd.Timestamp('2023-01-03')
        self.end_date = pd.Timestamp('2025-12-31')

        # 結果存儲
        self.daily_results = []
        self.monthly_results = {}

    def get_all_trading_dates(self) -> List[pd.Timestamp]:
        """獲取完整交易日列表"""
        print(f"\n1️⃣ 加載交易日曆...")

        # 加載完整數據獲取交易日
        full_data = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date='2022-07-01',
            end_date='2025-12-31'
        )

        trading_dates = sorted(full_data['date'].unique())
        trading_dates = [pd.Timestamp(d) for d in trading_dates]

        print(f"   ✓ 共 {len(trading_dates)} 個交易日")
        print(f"   範圍: {trading_dates[0].date()} ~ {trading_dates[-1].date()}")

        return trading_dates

    def get_window_for_date(self, target_date: pd.Timestamp, all_dates: List[pd.Timestamp]) -> Tuple[pd.Timestamp, pd.Timestamp]:
        """為目標日期獲取訓練窗口"""
        # 找到目標日期的索引
        try:
            target_idx = all_dates.index(target_date)
        except ValueError:
            return None, None

        # 向前查找 180 天
        train_start_idx = max(0, target_idx - self.train_days)
        train_start = all_dates[train_start_idx]
        train_end = all_dates[target_idx - 1] if target_idx > 0 else all_dates[0]

        return train_start, train_end

    def calculate_ic_weights(self, train_data: pd.DataFrame, train_factors: pd.DataFrame) -> Dict[str, float]:
        """計算 IC 並生成動態權重"""
        try:
            # 計算下一日收益
            train_returns = train_data.groupby('sid').apply(
                lambda x: x.sort_values('date').assign(next_return=x['close'].shift(-1) / x['close'] - 1)
            ).reset_index(drop=True)

            train_returns = train_returns[['sid', 'date', 'next_return']].dropna()

            # 計算 IC
            factor_cols = [c for c in train_factors.columns if c not in ['sid', 'date']]
            ics = {}

            for col in factor_cols:
                try:
                    merged = train_factors[['sid', 'date', col]].merge(
                        train_returns[['sid', 'date', 'next_return']],
                        on=['sid', 'date'],
                        how='inner'
                    )

                    if len(merged) < 30:
                        continue

                    valid_mask = merged[col].notna() & merged['next_return'].notna()
                    if valid_mask.sum() < 30:
                        continue

                    corr = merged.loc[valid_mask, col].corr(merged.loc[valid_mask, 'next_return'])
                    if not np.isnan(corr):
                        ics[col] = abs(corr)  # 使用絕對值
                except:
                    pass

            # 轉換為權重（IC / 總和）
            if not ics:
                # 如果沒有有效 IC，使用均等權重
                n_factors = len(factor_cols)
                weights = {col: 1.0 / n_factors for col in factor_cols}
            else:
                total_ic = sum(ics.values())
                weights = {col: ic / total_ic for col, ic in ics.items()}

                # 對於沒有 IC 的因子，給予小權重
                for col in factor_cols:
                    if col not in weights:
                        weights[col] = 0.0

            return weights

        except Exception as e:
            logger.warning(f"計算 IC 權重失敗: {e}")
            # 返回均等權重
            factor_cols = [c for c in train_factors.columns if c not in ['sid', 'date']]
            n_factors = len(factor_cols)
            return {col: 1.0 / n_factors for col in factor_cols}

    def generate_signals_for_date(self, date_data: pd.DataFrame, weights: Dict[str, float]) -> pd.DataFrame:
        """為指定日期生成做空信號"""
        if len(date_data) == 0:
            return pd.DataFrame()

        # 篩選流動性（成交值 >= 1000 萬）
        date_data = date_data[date_data['turnover'] >= self.min_turnover].copy()

        if len(date_data) < 10:
            return pd.DataFrame()

        # 計算加權信號得分
        signal_scores = np.zeros(len(date_data))
        valid_count = 0

        for factor_name, weight in weights.items():
            if factor_name in date_data.columns:
                factor_values = date_data[factor_name].values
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
                        valid_count += 1

        if valid_count == 0:
            return pd.DataFrame()

        date_data['signal_score'] = signal_scores
        date_data['signal_rank_pct'] = date_data['signal_score'].rank(pct=True) * 100

        # 選擇百分位 threshold 以下的股票（Bottom 20%）
        threshold = 100 - self.percentile_threshold
        signals = date_data[date_data['signal_rank_pct'] <= threshold][['sid', 'name']].copy()

        return signals

    def process_single_day(self, current_date: pd.Timestamp, all_dates: List[pd.Timestamp],
                          all_data: pd.DataFrame) -> Dict:
        """處理單個交易日"""
        try:
            # 獲取訓練窗口
            train_start, train_end = self.get_window_for_date(current_date, all_dates)

            if train_start is None:
                return {
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': 0,
                    'num_trades': 0,
                    'win_count': 0,
                    'loss_count': 0,
                    'win_rate': 0.0,
                    'total_pnl_pct': 0.0,
                }

            # 加載訓練數據
            train_data = all_data[
                (all_data['date'] >= train_start) & (all_data['date'] <= train_end)
            ].copy()

            if len(train_data) == 0:
                return {
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': 0,
                    'num_trades': 0,
                    'win_count': 0,
                    'loss_count': 0,
                    'win_rate': 0.0,
                    'total_pnl_pct': 0.0,
                }

            # 計算訓練期的因子
            engine = FactorEngine(train_data)
            train_factors = engine.generate_all_factors()

            # 計算 IC 權重
            weights = self.calculate_ic_weights(train_data, train_factors)

            # 加載驗證日數據
            verify_data = all_data[all_data['date'] == current_date].copy()

            if len(verify_data) == 0:
                return {
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': 0,
                    'num_trades': 0,
                    'win_count': 0,
                    'loss_count': 0,
                    'win_rate': 0.0,
                    'total_pnl_pct': 0.0,
                }

            # 計算驗證日的因子
            engine = FactorEngine(verify_data)
            verify_factors = engine.generate_all_factors()

            # 添加 turnover 列用於流動性篩選
            verify_factors = verify_factors.merge(
                verify_data[['sid', 'date', 'turnover']],
                on=['sid', 'date'],
                how='left'
            )

            # 生成信號
            signals = self.generate_signals_for_date(verify_factors, weights)

            if len(signals) == 0:
                return {
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': 0,
                    'num_trades': 0,
                    'win_count': 0,
                    'loss_count': 0,
                    'win_rate': 0.0,
                    'total_pnl_pct': 0.0,
                }

            # 準備回測數據（當日及隔日）
            backtest_data = all_data[
                (all_data['date'] >= current_date) &
                (all_data['date'] <= current_date + timedelta(days=5))
            ].copy()

            if len(backtest_data) == 0:
                return {
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': len(signals),
                    'num_trades': 0,
                    'win_count': 0,
                    'loss_count': 0,
                    'win_rate': 0.0,
                    'total_pnl_pct': 0.0,
                }

            # 執行回測
            backtester = CapitalConstrainedBacktester(
                data_df=backtest_data,
                capital_limit=self.capital_limit,
                min_position_size_shares=self.min_position_size,
            )

            # 將信號添加到回測數據
            signal_ids = set(signals['sid'].values)
            backtest_data['final_signal'] = backtest_data['sid'].isin(signal_ids).astype(int)

            backtester.data = backtest_data
            backtester.run_with_signals()

            # 計算指標
            if len(backtester.trades) == 0:
                return {
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': len(signals),
                    'num_trades': 0,
                    'win_count': 0,
                    'loss_count': 0,
                    'win_rate': 0.0,
                    'total_pnl_pct': 0.0,
                }

            pnl_values = [t.net_return for t in backtester.trades]
            num_trades = len(backtester.trades)
            winning = sum(1 for t in backtester.trades if t.net_return > 0)
            losing = sum(1 for t in backtester.trades if t.net_return < 0)
            total_pnl_pct = sum(pnl_values) * 100

            return {
                'date': current_date.strftime('%Y-%m-%d'),
                'num_signals': len(signals),
                'num_trades': num_trades,
                'win_count': winning,
                'loss_count': losing,
                'win_rate': winning / num_trades * 100 if num_trades > 0 else 0.0,
                'total_pnl_pct': total_pnl_pct,
            }

        except Exception as e:
            logger.warning(f"處理 {current_date} 時出錯: {e}")
            return {
                'date': current_date.strftime('%Y-%m-%d'),
                'num_signals': 0,
                'num_trades': 0,
                'win_count': 0,
                'loss_count': 0,
                'win_rate': 0.0,
                'total_pnl_pct': 0.0,
            }

    def run(self):
        """執行完整的日度 Rolling 驗證"""
        print("\n" + "=" * 100)
        print("日度 Rolling 驗證器 - 基於 Phase 5 方案（56 因子，動態 IC 加權）")
        print("=" * 100)

        # 獲取交易日
        all_dates = self.get_all_trading_dates()

        # 加載完整數據
        print(f"\n2️⃣ 加載完整驗證數據...")
        all_data = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date='2022-07-01',
            end_date='2025-12-31'
        )
        print(f"   ✓ 已加載 {len(all_data)} 筆記錄")

        # 篩選驗證期間的日期
        verify_dates = [d for d in all_dates if self.start_date <= d <= self.end_date]
        print(f"\n3️⃣ 執行日度 Rolling 驗證...")
        print(f"   驗證日期: {verify_dates[0].date()} ~ {verify_dates[-1].date()}")
        print(f"   共 {len(verify_dates)} 個交易日\n")

        # 日度迴圈
        for idx, current_date in enumerate(verify_dates, 1):
            if idx % 50 == 0 or idx == 1:
                print(f"   [{idx:4d}/{len(verify_dates)}] {current_date.date()}...", flush=True)

            result = self.process_single_day(current_date, all_dates, all_data)
            self.daily_results.append(result)

        # 聚合結果
        self._aggregate_results()

        # 保存結果
        self._save_results()

        print("\n" + "=" * 100)
        print("✅ 日度 Rolling 驗證完成！")
        print("=" * 100)

    def _aggregate_results(self):
        """聚合結果為月度統計"""
        print(f"\n4️⃣ 聚合結果...")

        df = pd.DataFrame(self.daily_results)
        df['date'] = pd.to_datetime(df['date'])
        df = df[df['num_signals'] > 0]  # 只看有訊號的日期

        # 計算月度統計
        df['year_month'] = df['date'].dt.to_period('M')
        monthly = df.groupby('year_month').agg({
            'num_signals': 'sum',
            'num_trades': 'sum',
            'win_count': 'sum',
            'loss_count': 'sum',
            'total_pnl_pct': 'sum',
        }).reset_index()

        monthly['win_rate'] = (monthly['win_count'] / (monthly['win_count'] + monthly['loss_count']) * 100
                              if len(monthly) > 0 else 0.0)

        self.monthly_results = monthly

        # 計算年度匯總
        total_trades = df['num_trades'].sum()
        total_wins = df['win_count'].sum()
        total_losses = df['loss_count'].sum()
        total_pnl_pct = df['total_pnl_pct'].sum()

        # 年化報酬
        days = len(df)
        annual_return = (total_pnl_pct / 100) * (365 / days) * 100 if days > 0 else 0

        # Sharpe 比率
        daily_returns = df['total_pnl_pct'].values / 100
        if len(daily_returns) > 1:
            sharpe = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0
        else:
            sharpe = 0

        self.annual_summary = {
            'start_date': df['date'].min().strftime('%Y-%m-%d'),
            'end_date': df['date'].max().strftime('%Y-%m-%d'),
            'total_days': days,
            'total_trades': total_trades,
            'winning_trades': total_wins,
            'losing_trades': total_losses,
            'win_rate': total_wins / (total_wins + total_losses) * 100 if (total_wins + total_losses) > 0 else 0,
            'total_pnl_pct': total_pnl_pct,
            'annual_return_pct': annual_return,
            'sharpe_ratio': sharpe,
        }

        print(f"   ✓ 完成聚合")
        print(f"   驗證天數: {days}")
        print(f"   總交易數: {total_trades}")
        print(f"   勝率: {total_wins / (total_wins + total_losses) * 100:.1f}%")
        print(f"   年化報酬: {annual_return:.2f}%")
        print(f"   Sharpe 比率: {sharpe:.2f}")

    def _save_results(self):
        """保存結果"""
        print(f"\n5️⃣ 保存結果...")

        output_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling')
        output_dir.mkdir(parents=True, exist_ok=True)

        # 保存日度結果
        daily_df = pd.DataFrame(self.daily_results)
        daily_csv = output_dir / 'daily_results.csv'
        daily_df.to_csv(daily_csv, index=False)
        print(f"   ✓ {daily_csv}")

        # 保存月度結果
        monthly_csv = output_dir / 'monthly_results.csv'
        self.monthly_results.to_csv(monthly_csv, index=False)
        print(f"   ✓ {monthly_csv}")

        # 保存年度匯總
        summary_json = output_dir / 'annual_summary.json'
        with open(summary_json, 'w') as f:
            json.dump(self.annual_summary, f, indent=2)
        print(f"   ✓ {summary_json}")

        # 生成報告
        self._generate_report(output_dir)

    def _generate_report(self, output_dir: Path):
        """生成可讀報告"""
        report_path = output_dir / 'report.txt'

        with open(report_path, 'w') as f:
            f.write("=" * 100 + "\n")
            f.write("日度 Rolling 驗證 - Phase 5 方案（56 因子，動態 IC 加權）\n")
            f.write("=" * 100 + "\n\n")

            f.write("【驗證配置】\n")
            f.write(f"  訓練窗口: {self.train_days} 日（6 個月）\n")
            f.write(f"  驗證日期: {self.annual_summary['start_date']} ~ {self.annual_summary['end_date']}\n")
            f.write(f"  因子數: 56 個（52 基礎 + 4 新高階因子）\n\n")

            f.write("【績效指標】\n")
            f.write(f"  驗證天數: {self.annual_summary['total_days']}\n")
            f.write(f"  總交易數: {self.annual_summary['total_trades']}\n")
            f.write(f"  獲利交易: {self.annual_summary['winning_trades']} ({self.annual_summary['win_rate']:.1f}%)\n")
            f.write(f"  虧損交易: {self.annual_summary['losing_trades']}\n")
            f.write(f"  總報酬率: {self.annual_summary['total_pnl_pct']:.2f}%\n")
            f.write(f"  年化報酬: {self.annual_summary['annual_return_pct']:.2f}%\n")
            f.write(f"  Sharpe 比率: {self.annual_summary['sharpe_ratio']:.2f}\n\n")

            f.write("【月度績效排名（前 5）】\n")
            monthly_sorted = self.monthly_results.sort_values('total_pnl_pct')
            for idx, (_, row) in enumerate(monthly_sorted.head(5).iterrows(), 1):
                f.write(f"  {idx}. {row['year_month']:<12} : {row['total_pnl_pct']:7.2f}% "
                       f"({int(row['num_trades']):4d} 筆交易, 勝率 {row['win_rate']:5.1f}%)\n")

            f.write("\n" + "=" * 100 + "\n")

        print(f"   ✓ {report_path}")


def main():
    """主執行函數"""
    validator = DailyRollingValidatorPhase5()
    validator.run()


if __name__ == '__main__':
    main()
