"""
Polars-based factor engine to compute Phase 5 factors efficiently.
"""

from typing import List
import logging

import numpy as np
import pandas as pd
import polars as pl

logger = logging.getLogger(__name__)


def _safe_rank_pct(expr: pl.Expr, group: str) -> pl.Expr:
    return expr.rank(method="average").over(group) / pl.len().over(group)


class PolarsFactorEngine:
    """Polars-based factor engine mirroring Phase 5 factor definitions."""

    def __init__(self, data_df: pd.DataFrame):
        self.data_pd = data_df.copy().sort_values(['sid', 'date']).reset_index(drop=True)
        self.data = pl.from_pandas(self.data_pd)

    def generate_all_factors(self) -> pd.DataFrame:
        df = self._compute_basic_metrics(self.data)

        df = df.with_columns([
            pl.col('volume').alias('volume_vol_abs'),
            pl.col('volume').log1p().alias('volume_vol_log'),
            (pl.col('volume') / (pl.col('vol_ma5') + 1e-8)).alias('volume_vol_ratio_1d'),
            (pl.col('volume') / (pl.col('vol_ma5') + 1e-8)).alias('volume_vol_ratio_5d'),
            (pl.col('volume') / (pl.col('vol_ma20') + 1e-8)).alias('volume_vol_ratio_20d'),
            pl.col('volume').diff().alias('volume_vol_change_1d'),
            pl.col('volume').pct_change().over('sid').alias('volume_vol_change_pct_1d'),
            (pl.col('volume') / (pl.col('volume').shift(5).over('sid') + 1e-8) - 1).alias('volume_vol_change_pct_5d'),
            _safe_rank_pct(pl.col('volume'), 'date').alias('volume_vol_rank_cross_section'),
        ])

        df = df.with_columns([
            pl.col('turnover').alias('turnover_turnover_abs'),
            pl.col('turnover').log1p().alias('turnover_turnover_log'),
            (pl.col('turnover') / (pl.col('turnover_ma5') + 1e-8)).alias('turnover_turnover_ratio_1d'),
            (pl.col('turnover') / (pl.col('turnover_ma5') + 1e-8)).alias('turnover_turnover_ratio_5d'),
            (pl.col('turnover') / (pl.col('turnover_ma20') + 1e-8)).alias('turnover_turnover_ratio_20d'),
            pl.col('turnover').diff().alias('turnover_turnover_change_1d'),
            pl.col('turnover').pct_change().over('sid').alias('turnover_turnover_change_pct_1d'),
            (pl.col('turnover') / (pl.col('turnover').shift(5).over('sid') + 1e-8) - 1)
            .alias('turnover_turnover_change_pct_5d'),
            _safe_rank_pct(pl.col('turnover'), 'date').alias('turnover_turnover_rank_cross_section'),
            (pl.col('turnover') / (pl.col('volume') + 1e-8)).alias('turnover_vwap_indicator'),
        ])

        df = df.with_columns([
            pl.col('intraday_volatility').alias('volatility_volatility_intraday'),
            (pl.col('intraday_volatility') + 1e-8).log1p().alias('volatility_volatility_intraday_log'),
            pl.col('volatility_5d').alias('volatility_volatility_5d'),
            pl.col('volatility_20d').alias('volatility_volatility_20d'),
            ((pl.col('intraday_volatility') - pl.col('volatility_5d')) / (pl.col('volatility_5d') + 1e-8))
            .alias('volatility_volatility_change_5d_to_1d'),
            (((pl.col('high') / (pl.col('low') + 1e-8)).log()) / (4 * np.log(2))).alias('volatility_volatility_parkinson'),
            _safe_rank_pct(pl.col('intraday_volatility'), 'date').alias('volatility_volatility_rank_cross_section'),
        ])

        df = df.with_columns([
            pl.col('close_position').alias('price_position_close_position'),
            (pl.col('close_position') ** 2).alias('price_position_close_position_sq'),
            pl.col('gap').alias('price_position_gap'),
            pl.col('gap').abs().alias('price_position_gap_abs'),
            (pl.col('gap').abs() + 1e-8).log1p().alias('price_position_gap_log'),
            (pl.col('high') == pl.col('high').rolling_max(20)).cast(pl.Int8).alias('price_position_is_high_extreme'),
            (pl.col('low') == pl.col('low').rolling_min(20)).cast(pl.Int8).alias('price_position_is_low_extreme'),
            ((pl.col('high') - pl.col('open')) / (pl.col('high') - pl.col('low') + 1e-8)).alias('price_position_up_ratio'),
            ((pl.col('open') - pl.col('low')) / (pl.col('high') - pl.col('low') + 1e-8)).alias('price_position_down_ratio'),
        ])

        df = df.with_columns([
            ((pl.col('close') - pl.col('open')) / (pl.col('high') - pl.col('low') + 1e-8))
            .alias('supply_demand_body_ratio'),
            ((pl.col('close') - pl.col('low')) / (pl.col('high') - pl.col('low') + 1e-8))
            .alias('supply_demand_clv'),
            (pl.col('daily_pct_change').abs() / ((pl.col('high') - pl.col('low')) / (pl.col('open') + 1e-8) + 1e-8))
            .alias('supply_demand_efficiency'),
            ((pl.col('high') - pl.col('low')) / (pl.col('daily_pct_change').abs() + 1e-8))
            .alias('supply_demand_entropy'),
            ((pl.col('high') - pl.max_horizontal(pl.col('open'), pl.col('close')))
             / (pl.col('high') - pl.col('low') + 1e-8))
            .alias('supply_demand_upper_wick_ratio'),
            ((pl.min_horizontal(pl.col('open'), pl.col('close')) - pl.col('low'))
             / (pl.col('high') - pl.col('low') + 1e-8))
            .alias('supply_demand_lower_wick_ratio'),
        ])

        df = df.with_columns([
            pl.col('gap').alias('supply_demand_gap_pct'),
            (pl.col('gap') * pl.col('daily_pct_change')).alias('supply_demand_gap_reversal'),
            (pl.col('gap') / (pl.col('gap').rolling_std(5, min_samples=3).over('sid') + 1e-8))
            .alias('supply_demand_gap_zscore_5d'),
        ])

        df = df.with_columns([
            (pl.col('volume') / (pl.col('vol_ma3') + 1e-8)).alias('supply_demand_volume_ratio_3d'),
            (pl.col('volume') / (pl.col('vol_ma5') + 1e-8)).alias('supply_demand_volume_ratio_5d'),
            (pl.col('turnover') / (pl.col('turnover_ma3') + 1e-8)).alias('supply_demand_turnover_ratio_3d'),
            (pl.col('turnover') / (pl.col('turnover_ma5') + 1e-8)).alias('supply_demand_turnover_ratio_5d'),
        ])

        df = df.with_columns([
            (pl.col('daily_pct_change').sign() * pl.col('supply_demand_volume_ratio_3d'))
            .alias('supply_demand_volume_price_divergence'),
            (
                pl.col('daily_pct_change').sign()
                * pl.col('supply_demand_efficiency')
                * pl.col('supply_demand_volume_ratio_3d')
            ).alias('supply_demand_residual_impulse'),
            (
                (1 - pl.col('supply_demand_clv'))
                * pl.col('supply_demand_entropy')
                * pl.col('supply_demand_volume_ratio_3d')
            ).alias('supply_demand_hooke_compression'),
        ])

        df = df.with_columns([
            pl.col('close_position').pct_change().over('sid').alias('pct_change_position'),
        ])
        df = df.with_columns([
            _safe_rank_pct(pl.col('pct_change_position'), 'date').alias('price_position_pct_change_rank'),
        ])

        df = df.with_columns([
            pl.col('daily_pct_change').alias('momentum_momentum_1d'),
            (pl.col('close') / (pl.col('close').shift(5).over('sid') + 1e-8) - 1).alias('momentum_momentum_5d'),
            (pl.col('close') / (pl.col('close').shift(20).over('sid') + 1e-8) - 1).alias('momentum_momentum_20d'),
            (
                (pl.col('close') / (pl.col('close').shift(5).over('sid') + 1e-8)) -
                (pl.col('close') / (pl.col('close').shift(10).over('sid') + 1e-8))
            ).alias('momentum_momentum_acceleration'),
            pl.col('daily_pct_change').shift(1).over('sid').alias('momentum_prev_momentum_1d'),
            pl.col('is_limit_up').cast(pl.Int8).alias('momentum_is_limit_up_flag'),
        ])

        df = df.with_columns([
            _safe_rank_pct(pl.col('daily_pct_change'), 'date').alias('ranking_momentum_rank_cross_section'),
            _safe_rank_pct(pl.col('volume'), 'date').alias('ranking_volume_percentile'),
            _safe_rank_pct(pl.col('turnover'), 'date').alias('ranking_turnover_percentile'),
            _safe_rank_pct(pl.col('intraday_volatility'), 'date').alias('ranking_volatility_percentile'),
            _safe_rank_pct(pl.col('gap'), 'date').alias('ranking_gap_percentile'),
        ])

        df = df.with_columns([
            _safe_rank_pct(pl.col('turnover'), 'date').alias('turnover_rank_pct'),
            _safe_rank_pct(pl.col('daily_pct_change'), 'date').alias('momentum_rank_pct'),
            _safe_rank_pct(pl.col('intraday_volatility'), 'date').alias('volatility_rank_pct'),
        ])

        df = df.with_columns([
            (pl.col('turnover_rank_pct') * pl.col('momentum_rank_pct')).alias('hybrid_turnover_momentum_interaction'),
            (pl.col('turnover_rank_pct') * pl.col('volatility_rank_pct')).alias('hybrid_turnover_volatility_interaction'),
            ((pl.col('volume') / (pl.col('vol_ma5') + 1e-8)) * pl.col('daily_pct_change'))
            .alias('hybrid_vol_momentum_combined'),
            (pl.col('close_position') * pl.col('turnover_rank_pct')).alias('hybrid_price_turnover_combined'),
            (pl.col('momentum_rank_pct') - pl.col('turnover_rank_pct')).abs().alias('hybrid_price_volume_divergence'),
        ])

        df = df.with_columns([
            pl.col('volume').rolling_mean(50, min_samples=10).over('sid').alias('volume_mean_50d'),
            pl.col('volume').rolling_std(50, min_samples=10).over('sid').alias('volume_std_50d'),
        ])
        df = df.with_columns([
            ((pl.col('volume') - pl.col('volume_mean_50d')) / (pl.col('volume_std_50d') + 1e-8)).alias('volume_mass'),
            pl.col('daily_pct_change').diff().over('sid').alias('velocity_change'),
        ])
        df = df.with_columns([
            pl.col('velocity_change').rolling_mean(3, min_samples=1).over('sid').alias('acceleration_3d'),
        ])
        df = df.with_columns([
            (pl.col('volume_mass') * pl.col('acceleration_3d')).alias('force_raw'),
        ])
        df = df.with_columns([
            pl.col('force_raw').rolling_mean(20, min_samples=5).over('sid').alias('physics_force_20d'),
        ])

        df = df.with_columns([
            pl.col('close').rolling_mean(20, min_samples=5).over('sid').alias('close_ma20'),
            pl.col('volume').rolling_mean(20, min_samples=5).over('sid').alias('volume_mean_20d'),
            pl.col('volume').rolling_std(20, min_samples=5).over('sid').alias('volume_std_20d'),
        ])
        df = df.with_columns([
            ((pl.col('close') - pl.col('close_ma20')) / (pl.col('close_ma20') + 1e-8)).alias('radius_20d'),
            ((pl.col('volume') - pl.col('volume_mean_20d')) / (pl.col('volume_std_20d') + 1e-8)).alias('mass_20d'),
        ])
        df = df.with_columns([
            (pl.col('radius_20d') * pl.col('mass_20d') * pl.col('daily_pct_change')).alias('physics_angular_momentum'),
        ])

        df = df.with_columns([
            pl.col('daily_pct_change').rolling_skew(window_size=20, min_samples=10)
            .over('sid').alias('advanced_stats_skewness_20d'),
            pl.col('daily_pct_change').rolling_kurtosis(window_size=20, min_samples=10)
            .over('sid').alias('advanced_stats_kurtosis_20d'),
        ])

        keep_cols = [
            'sid', 'name', 'date', 'close', 'is_limit_up',
            'volume_vol_abs', 'volume_vol_log', 'volume_vol_ratio_1d', 'volume_vol_ratio_5d',
            'volume_vol_ratio_20d', 'volume_vol_change_1d', 'volume_vol_change_pct_1d',
            'volume_vol_change_pct_5d', 'volume_vol_rank_cross_section',
            'turnover_turnover_abs', 'turnover_turnover_log', 'turnover_turnover_ratio_1d',
            'turnover_turnover_ratio_5d', 'turnover_turnover_ratio_20d',
            'turnover_turnover_change_1d', 'turnover_turnover_change_pct_1d',
            'turnover_turnover_change_pct_5d', 'turnover_turnover_rank_cross_section',
            'turnover_vwap_indicator',
            'volatility_volatility_intraday', 'volatility_volatility_intraday_log',
            'volatility_volatility_5d', 'volatility_volatility_20d',
            'volatility_volatility_change_5d_to_1d', 'volatility_volatility_parkinson',
            'volatility_volatility_rank_cross_section',
            'price_position_close_position', 'price_position_close_position_sq',
            'price_position_gap', 'price_position_gap_abs', 'price_position_gap_log',
            'price_position_is_high_extreme', 'price_position_is_low_extreme',
            'price_position_up_ratio', 'price_position_down_ratio', 'price_position_pct_change_rank',
            'supply_demand_body_ratio', 'supply_demand_clv', 'supply_demand_efficiency',
            'supply_demand_entropy', 'supply_demand_upper_wick_ratio', 'supply_demand_lower_wick_ratio',
            'supply_demand_gap_pct', 'supply_demand_gap_reversal', 'supply_demand_gap_zscore_5d',
            'supply_demand_volume_ratio_3d', 'supply_demand_volume_ratio_5d',
            'supply_demand_turnover_ratio_3d', 'supply_demand_turnover_ratio_5d',
            'supply_demand_volume_price_divergence', 'supply_demand_residual_impulse',
            'supply_demand_hooke_compression',
            'momentum_momentum_1d', 'momentum_momentum_5d', 'momentum_momentum_20d',
            'momentum_momentum_acceleration', 'momentum_prev_momentum_1d',
            'momentum_is_limit_up_flag',
            'ranking_momentum_rank_cross_section', 'ranking_volume_percentile',
            'ranking_turnover_percentile', 'ranking_volatility_percentile',
            'ranking_gap_percentile',
            'hybrid_turnover_momentum_interaction', 'hybrid_turnover_volatility_interaction',
            'hybrid_vol_momentum_combined', 'hybrid_price_turnover_combined',
            'hybrid_price_volume_divergence',
            'physics_force_20d', 'physics_angular_momentum',
            'advanced_stats_skewness_20d', 'advanced_stats_kurtosis_20d',
        ]

        result = df.select([c for c in keep_cols if c in df.columns]).to_pandas()
        return result

    def _compute_basic_metrics(self, df: pl.DataFrame) -> pl.DataFrame:
        df = df.with_columns([
            pl.col('volume').rolling_mean(3, min_samples=1).over('sid').alias('vol_ma3'),
            pl.col('volume').rolling_mean(5, min_samples=1).over('sid').alias('vol_ma5'),
            pl.col('volume').rolling_mean(20, min_samples=1).over('sid').alias('vol_ma20'),
            pl.col('turnover').rolling_mean(3, min_samples=1).over('sid').alias('turnover_ma3'),
            pl.col('turnover').rolling_mean(5, min_samples=1).over('sid').alias('turnover_ma5'),
            pl.col('turnover').rolling_mean(20, min_samples=1).over('sid').alias('turnover_ma20'),
        ])

        df = df.with_columns([
            ((pl.col('high') - pl.col('low')) / (pl.col('close') + 1e-8)).alias('intraday_volatility'),
            ((pl.col('close') - pl.col('open')) / (pl.col('open') + 1e-8)).alias('daily_pct_change'),
            ((pl.col('close') - pl.col('open')) / (pl.col('high') - pl.col('low') + 1e-8)).alias('close_position'),
            ((pl.col('open') - pl.col('prev_close')) / (pl.col('prev_close') + 1e-8)).alias('gap'),
        ])

        df = df.with_columns([
            pl.col('daily_pct_change').rolling_std(5, min_samples=1).over('sid').alias('volatility_5d'),
            pl.col('daily_pct_change').rolling_std(20, min_samples=1).over('sid').alias('volatility_20d'),
        ])

        return df
