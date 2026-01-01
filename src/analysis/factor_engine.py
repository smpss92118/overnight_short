"""
因子引擎 - 生成 100+ 個候選因子

價量變化的各個維度：
1. 成交量族 - 絕對成交量、成交量變化、成交量排名
2. 成交額族 - 絕對成交額、成交額變化、成交額排名
3. 波動率族 - 當日波動、5日波動、20日波動
4. 價格位置族 - 收盤位置、開盤缺口、極端價格
5. 動量族 - 單日動量、多日動量、動量加速度
6. 排名族 - 各種因子的百分位排名
7. 混合族 - 多個因子組合
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import logging

logger = logging.getLogger(__name__)


class FactorEngine:
    """因子計算引擎"""

    def __init__(self, data_df: pd.DataFrame):
        """
        Args:
            data_df: 包含 [sid, name, date, open, high, low, close, volume, turnover, prev_close, is_limit_up] 的 DataFrame
        """
        self.data = data_df.copy().sort_values(['sid', 'date']).reset_index(drop=True)
        self.factors = pd.DataFrame()
        logger.info(f"FactorEngine initialized with {len(self.data)} records")

    def generate_all_factors(self) -> pd.DataFrame:
        """生成所有候選因子"""
        logger.info("Generating all candidate factors...")

        # 計算基礎指標
        self._compute_basic_metrics()

        # 按族群生成因子
        self._generate_volume_factors()
        self._generate_turnover_factors()
        self._generate_volatility_factors()
        self._generate_price_position_factors()
        self._generate_momentum_factors()
        self._generate_ranking_factors()
        self._generate_hybrid_factors()

        # 添加索引欄位
        self.factors['sid'] = self.data['sid']
        self.factors['name'] = self.data['name']
        self.factors['date'] = self.data['date']
        self.factors['close'] = self.data['close']
        self.factors['is_limit_up'] = self.data['is_limit_up']

        logger.info(f"Generated {len(self.factors.columns) - 5} factors (excluding sid, name, date, close, is_limit_up)")

        return self.factors

    def _compute_basic_metrics(self):
        """計算基礎度量"""
        # 按股票計算滾動統計
        self.data['vol_ma5'] = self.data.groupby('sid')['volume'].transform(lambda x: x.rolling(5, min_periods=1).mean())
        self.data['vol_ma20'] = self.data.groupby('sid')['volume'].transform(lambda x: x.rolling(20, min_periods=1).mean())
        self.data['turnover_ma5'] = self.data.groupby('sid')['turnover'].transform(lambda x: x.rolling(5, min_periods=1).mean())
        self.data['turnover_ma20'] = self.data.groupby('sid')['turnover'].transform(lambda x: x.rolling(20, min_periods=1).mean())

        # 波動率計算
        self.data['intraday_volatility'] = (self.data['high'] - self.data['low']) / self.data['close']
        self.data['daily_pct_change'] = (self.data['close'] - self.data['open']) / self.data['open']
        self.data['close_position'] = (self.data['close'] - self.data['open']) / (self.data['high'] - self.data['low'] + 1e-8)
        self.data['gap'] = (self.data['open'] - self.data['prev_close']) / (self.data['prev_close'] + 1e-8)

        # 5日和20日波動率
        self.data['volatility_5d'] = self.data.groupby('sid')['daily_pct_change'].transform(
            lambda x: x.rolling(5, min_periods=1).std()
        )
        self.data['volatility_20d'] = self.data.groupby('sid')['daily_pct_change'].transform(
            lambda x: x.rolling(20, min_periods=1).std()
        )

        # 前一日數據
        self.data['prev_close_pct_change'] = self.data.groupby('sid')['daily_pct_change'].shift(1)
        self.data['prev_close_volatility'] = self.data.groupby('sid')['intraday_volatility'].shift(1)

    def _generate_volume_factors(self):
        """成交量族因子"""
        factors_dict = {}

        # 絕對成交量
        factors_dict['vol_abs'] = self.data['volume']
        factors_dict['vol_log'] = np.log1p(self.data['volume'])

        # 成交量比率
        factors_dict['vol_ratio_1d'] = self.data['volume'] / (self.data['vol_ma5'] + 1e-8)
        factors_dict['vol_ratio_5d'] = self.data['volume'] / (self.data['vol_ma5'] + 1e-8)
        factors_dict['vol_ratio_20d'] = self.data['volume'] / (self.data['vol_ma20'] + 1e-8)

        # 成交量變化
        factors_dict['vol_change_1d'] = self.data['volume'].diff()
        factors_dict['vol_change_pct_1d'] = self.data.groupby('sid')['volume'].pct_change()
        factors_dict['vol_change_pct_5d'] = (
            self.data.groupby('sid')['volume'].transform(lambda x: x / x.shift(5)) - 1
        )

        # 成交量排名
        factors_dict['vol_rank_cross_section'] = self.data.groupby('date')['volume'].rank(pct=True)

        self._add_factors(factors_dict, 'volume')

    def _generate_turnover_factors(self):
        """成交額族因子"""
        factors_dict = {}

        # 絕對成交額
        factors_dict['turnover_abs'] = self.data['turnover']
        factors_dict['turnover_log'] = np.log1p(self.data['turnover'])

        # 成交額比率
        factors_dict['turnover_ratio_1d'] = self.data['turnover'] / (self.data['turnover_ma5'] + 1e-8)
        factors_dict['turnover_ratio_5d'] = self.data['turnover'] / (self.data['turnover_ma5'] + 1e-8)
        factors_dict['turnover_ratio_20d'] = self.data['turnover'] / (self.data['turnover_ma20'] + 1e-8)

        # 成交額變化
        factors_dict['turnover_change_1d'] = self.data['turnover'].diff()
        factors_dict['turnover_change_pct_1d'] = self.data.groupby('sid')['turnover'].pct_change()
        factors_dict['turnover_change_pct_5d'] = (
            self.data.groupby('sid')['turnover'].transform(lambda x: x / x.shift(5)) - 1
        )

        # 成交額排名
        factors_dict['turnover_rank_cross_section'] = self.data.groupby('date')['turnover'].rank(pct=True)

        # 成交額與成交量比
        factors_dict['vwap_indicator'] = self.data['turnover'] / (self.data['volume'] + 1e-8)

        self._add_factors(factors_dict, 'turnover')

    def _generate_volatility_factors(self):
        """波動率族因子"""
        factors_dict = {}

        # 當日波動率
        factors_dict['volatility_intraday'] = self.data['intraday_volatility']
        factors_dict['volatility_intraday_log'] = np.log1p(self.data['intraday_volatility'])

        # 多日波動率
        factors_dict['volatility_5d'] = self.data['volatility_5d']
        factors_dict['volatility_20d'] = self.data['volatility_20d']

        # 波動率變化
        factors_dict['volatility_change_5d_to_1d'] = (
            self.data['intraday_volatility'] - self.data['volatility_5d']
        ) / (self.data['volatility_5d'] + 1e-8)

        # Parkinson's volatility (用 high-low)
        factors_dict['volatility_parkinson'] = (
            np.log(self.data['high'] / (self.data['low'] + 1e-8))
        ) / (4 * np.log(2))

        # 波動率排名
        factors_dict['volatility_rank_cross_section'] = self.data.groupby('date')['intraday_volatility'].rank(pct=True)

        self._add_factors(factors_dict, 'volatility')

    def _generate_price_position_factors(self):
        """價格位置族因子"""
        factors_dict = {}

        # 收盤位置 (在當日 open-high-low 區間內的位置)
        factors_dict['close_position'] = self.data['close_position']
        factors_dict['close_position_sq'] = self.data['close_position'] ** 2

        # 開盤缺口
        factors_dict['gap'] = self.data['gap']
        factors_dict['gap_abs'] = np.abs(self.data['gap'])
        factors_dict['gap_log'] = np.log1p(np.abs(self.data['gap']))

        # 極端價格標記
        factors_dict['is_high_extreme'] = (self.data['high'] == self.data['high'].rolling(20).max()).astype(int)
        factors_dict['is_low_extreme'] = (self.data['low'] == self.data['low'].rolling(20).min()).astype(int)

        # 上漲幅度
        factors_dict['up_ratio'] = ((self.data['high'] - self.data['open']) /
                                    (self.data['high'] - self.data['low'] + 1e-8))
        # 下跌幅度
        factors_dict['down_ratio'] = ((self.data['open'] - self.data['low']) /
                                      (self.data['high'] - self.data['low'] + 1e-8))

        self._add_factors(factors_dict, 'price_position')

    def _generate_momentum_factors(self):
        """動量族因子"""
        factors_dict = {}

        # 單日漲幅（做空的正向信號）
        factors_dict['momentum_1d'] = self.data['daily_pct_change']

        # 多日動量
        factors_dict['momentum_5d'] = (
            self.data.groupby('sid')['close'].transform(lambda x: x / x.shift(5)) - 1
        )
        factors_dict['momentum_20d'] = (
            self.data.groupby('sid')['close'].transform(lambda x: x / x.shift(20)) - 1
        )

        # 動量加速度（5日動量 vs 10日動量）
        factors_dict['momentum_acceleration'] = (
            self.data.groupby('sid')['close'].transform(lambda x: x / x.shift(5)) -
            self.data.groupby('sid')['close'].transform(lambda x: x / x.shift(10))
        )

        # 前一日漲幅
        factors_dict['prev_momentum_1d'] = self.data['prev_close_pct_change']

        # 是否漲停
        factors_dict['is_limit_up_flag'] = self.data['is_limit_up'].astype(int)

        self._add_factors(factors_dict, 'momentum')

    def _generate_ranking_factors(self):
        """排名族因子 - 各種因子的百分位排名"""
        factors_dict = {}

        # 漲幅排名
        factors_dict['momentum_rank_cross_section'] = self.data.groupby('date')['daily_pct_change'].rank(pct=True)

        # 成交量排名（已在 volume 族中，這裡再做一次百分位）
        factors_dict['volume_percentile'] = self.data.groupby('date')['volume'].rank(pct=True)

        # 成交額排名
        factors_dict['turnover_percentile'] = self.data.groupby('date')['turnover'].rank(pct=True)

        # 波動率排名
        factors_dict['volatility_percentile'] = self.data.groupby('date')['intraday_volatility'].rank(pct=True)

        # 缺口排名
        factors_dict['gap_percentile'] = self.data.groupby('date')['gap'].rank(pct=True)

        self._add_factors(factors_dict, 'ranking')

    def _generate_hybrid_factors(self):
        """混合族因子 - 多個因子的組合"""
        factors_dict = {}

        # 成交額 × 漲幅 (大額成交且大漲 = 強反轉信號)
        factors_dict['turnover_momentum_interaction'] = (
            self.data.groupby('date')['turnover'].rank(pct=True) *
            self.data.groupby('date')['daily_pct_change'].rank(pct=True)
        )

        # 成交額 × 波動率 (大額成交且高波動)
        factors_dict['turnover_volatility_interaction'] = (
            self.data.groupby('date')['turnover'].rank(pct=True) *
            self.data.groupby('date')['intraday_volatility'].rank(pct=True)
        )

        # 成交量增加 + 漲幅大 (買氣強烈 + 漲幅大 = 反轉)
        factors_dict['vol_momentum_combined'] = (
            (self.data['volume'] / (self.data['vol_ma5'] + 1e-8)) *
            self.data['daily_pct_change']
        )

        # 價格位置 × 成交額 (收盤在高位 + 高成交額)
        factors_dict['price_turnover_combined'] = (
            self.data['close_position'] *
            self.data.groupby('date')['turnover'].rank(pct=True)
        )

        self._add_factors(factors_dict, 'hybrid')

    def _add_factors(self, factors_dict: Dict, group_name: str):
        """添加一組因子"""
        for factor_name, factor_values in factors_dict.items():
            self.factors[f"{group_name}_{factor_name}"] = factor_values

        logger.info(f"Added {len(factors_dict)} {group_name} factors")

    def get_factor_info(self) -> pd.DataFrame:
        """獲取因子信息"""
        factor_cols = [col for col in self.factors.columns
                      if col not in ['sid', 'name', 'date', 'close', 'is_limit_up']]

        info = pd.DataFrame({
            'factor_name': factor_cols,
            'non_null_count': [self.factors[col].notna().sum() for col in factor_cols],
            'mean': [self.factors[col].mean() for col in factor_cols],
            'std': [self.factors[col].std() for col in factor_cols],
            'min': [self.factors[col].min() for col in factor_cols],
            'max': [self.factors[col].max() for col in factor_cols],
        })

        return info.sort_values('factor_name').reset_index(drop=True)

    def save_factors(self, output_path: str):
        """保存因子到 parquet"""
        self.factors.to_parquet(output_path)
        logger.info(f"Factors saved to {output_path}")

    def clean_factors(self) -> pd.DataFrame:
        """清洗因子（處理 NaN 和無窮）"""
        factors_clean = self.factors.copy()

        # 替換無窮為 NaN
        factors_clean = factors_clean.replace([np.inf, -np.inf], np.nan)

        # 按股票分組，用每個股票的中位數填充 NaN
        factor_cols = [col for col in factors_clean.columns
                      if col not in ['sid', 'name', 'date', 'close', 'is_limit_up']]

        for col in factor_cols:
            factors_clean[col] = factors_clean.groupby('sid')[col].transform(
                lambda x: x.fillna(x.median())
            )

        # 最後用全局中位數填充剩餘 NaN
        for col in factor_cols:
            median_val = factors_clean[col].median()
            factors_clean[col] = factors_clean[col].fillna(median_val)

        logger.info(f"Cleaned factors. Remaining NaN: {factors_clean[factor_cols].isna().sum().sum()}")

        return factors_clean
