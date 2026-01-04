"""
信號生成器 - 基於因子的聯合打分信號

支持多種信號組合方法：
1. 百分位排名組合
2. Z-score 標準化組合
3. 加權投票
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import logging

logger = logging.getLogger(__name__)


class SignalGenerator:
    """信號生成器"""

    def __init__(self, data_df: pd.DataFrame, factors_df: pd.DataFrame):
        """
        Args:
            data_df: 原始行情數據 (包含 sid, date, turnover 等)
            factors_df: 因子數據 (包含所有因子列)
        """
        self.data = data_df.copy()
        self.factors = factors_df.copy()

        # 合併數據
        self.merged = self._merge_data()

        logger.info(f"SignalGenerator initialized with {len(self.merged)} records")

    def _merge_data(self) -> pd.DataFrame:
        """合併行情數據和因子數據"""
        merged = self.data.merge(
            self.factors,
            on=['sid', 'date'],
            how='inner'
        )
        return merged.sort_values(['date', 'sid']).reset_index(drop=True)

    def generate_percentile_ranking_signal(
        self,
        factor_names: List[str],
        factor_weights: Dict[str, float] = None,
        combined_threshold: float = 80,
        max_positions_per_day: int = None,
        turnover_threshold: float = 20.0
    ) -> Tuple[pd.DataFrame, Dict]:
        """
        生成百分位排名組合信號

        Args:
            factor_names: 因子名稱清單
            factor_weights: 因子權重字典（default: 均等加權）
            combined_threshold: 綜合分數閾值百分位 (0-100)
            max_positions_per_day: 每日最多選幾檔股票
            turnover_threshold: 成交額門檻（百萬元）

        Returns:
            (signals_df, stats_dict)
        """
        if factor_weights is None:
            # 均等加權
            factor_weights = {f: 1.0 / len(factor_names) for f in factor_names}

        # 重要：歸一化權重以確保combined_score始終在 0-100 範圍內
        weight_sum = sum(factor_weights.values())
        if weight_sum > 0 and abs(weight_sum - 1.0) > 1e-6:  # 如果權重不和為 1.0
            logger.info(f"Normalizing weights: sum was {weight_sum}, normalizing to 1.0")
            factor_weights = {k: v / weight_sum for k, v in factor_weights.items()}

        logger.info(f"Generating percentile ranking signal with factors: {factor_names}")
        logger.info(f"Weights (normalized): {factor_weights}")
        logger.info(f"Threshold: {combined_threshold} percentile")

        # 檢查因子是否存在
        missing_factors = [f for f in factor_names if f not in self.merged.columns]
        if missing_factors:
            raise ValueError(f"Missing factors: {missing_factors}")

        signals_df = self.merged.copy()

        # 第 1 步：基礎成交額篩選（硬性規則）
        signals_df['base_signal'] = signals_df['turnover'] > turnover_threshold

        # 第 2 步：為每個因子計算百分位排名（按日期）
        percentile_cols = {}
        for factor in factor_names:
            percentile_col = f'{factor}_percentile'
            percentile_cols[factor] = percentile_col

            signals_df[percentile_col] = signals_df.groupby('date')[factor].transform(
                lambda x: pd.Series(x).rank(pct=True) * 100
            )

        # 第 3 步：計算綜合分數（加權平均）
        scores = []
        for factor, weight in factor_weights.items():
            percentile_col = percentile_cols[factor]
            scores.append(signals_df[percentile_col] * weight)

        signals_df['combined_score'] = sum(scores)

        # 第 4 步：應用閾值篩選
        signals_df['high_score_signal'] = (
            signals_df['combined_score'] >= combined_threshold
        )

        # 第 5 步：應用每日位置限制（只在base_signal=True的記錄中排名）
        signals_df['rank_in_date'] = np.nan
        signals_df['position_limit_signal'] = False

        if max_positions_per_day:
            # 只在 base_signal=True 的記錄中計算排名
            base_indices = signals_df[signals_df['base_signal']].index
            signals_df.loc[base_indices, 'rank_in_date'] = signals_df.loc[base_indices].groupby('date')[
                'combined_score'
            ].rank(ascending=False)
            signals_df['position_limit_signal'] = (
                signals_df['rank_in_date'] <= max_positions_per_day
            )
        else:
            signals_df['position_limit_signal'] = signals_df['base_signal']

        # 最終信號：所有條件都滿足
        signals_df['final_signal'] = (
            signals_df['base_signal'] &
            signals_df['high_score_signal'] &
            signals_df['position_limit_signal']
        )

        # 統計
        stats = self._calculate_signal_stats(signals_df)

        logger.info(f"Signal generation complete. Stats: {stats}")

        return signals_df, stats

    def _calculate_signal_stats(self, signals_df: pd.DataFrame) -> Dict:
        """計算信號統計"""
        stats = {
            'total_records': len(signals_df),
            'base_signals': signals_df['base_signal'].sum(),
            'final_signals': signals_df['final_signal'].sum(),
            'avg_signals_per_day': signals_df.groupby('date')['final_signal'].sum().mean(),
        }

        # 處理百分位或 Z-score 特定的列
        if 'high_score_signal' in signals_df.columns:
            stats['high_score_signals'] = signals_df['high_score_signal'].sum()
            stats['avg_combined_score'] = signals_df['combined_score'].mean()
            stats['median_combined_score'] = signals_df['combined_score'].median()
        elif 'high_zscore_signal' in signals_df.columns:
            stats['high_zscore_signals'] = signals_df['high_zscore_signal'].sum()
            stats['avg_combined_zscore'] = signals_df['combined_zscore'].mean()
            stats['median_combined_zscore'] = signals_df['combined_zscore'].median()

        return stats

    def generate_zscore_signal(
        self,
        factor_names: List[str],
        factor_weights: Dict[str, float] = None,
        zscore_threshold: float = 1.0,
        max_positions_per_day: int = None,
        turnover_threshold: float = 20.0
    ) -> Tuple[pd.DataFrame, Dict]:
        """
        生成 Z-score 標準化信號

        Args:
            factor_names: 因子名稱清單
            factor_weights: 因子權重字典
            zscore_threshold: Z-score 閾值 (單位標準差)
            max_positions_per_day: 每日最多選幾檔
            turnover_threshold: 成交額門檻

        Returns:
            (signals_df, stats_dict)
        """
        if factor_weights is None:
            factor_weights = {f: 1.0 / len(factor_names) for f in factor_names}

        logger.info(f"Generating Z-score signal with factors: {factor_names}")

        signals_df = self.merged.copy()

        # 基礎成交額篩選
        signals_df['base_signal'] = signals_df['turnover'] > turnover_threshold

        # 為每個因子計算 Z-score（按日期）
        zscore_cols = {}
        for factor in factor_names:
            zscore_col = f'{factor}_zscore'
            zscore_cols[factor] = zscore_col

            signals_df[zscore_col] = signals_df.groupby('date')[factor].transform(
                lambda x: (x - x.mean()) / (x.std() + 1e-8)
            )

        # 計算綜合 Z-score
        zscores = []
        for factor, weight in factor_weights.items():
            zscore_col = zscore_cols[factor]
            zscores.append(signals_df[zscore_col] * weight)

        signals_df['combined_zscore'] = sum(zscores)

        # 應用閾值
        signals_df['high_zscore_signal'] = (
            signals_df['combined_zscore'] >= zscore_threshold
        )

        # 位置限制
        if max_positions_per_day:
            signals_df['rank_in_date'] = signals_df.groupby('date')[
                'combined_zscore'
            ].rank(ascending=False)
            signals_df['position_limit_signal'] = (
                signals_df['rank_in_date'] <= max_positions_per_day
            )
        else:
            signals_df['position_limit_signal'] = True

        # 最終信號
        signals_df['final_signal'] = (
            signals_df['base_signal'] &
            signals_df['high_zscore_signal'] &
            signals_df['position_limit_signal']
        )

        stats = self._calculate_signal_stats(signals_df)

        return signals_df, stats

    def analyze_signal_quality(self, signals_df: pd.DataFrame, next_day_returns: pd.Series) -> Dict:
        """
        分析信號品質

        Args:
            signals_df: 信號 DataFrame
            next_day_returns: T+1 日報酬 Series (與 signals_df 同步)

        Returns:
            信號品質統計
        """
        # 過濾有信號的記錄
        signal_records = signals_df[signals_df['final_signal']].copy()

        if len(signal_records) == 0:
            return {'error': 'No signals generated'}

        signal_records['next_day_return'] = next_day_returns.loc[signal_records.index]

        # 計算統計
        quality = {
            'num_signals': len(signal_records),
            'win_rate': (signal_records['next_day_return'] > 0).sum() / len(signal_records),
            'avg_return': signal_records['next_day_return'].mean(),
            'std_return': signal_records['next_day_return'].std(),
            'min_return': signal_records['next_day_return'].min(),
            'max_return': signal_records['next_day_return'].max(),
            'positive_count': (signal_records['next_day_return'] > 0).sum(),
            'negative_count': (signal_records['next_day_return'] < 0).sum(),
        }

        return quality
