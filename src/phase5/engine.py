import json
import logging
import math
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from analysis.factor_engine_polars import PolarsFactorEngine
from phase5.position_sizing import allocate_positions
from utils.short_returns import compute_short_returns
from utils.data_loader import prepare_backtest_data
from phase5.config import Phase5Config


logger = logging.getLogger(__name__)


class Phase5SignalEngine:
    """Phase 5 動態 IC 權重信號引擎"""

    def __init__(self, project_root: Path, config: Phase5Config):
        self.project_root = project_root
        self.config = config
        self.results_dir = project_root / config.results_dir
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir = project_root / config.factor_cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._disposition_cache: Dict[pd.Timestamp, set] = {}

    def run(self, target_date: datetime) -> Dict:
        logger.info("=" * 80)
        logger.info("Starting Phase 5 daily signal generation")
        logger.info("=" * 80)

        data = self._load_data(target_date)
        if data.empty:
            raise ValueError("No data loaded for the requested date range")

        factors_df = self._load_factors_with_cache(data, target_date)
        factor_cols = self._resolve_factor_columns(factors_df)
        if not factor_cols:
            raise ValueError("No configured factors available in factor data")

        weight_date = self._resolve_weight_date(data, target_date)
        if weight_date.date() != target_date.date():
            logger.info("Using IC weights from %s for %s", weight_date.date(), target_date.date())
        weights = self._calculate_ic_weights(data, factors_df, factor_cols, weight_date)
        signals_df = self._generate_signals(data, factors_df, factor_cols, weights, target_date)
        stats = self._compute_stats(signals_df, target_date)
        position_sizing, excluded_signals = self._calculate_position_sizing(signals_df)

        result = self._save_results(signals_df, stats, position_sizing, excluded_signals, target_date)
        self._generate_report(result, target_date)

        logger.info("=" * 80)
        logger.info("Phase 5 daily signal generation completed")
        logger.info("=" * 80)

        return result

    def _load_data(self, target_date: datetime) -> pd.DataFrame:
        end_date = target_date.strftime("%Y-%m-%d")
        if self.config.lookback_calendar_days <= 0:
            start_date = None
        else:
            start_date = (target_date - timedelta(days=self.config.lookback_calendar_days)).strftime("%Y-%m-%d")

        logger.info("Loading data from %s", self.config.data_dir)
        data = prepare_backtest_data(
            str(self.config.data_dir),
            start_date=start_date,
            end_date=end_date,
            limit_up_pct=self.config.limit_up_pct,
            traditional_limit_up_pct=self.config.traditional_limit_up_pct,
        )

        data['date'] = pd.to_datetime(data['date'])
        data['sid'] = data['sid'].astype(str)
        data = self._filter_universe(data)
        logger.info(
            "Loaded %s records (%s to %s)",
            len(data),
            data['date'].min().date(),
            data['date'].max().date(),
        )
        return data

    def _filter_universe(self, data: pd.DataFrame) -> pd.DataFrame:
        mask = data['sid'].str.match(self.config.sid_regex)
        filtered = data[mask].copy()
        logger.info("Filtered universe: %s -> %s records", len(data), len(filtered))
        return filtered

    def _load_factors_with_cache(self, data: pd.DataFrame, target_date: datetime) -> pd.DataFrame:
        target_ts = pd.Timestamp(target_date.date())
        data_dates = sorted(data['date'].unique())
        if target_ts not in data_dates:
            raise ValueError(f"Target date {target_ts.date()} not in data")

        target_idx = data_dates.index(target_ts)
        if target_idx < self.config.train_window_days:
            raise ValueError(
                f"Insufficient history for IC weighting: have {target_idx} trading days,"
                f" need {self.config.train_window_days}"
            )
        train_start_idx = max(0, target_idx - self.config.train_window_days)
        required_dates = data_dates[train_start_idx:target_idx] + [target_ts]

        missing_dates = [d for d in required_dates if not self._cache_path(d).exists()]
        if missing_dates:
            self._compute_and_cache_factors(data, missing_dates)

        cached_frames = []
        for date in required_dates:
            cache_path = self._cache_path(date)
            if not cache_path.exists():
                logger.warning("Missing cache for %s", date.date())
                continue
            cached_frames.append(pd.read_parquet(cache_path))

        if not cached_frames:
            raise ValueError("No cached factor data available")

        factors_df = pd.concat(cached_frames, ignore_index=True)
        factors_df['date'] = pd.to_datetime(factors_df['date'])
        return factors_df

    def _resolve_weight_date(self, data: pd.DataFrame, target_date: datetime) -> pd.Timestamp:
        if self.config.ic_update_frequency_days <= 1:
            return pd.Timestamp(target_date.date())

        data_dates = sorted(pd.to_datetime(data['date']).unique())
        target_ts = pd.Timestamp(target_date.date())
        if target_ts not in data_dates:
            raise ValueError(f"Target date {target_ts.date()} not in data")

        target_idx = data_dates.index(target_ts)
        update_idx = target_idx - (target_idx % self.config.ic_update_frequency_days)
        return pd.Timestamp(data_dates[update_idx])

    def _cache_path(self, date: pd.Timestamp) -> Path:
        return self.cache_dir / f"factors_{date.strftime('%Y%m%d')}.parquet"

    def _compute_and_cache_factors(self, data: pd.DataFrame, missing_dates: List[pd.Timestamp]) -> None:
        missing_dates = sorted(set(pd.Timestamp(d) for d in missing_dates))
        min_missing = missing_dates[0]
        max_missing = missing_dates[-1]

        data_dates = sorted(data['date'].unique())
        min_idx = data_dates.index(min_missing)
        start_idx = max(0, min_idx - self.config.factor_cache_lookback_days)
        start_date = data_dates[start_idx]

        logger.info(
            "Computing factors for cache: %s to %s (lookback start %s)",
            min_missing.date(),
            max_missing.date(),
            start_date.date(),
        )

        subset = data[(data['date'] >= start_date) & (data['date'] <= max_missing)].copy()
        engine = PolarsFactorEngine(subset)
        factors = engine.generate_all_factors()
        factors['date'] = pd.to_datetime(factors['date'])

        for date in missing_dates:
            df_date = factors[factors['date'] == date]
            if df_date.empty:
                logger.warning("No factor data for %s", date.date())
                continue
            df_date.to_parquet(self._cache_path(date), index=False)

    def _resolve_factor_columns(self, factors_df: pd.DataFrame) -> List[str]:
        available = set(factors_df.columns)
        factor_cols = [f for f in self.config.factor_names if f in available]

        missing = [f for f in self.config.factor_names if f not in available]
        if missing:
            logger.warning("Missing %s configured factors (skipped)", len(missing))
        return factor_cols

    def _calculate_ic_weights(
        self,
        data: pd.DataFrame,
        factors_df: pd.DataFrame,
        factor_cols: List[str],
        target_date: datetime,
    ) -> Dict[str, float]:
        logger.info("Calculating dynamic IC weights...")
        ics = self._calculate_ic_values(data, factors_df, factor_cols, target_date)
        return self._weights_from_ics(factor_cols, ics)

    def _calculate_ic_values(
        self,
        data: pd.DataFrame,
        factors_df: pd.DataFrame,
        factor_cols: List[str],
        target_date: datetime,
    ) -> Dict[str, float]:
        data = data.copy()
        data['date'] = pd.to_datetime(data['date'])
        if self.config.ic_target == "short_return":
            data = compute_short_returns(
                data,
                transaction_cost_pct=self.config.transaction_cost_pct,
                limit_up_delay_enabled=self.config.limit_up_delay_enabled,
            )
        unique_dates = sorted(data['date'].unique())
        target_ts = pd.Timestamp(target_date.date())

        if target_ts not in unique_dates:
            raise ValueError(f"Target date {target_ts.date()} not in data")

        target_idx = unique_dates.index(target_ts)
        train_start_idx = max(0, target_idx - self.config.train_window_days)
        train_dates = unique_dates[train_start_idx:target_idx]

        if not train_dates:
            raise ValueError("Insufficient history for IC weighting")

        target_col = "next_return"
        if self.config.ic_target == "short_return":
            target_col = "short_return"
        else:
            if 'next_return' not in data.columns:
                data = data.sort_values(['sid', 'date'])
                data['next_return'] = data.groupby('sid')['close'].shift(-1) / data['close'] - 1

        train_data = data[data['date'].isin(train_dates)].copy()
        train_returns = data[['sid', 'date', target_col]].dropna()
        train_returns = train_returns[train_returns['date'].isin(train_dates)]

        train_factors = factors_df[factors_df['date'].isin(train_dates)].copy()
        eligible_pairs = self._get_tradeable_pairs(train_data)

        merged = train_factors[['sid', 'date'] + factor_cols].merge(
            train_returns,
            on=['sid', 'date'],
            how='inner',
        )
        if not eligible_pairs.empty:
            merged = merged.merge(eligible_pairs, on=['sid', 'date'], how='inner')

        if merged.empty:
            return {}

        target = merged[target_col]
        mask = target.notna()
        factor_frame = merged.loc[mask, factor_cols]
        target = target.loc[mask]

        counts = factor_frame.notna().sum()
        corrs = factor_frame.corrwith(target)

        ics: Dict[str, float] = {}
        for factor in factor_cols:
            if counts.get(factor, 0) < self.config.min_ic_samples:
                continue
            corr = corrs.get(factor)
            if pd.isna(corr):
                continue
            ics[factor] = abs(corr) if self.config.use_absolute_ic else corr

        return ics

    def _apply_ic_gating(self, ics: Dict[str, float]) -> Dict[str, float]:
        if not ics:
            return {}

        filtered = dict(ics)
        if self.config.ic_min_abs > 0:
            filtered = {k: v for k, v in filtered.items() if abs(v) >= self.config.ic_min_abs}

        if self.config.ic_top_n > 0 and len(filtered) > self.config.ic_top_n:
            filtered = dict(
                sorted(filtered.items(), key=lambda item: abs(item[1]), reverse=True)[:self.config.ic_top_n]
            )

        return filtered

    def _weights_from_ics(self, factor_cols: List[str], ics: Dict[str, float]) -> Dict[str, float]:
        ics = self._apply_ic_gating(ics)
        if not ics:
            logger.warning("No valid IC values; falling back to equal weights")
            return {f: 1.0 / len(factor_cols) for f in factor_cols}

        total_ic = sum(abs(ic) for ic in ics.values())
        if total_ic == 0:
            logger.warning("IC sum is zero; falling back to equal weights")
            return {f: 1.0 / len(factor_cols) for f in factor_cols}

        weights = {factor: ic / total_ic for factor, ic in ics.items()}
        for factor in factor_cols:
            weights.setdefault(factor, 0.0)

        logger.info("Computed IC weights for %s factors", len(ics))
        return weights

    def _get_tradeable_pairs(self, train_data: pd.DataFrame) -> pd.DataFrame:
        eligible = train_data[['sid', 'date', 'turnover', 'is_limit_up_intraday']].copy()

        eligible = eligible[eligible['turnover'] >= self.config.min_turnover_millions]

        if self.config.exclude_limit_up and 'is_limit_up_intraday' in eligible.columns:
            eligible = eligible[eligible['is_limit_up_intraday'] == False]

        if self.config.disposition_filter_enabled:
            mask = pd.Series(True, index=eligible.index)
            for date, idxs in eligible.groupby('date').groups.items():
                sids = self._get_disposition_sids(pd.Timestamp(date))
                if sids:
                    mask.loc[idxs] = ~eligible.loc[idxs, 'sid'].isin(sids)
            eligible = eligible[mask]

        return eligible[['sid', 'date']].drop_duplicates()

    def _generate_signals(
        self,
        data: pd.DataFrame,
        factors_df: pd.DataFrame,
        factor_cols: List[str],
        weights: Dict[str, float],
        target_date: datetime,
    ) -> pd.DataFrame:
        target_ts = pd.Timestamp(target_date.date())
        data['date'] = pd.to_datetime(data['date'])

        daily_data = data[data['date'] == target_ts][['sid', 'name', 'date', 'turnover', 'is_limit_up_intraday']].copy()
        daily_factors = factors_df[factors_df['date'] == target_ts].copy()

        if daily_factors.empty:
            return pd.DataFrame()

        combined = daily_factors.merge(daily_data, on=['sid', 'date'], how='left')

        if self.config.exclude_limit_up:
            limit_up_col = None
            for candidate in ['is_limit_up_intraday_y', 'is_limit_up_intraday', 'is_limit_up_intraday_x']:
                if candidate in combined.columns:
                    limit_up_col = candidate
                    break
            if limit_up_col is None:
                logger.warning("is_limit_up_intraday column missing; skipping limit-up filter")
            else:
                combined = combined[combined[limit_up_col] == False]

        if self.config.disposition_filter_enabled:
            disposition_sids = self._get_disposition_sids(target_ts)
            if disposition_sids:
                before = len(combined)
                combined = combined[~combined['sid'].isin(disposition_sids)]
                logger.info(
                    "Disposition filter: %s -> %s records",
                    before,
                    len(combined),
                )

        combined = combined[combined['turnover'] >= self.config.min_turnover_millions]

        if combined.empty:
            return pd.DataFrame()

        scores = np.zeros(len(combined))
        valid_factor_count = 0

        for factor in factor_cols:
            if factor not in combined.columns:
                continue
            values = combined[factor].values.astype(float)
            valid_mask = ~np.isnan(values)
            if valid_mask.sum() < 2:
                continue
            mean_val = np.nanmean(values)
            std_val = np.nanstd(values)
            if std_val <= 0:
                continue
            normalized = np.where(valid_mask, (values - mean_val) / std_val, 0.0)
            scores += weights.get(factor, 0.0) * normalized
            valid_factor_count += 1

        if valid_factor_count == 0:
            return pd.DataFrame()

        if self.config.score_adjustments:
            for adjustment in self.config.score_adjustments:
                factor = adjustment.get('factor')
                if not factor or factor not in combined.columns:
                    continue
                values = combined[factor].values.astype(float)
                valid_mask = ~np.isnan(values)
                if valid_mask.sum() < 2:
                    continue
                mean_val = np.nanmean(values)
                std_val = np.nanstd(values)
                if std_val <= 0:
                    continue
                normalized = np.where(valid_mask, (values - mean_val) / std_val, 0.0)
                weight = float(adjustment.get('weight', 0.0))
                scores += weight * normalized

        combined['signal_score'] = scores
        combined['signal_rank_pct'] = combined['signal_score'].rank(pct=True) * 100

        if self.config.signal_side == "top":
            combined['final_signal'] = combined['signal_rank_pct'] >= (100 - self.config.bottom_percentile)
        else:
            combined['final_signal'] = combined['signal_rank_pct'] <= self.config.bottom_percentile

        if self.config.selected_rank_pct_min is not None or self.config.selected_rank_pct_max is not None:
            selected_mask = combined['final_signal']
            if selected_mask.any():
                ascending = self.config.signal_side != "top"
                selected_rank_pct = combined.loc[selected_mask, 'signal_score'].rank(
                    pct=True,
                    ascending=ascending,
                ) * 100
                combined.loc[selected_mask, 'selected_rank_pct'] = selected_rank_pct
                min_pct = self.config.selected_rank_pct_min
                max_pct = self.config.selected_rank_pct_max
                band_mask = pd.Series(True, index=combined.index)
                if min_pct is not None:
                    band_mask &= combined['selected_rank_pct'] >= min_pct
                if max_pct is not None:
                    band_mask &= combined['selected_rank_pct'] <= max_pct
                combined['final_signal'] = selected_mask & band_mask

        if self.config.delay_risk_filters:
            final_mask = combined['final_signal']
            if final_mask.any():
                for rule in self.config.delay_risk_filters:
                    factor = rule.get('factor')
                    if not factor or factor not in combined.columns:
                        continue
                    series = pd.to_numeric(combined[factor], errors='coerce')
                    if series.notna().sum() < 2:
                        continue
                    rank_pct = series.rank(pct=True) * 100
                    side = str(rule.get('side', 'top')).lower()
                    if side == 'top':
                        percentile = float(rule.get('percentile', 80))
                        exclude = rank_pct >= percentile
                    elif side == 'bottom':
                        percentile = float(rule.get('percentile', 20))
                        exclude = rank_pct <= percentile
                    elif side == 'between':
                        min_pct = float(rule.get('min_percentile', 0))
                        max_pct = float(rule.get('max_percentile', 100))
                        exclude = (rank_pct >= min_pct) & (rank_pct <= max_pct)
                    else:
                        continue
                    final_mask = final_mask & (~exclude)
                combined['final_signal'] = final_mask
        combined['combined_score'] = combined['signal_score']

        return combined

    def _get_disposition_sids(self, target_ts: pd.Timestamp) -> set:
        if target_ts in self._disposition_cache:
            return self._disposition_cache[target_ts]

        disposition_file = self.config.disposition_dir / f"{target_ts.strftime('%Y-%m-%d')}.parquet"
        if not disposition_file.exists():
            logger.warning("Disposition file not found: %s", disposition_file)
            self._disposition_cache[target_ts] = set()
            return set()

        try:
            df = pd.read_parquet(disposition_file)
        except Exception as exc:
            logger.warning("Failed to read disposition file %s: %s", disposition_file, exc)
            return set()

        if 'sid' not in df.columns:
            logger.warning("Disposition file missing sid column: %s", disposition_file)
            self._disposition_cache[target_ts] = set()
            return set()

        df['sid'] = df['sid'].astype(str)
        df = df[df['sid'].str.match(self.config.sid_regex)]
        sids = set(df['sid'].dropna().unique())
        self._disposition_cache[target_ts] = sids
        return sids

    def _compute_stats(self, signals_df: pd.DataFrame, target_date: datetime) -> Dict:
        if signals_df.empty:
            return {
                'date': target_date.strftime("%Y-%m-%d"),
                'total_signals': 0,
                'final_signals': 0,
                'avg_combined_score': 0.0,
                'avg_turnover': 0.0,
                'score_stats_final': self._build_score_stats(pd.Series(dtype=float)),
            }

        final_signals = signals_df[signals_df['final_signal']]
        return {
            'date': target_date.strftime("%Y-%m-%d"),
            'total_signals': int(len(signals_df)),
            'final_signals': int(final_signals.shape[0]),
            'avg_combined_score': float(signals_df['combined_score'].mean()),
            'avg_turnover': float(final_signals['turnover'].mean()) if not final_signals.empty else 0.0,
            'score_stats_final': self._build_score_stats(final_signals['combined_score']),
        }

    def _build_score_stats(self, scores: pd.Series, bucket_step: float = 1.0) -> Dict:
        values = pd.to_numeric(scores, errors='coerce').dropna()
        if values.empty:
            return {
                'count': 0,
                'mean': 0.0,
                'std': 0.0,
                'min': 0.0,
                'max': 0.0,
                'bucket_step': bucket_step,
                'buckets': [],
            }

        min_score = float(values.min())
        max_score = float(values.max())
        min_bin = math.floor(min_score)
        max_bin = math.ceil(max_score)
        if max_bin == min_bin:
            max_bin = min_bin + 1

        bins = np.arange(min_bin, max_bin + bucket_step, bucket_step)
        counts, edges = np.histogram(values.to_numpy(), bins=bins)
        buckets = []
        for idx, count in enumerate(counts):
            buckets.append({
                'range': f"[{edges[idx]:.0f}, {edges[idx + 1]:.0f})",
                'count': int(count),
            })

        return {
            'count': int(values.shape[0]),
            'mean': float(values.mean()),
            'std': float(values.std(ddof=0)),
            'min': min_score,
            'max': max_score,
            'bucket_step': bucket_step,
            'buckets': buckets,
        }

    def _calculate_position_sizing(self, signals_df: pd.DataFrame) -> Tuple[List[Dict], List[Dict]]:
        final_signals = signals_df[signals_df['final_signal']].copy()
        if final_signals.empty:
            return [], []

        sort_ascending = self.config.allocation_sort == "asc"
        final_signals = final_signals.sort_values('combined_score', ascending=sort_ascending)

        position_sizing = []
        excluded_signals = []
        use_total_capital = self.config.capital_mode == "total_capital"
        position_cap = self.config.max_position_value
        if use_total_capital:
            position_cap = min(position_cap, self.config.max_portfolio_value)

        candidates = []
        for _, row in final_signals.iterrows():
            price = float(row.get('close', np.nan))
            if np.isnan(price):
                excluded_signals.append({
                    'sid': row['sid'],
                    'name': row.get('name', ''),
                    'reason': 'missing_close',
                })
                continue
            lot_cost = price * self.config.shares_per_position
            if lot_cost > position_cap:
                excluded_signals.append({
                    'sid': row['sid'],
                    'name': row.get('name', ''),
                    'price': price,
                    'combined_score': float(row['combined_score']),
                    'turnover': float(row['turnover']),
                    'reason': 'min_lot_exceeds_cap',
                })
                continue
            candidates.append((row, str(row['sid']), price, lot_cost))

        allocations, _ = allocate_positions(candidates, self.config, use_total_capital)
        rank = 1
        for allocation in allocations:
            row = allocation['row']
            price = allocation['price']
            num_positions = allocation['lots']
            total_shares = num_positions * self.config.shares_per_position
            position_cost = total_shares * price
            position_sizing.append({
                'rank': rank,
                'sid': row['sid'],
                'name': row.get('name', ''),
                'price': price,
                'combined_score': float(row['combined_score']),
                'num_positions': int(num_positions),
                'total_shares': int(total_shares),
                'position_cost': float(position_cost),
                'turnover': float(row['turnover']),
            })
            rank += 1

        return position_sizing, excluded_signals

    def _save_results(
        self,
        signals_df: pd.DataFrame,
        stats: Dict,
        position_sizing: List[Dict],
        excluded_signals: List[Dict],
        target_date: datetime,
    ) -> Dict:
        date_str = target_date.strftime("%Y%m%d")
        year_dir = self.results_dir / target_date.strftime("%Y")
        year_dir.mkdir(parents=True, exist_ok=True)

        signals_path = year_dir / f"{date_str}_signals.csv"
        signals_df.to_csv(signals_path, index=False)

        stats_path = year_dir / f"{date_str}_stats.json"
        with open(stats_path, 'w', encoding='utf-8') as f:
            json.dump({
                'timestamp': datetime.now().isoformat(),
                'config': asdict(self.config),
                'stats': stats,
                'excluded_signals': excluded_signals,
            }, f, indent=2, default=str)

        execution_path = year_dir / f"{date_str}_execution.json"
        total_cost = sum(p['position_cost'] for p in position_sizing)
        with open(execution_path, 'w', encoding='utf-8') as f:
            json.dump({
                'date': target_date.strftime("%Y-%m-%d"),
                'timestamp': datetime.now().isoformat(),
                'portfolio': {
                    'max_value': self.config.max_portfolio_value,
                    'total_cost': total_cost,
                    'available_cash': self.config.max_portfolio_value - total_cost,
                    'num_positions': len(position_sizing),
                },
                'positions': position_sizing,
            }, f, indent=2, default=str)

        return {
            'date': target_date.strftime("%Y-%m-%d"),
            'stats': stats,
            'position_sizing': position_sizing,
            'excluded_signals': excluded_signals,
            'files': {
                'signals': str(signals_path),
                'stats': str(stats_path),
                'execution': str(execution_path),
            }
        }

    def _generate_report(self, result: Dict, target_date: datetime) -> None:
        date_str = target_date.strftime("%Y%m%d")
        year_dir = self.results_dir / target_date.strftime("%Y")
        year_dir.mkdir(parents=True, exist_ok=True)
        report_path = year_dir / f"{date_str}_report.txt"

        stats = result['stats']
        position_sizing = result['position_sizing']

        with open(report_path, 'w', encoding=self.config.report_encoding) as f:
            f.write("=" * 80 + "\n")
            f.write(f"Phase 5 每日做空訊號報告 - {result['date']}\n")
            f.write(f"產生時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write("=" * 80 + "\n\n")

            f.write("【訊號統計】\n")
            f.write(f"總訊號數: {stats['total_signals']}\n")
            f.write(f"最終訊號數: {stats['final_signals']}\n")
            f.write(f"平均分數: {stats['avg_combined_score']:.4f}\n")
            f.write(f"平均成交額: {stats['avg_turnover']:.2f}M\n\n")

            score_stats = stats.get('score_stats_final', {})
            f.write("【分數統計（最終訊號）】\n")
            f.write(f"筆數: {score_stats.get('count', 0)}\n")
            f.write(f"平均: {score_stats.get('mean', 0.0):.4f}\n")
            f.write(f"標準差: {score_stats.get('std', 0.0):.4f}\n")
            f.write(f"最小: {score_stats.get('min', 0.0):.4f}\n")
            f.write(f"最大: {score_stats.get('max', 0.0):.4f}\n")
            f.write("分數分佈（每 1 分一級距）:\n")
            buckets = score_stats.get('buckets', []) if isinstance(score_stats, dict) else []
            if buckets:
                for bucket in buckets:
                    f.write(f"  {bucket.get('range', '')}: {bucket.get('count', 0)}\n")
            else:
                f.write("  (無資料)\n")
            f.write("\n")

            hist_bucket = self._load_historical_score_bucket_stats()
            if hist_bucket:
                source_path, rows, label = hist_bucket
                f.write(f"【歷史分數區間績效（回測/{label}）】\n")
                f.write(f"來源：{source_path}\n")
                if rows:
                    for row in rows:
                        f.write(
                            f"  - {row['bucket']}: {row['trades']}筆，"
                            f"勝率 {row['win_rate_pct']:.2f}%，"
                            f"平均報酬 {row['avg_return_pct']:.4f}%\n"
                        )
                else:
                    f.write("  (無有效資料)\n")
            else:
                f.write("【歷史分數區間績效（回測）】\n")
                f.write("  (無資料)\n")
            f.write("\n")

            f.write("【資金配置】\n")
            f.write(f"最大投資額: {self.config.max_portfolio_value:,.0f}\n")
            total_cost = sum(p['position_cost'] for p in position_sizing)
            f.write(f"已配置金額: {total_cost:,.2f}\n")
            f.write(f"配置持倉數: {len(position_sizing)}\n\n")

            f.write("【做空清單】\n")
            if position_sizing:
                f.write("排名 代碼  名稱         價格    張數  股數   投資額     成交額  分數\n")
                f.write("-" * 80 + "\n")
                for pos in position_sizing:
                    f.write(
                        f"{pos['rank']:>3d}  {pos['sid']:<5} {pos['name']:<10} "
                        f"{pos['price']:>8.2f}  {pos['num_positions']:>4d}  {pos['total_shares']:>6d} "
                        f"{pos['position_cost']:>10,.0f}  {pos['turnover']:>7.2f}  {pos['combined_score']:>6.2f}\n"
                    )
            else:
                f.write("無訊號\n")

            f.write("\n" + "=" * 80 + "\n")
            f.write("報告結束\n")
            f.write("=" * 80 + "\n")

        logger.info("Report saved to %s", report_path)

    def _load_historical_score_bucket_stats(self) -> Tuple[str, List[Dict], str] | None:
        research_dir = self.project_root / "logs" / "research"
        if not research_dir.exists():
            return None
        candidates = sorted(research_dir.glob("phase5_score_bucket_1pt_all_signals_*.csv"))
        label = "全訊號"
        if not candidates:
            candidates = sorted(research_dir.glob("phase5_score_bucket_1pt_*.csv"))
            label = "成交"
        if not candidates:
            return None

        path = candidates[-1]
        try:
            df = pd.read_csv(path)
        except Exception as exc:
            logger.warning("Failed to read score bucket stats: %s", exc)
            return None

        required = {"bucket", "trades", "win_rate_pct", "avg_return_pct"}
        if not required.issubset(df.columns):
            logger.warning("Score bucket stats missing columns: %s", sorted(required - set(df.columns)))
            return None

        rows = []
        for _, row in df.iterrows():
            trades = int(row.get("trades", 0) or 0)
            if trades <= 0:
                continue
            rows.append({
                "bucket": str(row.get("bucket", "")),
                "trades": trades,
                "win_rate_pct": float(row.get("win_rate_pct", 0.0) or 0.0),
                "avg_return_pct": float(row.get("avg_return_pct", 0.0) or 0.0),
            })

        return str(path), rows, label
