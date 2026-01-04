#!/usr/bin/env python3
"""
IC/IR 優化器：找出最強的做空訊號

流程：
1. 加載訓練數據 (2023-01-03 ~ 2025-06-01，~880 天)
2. 計算全部 56 因子
3. 計算每個因子的 IC (與次日報酬的相關性)
4. 優化多因子組合，找出最強信號
5. 生成可用於驗證集的信號定義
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
from analysis.ic_analysis import ICAnalyzer
from utils.data_loader import prepare_backtest_data
from backtest.backtester_capital_constrained import CapitalConstrainedBacktester

# 配置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)


class ICIROptimizer:
    """IC/IR 優化引擎"""

    def __init__(self):
        self.training_start = pd.Timestamp('2023-01-03')
        self.training_end = pd.Timestamp('2025-06-01')
        self.verification_start = pd.Timestamp('2025-06-02')
        self.verification_end = pd.Timestamp('2026-01-04')

        self.train_data = None
        self.train_factors = None
        self.ic_analyzer = None
        self.ic_report = None
        self.optimal_factors = None
        self.optimal_signal_def = None

    def run(self):
        """執行完整的 IC/IR 優化流程"""
        print("\n" + "=" * 100)
        print("IC/IR 優化器 - 找出最強做空訊號")
        print("=" * 100)

        # Step 1: 加載訓練數據
        self._load_training_data()

        # Step 2: 計算所有因子
        self._calculate_factors()

        # Step 3: 計算下一日報酬（短做空目標）
        self._calculate_next_day_returns()

        # Step 4: 執行 IC 分析
        self._perform_ic_analysis()

        # Step 5: 優化因子組合
        self._optimize_factor_combinations()

        # Step 6: 保存結果
        self._save_results()

        # Step 7: 生成報告
        self._generate_report()

        print("\n" + "=" * 100)
        print("✅ IC/IR 優化完成！")
        print("=" * 100)

        return self.optimal_signal_def

    def _load_training_data(self):
        """加載訓練數據 (2023-01-03 ~ 2025-06-01)"""
        print(f"\n1️⃣ 加載訓練數據...")
        print(f"   日期範圍: {self.training_start} ~ {self.training_end}")

        # 加載日線數據
        data_dir = '/Users/sony/ml_stock/dilsy_short/data'
        self.train_data = prepare_backtest_data(
            data_dir=data_dir,
            start_date=self.training_start.strftime('%Y-%m-%d'),
            end_date=self.training_end.strftime('%Y-%m-%d')
        )

        print(f"   ✓ 已加載 {len(self.train_data)} 筆記錄")
        print(f"   日期範圍: {self.train_data['date'].min()} ~ {self.train_data['date'].max()}")
        print(f"   股票數: {self.train_data['sid'].nunique()}")

    def _calculate_factors(self):
        """計算所有 56 因子"""
        print(f"\n2️⃣ 計算因子...")

        engine = PolarsFactorEngine(self.train_data)
        self.train_factors = engine.generate_all_factors()

        # 提取所有因子名稱（排除 sid, name, date, close, is_limit_up）
        exclude_cols = {'sid', 'name', 'date', 'close', 'is_limit_up'}
        self.all_factors = [col for col in self.train_factors.columns if col not in exclude_cols]

        print(f"   ✓ 計算完成")
        print(f"   因子總數: {len(self.all_factors)}")
        print(f"   數據記錄: {len(self.train_factors)}")

        # 驗證因子
        print(f"\n   因子統計:")
        for factor in self.all_factors[:5]:  # 顯示前 5 個
            valid_count = self.train_factors[factor].notna().sum()
            mean_val = self.train_factors[factor].mean()
            print(f"   - {factor:30s}: {valid_count:7d} 有效, 均值 {mean_val:10.4f}")
        print(f"   ... (還有 {len(self.all_factors)-5} 個因子)")

    def _calculate_next_day_returns(self):
        """計算次日報酬（做空目標）

        對於做空策略，報酬定義為：
        - 次日做空開盤價
        - 隔日（或之後）回補
        - 負報酬 = 做空盈利
        """
        print(f"\n3️⃣ 計算次日報酬（做空目標）...")

        # 因子是 T 日計算，用於 T+1 日做空
        # 所以需要計算 T+1 日的開盤價 vs 隔日回補的報酬

        # 簡化：計算 T+1 日開盤至 T+2 日收盤的報酬
        data_sorted = self.train_data.sort_values(['sid', 'date']).reset_index(drop=True)

        # 計算次日開盤至隔日收盤的報酬
        data_sorted['next_open'] = data_sorted.groupby('sid')['open'].shift(-1)
        data_sorted['next_next_close'] = data_sorted.groupby('sid')['close'].shift(-2)

        # 做空報酬 = -(next_open - next_next_close) / next_open
        # 負數表示做空盈利
        data_sorted['short_return'] = -(data_sorted['next_next_close'] - data_sorted['next_open']) / data_sorted['next_open']

        # 使用 entry_date 進行匹配（T日 → T+1日 entry）
        data_sorted['entry_date'] = data_sorted['date'] + pd.Timedelta(days=1)

        # 與因子合併
        self.train_factors = self.train_factors.merge(
            data_sorted[['sid', 'date', 'short_return', 'entry_date']],
            left_on=['sid', 'date'],
            right_on=['sid', 'date'],
            how='left'
        )

        # 移除無報酬的記錄
        self.train_factors = self.train_factors.dropna(subset=['short_return'])

        print(f"   ✓ 計算完成")
        print(f"   有效記錄: {len(self.train_factors)}")
        print(f"   報酬統計:")
        print(f"     均值: {self.train_factors['short_return'].mean():10.4f}")
        print(f"     標差: {self.train_factors['short_return'].std():10.4f}")
        print(f"     最小: {self.train_factors['short_return'].min():10.4f}")
        print(f"     最大: {self.train_factors['short_return'].max():10.4f}")

    def _perform_ic_analysis(self):
        """執行 IC 分析"""
        print(f"\n4️⃣ 執行 IC 分析...")

        # 準備 IC 分析器輸入
        factors_for_ic = self.train_factors[['sid', 'name', 'date'] + self.all_factors].copy()
        returns_for_ic = self.train_factors[['sid', 'entry_date', 'short_return']].copy()

        # 重命名以符合 ICAnalyzer 的期望
        returns_for_ic = returns_for_ic.rename(columns={'short_return': 'net_return'})

        returns_for_ic['entry_date'] = pd.to_datetime(returns_for_ic['entry_date'])
        factors_for_ic['date'] = pd.to_datetime(factors_for_ic['date'])

        # 創建 IC 分析器
        self.ic_analyzer = ICAnalyzer(factors_for_ic, returns_for_ic)

        # 計算所有因子的 IC
        print(f"   計算 IC...")
        self.ic_report = self.ic_analyzer.generate_ic_report()

        # 顯示結果
        print(f"\n   ✓ IC 分析完成")
        print(f"   有效因子總數: {len(self.ic_report)}")

        # 顯示 Top 20 因子
        print(f"\n   【Top 20 因子（按 IC 絕對值）】")
        print(f"   {'排名':3s} {'因子名':30s} {'IC':10s} {'P-value':10s} {'有效性':8s} {'Q5-Q1':8s}")
        print(f"   {'-'*3} {'-'*30} {'-'*10} {'-'*10} {'-'*8} {'-'*8}")

        for idx, (_, row) in enumerate(self.ic_report.head(20).iterrows(), 1):
            significant = '✓' if row['significant'] else '✗'
            print(f"   {idx:3d} {row['factor']:30s} {row['ic']:10.6f} {row['pvalue']:10.4f} {significant:8s} {row['q5_q1_spread']:8.4f}")

        # 儲存 IC 報告
        report_file = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results') / 'ic_analysis_report.csv'
        report_file.parent.mkdir(parents=True, exist_ok=True)
        self.ic_report.to_csv(report_file, index=False)
        print(f"\n   IC 報告已保存: {report_file}")

    def _optimize_factor_combinations(self):
        """優化因子組合，找出最強信號"""
        print(f"\n5️⃣ 優化因子組合...")

        # 獲取統計顯著且 IC 正向的因子
        valid_factors = self.ic_report[
            (self.ic_report['significant']) &
            (self.ic_report['ic'] > 0.01)
        ]['factor'].tolist()

        print(f"   統計顯著的正 IC 因子: {len(valid_factors)}")
        print(f"   因子列表: {valid_factors}")

        # 測試不同的因子組合
        combinations = []

        # 組合 1: Top 5
        top_5 = self.ic_report.head(5)['factor'].tolist()
        combinations.append(('Top 5 (最高 IC)', top_5))

        # 組合 2: Top 10
        top_10 = self.ic_report.head(10)['factor'].tolist()
        combinations.append(('Top 10 (最高 IC)', top_10))

        # 組合 3: 所有顯著因子
        if valid_factors:
            combinations.append(('所有顯著因子', valid_factors))

        # 組合 4: Top 3 (最保守)
        top_3 = self.ic_report.head(3)['factor'].tolist()
        combinations.append(('Top 3 (最保守)', top_3))

        # 評估每個組合
        print(f"\n   【評估因子組合】")
        print(f"   {'組合名':20s} {'因子數':6s} {'平均IC':8s} {'組合IC':8s} {'推薦':6s}")
        print(f"   {'-'*20} {'-'*6} {'-'*8} {'-'*8} {'-'*6}")

        best_combination = None
        best_score = -1

        for combo_name, combo_factors in combinations:
            # 計算組合的 IC
            combo_ic_values = self.ic_report[self.ic_report['factor'].isin(combo_factors)]['ic'].values

            if len(combo_ic_values) > 0:
                avg_ic = combo_ic_values.mean()
                # 簡單組合 IC（使用均值）
                combo_ic = avg_ic

                # 組合得分：使用平均 IC 和因子數的平衡
                score = combo_ic * np.sqrt(len(combo_factors))

                is_best = '⭐' if score > best_score else ''
                print(f"   {combo_name:20s} {len(combo_factors):6d} {avg_ic:8.6f} {combo_ic:8.6f} {is_best:6s}")

                if score > best_score:
                    best_score = score
                    best_combination = (combo_name, combo_factors)

        if best_combination:
            self.optimal_factors = best_combination[1]
            print(f"\n   ✓ 最優組合: {best_combination[0]}")
            print(f"   因子數: {len(self.optimal_factors)}")
        else:
            # 降級：使用 Top 5
            self.optimal_factors = self.ic_report.head(5)['factor'].tolist()
            print(f"\n   ✓ 使用 Top 5 因子作為備選")

        print(f"\n   最優因子清單:")
        for idx, factor in enumerate(self.optimal_factors, 1):
            ic_row = self.ic_report[self.ic_report['factor'] == factor].iloc[0]
            print(f"     {idx}. {factor:30s} (IC={ic_row['ic']:8.6f}, p={ic_row['pvalue']:.4f})")

        # 生成信號定義
        self._define_optimal_signal()

    def _define_optimal_signal(self):
        """基於最優因子生成信號定義"""
        print(f"\n6️⃣ 生成信號定義...")

        self.optimal_signal_def = {
            'training_period': {
                'start_date': self.training_start.strftime('%Y-%m-%d'),
                'end_date': self.training_end.strftime('%Y-%m-%d'),
            },
            'verification_period': {
                'start_date': self.verification_start.strftime('%Y-%m-%d'),
                'end_date': self.verification_end.strftime('%Y-%m-%d'),
            },
            'signal_type': 'short_ranking',
            'signal_name': f"Top {len(self.optimal_factors)} IC 加權信號",
            'factors': self.optimal_factors,
            'weights': self._calculate_factor_weights(),
            'percentile_threshold': 80,  # 取排名後 20% 做空
            'min_turnover': 10_000_000,  # 1000 萬成交額
            'capital_limits': {
                'limit_1': 500_000,     # 50 萬
                'limit_2': 1_000_000,   # 100 萬
            },
            'min_position_size': 1000,  # 1 張
            'description': f"使用 IC 分析找到的最優 {len(self.optimal_factors)} 個因子組合，加權等同平均排名"
        }

        print(f"   ✓ 信號定義完成")
        print(f"   信號名稱: {self.optimal_signal_def['signal_name']}")
        print(f"   因子數: {len(self.optimal_factors)}")
        print(f"   百分位閾值: {self.optimal_signal_def['percentile_threshold']}%")

    def _calculate_factor_weights(self) -> Dict[str, float]:
        """計算因子權重（基於 IC）"""
        weights = {}

        for factor in self.optimal_factors:
            ic_row = self.ic_report[self.ic_report['factor'] == factor].iloc[0]
            ic_value = max(ic_row['ic'], 0.001)  # 避免零權重
            weights[factor] = float(ic_value)

        # 正規化
        total = sum(weights.values())
        weights = {k: v/total for k, v in weights.items()}

        return weights

    def _save_results(self):
        """保存結果"""
        print(f"\n7️⃣ 保存結果...")

        results_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results')
        results_dir.mkdir(parents=True, exist_ok=True)

        # 保存信號定義
        signal_file = results_dir / 'optimal_signal_definition.json'
        with open(signal_file, 'w', encoding='utf-8') as f:
            json.dump(self.optimal_signal_def, f, indent=2, ensure_ascii=False)
        print(f"   ✓ 信號定義: {signal_file}")

        # 保存 IC 報告
        ic_file = results_dir / 'ic_analysis_full_report.csv'
        self.ic_report.to_csv(ic_file, index=False)
        print(f"   ✓ IC 報告: {ic_file}")

        # 保存最優因子權重
        weights_file = results_dir / 'optimal_factor_weights.json'
        with open(weights_file, 'w', encoding='utf-8') as f:
            json.dump(self.optimal_signal_def['weights'], f, indent=2, ensure_ascii=False)
        print(f"   ✓ 因子權重: {weights_file}")

    def _generate_report(self):
        """生成人類可讀的報告"""
        print(f"\n8️⃣ 生成報告...")

        report_lines = [
            "=" * 100,
            "IC/IR 優化報告 - 最強做空訊號識別",
            "=" * 100,
            "",
            f"執行日期: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "【訓練數據】",
            f"  時間範圍: {self.training_start} ~ {self.training_end}",
            f"  記錄數: {len(self.train_factors)}",
            f"  股票數: {self.train_factors['sid'].nunique()}",
            "",
            "【因子分析】",
            f"  因子總數: {len(self.all_factors)}",
            f"  統計顯著因子: {(self.ic_report['significant']).sum()}",
            f"  正 IC 因子: {(self.ic_report['ic'] > 0).sum()}",
            "",
            "【Top 10 因子】",
        ]

        for idx, (_, row) in enumerate(self.ic_report.head(10).iterrows(), 1):
            report_lines.append(
                f"  {idx:2d}. {row['factor']:30s} "
                f"IC={row['ic']:8.6f} p={row['pvalue']:.4f} "
                f"Q5-Q1={row['q5_q1_spread']:8.4f}"
            )

        report_lines.extend([
            "",
            "【最優信號定義】",
            f"  信號名稱: {self.optimal_signal_def['signal_name']}",
            f"  因子數: {len(self.optimal_factors)}",
            f"  百分位閾值: {self.optimal_signal_def['percentile_threshold']}%",
            "",
            "  因子清單及權重:",
        ])

        for idx, factor in enumerate(self.optimal_factors, 1):
            weight = self.optimal_signal_def['weights'][factor]
            report_lines.append(f"    {idx:2d}. {factor:30s} 權重={weight:.4f}")

        report_lines.extend([
            "",
            "【驗證配置】",
            f"  時間範圍: {self.verification_start} ~ {self.verification_end}",
            f"  日期數: ~216 天",
            f"  驗證方法: 日度 rolling，每日使用該信號進行做空回測",
            "",
            "【後續步驟】",
            "  1. 使用該信號在驗證集上進行日度 Rolling 回測",
            "  2. 計算 2025-06-02 ~ 2026-01-04 的日度績效",
            "  3. 聚合成月度績效統計",
            "  4. 與 Phase 5 (Walk-Forward) 進行對比",
            "",
            "=" * 100,
        ])

        report_text = "\n".join(report_lines)

        report_file = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results') / 'ic_optimization_report.txt'
        with open(report_file, 'w', encoding='utf-8') as f:
            f.write(report_text)

        print(report_text)
        print(f"\n   ✓ 報告已保存: {report_file}")


def main():
    """主程式"""
    optimizer = ICIROptimizer()
    signal_def = optimizer.run()

    return signal_def


if __name__ == '__main__':
    main()
