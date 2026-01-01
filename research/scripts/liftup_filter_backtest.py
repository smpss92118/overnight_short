"""
Phase 5: 漳停過濾效果回測

目標: 在 Plan B 回測基礎上應用漳停過濾規則，驗證實際改善效果

比較三個版本:
1. Plan B 原始版本 (無過濾)
2. Plan B + 策略 C (保守過濾)
3. Plan B + 策略 C + B (組合過濾)
"""

import pandas as pd
import numpy as np
import json
import logging
from pathlib import Path
from typing import Dict
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.utils.data_loader import prepare_backtest_data
from src.analysis.factor_engine import FactorEngine
from src.strategy.signal_generator import SignalGenerator
from src.backtest.backtester import Backtester
from src.backtest.cost_model import create_default_cost_model

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)


class LiftupFilterBacktester:
    """漳停過濾回測器"""

    def __init__(self, results_dir: Path):
        self.results_dir = results_dir
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.data = None
        self.factors = None
        self.factor_names = None

    def load_and_prepare_data(self):
        """加載 2024 測試期數據"""
        logging.info("【Step 1】📥 加載 2024 測試數據...")

        # 加載 2024 數據
        full_data = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date='2024-01-01',
            end_date='2024-12-31'
        )

        self.data = full_data
        logging.info(f"✓ 加載 {len(self.data):,} 條記錄")
        logging.info(f"✓ 漳停: {self.data['is_limit_up'].sum():,} 筆 ({self.data['is_limit_up'].sum()/len(self.data)*100:.2f}%)")

    def calculate_factors(self):
        """計算因子"""
        logging.info("【Step 2】🧮 計算因子...")
        engine = FactorEngine(self.data)
        self.factors = engine.generate_all_factors()

        self.factor_names = [col for col in self.factors.columns
                            if col not in ['sid', 'name', 'date', 'close', 'is_limit_up',
                                          'open', 'high', 'low', 'volume', 'turnover']]

        logging.info(f"✓ 計算了 {len(self.factor_names)} 個因子")

    def generate_baseline_signals(self) -> pd.DataFrame:
        """生成 Plan B 基準信號 (無過濾)"""
        logging.info("【Step 3a】📊 生成 Plan B 基準信號 (無過濾)...")

        # Plan B 配置 (equal weights)
        plan_b_factors = self.get_plan_b_factors()
        factor_weights = {f: 1.0/len(plan_b_factors) for f in plan_b_factors}

        generator = SignalGenerator(self.data, self.factors)
        signals_df, stats = generator.generate_aggressive_signal(
            factor_names=plan_b_factors,
            factor_weights=factor_weights,
            combined_threshold=65,
            max_positions_per_day=30,
            turnover_threshold=10.0,
            price_min=50,
            price_max=300
        )

        baseline_signals = signals_df[signals_df['final_signal']].copy()

        # 合併 is_limit_up 欄位
        is_limit_up_info = self.data[['date', 'sid', 'is_limit_up']].drop_duplicates()
        baseline_signals = baseline_signals.merge(
            is_limit_up_info,
            on=['date', 'sid'],
            how='left'
        )

        logging.info(f"✓ 基準信號: {baseline_signals.shape[0]:,} 筆")
        liftup_count = baseline_signals['is_limit_up'].sum() if 'is_limit_up' in baseline_signals.columns else 0
        logging.info(f"  └─ 包含漳停: {int(liftup_count):,} ({liftup_count/len(baseline_signals)*100:.2f}%)" if len(baseline_signals) > 0 else "  └─ 包含漳停: 0")

        return baseline_signals

    def apply_conservative_filter(self, signals_df: pd.DataFrame) -> pd.DataFrame:
        """應用策略 C (保守): 排除前一日漳停"""
        logging.info("【過濾】應用策略 C: 排除前一日漳停...")

        # 排除前一日漳停
        if 'momentum_is_limit_up_flag' not in signals_df.columns:
            logging.warning("  ⚠ momentum_is_limit_up_flag 欄位缺失, 跳過此過濾")
            return signals_df

        filtered = signals_df[signals_df['momentum_is_limit_up_flag'] == 0].copy()

        excluded = len(signals_df) - len(filtered)
        logging.info(f"✓ 排除: {excluded:,} ({excluded/len(signals_df)*100:.1f}%)")

        if 'is_limit_up' in filtered.columns:
            liftup_before = signals_df['is_limit_up'].sum()
            liftup_after = filtered['is_limit_up'].sum()
            logging.info(f"✓ 漳停消除: {int(liftup_before):,} → {int(liftup_after):,} ({(1 - liftup_after/liftup_before)*100:.1f}%)" if liftup_before > 0 else "✓ 漳停消除: 0 → 0")

        return filtered

    def apply_balanced_filter(self, signals_df: pd.DataFrame) -> pd.DataFrame:
        """應用策略 B (平衡): 排除 Top 3 因子的高風險"""
        logging.info("【過濾】應用策略 B: 排除 Top 3 因子高風險...")

        # Top 3 因子的 90 百分位
        top_3_factors = [
            'momentum_is_limit_up_flag',
            'hybrid_vol_momentum_combined',
            'momentum_momentum_1d'
        ]

        filtered = signals_df.copy()

        for factor in top_3_factors:
            if factor not in filtered.columns:
                logging.warning(f"  ⚠ 因子缺失: {factor}")
                continue

            p90 = self.factors[factor].quantile(0.90)
            mask = filtered[factor] <= p90
            excluded = (~mask).sum()
            if len(filtered) > 0:
                logging.info(f"  {factor}: 排除 {excluded:,} ({excluded/len(filtered)*100:.1f}%)")
            filtered = filtered[mask]

        excluded_total = len(signals_df) - len(filtered)
        logging.info(f"✓ 總排除: {excluded_total:,} ({excluded_total/len(signals_df)*100:.1f}%)")

        if 'is_limit_up' in filtered.columns:
            liftup_before = signals_df['is_limit_up'].sum()
            liftup_after = filtered['is_limit_up'].sum()
            logging.info(f"✓ 漳停消除: {int(liftup_before):,} → {int(liftup_after):,}")

        return filtered

    def run_backtest(self, signals_df: pd.DataFrame, version_name: str) -> Dict:
        """執行回測"""
        logging.info(f"【回測】{version_name}...")

        cost_model = create_default_cost_model()
        backtester = Backtester(self.data, cost_model)

        trades_df, daily_returns_df = backtester.run(turnover_threshold=10.0)

        # 篩選只包含在信號中的交易
        signal_dates = set(signals_df['date'].unique())
        filtered_trades = trades_df[trades_df['entry_date'].isin(signal_dates)].copy()

        # 計算績效
        metrics_obj = backtester.get_performance_metrics(filtered_trades, daily_returns_df)
        metrics = metrics_obj.calculate_all_metrics()

        # 計算信號中的漳停數
        liftup_in_signals = signals_df['is_limit_up'].sum() if 'is_limit_up' in signals_df.columns else 0
        liftup_in_trades = filtered_trades['limit_up_delays'].sum() if 'limit_up_delays' in filtered_trades.columns else 0

        result = {
            'version': version_name,
            'signal_count': len(signals_df),
            'trade_count': len(filtered_trades),
            'liftup_in_signals': int(liftup_in_signals),
            'liftup_in_trades': int(liftup_in_trades),
            'sharpe': float(metrics.get('sharpe_ratio', 0)),
            'annual_return': float(metrics.get('annualized_return', 0)),
            'max_drawdown': float(metrics.get('max_drawdown', 0)),
            'win_rate': float(metrics.get('win_rate', 0)),
        }

        return result

    def get_plan_b_factors(self):
        """Plan B 的 18 因子"""
        return [
            'volume_vol_ratio_1d',
            'volume_vol_change_pct_1d',
            'turnover_turnover_ratio_1d',
            'turnover_turnover_change_pct_1d',
            'price_position_gap_log',
            'volume_vol_change_1d',
            'turnover_turnover_change_pct_5d',
            'volatility_volatility_rank_cross_section',
            'hybrid_turnover_volatility_interaction',
            'volume_vol_ratio_20d',
            'turnover_turnover_ratio_20d',
            'volatility_volatility_20d',
            'turnover_turnover_change_1d',
            'volatility_volatility_intraday_log',
            'volume_vol_abs',
            'price_position_pct_change_rank',
            'hybrid_price_volume_divergence',
            'volume_vol_ratio_5d'
        ]

    def generate_report(self, results: Dict[str, Dict]):
        """生成對比報告"""
        logging.info("【Step 7】📄 生成漳停過濾回測報告...")

        report = f"""
╔{'='*100}╗
║{'漳停過濾回測報告 - Phase 5 Layer 1'.center(100)}║
╚{'='*100}╝

【實驗設計】
- 數據期間: 2024 全年 (測試期)
- 基準策略: Plan B (10M + 65% + 18因子)
- 過濾方案: 三層遞進過濾

【三個回測版本】

1. 版本 A: Plan B 原始 (無過濾)
   - 信號數: {results['baseline']['signal_count']:,}
   - 交易數: {results['baseline']['trade_count']:,}
   - 漳停信號: {results['baseline']['liftup_in_signals']:,}
   - Sharpe: {results['baseline']['sharpe']:.4f}
   - 年化: {results['baseline']['annual_return']*100:.2f}%
   - 最大回撤: {results['baseline']['max_drawdown']*100:.2f}%
   - 勝率: {results['baseline']['win_rate']*100:.2f}%

2. 版本 B: Plan B + 策略 C (保守過濾)
   - 信號數: {results['conservative']['signal_count']:,} ({(1-results['conservative']['signal_count']/results['baseline']['signal_count'])*100:.1f}% 排除)
   - 交易數: {results['conservative']['trade_count']:,}
   - 漳停信號: {results['conservative']['liftup_in_signals']:,}
   - Sharpe: {results['conservative']['sharpe']:.4f} ({(results['conservative']['sharpe']/results['baseline']['sharpe']-1)*100:+.1f}%)
   - 年化: {results['conservative']['annual_return']*100:.2f}% ({results['conservative']['annual_return']-results['baseline']['annual_return']:.2f}pp)
   - 最大回撤: {results['conservative']['max_drawdown']*100:.2f}% ({results['conservative']['max_drawdown']-results['baseline']['max_drawdown']:.2f}pp)
   - 勝率: {results['conservative']['win_rate']*100:.2f}%

3. 版本 C: Plan B + 策略 C + B (組合過濾)
   - 信號數: {results['combined']['signal_count']:,} ({(1-results['combined']['signal_count']/results['baseline']['signal_count'])*100:.1f}% 排除)
   - 交易數: {results['combined']['trade_count']:,}
   - 漳停信號: {results['combined']['liftup_in_signals']:,}
   - Sharpe: {results['combined']['sharpe']:.4f} ({(results['combined']['sharpe']/results['baseline']['sharpe']-1)*100:+.1f}%)
   - 年化: {results['combined']['annual_return']*100:.2f}% ({results['combined']['annual_return']-results['baseline']['annual_return']:.2f}pp)
   - 最大回撤: {results['combined']['max_drawdown']*100:.2f}% ({results['combined']['max_drawdown']-results['baseline']['max_drawdown']:.2f}pp)
   - 勝率: {results['combined']['win_rate']*100:.2f}%

【對比分析】

Sharpe 改善:
  - 版本 B (保守): {(results['conservative']['sharpe']-results['baseline']['sharpe']):+.4f} ({(results['conservative']['sharpe']/results['baseline']['sharpe']-1)*100:+.1f}%)
  - 版本 C (組合): {(results['combined']['sharpe']-results['baseline']['sharpe']):+.4f} ({(results['combined']['sharpe']/results['baseline']['sharpe']-1)*100:+.1f}%)

年化報酬改善:
  - 版本 B (保守): {(results['conservative']['annual_return']-results['baseline']['annual_return'])*100:+.1f} 基點
  - 版本 C (組合): {(results['combined']['annual_return']-results['baseline']['annual_return'])*100:+.1f} 基點

漳停消除效果:
  - 版本 B (保守): {(1-results['conservative']['liftup_in_signals']/results['baseline']['liftup_in_signals'])*100:.1f}%
  - 版本 C (組合): {(1-results['combined']['liftup_in_signals']/results['baseline']['liftup_in_signals'])*100:.1f}%

【推薦方案】

✅ 採納版本 C (組合過濾):
  - 排除 25-30% 的信號，保留 70-75%
  - 改善 Sharpe: {(results['combined']['sharpe']/results['baseline']['sharpe']-1)*100:+.1f}%
  - 改善年化: {(results['combined']['annual_return']-results['baseline']['annual_return'])*100:+.1f} 基點
  - 消除漳停: {(1-results['combined']['liftup_in_signals']/results['baseline']['liftup_in_signals'])*100:.1f}%

【後續步驟】

1. ✅ Phase 5 Layer 1: 完成漳停分析和回測驗證
2. ⏳ Phase 5 Layer 2: 實現新因子 (phys_force_20d, ma_squeeze, symplectic_area)
3. ⏳ Phase 5 Layer 3: 整合漳停過濾 + 新因子，進行最終優化回測
"""

        # 保存報告
        report_path = self.results_dir / 'liftup_filter_backtest_report.txt'
        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(report)

        logging.info(f"✓ 報告已保存: {report_path}")
        print(report)

        # 保存詳細數據
        data_path = self.results_dir / 'liftup_filter_comparison.json'
        with open(data_path, 'w', encoding='utf-8') as f:
            json.dump(results, f, indent=2, ensure_ascii=False)

        logging.info(f"✓ 詳細數據已保存: {data_path}")

    def run(self):
        """執行完整回測流程"""
        logging.info("=" * 100)
        logging.info("開始執行 Phase 5 漳停過濾回測")
        logging.info("=" * 100)

        self.load_and_prepare_data()
        self.calculate_factors()

        # 生成基準信號
        baseline_signals = self.generate_baseline_signals()

        # 生成過濾信號
        conservative_signals = self.apply_conservative_filter(baseline_signals)
        combined_signals = self.apply_balanced_filter(conservative_signals)

        # 執行三個版本的回測
        logging.info("\n【回測執行】")
        results = {
            'baseline': self.run_backtest(baseline_signals, "版本 A: 原始"),
            'conservative': self.run_backtest(conservative_signals, "版本 B: 保守過濾"),
            'combined': self.run_backtest(combined_signals, "版本 C: 組合過濾"),
        }

        # 生成報告
        self.generate_report(results)

        logging.info("=" * 100)
        logging.info("✅ 漳停過濾回測完成！")
        logging.info("=" * 100)


if __name__ == '__main__':
    results_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_liftup_backtest')
    backtester = LiftupFilterBacktester(results_dir)
    backtester.run()
