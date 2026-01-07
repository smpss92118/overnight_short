#!/usr/bin/env python3
"""
Phase 5 因子強度分析（繁體中文）

Usage:
  python src/pipeline/phase5_factor_analysis.py --start-date 2024-01-03 --end-date 2026-01-02
"""

import argparse
import logging
from datetime import datetime, timedelta
from pathlib import Path
import sys
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from analysis.factor_engine_polars import PolarsFactorEngine
from phase5 import load_phase5_config
from utils.data_loader import prepare_backtest_data
from utils.short_returns import compute_short_returns


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)


def _load_disposition_sets(
    disposition_dir: Path,
    start_date: datetime,
    end_date: datetime,
    sid_regex: str,
) -> Dict[pd.Timestamp, set]:
    if not disposition_dir.exists():
        logger.warning("Disposition dir not found: %s", disposition_dir)
        return {}

    date_to_sids: Dict[pd.Timestamp, set] = {}
    for path in sorted(disposition_dir.glob("*.parquet")):
        try:
            date = pd.to_datetime(path.stem)
        except ValueError:
            continue
        if date < pd.Timestamp(start_date.date()) or date > pd.Timestamp(end_date.date()):
            continue
        try:
            df = pd.read_parquet(path)
        except Exception as exc:
            logger.warning("Failed to read disposition file %s: %s", path, exc)
            continue
        if 'sid' not in df.columns:
            continue
        df['sid'] = df['sid'].astype(str)
        df = df[df['sid'].str.match(sid_regex)]
        date_to_sids[pd.Timestamp(date.date())] = set(df['sid'].dropna().unique())

    return date_to_sids


 


def _apply_disposition_filter(
    df: pd.DataFrame,
    disposition_sets: Dict[pd.Timestamp, set],
) -> pd.Series:
    if not disposition_sets:
        return pd.Series(False, index=df.index)

    is_disposition = pd.Series(False, index=df.index)
    for date, idxs in df.groupby('date', sort=False).groups.items():
        sids = disposition_sets.get(pd.Timestamp(date).normalize(), set())
        if not sids:
            continue
        is_disposition.loc[list(idxs)] = df.loc[list(idxs), 'sid'].isin(sids)
    return is_disposition


def _factor_daily_stats(
    merged: pd.DataFrame,
    factor_cols: List[str],
    min_samples: int = 10,
    bottom_quantile: float = 0.2,
) -> pd.DataFrame:
    ic_series = {factor: [] for factor in factor_cols}
    bottom_returns = {factor: [] for factor in factor_cols}
    top_returns = {factor: [] for factor in factor_cols}
    bottom_hit = {factor: [] for factor in factor_cols}
    top_hit = {factor: [] for factor in factor_cols}
    daily_counts = {factor: [] for factor in factor_cols}

    for date, df_day in merged.groupby('date', sort=False):
        returns = df_day['short_return']
        if returns.notna().sum() < min_samples:
            continue

        factors = df_day[factor_cols]
        mask = returns.notna()
        factors = factors[mask]
        returns = returns[mask]

        if len(returns) < min_samples:
            continue

        ic_day = factors.corrwith(returns)

        for factor in factor_cols:
            ic = ic_day.get(factor)
            if pd.isna(ic):
                continue
            values = factors[factor]
            vals_mask = values.notna()
            if vals_mask.sum() < min_samples:
                continue

            values = values[vals_mask]
            ret_vals = returns[vals_mask]

            q_low = values.quantile(bottom_quantile)
            q_high = values.quantile(1 - bottom_quantile)

            bottom_ret = ret_vals[values <= q_low]
            top_ret = ret_vals[values >= q_high]

            ic_series[factor].append(ic)
            daily_counts[factor].append(len(ret_vals))

            if not bottom_ret.empty:
                bottom_returns[factor].append(bottom_ret.mean())
                bottom_hit[factor].append((bottom_ret > 0).mean())
            if not top_ret.empty:
                top_returns[factor].append(top_ret.mean())
                top_hit[factor].append((top_ret > 0).mean())

    records = []
    for factor in factor_cols:
        ics = np.array(ic_series[factor], dtype=float)
        if ics.size == 0:
            continue
        ic_mean = float(np.nanmean(ics))
        ic_std = float(np.nanstd(ics))
        ic_ir = float(ic_mean / (ic_std + 1e-8))
        ic_tstat = float(ic_mean / (ic_std / np.sqrt(len(ics)) + 1e-8))
        ic_pos_ratio = float((ics > 0).mean() * 100)

        bottom_mean = float(np.nanmean(bottom_returns[factor])) if bottom_returns[factor] else 0.0
        top_mean = float(np.nanmean(top_returns[factor])) if top_returns[factor] else 0.0
        bottom_hit_rate = float(np.nanmean(bottom_hit[factor]) * 100) if bottom_hit[factor] else 0.0
        top_hit_rate = float(np.nanmean(top_hit[factor]) * 100) if top_hit[factor] else 0.0

        preferred_side = "bottom" if bottom_mean >= top_mean else "top"
        preferred_edge = bottom_mean if preferred_side == "bottom" else top_mean
        preferred_hit = bottom_hit_rate if preferred_side == "bottom" else top_hit_rate

        records.append({
            "factor": factor,
            "ic_mean": ic_mean,
            "ic_std": ic_std,
            "ic_ir": ic_ir,
            "ic_tstat": ic_tstat,
            "ic_pos_ratio_pct": ic_pos_ratio,
            "bottom20_mean_short_return": bottom_mean,
            "bottom20_hit_rate_pct": bottom_hit_rate,
            "top20_mean_short_return": top_mean,
            "top20_hit_rate_pct": top_hit_rate,
            "preferred_side": preferred_side,
            "preferred_edge": preferred_edge,
            "preferred_hit_rate_pct": preferred_hit,
            "ic_days": len(ics),
        })

    return pd.DataFrame(records)


def _factor_pooled_stats(
    merged: pd.DataFrame,
    factor_cols: List[str],
    min_samples: int = 50,
) -> pd.DataFrame:
    records = []
    for factor in factor_cols:
        series = merged[['date', factor, 'short_return']].copy()

        def _zscore(x: pd.Series) -> pd.Series:
            std = x.std()
            if std == 0 or np.isnan(std):
                return pd.Series([np.nan] * len(x), index=x.index)
            return (x - x.mean()) / std

        series['z'] = series.groupby('date')[factor].transform(_zscore)
        valid = series['z'].notna() & series['short_return'].notna()
        if valid.sum() < min_samples:
            continue

        pooled_ic = series.loc[valid, 'z'].corr(series.loc[valid, 'short_return'])
        records.append({
            'factor': factor,
            'pooled_ic': float(pooled_ic) if pd.notna(pooled_ic) else 0.0,
            'pooled_samples': int(valid.sum()),
        })

    return pd.DataFrame(records)


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 5 factor analysis")
    parser.add_argument('--start-date', type=str, help='Start date (YYYY-MM-DD)')
    parser.add_argument('--end-date', type=str, help='End date (YYYY-MM-DD)')
    parser.add_argument('--config', type=str, help='Path to phase5 runtime config YAML')
    args = parser.parse_args()

    config_path = Path(args.config) if args.config else None
    config = load_phase5_config(project_root, config_path=config_path)

    if args.end_date:
        end_date = datetime.strptime(args.end_date, '%Y-%m-%d')
    else:
        end_date = datetime.today()

    if args.start_date:
        start_date = datetime.strptime(args.start_date, '%Y-%m-%d')
    else:
        start_date = end_date - timedelta(days=730)

    load_start = start_date - timedelta(days=120)

    data = prepare_backtest_data(
        str(config.data_dir),
        start_date=load_start.strftime('%Y-%m-%d'),
        end_date=end_date.strftime('%Y-%m-%d'),
        limit_up_pct=config.limit_up_pct,
        traditional_limit_up_pct=config.traditional_limit_up_pct,
    )
    if data.empty:
        raise ValueError("No data loaded for analysis")

    data['date'] = pd.to_datetime(data['date'])
    data['sid'] = data['sid'].astype(str)
    data = data[data['sid'].str.match(config.sid_regex)].copy()

    actual_min = data['date'].min()
    actual_max = data['date'].max()
    logger.info("Actual data range: %s to %s", actual_min.date(), actual_max.date())

    trading_dates = sorted(data['date'].unique())
    start_ts = pd.Timestamp(start_date.date())
    end_ts = pd.Timestamp(end_date.date())

    if start_ts not in trading_dates:
        start_ts = next((d for d in trading_dates if d >= start_ts), trading_dates[0])
    if end_ts not in trading_dates:
        end_ts = next((d for d in reversed(trading_dates) if d <= end_ts), trading_dates[-1])

    start_date = datetime.combine(start_ts.date(), datetime.min.time())
    end_date = datetime.combine(end_ts.date(), datetime.min.time())

    data = compute_short_returns(
        data,
        transaction_cost_pct=config.transaction_cost_pct,
        limit_up_delay_enabled=config.limit_up_delay_enabled,
    )

    disposition_sets = _load_disposition_sets(
        config.disposition_dir,
        start_date=start_date,
        end_date=end_date,
        sid_regex=config.sid_regex,
    )

    data_for_factors = data.copy()
    factor_engine = PolarsFactorEngine(data_for_factors)
    factors_df = factor_engine.generate_all_factors()
    factors_df['date'] = pd.to_datetime(factors_df['date'])

    factor_cols = [f for f in config.factor_names if f in factors_df.columns]
    if not factor_cols:
        raise ValueError("No configured factors available for analysis")

    merged = factors_df[['sid', 'date'] + factor_cols].merge(
        data[['sid', 'date', 'turnover', 'is_limit_up', 'short_return']],
        on=['sid', 'date'],
        how='inner',
    )
    logger.info("Merged rows before filters: %s", len(merged))

    disposition_mask = (
        _apply_disposition_filter(merged, disposition_sets)
        if config.disposition_filter_enabled
        else pd.Series(False, index=merged.index)
    )

    date_mask = (
        (merged['date'] >= pd.Timestamp(start_date.date())) &
        (merged['date'] <= pd.Timestamp(end_date.date()))
    )
    turnover_mask = merged['turnover'] >= config.min_turnover_millions
    limit_mask = ~merged['is_limit_up']
    return_mask = merged['short_return'].notna()

    logger.info(
        "Filter counts - date: %s turnover: %s limit: %s disposition: %s return: %s",
        int(date_mask.sum()),
        int(turnover_mask.sum()),
        int(limit_mask.sum()),
        int((~disposition_mask).sum()),
        int(return_mask.sum()),
    )

    merged = merged[
        date_mask &
        turnover_mask &
        limit_mask &
        (~disposition_mask) &
        return_mask
    ]

    logger.info("Analysis rows after filters: %s", len(merged))

    daily_counts = merged.groupby('date').size()
    if daily_counts.empty:
        raise ValueError("No daily samples after filters")

    median_daily = float(daily_counts.median())
    analysis_min_samples = max(5, int(median_daily))
    logger.info("Median daily samples: %.2f, analysis min_samples=%s", median_daily, analysis_min_samples)

    stats_df = _factor_daily_stats(merged, factor_cols, min_samples=analysis_min_samples)
    pooled_df = _factor_pooled_stats(merged, factor_cols, min_samples=max(50, analysis_min_samples * 10))
    if not pooled_df.empty:
        stats_df = stats_df.merge(pooled_df, on='factor', how='left')

    if stats_df.empty:
        raise ValueError("No factor statistics computed")

    stats_df['abs_ic_mean'] = stats_df['ic_mean'].abs()
    if 'pooled_ic' in stats_df.columns:
        stats_df['abs_pooled_ic'] = stats_df['pooled_ic'].abs()
    stats_df = stats_df.sort_values(['preferred_edge', 'abs_ic_mean'], ascending=False)

    output_dir = project_root / "logs" / "research"
    output_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{start_date:%Y%m%d}_{end_date:%Y%m%d}"

    csv_path = output_dir / f"phase5_factor_strength_{tag}.csv"
    stats_df.to_csv(csv_path, index=False)

    report_path = output_dir / f"phase5_factor_strength_report_{tag}.md"
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write("# Phase 5 因子強度分析報告（繁體中文版）\n\n")
        f.write(f"分析區間：{start_date:%Y-%m-%d} ~ {end_date:%Y-%m-%d}\n")
        f.write(f"實際資料範圍：{actual_min:%Y-%m-%d} ~ {actual_max:%Y-%m-%d}\n")
        f.write(f"流動性門檻：{config.min_turnover_millions}M\n")
        f.write(f"處置過濾：{'啟用' if config.disposition_filter_enabled else '停用'}\n")
        f.write(f"交易成本：來回 {config.transaction_cost_pct * 100:.2f}%\n")
        f.write(f"Universe：{config.sid_regex}\n\n")
        f.write(f"IC 權重更新頻率（設定值）：{config.ic_update_frequency_days} 交易日\n\n")
        f.write(f"分析樣本：{len(merged)}\n")
        f.write(f"每日樣本中位數：{median_daily:.2f}\n\n")

        f.write("## 因子強度（Top 15）\n")
        top15 = stats_df.head(15)
        for _, row in top15.iterrows():
            f.write(
                f"- {row['factor']}: IC均值={row['ic_mean']:.4f}, "
                f"IR={row['ic_ir']:.2f}, 偏好={row['preferred_side']}, "
                f"短線邊際={row['preferred_edge']:.4f}\n"
            )

        f.write("\n## 因子強度（Top 15 依 IC 絕對值）\n")
        top_ic = stats_df.sort_values('abs_ic_mean', ascending=False).head(15)
        for _, row in top_ic.iterrows():
            f.write(
                f"- {row['factor']}: IC均值={row['ic_mean']:.4f}, "
                f"IC正向比={row['ic_pos_ratio_pct']:.1f}%, "
                f"短線邊際={row['preferred_edge']:.4f}\n"
            )

        if 'pooled_ic' in stats_df.columns:
            f.write("\n## 因子強度（Top 15 依 pooled IC）\n")
            top_pooled = stats_df.sort_values('abs_pooled_ic', ascending=False).head(15)
            for _, row in top_pooled.iterrows():
                f.write(
                    f"- {row['factor']}: pooled_IC={row.get('pooled_ic', 0.0):.4f}, "
                    f"短線邊際={row['preferred_edge']:.4f}\n"
                )

    logger.info("Saved factor stats: %s", csv_path)
    logger.info("Saved factor report: %s", report_path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
