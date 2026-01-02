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

        # 新增 Phase 5 Layer 2 的高階因子族群
        self._generate_physics_factors()
        self._generate_advanced_stats_factors()
        self._generate_advanced_math_factors()
        self._generate_geometry_factors()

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

        # 價格位置百分比變化排名
        self.data['pct_change_position'] = self.data.groupby('sid')['close_position'].pct_change()
        factors_dict['pct_change_rank'] = self.data.groupby('date')['pct_change_position'].rank(pct=True)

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

        # 價格成交量發散 (高漲幅但低成交額 = 弱反轉; 低漲幅但高成交額 = 蓄力信號)
        momentum_rank = self.data.groupby('date')['daily_pct_change'].rank(pct=True)
        turnover_rank = self.data.groupby('date')['turnover'].rank(pct=True)
        factors_dict['price_volume_divergence'] = np.abs(momentum_rank - turnover_rank)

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

    # ==================== Phase 5 Layer 2: 高階因子 ====================

    def _generate_physics_factors(self):
        """物理族因子 - 基於牛頓物理法則"""
        factors_dict = {}

        # 物理力因子: F = ma
        factors_dict['force_20d'] = self._calculate_phys_force()

        # 角動量因子: L = r × mv
        factors_dict['angular_momentum'] = self._calculate_angular_momentum()

        # 熵因子: Shannon entropy
        factors_dict['entropy_20d'] = self._calculate_entropy()

        self._add_factors(factors_dict, 'physics')

    def _calculate_phys_force(self):
        """
        計算物理力因子: F = ma
        - 質量: 成交量 Z-Score (50日滾動)
        - 速度: 日漲跌幅
        - 加速度: 速度變化的3日平滑
        """
        # 1. 質量: 成交量 Z-Score (50日滾動)
        volume_mean_50d = self.data.groupby('sid')['volume'].transform(
            lambda x: x.rolling(50, min_periods=10).mean()
        )
        volume_std_50d = self.data.groupby('sid')['volume'].transform(
            lambda x: x.rolling(50, min_periods=10).std()
        )
        mass = (self.data['volume'] - volume_mean_50d) / (volume_std_50d + 1e-8)

        # 2. 速度: 日漲跌幅
        velocity = self.data['daily_pct_change']

        # 3. 加速度: 速度變化的3日平滑
        velocity_change = self.data.groupby('sid')['daily_pct_change'].diff()
        acceleration = velocity_change.rolling(3, min_periods=1).mean()

        # 4. 力 = 質量 × 加速度
        force = mass * acceleration

        # 5. 20日移動平均
        phys_force_20d = force.groupby(self.data['sid']).transform(
            lambda x: x.rolling(20, min_periods=5).mean()
        )

        return phys_force_20d

    def _calculate_angular_momentum(self):
        """
        計算角動量因子: L = r × mv
        - r: 價格偏離20日均線的距離
        - m: 成交量 Z-Score
        - v: 日漲跌幅
        """
        # 半徑: 價格偏離20日均線
        ma20 = self.data.groupby('sid')['close'].transform(
            lambda x: x.rolling(20, min_periods=5).mean()
        )
        radius = (self.data['close'] - ma20) / (ma20 + 1e-8)

        # 質量: 成交量 Z-Score (20日)
        volume_mean = self.data.groupby('sid')['volume'].transform(
            lambda x: x.rolling(20, min_periods=5).mean()
        )
        volume_std = self.data.groupby('sid')['volume'].transform(
            lambda x: x.rolling(20, min_periods=5).std()
        )
        mass = (self.data['volume'] - volume_mean) / (volume_std + 1e-8)

        # 速度: 日漲跌幅
        velocity = self.data['daily_pct_change']

        # 角動量 L = r × mv
        angular_momentum = radius * mass * velocity

        return angular_momentum

    def _calculate_entropy(self):
        """
        計算Shannon熵: H = -Σ p_i * log(p_i)
        衡量20日收益率分布的不確定性
        """
        def compute_entropy(returns):
            """計算收益率序列的熵"""
            if len(returns) < 5:
                return 0

            # 定義區間邊界
            bins = [-np.inf, -0.02, 0, 0.02, np.inf]
            hist, _ = np.histogram(returns.dropna(), bins=bins)

            # 計算概率
            probs = hist / (len(returns.dropna()) + 1e-8)
            probs = probs[probs > 0]  # 移除零概率

            # Shannon 熵
            if len(probs) == 0:
                return 0
            entropy = -np.sum(probs * np.log(probs + 1e-8))

            return entropy

        # 20日收益率序列
        entropy_20d = self.data.groupby('sid')['daily_pct_change'].transform(
            lambda x: x.rolling(20, min_periods=5).apply(compute_entropy, raw=False)
        )

        return entropy_20d

    def _generate_advanced_stats_factors(self):
        """高階統計族因子 - 基於統計理論"""
        factors_dict = {}

        # 峰度因子
        factors_dict['kurtosis_20d'] = self._calculate_kurtosis()

        # 偏度因子
        factors_dict['skewness_20d'] = self._calculate_skewness()

        # Hurst指數
        factors_dict['hurst_exponent'] = self._calculate_hurst_exponent()

        self._add_factors(factors_dict, 'advanced_stats')

    def _calculate_kurtosis(self):
        """
        計算峰度（Kurtosis）: E[(X - μ)^4] / σ^4 - 3
        高峰度 = 厚尾分布 = 極端值頻繁 = 風險高
        """
        from scipy.stats import kurtosis as scipy_kurtosis

        def compute_kurt(returns):
            if len(returns.dropna()) < 10:
                return 0
            try:
                return scipy_kurtosis(returns.dropna(), fisher=True, nan_policy='omit')
            except:
                return 0

        kurtosis_20d = self.data.groupby('sid')['daily_pct_change'].transform(
            lambda x: x.rolling(20, min_periods=10).apply(compute_kurt, raw=False)
        )

        return kurtosis_20d

    def _calculate_skewness(self):
        """
        計算偏度（Skewness）: E[(X - μ)^3] / σ^3
        正偏度 = 上漲多 = 做空風險高
        """
        from scipy.stats import skew as scipy_skew

        def compute_skew(returns):
            if len(returns.dropna()) < 10:
                return 0
            try:
                return scipy_skew(returns.dropna(), nan_policy='omit')
            except:
                return 0

        skewness_20d = self.data.groupby('sid')['daily_pct_change'].transform(
            lambda x: x.rolling(20, min_periods=10).apply(compute_skew, raw=False)
        )

        return skewness_20d

    def _calculate_hurst_exponent(self):
        """
        計算Hurst指數: 測量時間序列的長期記憶性
        H > 0.5 = 趨勢性 = 做空風險高
        H < 0.5 = 均值回歸
        """
        def compute_hurst(prices):
            if len(prices) < 10:
                return 0.5

            price_array = np.array(prices)
            lags = range(2, min(20, len(price_array) // 2))
            tau = []

            for lag in lags:
                diff = np.diff(price_array, n=lag)
                if len(diff) > 0 and np.std(diff) > 0:
                    tau.append(np.std(diff))
                else:
                    tau.append(1e-8)

            tau = np.array([t if t > 0 else 1e-8 for t in tau])

            if len(lags) < 2 or np.std(np.log(tau)) == 0:
                return 0.5

            try:
                poly = np.polyfit(np.log(list(lags)), np.log(tau), 1)
                hurst = poly[0]
                # 限制在合理範圍
                return np.clip(hurst, 0.0, 2.0)
            except:
                return 0.5

        hurst_20d = self.data.groupby('sid')['close'].transform(
            lambda x: x.rolling(20, min_periods=10).apply(compute_hurst, raw=False)
        )

        return hurst_20d

    def _generate_advanced_math_factors(self):
        """高階數學族因子 - 基於高等數學"""
        factors_dict = {}

        # 分形維度因子
        factors_dict['fractal_dimension'] = self._calculate_fractal_dimension()

        # 拉普拉斯壓力因子
        factors_dict['laplacian_pressure'] = self._calculate_laplacian_pressure()

        # 小波能量因子 (跳過因為需要外部庫)
        # factors_dict['wavelet_energy'] = self._calculate_wavelet_energy()

        self._add_factors(factors_dict, 'advanced_math')

    def _calculate_fractal_dimension(self):
        """
        計算分形維度（Higuchi方法）
        D 接近 1 = 平滑序列 = 趨勢強
        D 接近 2 = 隨機序列 = 波動大
        """
        def higuchi_fd(prices, kmax=10):
            N = len(prices)
            if N < 10:
                return 1.5

            price_array = np.array(prices)
            L = []

            for k in range(1, min(kmax, N // 2)):
                Lk = []
                for m in range(k):
                    Lmk = 0
                    for i in range(1, (N - m) // k):
                        Lmk += abs(price_array[m + i * k] - price_array[m + (i - 1) * k])
                    if (N - m) // k > 0:
                        Lmk = Lmk * (N - 1) / (((N - m) // k) * k)
                    Lk.append(Lmk)

                if len(Lk) > 0:
                    L.append(np.mean(Lk))

            if len(L) < 2:
                return 1.5

            L = np.array([l if l > 0 else 1e-8 for l in L])
            x = np.array(range(1, len(L) + 1))

            try:
                poly = np.polyfit(np.log(x), np.log(L), 1)
                fd = -poly[0]
                return np.clip(fd, 0.5, 2.5)
            except:
                return 1.5

        fractal_dim = self.data.groupby('sid')['close'].transform(
            lambda x: x.rolling(20, min_periods=10).apply(higuchi_fd, raw=False)
        )

        return fractal_dim

    def _calculate_laplacian_pressure(self):
        """
        計算拉普拉斯壓力: ∇²p = p[t+1] + p[t-1] - 2*p[t]
        負值 = 峰值 = 反轉風險高 = 做空機會
        """
        # 前一日和後一日價格
        prev_price = self.data.groupby('sid')['close'].shift(1)
        next_price = self.data.groupby('sid')['close'].shift(-1)
        curr_price = self.data['close']

        # 拉普拉斯算子
        laplacian = (next_price + prev_price - 2 * curr_price) / (curr_price + 1e-8)

        # 5日平滑
        laplacian_smooth = laplacian.groupby(self.data['sid']).transform(
            lambda x: x.rolling(5, min_periods=1).mean()
        )

        return laplacian_smooth

    def _generate_geometry_factors(self):
        """幾何族因子 - 基於幾何和相空間"""
        factors_dict = {}

        # 均線壓縮率因子
        factors_dict['ma_squeeze'] = self._calculate_ma_squeeze()

        # 辛幾何籌碼面積因子
        factors_dict['symplectic_area'] = self._calculate_symplectic_area()

        self._add_factors(factors_dict, 'geometry')

    def _calculate_ma_squeeze(self):
        """
        計算均線壓縮率: (Max(MA) - Min(MA)) / Close
        低壓縮率 = 均線糾結 = 箭在弦上 = 容易突破 = 做空風險高
        """
        # 計算三條均線
        ma20 = self.data.groupby('sid')['close'].transform(
            lambda x: x.rolling(20, min_periods=10).mean()
        )
        ma50 = self.data.groupby('sid')['close'].transform(
            lambda x: x.rolling(50, min_periods=20).mean()
        )
        ma200 = self.data.groupby('sid')['close'].transform(
            lambda x: x.rolling(200, min_periods=50).mean()
        )

        # 計算最大最小值
        max_ma = pd.concat([ma20, ma50, ma200], axis=1).max(axis=1)
        min_ma = pd.concat([ma20, ma50, ma200], axis=1).min(axis=1)

        # 壓縮率
        squeeze = (max_ma - min_ma) / (self.data['close'] + 1e-8)

        return squeeze

    def _calculate_symplectic_area(self):
        """
        計算辛幾何籌碼面積: 鞋帶公式計算 (價格 × 成交額)
        面積大 = 機構活動頻繁 = 波動風險高
        """
        # 使用收盤價 × 成交額的相空間
        x = self.data['close'].values
        y = self.data['turnover'].values

        # 計算鞋帶公式的滾動面積 (20日窗口)
        areas = []

        for i in range(len(self.data)):
            if i < 19:  # 前19筆數據不足20日
                areas.append(0)
                continue

            # 取20日數據
            x_window = x[i-19:i+1]
            y_window = y[i-19:i+1]

            # 鞋帶公式: Area = 0.5 * |Σ(x_i * y_{i+1} - x_{i+1} * y_i)|
            area = 0
            for j in range(len(x_window) - 1):
                area += (x_window[j] * y_window[j+1] - x_window[j+1] * y_window[j])
            area = abs(area) / 2

            areas.append(area)

        symplectic_area = pd.Series(areas, index=self.data.index)

        # 標準化
        symplectic_area_normalized = symplectic_area / (self.data['close'].values * self.data['turnover'].values + 1e-8)

        return symplectic_area_normalized
