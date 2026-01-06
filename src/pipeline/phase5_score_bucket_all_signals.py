#!/usr/bin/env python3
"""
Phase 5 歷史分數區間績效（全訊號）統計

Usage:
  python src/pipeline/phase5_score_bucket_all_signals.py --start-date 2024-10-04 --end-date 2026-01-02
"""

import argparse
import logging
import math
from datetime import datetime
from pathlib import Path
import sys

import numpy as np
import pandas as pd

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from phase5 import load_phase5_config
from phase5.backtest import Phase5Backtester
from phase5.engine import Phase5SignalEngine


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)


def _score_bucket_stats(
    records: list[dict],
    bucket_step: float,
) -> tuple[pd.DataFrame, float, float]:
    df = pd.DataFrame(records)
    scores = pd.to_numeric(df['combined_score'], errors='coerce').dropna()
    if scores.empty:
        return pd.DataFrame(), 0.0, 0.0

    min_score = float(scores.min())
    max_score = float(scores.max())
    min_bin = math.floor(min_score)
    max_bin = math.ceil(max_score)
    if max_bin == min_bin:
        max_bin = min_bin + 1

    bins = np.arange(min_bin, max_bin + bucket_step, bucket_step)
    intervals = pd.IntervalIndex.from_breaks(bins, closed='left')

    df = df.loc[scores.index].copy()
    df['score_bucket'] = pd.cut(scores, bins=bins, right=False, include_lowest=True)
    df['is_win'] = df['net_return_pct'] > 0

    stats = df.groupby('score_bucket', observed=False).agg(
        trades=('score_bucket', 'size'),
        win_rate_pct=('is_win', lambda s: float(s.mean() * 100)),
        avg_return_pct=('net_return_pct', 'mean'),
        avg_score=('combined_score', 'mean'),
    ).reindex(intervals)

    stats['trades'] = stats['trades'].fillna(0).astype(int)
    stats_df = stats.reset_index().rename(columns={'index': 'bucket'})
    stats_df['bucket'] = stats_df['bucket'].apply(
        lambda interval: '' if pd.isna(interval) else f"[{interval.left:.0f}, {interval.right:.0f})"
    )
    return stats_df, min_score, max_score


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 5 全訊號分數分桶統計")
    parser.add_argument('--start-date', required=True, help='Start date (YYYY-MM-DD)')
    parser.add_argument('--end-date', required=True, help='End date (YYYY-MM-DD)')
    parser.add_argument('--config', type=str, help='Path to phase5 runtime config YAML')
    parser.add_argument('--bucket-step', type=float, default=1.0, help='Score bucket step size')
    args = parser.parse_args()

    try:
        start_date = datetime.strptime(args.start_date, '%Y-%m-%d')
        end_date = datetime.strptime(args.end_date, '%Y-%m-%d')
    except ValueError:
        logger.error("Invalid date format; use YYYY-MM-DD")
        return 1

    if end_date <= start_date:
        logger.error("End date must be after start date")
        return 1

    config_path = Path(args.config) if args.config else None
    config = load_phase5_config(project_root, config_path=config_path)
    engine = Phase5SignalEngine(project_root, config)
    backtester = Phase5Backtester(project_root, config)

    data = engine._load_data(end_date)
    if data.empty:
        logger.error("No data loaded for range")
        return 1

    data = data.copy()
    data['date'] = pd.to_datetime(data['date'])
    data['sid'] = data['sid'].astype(str)
    data_by_date = {date: df.set_index('sid') for date, df in data.groupby('date')}
    trading_dates = sorted(data_by_date.keys())

    start_ts = pd.Timestamp(start_date.date())
    end_ts = pd.Timestamp(end_date.date())
    if start_ts not in trading_dates or end_ts not in trading_dates:
        logger.error("Date range not fully covered by data")
        return 1

    start_idx = trading_dates.index(start_ts)
    end_idx = trading_dates.index(end_ts)
    if end_idx <= start_idx:
        logger.error("End date must be after start date")
        return 1

    min_start_idx = start_idx + config.train_window_days
    if min_start_idx >= end_idx:
        logger.error("Backtest range too short for IC weighting window")
        return 1

    if min_start_idx > start_idx:
        logger.warning(
            "Adjusting start date to satisfy IC window: %s -> %s",
            trading_dates[start_idx].date(),
            trading_dates[min_start_idx].date(),
        )
        start_idx = min_start_idx

    actual_start_date = trading_dates[start_idx]
    cost_per_side = config.transaction_cost_pct / 2

    ic_cache: dict[pd.Timestamp, dict[str, float]] = {}
    last_weight_date = None
    last_weights = None

    records: list[dict] = []

    for idx in range(start_idx, end_idx):
        current_date = trading_dates[idx]
        next_date = trading_dates[idx + 1]

        factors_df = engine._load_factors_with_cache(data, current_date)
        factor_cols = engine._resolve_factor_columns(factors_df)
        if not factor_cols:
            continue

        weight_date = engine._resolve_weight_date(data, current_date)
        if weight_date in ic_cache:
            weights = engine._weights_from_ics(factor_cols, ic_cache[weight_date])
        elif last_weight_date == weight_date and last_weights is not None:
            weights = last_weights
        else:
            weights = engine._calculate_ic_weights(
                data,
                factors_df,
                factor_cols,
                weight_date.to_pydatetime(),
            )
            last_weights = weights
            last_weight_date = weight_date

        signals_df = engine._generate_signals(
            data,
            factors_df,
            factor_cols,
            weights,
            current_date,
        )
        if signals_df.empty:
            continue

        final_signals = signals_df[signals_df['final_signal']].copy()
        if final_signals.empty:
            continue

        next_day = data_by_date.get(next_date)
        if next_day is None:
            continue

        for _, row in final_signals.iterrows():
            sid = str(row['sid'])
            if sid not in next_day.index:
                continue
            entry_open = float(next_day.loc[sid]['open'])
            if np.isnan(entry_open) or entry_open <= 0:
                continue

            cover_price, cover_date, delay_count = backtester._find_cover_price(
                data_by_date,
                sid,
                idx + 1,
                trading_dates,
            )
            if cover_price is None:
                continue

            entry_effective = entry_open * (1 - cost_per_side)
            cover_effective = cover_price * (1 + cost_per_side)
            net_return = (entry_effective - cover_effective) / entry_open

            records.append({
                'signal_date': current_date.strftime('%Y-%m-%d'),
                'sid': sid,
                'combined_score': float(row['combined_score']),
                'net_return_pct': net_return * 100,
                'delay_days': delay_count,
            })

    if not records:
        logger.error("No signal records generated")
        return 1

    stats_df, min_score, max_score = _score_bucket_stats(records, args.bucket_step)
    if stats_df.empty:
        logger.error("No score bucket statistics generated")
        return 1

    output_dir = project_root / "logs" / "research"
    output_dir.mkdir(parents=True, exist_ok=True)
    date_tag = f"{actual_start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}"
    csv_path = output_dir / f"phase5_score_bucket_1pt_all_signals_{date_tag}.csv"
    md_path = output_dir / f"phase5_score_bucket_1pt_all_signals_{date_tag}.md"

    stats_df.to_csv(csv_path, index=False)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Phase 5 分數 1 點級距績效（全訊號，繁體中文）\n\n")
        f.write(f"- 期間：{actual_start_date.date()} ~ {end_date.date()}\n")
        f.write(f"- 訊號筆數：{len(records)}\n")
        f.write("- 分桶定義：每 1 分一個區間（左閉右開）\n")
        f.write(f"- 分數範圍：{min_score:.6f} ~ {max_score:.6f}\n")
        f.write(f"- 明細 CSV：`{csv_path}`\n\n")
        f.write("| 分數區間 | 訊號數 | 勝率(%) | 平均報酬(%) | 平均分數 |\n")
        f.write("| --- | --- | --- | --- | --- |\n")
        for _, row in stats_df.iterrows():
            count = int(row['trades'])
            if count == 0:
                f.write(f"| {row['bucket']} | 0 |  |  |  |\n")
                continue
            f.write(
                f"| {row['bucket']} | {count} | {row['win_rate_pct']:.2f} | "
                f"{row['avg_return_pct']:.4f} | {row['avg_score']:.6f} |\n"
            )

    logger.info("Saved all-signals bucket stats: %s", md_path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
