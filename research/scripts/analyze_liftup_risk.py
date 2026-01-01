"""
Phase 5: 漲停風險分析
分析漲停案例，識別哪些因子強烈導致漲停

時間切分:
- 2023 (訓練期): 識別漲停因子特徵，設計過濾規則
- 2024 (測試期): 驗證規則效果，計算改善

目標:
1. 只用 2023 數據提取漲停特徵
2. 在 2024 驗證過濾規則的効果
3. 設計完整的漲停過濾管道
"""

import pandas as pd
import numpy as np
import json
import logging
from pathlib import Path
from typing import Dict, List, Tuple
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.utils.data_loader import DataLoader, prepare_backtest_data
from src.analysis.factor_engine import FactorEngine

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)


class LiftupRiskAnalyzer:
    """漲停風險分析器 - Phase 5"""

    def __init__(self, data_dir: Path, results_dir: Path):
        self.data_dir = data_dir
        self.results_dir = results_dir
        self.results_dir.mkdir(parents=True, exist_ok=True)

        self.train_data = None  # 2023
        self.test_data = None   # 2024
        self.train_factors = None
        self.test_factors = None
        self.factor_names = None

    def load_data(self):
        """加載 2023-2024 數據"""
        logging.info("【Step 1】📥 加載訓練期 (2023) 和測試期 (2024) 數據...")

        # 加載完整 2023-2024 數據
        # prepare_backtest_data 期望路徑是 /Users/sony/ml_stock/stock/data
        # 它會自動加上 raw/daily_quotes_parquet
        full_data = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date='2023-01-01',
            end_date='2024-12-31'
        )

        # 分割訓練期和測試期
        self.train_data = full_data[
            (full_data['date'] >= '2023-01-01') &
            (full_data['date'] <= '2023-12-31')
        ].copy()

        self.test_data = full_data[
            (full_data['date'] >= '2024-01-01') &
            (full_data['date'] <= '2024-12-31')
        ].copy()

        logging.info(f"✓ 訓練期 (2023): {len(self.train_data):,} 條記錄")
        logging.info(f"  └─ 漲停: {self.train_data['is_limit_up'].sum():,} 筆 ({self.train_data['is_limit_up'].sum()/len(self.train_data)*100:.2f}%)")
        logging.info(f"✓ 測試期 (2024): {len(self.test_data):,} 條記錄")
        logging.info(f"  └─ 漲停: {self.test_data['is_limit_up'].sum():,} 筆 ({self.test_data['is_limit_up'].sum()/len(self.test_data)*100:.2f}%)")

    def calculate_factors(self):
        """計算訓練期和測試期因子"""
        logging.info("【Step 2】🧮 計算因子...")

        # 訓練期
        logging.info("  計算訓練期 (2023) 因子...")
        train_engine = FactorEngine(self.train_data)
        self.train_factors = train_engine.generate_all_factors()

        # 測試期
        logging.info("  計算測試期 (2024) 因子...")
        test_engine = FactorEngine(self.test_data)
        self.test_factors = test_engine.generate_all_factors()

        # 提取因子名稱
        self.factor_names = [col for col in self.train_factors.columns
                            if col not in ['sid', 'name', 'date', 'close', 'is_limit_up',
                                          'open', 'high', 'low', 'volume', 'turnover']]

        logging.info(f"✓ 計算了 {len(self.factor_names)} 個因子")

    def analyze_train_liftup_characteristics(self) -> Dict:
        """【訓練期分析】分析漲停股票的特徵 (只用 2023)"""
        logging.info("【Step 3】📊 在訓練期 (2023) 分析漲停股票特徵...")

        # 分離漲停和正常
        liftup_mask = self.train_factors['is_limit_up'] == 1
        normal_mask = self.train_factors['is_limit_up'] == 0

        liftup_data = self.train_factors[liftup_mask]
        normal_data = self.train_factors[normal_mask]

        logging.info(f"✓ 訓練期漲停: {liftup_mask.sum():,} ({liftup_mask.sum()/len(self.train_factors)*100:.2f}%)")

        characteristics = {
            'liftup_count': int(liftup_mask.sum()),
            'normal_count': int(normal_mask.sum()),
            'liftup_rate': float(liftup_mask.sum() / len(self.train_factors)),
        }

        # 基礎特徵
        logging.info("  計算基礎特徵...")
        basic_features = {}
        for col in ['close', 'volume', 'turnover']:
            if col in self.train_factors.columns:
                liftup_mean = liftup_data[col].mean()
                normal_mean = normal_data[col].mean()
                diff_pct = (liftup_mean - normal_mean) / normal_mean * 100 if normal_mean != 0 else 0

                basic_features[f'{col}_liftup_mean'] = float(liftup_mean)
                basic_features[f'{col}_normal_mean'] = float(normal_mean)
                basic_features[f'{col}_diff_pct'] = float(diff_pct)

        characteristics['basic_features'] = basic_features

        return characteristics, liftup_data, normal_data

    def calculate_factor_ic(self, liftup_data: pd.DataFrame, normal_data: pd.DataFrame) -> Dict:
        """【訓練期分析】計算因子對漲停的 Information Coefficient (IC)"""
        logging.info("【Step 4】📈 計算因子 IC (Information Coefficient)...")

        factor_ics = {}

        for factor in self.factor_names:
            try:
                liftup_values = liftup_data[factor].dropna()
                normal_values = normal_data[factor].dropna()

                if len(liftup_values) < 10 or len(normal_values) < 10:
                    continue

                liftup_mean = liftup_values.mean()
                normal_mean = normal_values.mean()
                liftup_std = liftup_values.std()
                normal_std = normal_values.std()

                # 點雙序列相關 (漲停 vs 不漲停)
                combined = pd.concat([liftup_values, normal_values])
                labels = np.concatenate([np.ones(len(liftup_values)), np.zeros(len(normal_values))])
                correlation = np.corrcoef(combined, labels)[0, 1]
                if np.isnan(correlation):
                    correlation = 0

                # Cohen's d
                pooled_std = np.sqrt(((len(liftup_values)-1)*liftup_std**2 +
                                     (len(normal_values)-1)*normal_std**2) /
                                    (len(liftup_values) + len(normal_values) - 2))
                cohens_d = (liftup_mean - normal_mean) / pooled_std if pooled_std > 0 else 0

                factor_ics[factor] = {
                    'liftup_mean': float(liftup_mean),
                    'normal_mean': float(normal_mean),
                    'mean_diff': float(liftup_mean - normal_mean),
                    'mean_diff_pct': float((liftup_mean - normal_mean) / abs(normal_mean) * 100) if normal_mean != 0 else 0,
                    'correlation': float(correlation),
                    'cohens_d': float(cohens_d),
                    'liftup_count': int(len(liftup_values)),
                    'normal_count': int(len(normal_values)),
                }

            except Exception as e:
                logging.debug(f"跳過因子 {factor}: {e}")
                continue

        # 按相關性排序
        sorted_ics = sorted(factor_ics.items(),
                          key=lambda x: abs(x[1]['correlation']),
                          reverse=True)

        logging.info(f"✓ 計算了 {len(factor_ics)} 個因子的 IC")
        logging.info("\n🎯 Top 10 漲停預測因子 (訓練期):")
        for i, (factor, metrics) in enumerate(sorted_ics[:10]):
            logging.info(f"  {i+1}. {factor}")
            logging.info(f"     相關性: {metrics['correlation']:+.4f}, 效應量: {metrics['cohens_d']:+.4f}")

        return dict(sorted_ics)

    def design_filtering_rules(self, factor_ics: Dict) -> Dict:
        """【訓練期設計】設計漲停過濾規則"""
        logging.info("【Step 5】🎯 在訓練期設計漲停過濾規則...")

        # 強預測因子
        strong_predictors = {
            factor: metrics
            for factor, metrics in factor_ics.items()
            if abs(metrics['correlation']) > 0.05 or abs(metrics['cohens_d']) > 0.3
        }

        logging.info(f"✓ 識別 {len(strong_predictors)} 個強預測因子")

        # 設計規則
        rules = {}

        for factor, metrics in list(strong_predictors.items())[:10]:
            if metrics['correlation'] > 0:  # 高值 → 高漲停率
                percentile_75 = self.train_factors[factor].quantile(0.75)
                rules[factor] = {
                    'filter_type': 'exclude_high',
                    'threshold': float(percentile_75),
                    'description': f"排除 {factor} > {percentile_75:.4f} (前 25%)",
                    'correlation': metrics['correlation'],
                    'cohens_d': metrics['cohens_d'],
                }
            else:  # 低值 → 高漲停率
                percentile_25 = self.train_factors[factor].quantile(0.25)
                rules[factor] = {
                    'filter_type': 'exclude_low',
                    'threshold': float(percentile_25),
                    'description': f"排除 {factor} < {percentile_25:.4f} (後 25%)",
                    'correlation': metrics['correlation'],
                    'cohens_d': metrics['cohens_d'],
                }

        logging.info("\n📋 推薦的漲停過濾規則:")
        for factor, rule in rules.items():
            logging.info(f"  {rule['description']}")

        return rules

    def evaluate_rules_on_test_data(self, rules: Dict) -> Dict:
        """【測試期驗證】在測試期 (2024) 驗證過濾規則的效果"""
        logging.info("【Step 6】⚖️ 在測試期 (2024) 驗證過濾規則效果...")

        # 原始統計
        test_liftup_count = (self.test_factors['is_limit_up'] == 1).sum()
        test_total = len(self.test_factors)
        original_liftup_rate = test_liftup_count / test_total

        # 模擬應用規則
        filtered_test = self.test_factors.copy()
        excluded_count = 0

        for factor, rule in rules.items():
            if rule['filter_type'] == 'exclude_high':
                mask = filtered_test[factor] <= rule['threshold']
            elif rule['filter_type'] == 'exclude_low':
                mask = filtered_test[factor] >= rule['threshold']
            else:
                continue

            excluded_count += (~mask).sum()
            filtered_test = filtered_test[mask]

        # 計算改善
        filtered_liftup_count = (filtered_test['is_limit_up'] == 1).sum()
        filtered_liftup_rate = filtered_liftup_count / len(filtered_test) if len(filtered_test) > 0 else 0

        effect = {
            'test_period': '2024',
            'original_records': int(test_total),
            'original_liftup_count': int(test_liftup_count),
            'original_liftup_rate': float(original_liftup_rate),
            'excluded_records': int(excluded_count),
            'excluded_rate': float(excluded_count / test_total),
            'filtered_records': int(len(filtered_test)),
            'filtered_liftup_count': int(filtered_liftup_count),
            'filtered_liftup_rate': float(filtered_liftup_rate),
            'liftup_rate_reduction_pct': float((original_liftup_rate - filtered_liftup_rate) / original_liftup_rate * 100) if original_liftup_rate > 0 else 0,
        }

        logging.info(f"✓ 原始漲停率 (2024): {original_liftup_rate*100:.2f}% ({test_liftup_count:,}/{test_total:,})")
        logging.info(f"✓ 過濾後漲停率: {filtered_liftup_rate*100:.2f}% ({filtered_liftup_count:,}/{len(filtered_test):,})")
        logging.info(f"✓ 排除記錄: {excluded_count:,} ({excluded_count/test_total*100:.1f}%)")
        logging.info(f"✓ 漲停率改善: {effect['liftup_rate_reduction_pct']:.1f}%")

        return effect

    def generate_report(self, characteristics: Dict, factor_ics: Dict,
                       rules: Dict, test_effect: Dict):
        """生成完整報告"""
        logging.info("【Step 7】📄 生成漳停分析報告...")

        report = f"""
╔{'='*100}╗
║{'漲停風險分析報告 - Phase 5 (時間切分版本)'.center(100)}║
╚{'='*100}╝

【分析方法】

訓練期 (2023):
  - 用途: 識別漳停特徵，計算因子 IC
  - 目標: 設計漳停過濾規則

測試期 (2024):
  - 用途: 驗證過濾規則在新數據上的效果
  - 目標: 評估改善潛力

【訓練期 (2023) 數據概況】

漳停筆數: {characteristics['liftup_count']:,}
正常筆數: {characteristics['normal_count']:,}
漳停率: {characteristics['liftup_rate']*100:.2f}%

【Top 10 漳停預測因子 (訓練期計算)】

因子名稱                                    | 相關性    | Cohen's d | 漳停均值  | 正常均值  |
"""

        for i, (factor, metrics) in enumerate(list(factor_ics.items())[:10]):
            report += f"{factor:40} | {metrics['correlation']:>8.4f} | {metrics['cohens_d']:>9.4f} | {metrics['liftup_mean']:>9.4f} | {metrics['normal_mean']:>9.4f} |\n"

        report += f"""
【推薦的漳停過濾規則】

"""
        for i, (factor, rule) in enumerate(rules.items(), 1):
            report += f"{i}. {rule['description']}\n   相關性: {rule['correlation']:+.4f} | 效應量: {rule['cohens_d']:+.4f}\n"

        report += f"""
【測試期 (2024) 效果驗證】

原始數據 (無過濾):
  - 總筆數: {test_effect['original_records']:,}
  - 漳停筆數: {test_effect['original_liftup_count']:,}
  - 漳停率: {test_effect['original_liftup_rate']*100:.2f}%

過濾後數據 (應用規則):
  - 總筆數: {test_effect['filtered_records']:,}
  - 漳停筆數: {test_effect['filtered_liftup_count']:,}
  - 漳停率: {test_effect['filtered_liftup_rate']*100:.2f}%

改善效果:
  - 排除筆數: {test_effect['excluded_records']:,} ({test_effect['excluded_rate']*100:.1f}% 的原始數據)
  - 漳停率降低: {test_effect['liftup_rate_reduction_pct']:.1f}%

【預期報酬改善】

假設:
  - 每次漳停造成 15-18% 的損失
  - 原始漳停率: {test_effect['original_liftup_rate']*100:.2f}%
  - 過濾後漳停率: {test_effect['filtered_liftup_rate']*100:.2f}%
  - 年化報酬: 2024 實際 103.94% (來自 Phase 4)

預期改善:
  - 消除的漳停損失: {(test_effect['original_liftup_rate'] - test_effect['filtered_liftup_rate']) * 15 * 100:.1f}-{(test_effect['original_liftup_rate'] - test_effect['filtered_liftup_rate']) * 18 * 100:.1f} 基點
  - 預期新年化: 104-105%+ (如無其他改變)

【後續步驟】

1. ✅ Phase 5 Layer 1: 完成漳停分析 (本報告)
2. ⏳ Phase 5 Layer 2: 實現新因子 (phys_force_20d, ma_squeeze, symplectic_area)
3. ⏳ Phase 5 Layer 3: 整合優化並回測

下一步: 創建 liftup_filter_backtest.py，在 Plan B 上應用過濾規則進行完整回測驗證。
"""

        # 保存
        report_path = self.results_dir / 'liftup_analysis_report.txt'
        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(report)

        logging.info(f"✓ 報告已保存: {report_path}")
        print(report)

        # 詳細數據 JSON
        data_path = self.results_dir / 'liftup_analysis_detailed.json'
        with open(data_path, 'w', encoding='utf-8') as f:
            json.dump({
                'train_characteristics': characteristics,
                'factor_ics': {k: v for k, v in factor_ics.items()},
                'rules': rules,
                'test_validation': test_effect,
            }, f, indent=2, ensure_ascii=False)

        logging.info(f"✓ 詳細數據已保存: {data_path}")

    def run(self):
        """執行完整分析流程"""
        logging.info("=" * 100)
        logging.info("開始執行 Phase 5 漲停風險分析")
        logging.info("=" * 100)

        self.load_data()
        self.calculate_factors()
        characteristics, liftup_data, normal_data = self.analyze_train_liftup_characteristics()
        factor_ics = self.calculate_factor_ic(liftup_data, normal_data)
        rules = self.design_filtering_rules(factor_ics)
        test_effect = self.evaluate_rules_on_test_data(rules)
        self.generate_report(characteristics, factor_ics, rules, test_effect)

        logging.info("=" * 100)
        logging.info("✅ 漲停風險分析完成！")
        logging.info("=" * 100)


if __name__ == '__main__':
    data_dir = Path('/Users/sony/ml_stock/stock/data/raw/daily_quotes_parquet')
    results_dir = Path('/Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_liftup_analysis')

    analyzer = LiftupRiskAnalyzer(data_dir, results_dir)
    analyzer.run()
