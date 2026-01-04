import json
import logging
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from analysis.factor_engine_polars import PolarsFactorEngine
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

        weights = self._calculate_ic_weights(data, factors_df, factor_cols, target_date)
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
        start_date = (target_date - timedelta(days=self.config.lookback_calendar_days)).strftime("%Y-%m-%d")

        logger.info("Loading data from %s", self.config.data_dir)
        data = prepare_backtest_data(
            str(self.config.data_dir),
            start_date=start_date,
            end_date=end_date,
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

        data = data.copy()
        data['date'] = pd.to_datetime(data['date'])
        unique_dates = sorted(data['date'].unique())
        target_ts = pd.Timestamp(target_date.date())

        if target_ts not in unique_dates:
            raise ValueError(f"Target date {target_ts.date()} not in data")

        target_idx = unique_dates.index(target_ts)
        train_start_idx = max(0, target_idx - self.config.train_window_days)
        train_dates = unique_dates[train_start_idx:target_idx]

        if not train_dates:
            raise ValueError("Insufficient history for IC weighting")

        train_data = data[data['date'].isin(train_dates)].copy()
        train_data = train_data.sort_values(['sid', 'date'])
        train_data['next_return'] = train_data.groupby('sid')['close'].shift(-1) / train_data['close'] - 1
        train_returns = train_data[['sid', 'date', 'next_return']].dropna()

        train_factors = factors_df[factors_df['date'].isin(train_dates)].copy()

        ics: Dict[str, float] = {}
        for factor in factor_cols:
            merged = train_factors[['sid', 'date', factor]].merge(
                train_returns,
                on=['sid', 'date'],
                how='inner',
            )
            merged = merged[[factor, 'next_return']].dropna()
            if len(merged) < self.config.min_ic_samples:
                continue
            corr = merged[factor].corr(merged['next_return'])
            if pd.isna(corr):
                continue
            ics[factor] = abs(corr) if self.config.use_absolute_ic else corr

        if not ics:
            logger.warning("No valid IC values; falling back to equal weights")
            return {f: 1.0 / len(factor_cols) for f in factor_cols}

        total_ic = sum(ics.values())
        weights = {factor: ic / total_ic for factor, ic in ics.items()}
        for factor in factor_cols:
            weights.setdefault(factor, 0.0)

        logger.info("Computed IC weights for %s factors", len(ics))
        return weights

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

        daily_data = data[data['date'] == target_ts][['sid', 'name', 'date', 'turnover', 'is_limit_up']].copy()
        daily_factors = factors_df[factors_df['date'] == target_ts].copy()

        if daily_factors.empty:
            return pd.DataFrame()

        combined = daily_factors.merge(daily_data, on=['sid', 'date'], how='left')

        if self.config.exclude_limit_up:
            limit_up_col = None
            for candidate in ['is_limit_up', 'is_limit_up_x', 'is_limit_up_y']:
                if candidate in combined.columns:
                    limit_up_col = candidate
                    break
            if limit_up_col is None:
                logger.warning("is_limit_up column missing; skipping limit-up filter")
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

        combined['signal_score'] = scores
        combined['signal_rank_pct'] = combined['signal_score'].rank(pct=True) * 100

        combined['final_signal'] = combined['signal_rank_pct'] <= self.config.bottom_percentile
        combined['combined_score'] = combined['signal_score']

        return combined

    def _get_disposition_sids(self, target_ts: pd.Timestamp) -> set:
        disposition_file = self.config.disposition_dir / f"{target_ts.strftime('%Y-%m-%d')}.parquet"
        if not disposition_file.exists():
            logger.warning("Disposition file not found: %s", disposition_file)
            return set()

        try:
            df = pd.read_parquet(disposition_file)
        except Exception as exc:
            logger.warning("Failed to read disposition file %s: %s", disposition_file, exc)
            return set()

        if 'sid' not in df.columns:
            logger.warning("Disposition file missing sid column: %s", disposition_file)
            return set()

        df['sid'] = df['sid'].astype(str)
        df = df[df['sid'].str.match(self.config.sid_regex)]
        return set(df['sid'].dropna().unique())

    def _compute_stats(self, signals_df: pd.DataFrame, target_date: datetime) -> Dict:
        if signals_df.empty:
            return {
                'date': target_date.strftime("%Y-%m-%d"),
                'total_signals': 0,
                'final_signals': 0,
                'avg_combined_score': 0.0,
                'avg_turnover': 0.0,
            }

        final_signals = signals_df[signals_df['final_signal']]
        return {
            'date': target_date.strftime("%Y-%m-%d"),
            'total_signals': int(len(signals_df)),
            'final_signals': int(final_signals.shape[0]),
            'avg_combined_score': float(signals_df['combined_score'].mean()),
            'avg_turnover': float(final_signals['turnover'].mean()) if not final_signals.empty else 0.0,
        }

    def _calculate_position_sizing(self, signals_df: pd.DataFrame) -> Tuple[List[Dict], List[Dict]]:
        final_signals = signals_df[signals_df['final_signal']].copy()
        if final_signals.empty:
            return [], []

        final_signals = final_signals.sort_values('combined_score', ascending=True)

        budget_per_signal = self.config.max_portfolio_value / len(final_signals)
        position_sizing = []
        excluded_signals = []
        total_cost = 0.0
        rank = 1

        for _, row in final_signals.iterrows():
            price = float(row.get('close', np.nan))
            if np.isnan(price):
                excluded_signals.append({
                    'sid': row['sid'],
                    'name': row.get('name', ''),
                    'reason': 'missing_close',
                })
                continue

            num_positions = max(1, int(budget_per_signal / (price * self.config.shares_per_position)))
            total_shares = num_positions * self.config.shares_per_position
            position_cost = total_shares * price

            if total_cost + position_cost > self.config.max_portfolio_value:
                remaining_budget = self.config.max_portfolio_value - total_cost
                num_positions = int(remaining_budget / (price * self.config.shares_per_position))
                if num_positions < 1:
                    excluded_signals.append({
                        'sid': row['sid'],
                        'name': row.get('name', ''),
                        'price': price,
                        'combined_score': float(row['combined_score']),
                        'turnover': float(row['turnover']),
                        'reason': 'budget_exceeded',
                    })
                    continue
                total_shares = num_positions * self.config.shares_per_position
                position_cost = total_shares * price

            total_cost += position_cost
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

        signals_path = self.results_dir / f"{date_str}_signals.csv"
        signals_df.to_csv(signals_path, index=False)

        stats_path = self.results_dir / f"{date_str}_stats.json"
        with open(stats_path, 'w', encoding='utf-8') as f:
            json.dump({
                'timestamp': datetime.now().isoformat(),
                'config': asdict(self.config),
                'stats': stats,
                'excluded_signals': excluded_signals,
            }, f, indent=2, default=str)

        execution_path = self.results_dir / f"{date_str}_execution.json"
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
        report_path = self.results_dir / f"{date_str}_report.txt"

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
