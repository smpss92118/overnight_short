"""
ML 特徵工程模組

基於 17-fold cross-validation 的特徵穩定性分析，只保留有效特徵：
1. 滾動統計特徵（ml_consecutive_up 等）
2. 滯後特徵（ml_1d_lag_2 等）

已移除（穩定性 = 0）：
- 時間特徵（day_of_week, month_start, month_end, quarter_end）
- 市場聚合特徵（market_momentum_mean, market_volatility_mean 等）
- 大部分交互特徵（低穩定性）
"""

import numpy as np
import pandas as pd
from typing import List, Optional
import logging

logger = logging.getLogger(__name__)


# 根據穩定性分析，只保留這些 ML 特徵
STABLE_ML_FEATURES = [
    "ml_consecutive_up",       # 穩定性 76.5%, 重要性 9.5%
    "ml_1d_lag_2",             # 穩定性 23.5%, 重要性 0.24%
    "ml_upper_wick_x_volume",  # 穩定性 23.5%, 重要性 0.11%
]


class MLFeatureEngineer:
    """
    ML 特徵工程器（精簡版）

    基於 17-fold 交叉驗證的特徵重要性分析，
    只保留穩定且有預測能力的特徵。
    """

    def __init__(self, use_all_features: bool = False):
        """
        Args:
            use_all_features: 是否使用所有特徵（包括不穩定的）。
                              False（預設）= 只用穩定特徵，減少過擬合
                              True = 用所有特徵，可能會過擬合
        """
        self.feature_names: List[str] = []
        self.market_features_cache: Optional[pd.DataFrame] = None
        self.use_all_features = use_all_features

    def add_interaction_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        新增交互特徵

        注意：所有計算使用當日數據，預測 T+1
        """
        df = df.copy()
        new_features = []

        # 成交量 x 動量（放量上漲/下跌信號）
        if "volume_vol_ratio_5d" in df.columns and "momentum_momentum_1d" in df.columns:
            df["ml_vol_x_momentum_1d"] = (
                df["volume_vol_ratio_5d"] * df["momentum_momentum_1d"]
            )
            new_features.append("ml_vol_x_momentum_1d")

        if "volume_vol_ratio_5d" in df.columns and "momentum_momentum_5d" in df.columns:
            df["ml_vol_x_momentum_5d"] = (
                df["volume_vol_ratio_5d"] * df["momentum_momentum_5d"]
            )
            new_features.append("ml_vol_x_momentum_5d")

        # 波動率 x 動量
        if (
            "volatility_volatility_intraday" in df.columns
            and "momentum_momentum_1d" in df.columns
        ):
            df["ml_volatility_x_momentum"] = (
                df["volatility_volatility_intraday"] * df["momentum_momentum_1d"]
            )
            new_features.append("ml_volatility_x_momentum")

        # 缺口 x 成交量
        if "price_position_gap" in df.columns and "volume_vol_ratio_5d" in df.columns:
            df["ml_gap_x_volume"] = (
                df["price_position_gap"] * df["volume_vol_ratio_5d"]
            )
            new_features.append("ml_gap_x_volume")

        # 收盤位置 x 波動率
        if (
            "price_position_close_position" in df.columns
            and "volatility_volatility_intraday" in df.columns
        ):
            df["ml_close_pos_x_volatility"] = (
                df["price_position_close_position"]
                * df["volatility_volatility_intraday"]
            )
            new_features.append("ml_close_pos_x_volatility")

        # 上影線 x 成交量（高位拋壓）
        if (
            "supply_demand_upper_wick_ratio" in df.columns
            and "volume_vol_ratio_5d" in df.columns
        ):
            df["ml_upper_wick_x_volume"] = (
                df["supply_demand_upper_wick_ratio"] * df["volume_vol_ratio_5d"]
            )
            new_features.append("ml_upper_wick_x_volume")

        # 價量背離強度
        if (
            "ranking_momentum_rank_cross_section" in df.columns
            and "ranking_turnover_percentile" in df.columns
        ):
            df["ml_price_vol_divergence"] = abs(
                df["ranking_momentum_rank_cross_section"]
                - df["ranking_turnover_percentile"]
            )
            new_features.append("ml_price_vol_divergence")

        # 動量背離（短期 vs 長期）
        if "momentum_momentum_5d" in df.columns and "momentum_momentum_20d" in df.columns:
            df["ml_momentum_divergence"] = (
                df["momentum_momentum_5d"] - df["momentum_momentum_20d"]
            )
            new_features.append("ml_momentum_divergence")

        # 波動率 regime shift
        if (
            "volatility_volatility_5d" in df.columns
            and "volatility_volatility_20d" in df.columns
        ):
            df["ml_volatility_regime_shift"] = df["volatility_volatility_5d"] / (
                df["volatility_volatility_20d"] + 1e-8
            )
            new_features.append("ml_volatility_regime_shift")

        self.feature_names.extend(new_features)
        logger.info("新增 %d 個交互特徵", len(new_features))
        return df

    def add_rolling_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        新增滾動統計特徵

        注意：所有 rolling 計算都需要 shift(1) 避免 look-ahead
        """
        df = df.copy()
        df = df.sort_values(["sid", "date"])
        new_features = []

        # 動量的滾動 Z-score
        if "momentum_momentum_1d" in df.columns:
            grouped = df.groupby("sid")["momentum_momentum_1d"]
            rolling_mean = grouped.transform(
                lambda x: x.rolling(10, min_periods=3).mean().shift(1)
            )
            rolling_std = grouped.transform(
                lambda x: x.rolling(10, min_periods=3).std().shift(1)
            )
            df["ml_momentum_zscore_10d"] = (
                df["momentum_momentum_1d"] - rolling_mean
            ) / (rolling_std + 1e-8)
            new_features.append("ml_momentum_zscore_10d")

        # 報酬的滾動偏度（市場情緒）
        if "momentum_momentum_1d" in df.columns:
            df["ml_return_skewness_10d"] = df.groupby("sid")[
                "momentum_momentum_1d"
            ].transform(lambda x: x.rolling(10, min_periods=5).skew().shift(1))
            new_features.append("ml_return_skewness_10d")

        # 波動率的滾動變化率
        if "volatility_volatility_intraday" in df.columns:
            grouped = df.groupby("sid")["volatility_volatility_intraday"]
            rolling_mean = grouped.transform(
                lambda x: x.rolling(5, min_periods=2).mean().shift(1)
            )
            df["ml_volatility_change_rate"] = (
                df["volatility_volatility_intraday"] / (rolling_mean + 1e-8)
            )
            new_features.append("ml_volatility_change_rate")

        # 連續上漲天數
        if "momentum_momentum_1d" in df.columns:
            df["ml_consecutive_up"] = df.groupby("sid")[
                "momentum_momentum_1d"
            ].transform(
                lambda x: (x > 0)
                .astype(int)
                .groupby((x <= 0).cumsum())
                .cumsum()
                .shift(1)
            )
            new_features.append("ml_consecutive_up")

        self.feature_names.extend(new_features)
        logger.info("新增 %d 個滾動特徵", len(new_features))
        return df

    def add_lag_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """新增滯後特徵"""
        df = df.copy()
        df = df.sort_values(["sid", "date"])
        new_features = []

        lag_cols = [
            ("momentum_momentum_1d", [1, 2, 5]),
            ("volume_vol_ratio_5d", [1]),
            ("volatility_volatility_intraday", [1]),
        ]

        for col, lags in lag_cols:
            if col not in df.columns:
                continue
            for lag in lags:
                new_col = f"ml_{col.split('_')[-1]}_lag_{lag}"
                df[new_col] = df.groupby("sid")[col].shift(lag)
                new_features.append(new_col)

        self.feature_names.extend(new_features)
        logger.info("新增 %d 個滯後特徵", len(new_features))
        return df

    def add_time_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """新增時間特徵"""
        df = df.copy()
        new_features = []

        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"])

            # 星期幾 (0-4)
            df["ml_day_of_week"] = df["date"].dt.dayofweek
            new_features.append("ml_day_of_week")

            # 月初效應
            df["ml_is_month_start"] = (df["date"].dt.day <= 5).astype(int)
            new_features.append("ml_is_month_start")

            # 月末效應
            df["ml_is_month_end"] = (df["date"].dt.day >= 25).astype(int)
            new_features.append("ml_is_month_end")

            # 季末效應
            df["ml_is_quarter_end"] = (
                (df["date"].dt.month % 3 == 0) & (df["date"].dt.day >= 20)
            ).astype(int)
            new_features.append("ml_is_quarter_end")

        self.feature_names.extend(new_features)
        logger.info("新增 %d 個時間特徵", len(new_features))
        return df

    def compute_market_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        計算市場整體特徵

        這些特徵需要先聚合所有股票數據
        """
        df = df.copy()

        # 計算市場每日統計
        market_stats = (
            df.groupby("date")
            .agg(
                {
                    "momentum_momentum_1d": ["mean", "std", "median"]
                    if "momentum_momentum_1d" in df.columns
                    else [],
                    "volatility_volatility_intraday": ["mean", "median"]
                    if "volatility_volatility_intraday" in df.columns
                    else [],
                    "volume_vol_ratio_5d": ["mean"]
                    if "volume_vol_ratio_5d" in df.columns
                    else [],
                }
            )
            .reset_index()
        )

        # 扁平化欄位名
        market_stats.columns = [
            "_".join(col).strip("_") if isinstance(col, tuple) else col
            for col in market_stats.columns
        ]

        # 重命名
        rename_map = {}
        for col in market_stats.columns:
            if col != "date":
                rename_map[col] = f"ml_market_{col}"

        market_stats = market_stats.rename(columns=rename_map)
        self.market_features_cache = market_stats

        # 合併回主數據
        market_cols = [c for c in market_stats.columns if c.startswith("ml_market_")]
        df = df.merge(market_stats[["date"] + market_cols], on="date", how="left")

        self.feature_names.extend(market_cols)
        logger.info("新增 %d 個市場特徵", len(market_cols))
        return df

    def add_relative_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """新增相對市場的特徵"""
        df = df.copy()
        new_features = []

        # 相對市場動量
        if (
            "momentum_momentum_1d" in df.columns
            and "ml_market_momentum_momentum_1d_mean" in df.columns
        ):
            df["ml_relative_momentum"] = (
                df["momentum_momentum_1d"] - df["ml_market_momentum_momentum_1d_mean"]
            )
            new_features.append("ml_relative_momentum")

        # 相對市場波動率
        if (
            "volatility_volatility_intraday" in df.columns
            and "ml_market_volatility_volatility_intraday_mean" in df.columns
        ):
            df["ml_relative_volatility"] = df["volatility_volatility_intraday"] / (
                df["ml_market_volatility_volatility_intraday_mean"] + 1e-8
            )
            new_features.append("ml_relative_volatility")

        self.feature_names.extend(new_features)
        logger.info("新增 %d 個相對特徵", len(new_features))
        return df

    def engineer_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        執行特徵工程流程

        根據 use_all_features 參數決定使用穩定特徵或全部特徵：
        - use_all_features=False（預設）: 只生成穩定特徵，減少過擬合
        - use_all_features=True: 生成所有特徵

        Returns:
            新增 ML 特徵後的 DataFrame
        """
        self.feature_names = []

        if self.use_all_features:
            logger.info("開始特徵工程（全特徵模式）...")
            # 全特徵模式：生成所有特徵（可能過擬合）
            df = self.add_interaction_features(df)
            df = self.add_rolling_features(df)
            df = self.add_lag_features(df)
            df = self.add_time_features(df)
            df = self.compute_market_features(df)
            df = self.add_relative_features(df)
        else:
            logger.info("開始特徵工程（精簡模式）...")
            # 精簡模式：只生成穩定特徵
            df = self._add_stable_features(df)

        logger.info("特徵工程完成，共新增 %d 個特徵", len(self.feature_names))
        return df

    def _add_stable_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        只添加經過驗證的穩定特徵

        基於 17-fold 交叉驗證分析，這些特徵有一致的預測能力
        """
        df = df.copy()
        df = df.sort_values(["sid", "date"])
        new_features = []

        # 1. ml_consecutive_up - 連續上漲天數（穩定性 76.5%）
        if "momentum_momentum_1d" in df.columns:
            df["ml_consecutive_up"] = df.groupby("sid")[
                "momentum_momentum_1d"
            ].transform(
                lambda x: (x > 0)
                .astype(int)
                .groupby((x <= 0).cumsum())
                .cumsum()
                .shift(1)
            )
            new_features.append("ml_consecutive_up")

        # 2. ml_1d_lag_2 - 動量 2 日滯後（穩定性 23.5%）
        if "momentum_momentum_1d" in df.columns:
            df["ml_1d_lag_2"] = df.groupby("sid")["momentum_momentum_1d"].shift(2)
            new_features.append("ml_1d_lag_2")

        # 3. ml_upper_wick_x_volume - 上影線 x 成交量（穩定性 23.5%）
        if (
            "supply_demand_upper_wick_ratio" in df.columns
            and "volume_vol_ratio_5d" in df.columns
        ):
            df["ml_upper_wick_x_volume"] = (
                df["supply_demand_upper_wick_ratio"] * df["volume_vol_ratio_5d"]
            )
            new_features.append("ml_upper_wick_x_volume")

        self.feature_names.extend(new_features)
        logger.info("新增 %d 個穩定特徵: %s", len(new_features), new_features)
        return df

    def get_ml_feature_names(self) -> List[str]:
        """獲取所有新增的 ML 特徵名"""
        return self.feature_names.copy()


def get_all_feature_columns(df: pd.DataFrame) -> List[str]:
    """
    獲取所有可用的特徵欄位

    排除 id 欄位、日期欄位、標籤欄位
    """
    exclude_prefixes = ["sid", "name", "date", "label_", "short_return"]
    exclude_exact = ["sid", "name", "date"]

    feature_cols = []
    for col in df.columns:
        if col in exclude_exact:
            continue
        if any(col.startswith(prefix) for prefix in exclude_prefixes):
            if col.startswith("label_") or col == "short_return":
                continue
        if df[col].dtype in [np.float64, np.float32, np.int64, np.int32]:
            feature_cols.append(col)

    return feature_cols
