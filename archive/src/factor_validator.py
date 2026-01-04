"""
因子驗證器 - 時間穩定性、相關性分析、報告生成
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import json
import logging

logger = logging.getLogger(__name__)


class FactorValidator:
    """因子驗證工具"""

    def __init__(self, ic_report: pd.DataFrame):
        """
        Args:
            ic_report: 從 ICAnalyzer.generate_ic_report() 得到的報告
        """
        self.ic_report = ic_report.copy()
        logger.info(f"FactorValidator initialized with {len(self.ic_report)} factors")

    def filter_by_significance(self, pvalue_threshold: float = 0.05,
                              min_ic_abs: float = 0.005) -> pd.DataFrame:
        """按統計顯著性篩選因子"""
        filtered = self.ic_report[
            (self.ic_report['pvalue'] < pvalue_threshold) &
            (np.abs(self.ic_report['ic']) > min_ic_abs)
        ].copy()

        logger.info(f"Filtered to {len(filtered)} significant factors")
        return filtered

    def analyze_ic_distribution(self) -> Dict:
        """分析 IC 分佈"""
        ic_values = self.ic_report['ic'].dropna()

        return {
            'mean': float(ic_values.mean()),
            'median': float(ic_values.median()),
            'std': float(ic_values.std()),
            'min': float(ic_values.min()),
            'max': float(ic_values.max()),
            'positive_count': int((ic_values > 0).sum()),
            'negative_count': int((ic_values < 0).sum()),
            'zero_count': int((ic_values == 0).sum()),
        }

    def get_factor_groups(self) -> Dict[str, List[str]]:
        """按因子族群分類"""
        groups = {}

        for _, row in self.ic_report.iterrows():
            factor_name = row['factor']
            # 提取族群名稱 (e.g., "volume_vol_abs" -> "volume")
            group = factor_name.split('_')[0]

            if group not in groups:
                groups[group] = []
            groups[group].append(factor_name)

        return groups

    def get_top_factors_by_group(self, top_n: int = 3) -> Dict[str, List[str]]:
        """按族群獲取 Top N 因子"""
        groups = self.get_factor_groups()
        result = {}

        for group, factors in groups.items():
            group_report = self.ic_report[self.ic_report['factor'].isin(factors)]
            top_factors = group_report.nlargest(top_n, 'ic')['factor'].tolist()
            result[group] = top_factors

        return result

    def calculate_correlation_matrix(self, factors_df: pd.DataFrame,
                                    factor_list: List[str] = None) -> np.ndarray:
        """計算因子相關性矩陣"""
        if factor_list is None:
            # 用 Top 20 因子
            factor_list = self.ic_report.head(20)['factor'].tolist()

        # 篩選因子
        selected_factors = [f for f in factor_list if f in factors_df.columns]

        if not selected_factors:
            logger.warning("No factors found in dataframe")
            return None

        # 計算相關性
        correlation_matrix = factors_df[selected_factors].corr()

        return correlation_matrix

    def find_highly_correlated_pairs(self, correlation_matrix: np.ndarray,
                                    factor_list: List[str],
                                    threshold: float = 0.7) -> List[Tuple]:
        """找出高度相關的因子對"""
        if correlation_matrix is None:
            return []

        pairs = []
        for i in range(len(factor_list)):
            for j in range(i + 1, len(factor_list)):
                corr = correlation_matrix.iloc[i, j]
                if abs(corr) > threshold:
                    pairs.append((factor_list[i], factor_list[j], corr))

        # 按相關係數絕對值排序
        pairs = sorted(pairs, key=lambda x: abs(x[2]), reverse=True)

        return pairs

    def generate_validation_report(self, top_n: int = 20) -> Dict:
        """生成完整的驗證報告"""
        # 篩選顯著因子
        significant = self.filter_by_significance()

        # Top N 因子
        top_factors = significant.head(top_n)

        # IC 分佈
        ic_dist = self.analyze_ic_distribution()

        # 按族群分類
        groups = self.get_factor_groups()
        top_by_group = self.get_top_factors_by_group(top_n=3)

        # 正負因子統計
        positive_factors = significant[significant['ic'] > 0]
        negative_factors = significant[significant['ic'] < 0]

        report = {
            'summary': {
                'total_factors': len(self.ic_report),
                'significant_factors': len(significant),
                'significant_pct': f"{len(significant) / len(self.ic_report) * 100:.1f}%",
            },
            'ic_distribution': ic_dist,
            'factor_groups': {
                'total_groups': len(groups),
                'groups': {k: len(v) for k, v in groups.items()},
            },
            'top_factors': top_factors[['factor', 'ic', 'pvalue', 'q5_q1_spread']].to_dict('records'),
            'top_by_group': top_by_group,
            'positive_factors': {
                'count': len(positive_factors),
                'pct': f"{len(positive_factors) / len(significant) * 100:.1f}%",
                'avg_ic': float(positive_factors['ic'].mean()),
            },
            'negative_factors': {
                'count': len(negative_factors),
                'pct': f"{len(negative_factors) / len(significant) * 100:.1f}%",
                'avg_ic': float(negative_factors['ic'].mean()),
            },
        }

        return report

    def generate_markdown_report(self, report: Dict, output_path: str):
        """生成 Markdown 格式的報告"""
        md = []

        md.append("# 因子發現 IC 分析報告\n")

        # 摘要
        md.append("## 摘要\n")
        summary = report['summary']
        md.append(f"- **總因子數**: {summary['total_factors']}")
        md.append(f"- **顯著因子數**: {summary['significant_factors']} ({summary['significant_pct']})")
        md.append("")

        # IC 分佈
        md.append("## IC 分佈統計\n")
        ic_dist = report['ic_distribution']
        md.append(f"- **平均 IC**: {ic_dist['mean']:.6f}")
        md.append(f"- **中位數 IC**: {ic_dist['median']:.6f}")
        md.append(f"- **標準差**: {ic_dist['std']:.6f}")
        md.append(f"- **正向因子**: {ic_dist['positive_count']}")
        md.append(f"- **負向因子**: {ic_dist['negative_count']}")
        md.append("")

        # 因子族群
        md.append("## 因子族群分佈\n")
        groups = report['factor_groups']
        md.append(f"- **總族群數**: {groups['total_groups']}")
        md.append("")
        for group, count in groups['groups'].items():
            md.append(f"  - **{group}**: {count} 個因子")
        md.append("")

        # Top 因子
        md.append("## Top 20 有效因子\n")
        md.append("| 排名 | 因子名稱 | IC | P-Value | Q5-Q1 Spread |")
        md.append("|------|--------|----|---------|--------------")
        for i, factor_info in enumerate(report['top_factors'], 1):
            md.append(f"| {i} | {factor_info['factor']} | "
                     f"{factor_info['ic']:.6f} | "
                     f"{factor_info['pvalue']:.4f} | "
                     f"{factor_info['q5_q1_spread']:.6f} |")
        md.append("")

        # 按族群 Top 因子
        md.append("## 各族群 Top 3 因子\n")
        for group, factors in report['top_by_group'].items():
            md.append(f"**{group}**:")
            for factor in factors:
                factor_info = next((f for f in report['top_factors'] if f['factor'] == factor), None)
                if factor_info:
                    md.append(f"  - {factor} (IC: {factor_info['ic']:.6f})")
            md.append("")

        # 正負因子分析
        md.append("## 正負因子分析\n")
        pos = report['positive_factors']
        neg = report['negative_factors']
        md.append(f"**正向因子** (與報酬正相關):")
        md.append(f"  - 數量: {pos['count']} ({pos['pct']})")
        md.append(f"  - 平均 IC: {pos['avg_ic']:.6f}")
        md.append("")
        md.append(f"**負向因子** (與報酬負相關):")
        md.append(f"  - 數量: {neg['count']} ({neg['pct']})")
        md.append(f"  - 平均 IC: {neg['avg_ic']:.6f}")
        md.append("")

        # 結論
        md.append("## 結論與建議\n")
        sig_pct = float(summary['significant_pct'].rstrip('%'))
        if sig_pct > 30:
            md.append("✅ **因子信號強度良好** - 有 30% 以上的因子在統計上顯著")
        elif sig_pct > 10:
            md.append("⚠️ **因子信號中等** - 約 10-30% 的因子在統計上顯著")
        else:
            md.append("❌ **因子信號較弱** - 少於 10% 的因子在統計上顯著")

        md.append("")
        md.append("### 下一步行動:")
        md.append("1. 選擇 Top 20 因子進行組合優化")
        md.append("2. 執行分層驗證 (按年度、按市場狀態)")
        md.append("3. 檢查因子相關性，設計非冗餘組合")
        md.append("4. 進行樣本外驗證 (Walk-forward)")

        # 寫入文件
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(md))

        logger.info(f"Markdown report saved to {output_path}")

    def save_json_report(self, report: Dict, output_path: str):
        """保存 JSON 格式的報告"""
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        logger.info(f"JSON report saved to {output_path}")
