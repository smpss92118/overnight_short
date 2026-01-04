"""
IC (Information Coefficient) 分析工具

IC = 因子值 與 T+1日報酬 的相關係數
- IC > 0.01: 有弱信號
- IC > 0.03: 有中等信號
- IC > 0.05: 有強信號
- IC p-value < 0.05: 統計顯著

分層分析 (Quintile Analysis):
- 將因子分成 5 組
- 計算每組的平均報酬
- 如果高組報酬 > 低組報酬，因子有效
"""

import pandas as pd
import numpy as np
from scipy import stats
from typing import Dict, Tuple, List
import logging

logger = logging.getLogger(__name__)


class ICAnalyzer:
    """IC 分析工具"""

    def __init__(self, factors_df: pd.DataFrame, returns_df: pd.DataFrame):
        """
        Args:
            factors_df: 因子 DataFrame (包含 T 日因子值)
            returns_df: 報酬 DataFrame (包含 T+1 日報酬)
        """
        self.factors = factors_df.copy()
        self.returns = returns_df.copy()

        # 合併因子與報酬
        self.merged = self._merge_data()

        logger.info(f"ICAnalyzer initialized with {len(self.merged)} records")

    def _merge_data(self) -> pd.DataFrame:
        """合併因子和報酬數據"""
        # factors 中的 date 對應於 T 日
        # returns 中的 entry_date 對應於 T+1 日進場
        # 所以要用 factors.date + 1 day 去匹配 returns.entry_date

        factors_copy = self.factors.copy()
        factors_copy['next_date'] = pd.to_datetime(factors_copy['date']) + pd.Timedelta(days=1)

        returns_copy = self.returns.copy()
        returns_copy['entry_date'] = pd.to_datetime(returns_copy['entry_date'])

        # 左連接（factors 為主）
        merged = factors_copy.merge(
            returns_copy[['sid', 'entry_date', 'net_return']],
            left_on=['sid', 'next_date'],
            right_on=['sid', 'entry_date'],
            how='left'
        )

        # 移除 NaN returns
        merged = merged.dropna(subset=['net_return'])

        logger.info(f"Merged {len(merged)} records with valid returns")

        return merged

    def calculate_ic(self) -> Dict[str, float]:
        """計算所有因子的 IC"""
        ic_dict = {}

        factor_cols = [col for col in self.merged.columns
                      if col not in ['sid', 'name', 'date', 'next_date', 'entry_date',
                                    'close', 'is_limit_up', 'net_return']]

        for factor in factor_cols:
            # 移除 NaN
            valid_mask = self.merged[factor].notna() & self.merged['net_return'].notna()
            factor_values = self.merged.loc[valid_mask, factor].values
            returns_values = self.merged.loc[valid_mask, 'net_return'].values

            if len(factor_values) < 10:  # 至少需要 10 個數據點
                ic_dict[factor] = np.nan
                continue

            # 計算 Pearson IC
            ic, pvalue = stats.pearsonr(factor_values, returns_values)
            ic_dict[factor] = {
                'ic': ic,
                'pvalue': pvalue,
                'n': len(factor_values),
                'significant': pvalue < 0.05,
            }

        return ic_dict

    def calculate_ic_by_period(self, period: str = 'Y') -> Dict[str, pd.DataFrame]:
        """按時間段計算 IC (年、月等)"""
        self.merged['year_month'] = pd.to_datetime(self.merged['date']).dt.to_period(period)

        ic_by_period = {}

        factor_cols = [col for col in self.merged.columns
                      if col not in ['sid', 'name', 'date', 'next_date', 'entry_date',
                                    'close', 'is_limit_up', 'net_return', 'year_month']]

        for factor in factor_cols:
            ics = []
            for period_val in sorted(self.merged['year_month'].unique()):
                subset = self.merged[self.merged['year_month'] == period_val]
                valid_mask = subset[factor].notna() & subset['net_return'].notna()

                if len(valid_mask) < 5:
                    continue

                factor_values = subset.loc[valid_mask, factor].values
                returns_values = subset.loc[valid_mask, 'net_return'].values

                ic, _ = stats.pearsonr(factor_values, returns_values)
                ics.append({'period': str(period_val), 'ic': ic})

            if ics:
                ic_by_period[factor] = pd.DataFrame(ics)

        return ic_by_period

    def quintile_analysis(self, factor_name: str, num_quintiles: int = 5) -> pd.DataFrame:
        """
        分層分析

        Args:
            factor_name: 因子名稱
            num_quintiles: 分層數量（default: 5）

        Returns:
            pd.DataFrame with quintile analysis results
        """
        if factor_name not in self.merged.columns:
            raise ValueError(f"Factor {factor_name} not found")

        valid_mask = self.merged[factor_name].notna() & self.merged['net_return'].notna()
        subset = self.merged[valid_mask].copy()

        # 分層
        subset[f'{factor_name}_quintile'] = pd.qcut(
            subset[factor_name],
            q=num_quintiles,
            labels=[f'Q{i}' for i in range(1, num_quintiles + 1)],
            duplicates='drop'
        )

        # 計算每層的統計
        quintile_stats = subset.groupby(f'{factor_name}_quintile')['net_return'].agg([
            ('count', 'count'),
            ('mean', 'mean'),
            ('median', 'median'),
            ('std', 'std'),
            ('min', 'min'),
            ('max', 'max'),
        ]).round(6)

        # 計算 Q5 - Q1 (Top - Bottom)
        mean_returns = subset.groupby(f'{factor_name}_quintile')['net_return'].mean()
        if len(mean_returns) >= 2:
            q5_q1_spread = mean_returns.iloc[-1] - mean_returns.iloc[0]
            q5_q1_tstat = self._calculate_tstat(
                subset[subset[f'{factor_name}_quintile'] == f'Q{num_quintiles}']['net_return'],
                subset[subset[f'{factor_name}_quintile'] == 'Q1']['net_return']
            )
        else:
            q5_q1_spread = np.nan
            q5_q1_tstat = np.nan

        quintile_stats.loc['Q5-Q1_spread'] = [np.nan, q5_q1_spread, np.nan, np.nan, np.nan, np.nan]
        quintile_stats.loc['Q5-Q1_tstat'] = [np.nan, q5_q1_tstat, np.nan, np.nan, np.nan, np.nan]

        return quintile_stats

    def _calculate_tstat(self, group1: pd.Series, group2: pd.Series) -> float:
        """計算兩組間的 t-statistic"""
        if len(group1) < 2 or len(group2) < 2:
            return np.nan

        t_stat, _ = stats.ttest_ind(group1.dropna(), group2.dropna())
        return t_stat

    def quintile_analysis_all_factors(self, num_quintiles: int = 5) -> Dict[str, Dict]:
        """對所有因子進行分層分析"""
        factor_cols = [col for col in self.merged.columns
                      if col not in ['sid', 'name', 'date', 'next_date', 'entry_date',
                                    'close', 'is_limit_up', 'net_return']]

        results = {}

        for factor in factor_cols:
            try:
                quintile_result = self.quintile_analysis(factor, num_quintiles)
                # 提取 Q5-Q1 spread
                q5_q1_spread = quintile_result.loc['Q5-Q1_spread', 'mean']
                q5_q1_tstat = quintile_result.loc['Q5-Q1_tstat', 'mean']

                results[factor] = {
                    'q5_q1_spread': q5_q1_spread,
                    'q5_q1_tstat': q5_q1_tstat,
                    'q1_mean': quintile_result.loc['Q1', 'mean'],
                    'q5_mean': quintile_result.loc[f'Q{num_quintiles}', 'mean'],
                }
            except Exception as e:
                logger.warning(f"Failed quintile analysis for {factor}: {e}")
                continue

        return results

    def generate_ic_report(self) -> pd.DataFrame:
        """生成 IC 報告"""
        ic_dict = self.calculate_ic()
        quintile_dict = self.quintile_analysis_all_factors()

        # 合併結果
        report_data = []
        for factor, ic_info in ic_dict.items():
            if not isinstance(ic_info, dict):
                continue

            quintile_info = quintile_dict.get(factor, {})

            report_data.append({
                'factor': factor,
                'ic': ic_info['ic'],
                'pvalue': ic_info['pvalue'],
                'significant': ic_info['significant'],
                'n_obs': ic_info['n'],
                'q5_q1_spread': quintile_info.get('q5_q1_spread', np.nan),
                'q5_q1_tstat': quintile_info.get('q5_q1_tstat', np.nan),
                'q1_mean': quintile_info.get('q1_mean', np.nan),
                'q5_mean': quintile_info.get('q5_mean', np.nan),
            })

        report = pd.DataFrame(report_data)

        # 排序：優先按 IC 絕對值
        report['ic_abs'] = np.abs(report['ic'])
        report = report.sort_values('ic_abs', ascending=False)

        return report.drop('ic_abs', axis=1)

    def get_top_factors(self, n: int = 20, min_ic_abs: float = 0.005) -> List[str]:
        """獲取 Top N 有效因子"""
        report = self.generate_ic_report()

        # 篩選
        valid = report[(np.abs(report['ic']) > min_ic_abs) & (report['pvalue'] < 0.05)]

        return valid['factor'].head(n).tolist()
