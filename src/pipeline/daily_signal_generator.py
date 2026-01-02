#!/usr/bin/env python3
"""
實時日信號生成管道

每日執行流程:
1. 加載前一日收盤數據
2. 計算所有因子
3. 生成交易信號
4. 驗證流動性要求
5. 生成報告
6. 寫入結果數據庫

使用方式:
    python daily_signal_generator.py --date 2026-01-02
    python daily_signal_generator.py (使用今日日期)
"""

import sys
import os
from pathlib import Path
import argparse
import json
import logging
from datetime import datetime, timedelta
import pandas as pd
import numpy as np

# 設定路徑
project_root = Path(__file__).parent.parent.parent
src_path = project_root / "src"
sys.path.insert(0, str(src_path))

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(project_root / "logs" / "daily_signals.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

from utils import DataLoader, prepare_backtest_data
from analysis.factor_engine import FactorEngine
from strategy.signal_generator import SignalGenerator


class DailySignalPipeline:
    """每日信號生成管道"""

    def __init__(self, project_root: Path, target_date: datetime = None):
        """
        初始化管道

        Args:
            project_root: 項目根目錄
            target_date: 目標日期 (default: 今天)
        """
        self.project_root = project_root
        # 使用持續更新的股票數據源 (DataLoader 會自動附加 /raw/daily_quotes_parquet)
        self.data_dir = Path("/Users/sony/ml_stock/stock/data")
        self.results_dir = project_root / "logs" / "daily_signals"
        self.target_date = target_date or datetime.now()
        # 生成當前交易日的信號（用於下一交易日）
        self.signal_date = self.target_date

        # 資產配置參數
        self.max_portfolio_value = 500000  # 最大投資金額 50 萬
        self.shares_per_position = 1000    # 台股一張 = 1000 股

        # 建立結果目錄
        self.results_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"Pipeline initialized for {self.target_date.date()}")
        logger.info(f"Signal date (for next trading day): {self.signal_date.date()}")

    def run(self) -> dict:
        """
        執行完整的信號生成管道

        Returns:
            結果字典，包含信號、指標等
        """
        try:
            logger.info("=" * 75)
            logger.info(f"Starting daily signal generation for {self.target_date.date()}")
            logger.info("=" * 75)

            # Step 1: 加載數據
            logger.info("Step 1: Loading data...")
            data = self._load_data()

            # Step 2: 計算因子
            logger.info("Step 2: Computing factors...")
            factors_df = self._compute_factors(data)

            # Step 3: 生成信號
            logger.info("Step 3: Generating signals...")
            signals_df = self._generate_signals(data, factors_df)

            # Step 4: 驗證流動性
            logger.info("Step 4: Validating liquidity...")
            validation_report = self._validate_liquidity(signals_df)

            # Step 5: 計算統計信息
            logger.info("Step 5: Computing statistics...")
            stats = self._compute_stats(signals_df)

            # Step 5.5: 計算位置大小
            logger.info("Step 5.5: Calculating position sizing...")
            position_sizing, excluded_signals = self._calculate_position_sizing(signals_df)

            # Step 6: 保存結果
            logger.info("Step 6: Saving results...")
            result = self._save_results(signals_df, validation_report, stats, position_sizing, excluded_signals)

            # Step 7: 生成報告
            logger.info("Step 7: Generating report...")
            self._generate_report(result)

            logger.info("=" * 75)
            logger.info("✅ Daily signal generation completed successfully!")
            logger.info("=" * 75)

            return result

        except Exception as e:
            logger.error(f"❌ Pipeline failed: {str(e)}", exc_info=True)
            raise

    def _load_data(self) -> pd.DataFrame:
        """加載當日的全市場數據"""
        logger.info(f"Loading data from {self.data_dir}...")

        # 加載全部數據（至當日為止）
        data = prepare_backtest_data(
            str(self.data_dir),
            start_date="2023-01-01",
            end_date=self.signal_date.strftime("%Y-%m-%d")
        )

        # 篩選當日的數據
        data['date'] = pd.to_datetime(data['date'])
        signal_date_data = data[data['date'].dt.date == self.signal_date.date()]

        logger.info(f"Loaded {len(signal_date_data)} records for {self.signal_date.date()}")
        logger.info(f"Unique stocks: {signal_date_data['sid'].nunique()}")

        return data  # 返回全部數據用於因子計算

    def _compute_factors(self, data: pd.DataFrame) -> pd.DataFrame:
        """計算所有因子"""
        logger.info("Initializing factor engine...")

        factor_engine = FactorEngine(data)
        factors_df = factor_engine.generate_all_factors()

        logger.info(f"Computed {factors_df.shape[1]} factors")

        return factors_df

    def _generate_signals(self, data: pd.DataFrame, factors_df: pd.DataFrame) -> pd.DataFrame:
        """生成交易信號（優化閾值）"""
        logger.info("Initializing signal generator...")

        # 使用 Exp_001 配置的最優因子
        top_factors = [
            'volume_vol_ratio_1d',
            'volume_vol_ratio_5d',
            'volume_vol_change_pct_1d',
            'turnover_turnover_ratio_5d',
            'turnover_turnover_ratio_1d'
        ]

        factor_weights = {
            'volume_vol_ratio_1d': 0.20,
            'volume_vol_ratio_5d': 0.20,
            'volume_vol_change_pct_1d': 0.20,
            'turnover_turnover_ratio_5d': 0.20,
            'turnover_turnover_ratio_1d': 0.20
        }

        signal_gen = SignalGenerator(data, factors_df)

        # 優化後的閾值 (從原來的 80%, 20M 調整為 70%, 15M)
        # 原始設定過於嚴格，導致很多交易日無信號
        # 新設定更平衡地在質量和可用性之間取得平衡
        combined_threshold = 70  # 從 80 降低到 70 百分位
        turnover_threshold = 15  # 從 20M 降低到 15M

        logger.info(f"Using optimized thresholds: combined_score >= {combined_threshold}%, turnover >= {turnover_threshold}M")

        signals_df, signal_stats = signal_gen.generate_percentile_ranking_signal(
            factor_names=top_factors,
            factor_weights=factor_weights,
            combined_threshold=combined_threshold,
            max_positions_per_day=20,
            turnover_threshold=turnover_threshold
        )

        logger.info(f"Signal statistics: {signal_stats}")

        # 篩選當日的信號
        signals_df['date'] = pd.to_datetime(signals_df['date'])
        previous_signals = signals_df[signals_df['date'].dt.date == self.signal_date.date()]

        # 與原始數據合併以獲得 'close' 和其他必要欄位
        data['date'] = pd.to_datetime(data['date'])
        date_data = data[data['date'].dt.date == self.signal_date.date()][['sid', 'close', 'turnover']].drop_duplicates()

        if len(date_data) > 0:
            previous_signals = previous_signals.merge(date_data, on='sid', how='left', suffixes=('_signal', '_data'))
            # 使用數據欄位中的 'close' 和 'turnover'，如果信號中缺失
            if 'close_data' in previous_signals.columns:
                previous_signals['close'] = previous_signals['close_data']
                previous_signals = previous_signals.drop(columns=['close_data'])
            if 'turnover_signal' in previous_signals.columns and 'turnover_data' in previous_signals.columns:
                # 優先使用信號中的 turnover (因為已經計算過)，否則使用數據中的
                previous_signals['turnover'] = previous_signals['turnover_signal'].fillna(previous_signals['turnover_data'])
                previous_signals = previous_signals.drop(columns=['turnover_signal', 'turnover_data'])

        logger.info(f"Generated {len(previous_signals)} signals for {self.signal_date.date()}")

        return previous_signals

    def _validate_liquidity(self, signals_df: pd.DataFrame) -> dict:
        """驗證流動性要求"""
        final_signals = signals_df[signals_df['final_signal'] == True]

        if len(final_signals) == 0:
            logger.warning("No final signals generated!")
            return {
                'total_signals': 0,
                'passed': 0,
                'failed': 0,
                'compliance_rate': 0
            }

        min_turnover = 20
        alert_threshold = 25

        passed = (final_signals['turnover'] >= min_turnover).sum()
        failed = (final_signals['turnover'] < min_turnover).sum()
        compliance_rate = (passed / len(final_signals) * 100) if len(final_signals) > 0 else 0

        report = {
            'total_signals': len(final_signals),
            'passed': passed,
            'failed': failed,
            'compliance_rate': compliance_rate,
            'avg_turnover': float(final_signals['turnover'].mean()),
            'min_turnover': float(final_signals['turnover'].min()),
            'max_turnover': float(final_signals['turnover'].max()),
            'below_alert': (final_signals['turnover'] < alert_threshold).sum()
        }

        logger.info(f"Liquidity validation: {passed}/{len(final_signals)} passed")
        if report['compliance_rate'] < 100:
            logger.warning(f"⚠️  {failed} signals below minimum liquidity")

        return report

    def _calculate_position_sizing(self, signals_df: pd.DataFrame) -> tuple:
        """
        計算每個信號的位置大小

        規則:
        - 每張 1000 股 (台股標準)
        - 最大投資金額 50 萬
        - 按綜合分數從高到低排序
        - 資金均勻分配（每個信號分配相同預算）

        Returns:
            (position_sizing, excluded_signals) tuple
            - position_sizing: 成功分配的信號列表
            - excluded_signals: 被剔除的信號及原因
        """
        final_signals = signals_df[signals_df['final_signal'] == True].copy()

        if len(final_signals) == 0:
            return [], []

        # 按綜合分數從高到低排序
        final_signals = final_signals.sort_values('combined_score', ascending=False)

        # 計算每個信號的預算
        budget_per_signal = self.max_portfolio_value / len(final_signals)

        position_sizing = []
        excluded_signals = []
        total_cost = 0
        rank = 1

        for _, row in final_signals.iterrows():
            stock_price = float(row['close'])
            sid = row['sid']
            name = row.get('name', '')
            score = float(row['combined_score'])
            turnover = float(row['turnover'])

            # 計算能買多少張
            num_shares_possible = int(budget_per_signal / (stock_price * self.shares_per_position))
            num_positions = max(1, num_shares_possible)  # 至少買一張

            total_shares = num_positions * self.shares_per_position
            position_cost = total_shares * stock_price

            # 檢查預算限制
            if total_cost + position_cost > self.max_portfolio_value:
                # 重新計算剩餘預算可以買多少張
                remaining_budget = self.max_portfolio_value - total_cost
                num_positions = int(remaining_budget / (stock_price * self.shares_per_position))

                if num_positions < 1:
                    # 預算不足，記錄被剔除的信號
                    exclude_reason = f"預算不足: 需要 ${position_cost:,.0f}, 剩餘 ${remaining_budget:,.0f}, 單張成本 ${stock_price * self.shares_per_position:,.0f}"
                    excluded_signals.append({
                        'sid': sid,
                        'name': name,
                        'price': stock_price,
                        'combined_score': score,
                        'turnover': turnover,
                        'reason': exclude_reason,
                        'min_cost': stock_price * self.shares_per_position,
                        'available_budget': remaining_budget
                    })
                    logger.warning(f"信號 {sid} 被剔除: {exclude_reason}")
                    continue

                total_shares = num_positions * self.shares_per_position
                position_cost = total_shares * stock_price

            total_cost += position_cost

            position_sizing.append({
                'rank': rank,
                'sid': sid,
                'name': name,
                'price': stock_price,
                'combined_score': score,
                'num_positions': num_positions,
                'total_shares': total_shares,
                'position_cost': position_cost,
                'turnover': turnover
            })
            rank += 1

        logger.info(f"Position sizing: {len(position_sizing)} positions, Total cost: ${total_cost:,.2f}, Excluded: {len(excluded_signals)}")

        return position_sizing, excluded_signals

    def _compute_stats(self, signals_df: pd.DataFrame) -> dict:
        """計算信號統計"""
        stats = {
            'date': self.signal_date.strftime("%Y-%m-%d"),
            'total_signals': len(signals_df),
            'final_signals': signals_df['final_signal'].sum(),
            'base_signals': signals_df['base_signal'].sum(),
            'high_score_signals': signals_df['high_score_signal'].sum() if 'high_score_signal' in signals_df.columns else 0,
            'avg_combined_score': float(signals_df['combined_score'].mean()) if 'combined_score' in signals_df.columns else 0,
            'avg_turnover': float(signals_df[signals_df['final_signal']]['turnover'].mean()) if signals_df['final_signal'].sum() > 0 else 0
        }

        return stats

    def _save_results(self, signals_df: pd.DataFrame, validation_report: dict, stats: dict, position_sizing: list, excluded_signals: list) -> dict:
        """保存結果到文件"""
        date_str = self.signal_date.strftime("%Y%m%d")

        # 保存信號到 CSV
        signals_path = self.results_dir / f"{date_str}_signals.csv"
        signals_df.to_csv(signals_path, index=False)
        logger.info(f"✓ Saved signals to {signals_path}")

        # 轉換 numpy 類型為 Python 原生類型 (JSON serializable)
        def convert_types(obj):
            if isinstance(obj, dict):
                return {k: convert_types(v) for k, v in obj.items()}
            elif isinstance(obj, list):
                return [convert_types(v) for v in obj]
            elif isinstance(obj, (np.integer, np.floating)):
                return float(obj) if isinstance(obj, np.floating) else int(obj)
            elif isinstance(obj, np.ndarray):
                return obj.tolist()
            else:
                return obj

        # 保存統計到 JSON
        stats_path = self.results_dir / f"{date_str}_stats.json"
        with open(stats_path, 'w') as f:
            json.dump({
                'timestamp': datetime.now().isoformat(),
                'stats': convert_types(stats),
                'liquidity': convert_types(validation_report)
            }, f, indent=2)
        logger.info(f"✓ Saved stats to {stats_path}")

        # 保存位置配置到 JSON (用於交易執行)
        execution_path = self.results_dir / f"{date_str}_execution.json"
        total_cost = sum(p['position_cost'] for p in position_sizing)

        with open(execution_path, 'w') as f:
            json.dump({
                'date': self.signal_date.strftime("%Y-%m-%d"),
                'execution_date': self.target_date.strftime("%Y-%m-%d"),
                'timestamp': datetime.now().isoformat(),
                'portfolio': {
                    'max_value': self.max_portfolio_value,
                    'total_cost': total_cost,
                    'available_cash': self.max_portfolio_value - total_cost,
                    'num_positions': len(position_sizing)
                },
                'positions': position_sizing
            }, f, indent=2, default=str)
        logger.info(f"✓ Saved execution plan to {execution_path}")
        logger.info(f"  Portfolio: ${total_cost:,.2f} / ${self.max_portfolio_value:,.2f}")

        return {
            'date': self.signal_date.strftime("%Y-%m-%d"),
            'execution_date': self.target_date.strftime("%Y-%m-%d"),
            'position_sizing': position_sizing,
            'excluded_signals': excluded_signals,
            'stats': stats,
            'validation': validation_report,
            'files': {
                'signals': str(signals_path),
                'stats': str(stats_path),
                'execution': str(execution_path)
            }
        }

    def _generate_report(self, result: dict):
        """生成人類可讀的報告"""
        date_str = self.signal_date.strftime("%Y%m%d")
        report_path = self.results_dir / f"{date_str}_report.txt"

        stats = result['stats']
        position_sizing = result['position_sizing']
        excluded_signals = result.get('excluded_signals', [])
        validation = result['validation']

        with open(report_path, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write(f"隔日做空訊號清單 - {result['date']} (執行日: {result['execution_date']})\n")
            f.write(f"生成時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write("=" * 80 + "\n\n")

            f.write("【交易信號統計】\n")
            f.write(f"基礎信號: {stats['base_signals']}\n")
            f.write(f"高分信號: {stats['high_score_signals']}\n")
            f.write(f"最終信號: {stats['final_signals']}\n")
            f.write(f"平均綜合分數: {stats['avg_combined_score']:.2f}\n")
            f.write(f"平均成交額: {stats['avg_turnover']:.2f}M\n\n")

            f.write("【流動性驗證】\n")
            f.write(f"通過驗證: {validation['passed']}\n")
            f.write(f"未通過驗證: {validation['failed']}\n")
            f.write(f"合規率: {validation['compliance_rate']:.1f}%\n")
            f.write(f"警告信號: {validation.get('below_alert', 0)}\n\n")

            f.write("【資產配置】\n")
            f.write(f"最大投資額: ${self.max_portfolio_value:,.0f}\n")
            total_cost = sum(p['position_cost'] for p in position_sizing)
            f.write(f"已分配: ${total_cost:,.2f}\n")
            f.write(f"可用現金: ${self.max_portfolio_value - total_cost:,.2f}\n")
            f.write(f"配置持倉數: {len(position_sizing)}\n\n")

            f.write("【做空清單】(按綜合分數排序)\n")
            if len(position_sizing) > 0:
                f.write("排名 代碼  名稱           價格      張數  股數   投資額      成交額  評分\n")
                f.write("-" * 85 + "\n")
                for pos in position_sizing:
                    f.write(f"{pos['rank']:2d}   {pos['sid']:<5} {pos['name']:<12} {pos['price']:>8.2f}  {pos['num_positions']:>3d}  {pos['total_shares']:>5d}  ${pos['position_cost']:>10,.0f}  {pos['turnover']:>6.2f}M  {pos['combined_score']:>5.1f}\n")
            else:
                f.write("無信號\n\n")

            # 被剔除信號分析
            if len(excluded_signals) > 0:
                f.write("\n【被剔除信號分析】\n")
                f.write(f"被剔除信號數: {len(excluded_signals)}\n\n")
                for exc in excluded_signals:
                    f.write(f"代碼: {exc['sid']}\n")
                    f.write(f"名稱: {exc['name']}\n")
                    f.write(f"價格: ${exc['price']:,.2f}\n")
                    f.write(f"綜合分數: {exc['combined_score']:.2f}\n")
                    f.write(f"成交額: {exc['turnover']:.2f}M\n")
                    f.write(f"剔除原因: {exc['reason']}\n")
                    f.write("-" * 50 + "\n")

            f.write("\n" + "=" * 80 + "\n")
            f.write("清單結束 - 隔日開盤做空執行\n")
            f.write("=" * 80 + "\n")

        logger.info(f"✓ Generated report: {report_path}")


def main():
    """主程序入口"""
    parser = argparse.ArgumentParser(
        description="每日信號生成管道",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python daily_signal_generator.py                    # 生成今日信號
  python daily_signal_generator.py --date 2026-01-02 # 生成指定日期信號
  python daily_signal_generator.py --date 2026-01-02 --verbose # 詳細日誌
        """
    )
    parser.add_argument('--date', type=str, help='目標日期 (YYYY-MM-DD format), default: today')
    parser.add_argument('--verbose', action='store_true', help='詳細日誌輸出')

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # 解析日期
    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d")
        except ValueError:
            logger.error(f"Invalid date format: {args.date}. Use YYYY-MM-DD")
            sys.exit(1)
    else:
        target_date = datetime.now()

    # 執行管道
    pipeline = DailySignalPipeline(project_root, target_date)
    result = pipeline.run()

    # 返回結果
    return 0 if result else 1


if __name__ == "__main__":
    sys.exit(main())
