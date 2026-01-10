#!/usr/bin/env python3
"""
Walk-forward IC/IR research with strict no-lookahead windows.

Usage:
  python src/pipeline/phase5_walkforward_research.py \
    --start-date 2023-01-03 --end-date 2026-01-10 \
    --oos-start 2025-01-01 --oos-end 2026-01-10
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
import sys
from typing import Dict, List

import numpy as np
import pandas as pd

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from analysis.factor_engine_polars import PolarsFactorEngine
from phase5 import load_phase5_config
from phase5.backtest import Phase5Backtester
from utils.data_loader import prepare_backtest_data
from utils.short_returns import compute_short_returns

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


META_COLUMNS = {"sid", "name", "date", "close", "is_limit_up"}

SHORT_WINDOW_BASE = [
    "price_position_gap",
    "price_position_gap_abs",
    "price_position_gap_log",
    "ranking_gap_percentile",
    "price_position_up_ratio",
    "price_position_down_ratio",
    "turnover_turnover_change_1d",
    "turnover_turnover_abs",
    "turnover_turnover_log",
    "turnover_turnover_rank_cross_section",
    "ranking_turnover_percentile",
    "volatility_volatility_intraday",
    "volatility_volatility_parkinson",
    "volatility_volatility_rank_cross_section",
    "ranking_volatility_percentile",
    "momentum_momentum_1d",
    "ranking_momentum_rank_cross_section",
    "hybrid_turnover_momentum_interaction",
    "hybrid_turnover_volatility_interaction",
]


def _short_window_factors(factors_df: pd.DataFrame) -> List[str]:
    candidates = [c for c in factors_df.columns if c.startswith("supply_demand_")]
    candidates += [c for c in SHORT_WINDOW_BASE if c in factors_df.columns]
    return sorted(set(candidates))


def _daily_ic_series(
    merged: pd.DataFrame,
    factor_cols: List[str],
    min_samples: int,
) -> Dict[str, List[float]]:
    ic_series = {factor: [] for factor in factor_cols}
    for _, df_day in merged.groupby("date", sort=False):
        returns = df_day["short_return"]
        if returns.notna().sum() < min_samples:
            continue
        mask = returns.notna()
        factor_frame = df_day.loc[mask, factor_cols]
        returns = returns.loc[mask]
        if len(returns) < min_samples:
            continue
        corrs = factor_frame.corrwith(returns)
        for factor, value in corrs.items():
            if pd.isna(value):
                continue
            ic_series[factor].append(float(value))
    return ic_series


def _select_factors(
    merged: pd.DataFrame,
    factor_cols: List[str],
    *,
    min_samples: int,
    min_ic_days: int,
    ic_min_abs: float,
    ic_ir_min: float,
    corr_threshold: float,
) -> List[str]:
    ic_series = _daily_ic_series(merged, factor_cols, min_samples)
    stats = []
    for factor, values in ic_series.items():
        if len(values) < min_ic_days:
            continue
        series = np.array(values, dtype=float)
        ic_mean = float(np.nanmean(series))
        ic_std = float(np.nanstd(series))
        ic_ir = float(ic_mean / (ic_std + 1e-8))
        stats.append({
            "factor": factor,
            "ic_mean": ic_mean,
            "ic_abs": abs(ic_mean),
            "ic_ir": ic_ir,
        })
    if not stats:
        return []

    stats_df = pd.DataFrame(stats)
    filtered = stats_df[
        (stats_df["ic_abs"] >= ic_min_abs) & (stats_df["ic_ir"] >= ic_ir_min)
    ].sort_values("ic_abs", ascending=False)
    if filtered.empty:
        return []

    zscores = merged[["date"] + factor_cols].copy()
    for factor in factor_cols:
        zscores[factor] = zscores.groupby("date")[factor].transform(
            lambda x: (x - x.mean()) / (x.std() + 1e-8)
        )
    zscores = zscores[factor_cols].dropna()
    if zscores.empty:
        return []
    corr = zscores.corr().abs()

    selected: List[str] = []
    for factor in filtered["factor"]:
        if not selected:
            selected.append(factor)
            continue
        if all(corr.loc[factor, sel] < corr_threshold for sel in selected):
            selected.append(factor)
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 5 walk-forward research (no lookahead)")
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--oos-start", required=True)
    parser.add_argument("--oos-end", required=True)
    parser.add_argument("--candidate-window", type=int, default=120)
    parser.add_argument("--weight-window", type=int, default=20)
    parser.add_argument("--update-frequency", type=int, default=10)
    parser.add_argument("--ic-min-abs", type=float, default=0.02)
    parser.add_argument("--ic-ir-min", type=float, default=0.2)
    parser.add_argument("--min-samples", type=int, default=30)
    parser.add_argument("--min-ic-days", type=int, default=30)
    parser.add_argument("--corr-threshold", type=float, default=0.85)
    parser.add_argument("--lookback-days", type=int, default=60)
    args = parser.parse_args()

    start_date = datetime.strptime(args.start_date, "%Y-%m-%d")
    end_date = datetime.strptime(args.end_date, "%Y-%m-%d")
    oos_start = datetime.strptime(args.oos_start, "%Y-%m-%d")
    oos_end = datetime.strptime(args.oos_end, "%Y-%m-%d")

    config = load_phase5_config(project_root)
    load_start = (start_date - timedelta(days=args.lookback_days)).strftime("%Y-%m-%d")
    data = prepare_backtest_data(
        str(config.data_dir),
        start_date=load_start,
        end_date=end_date.strftime("%Y-%m-%d"),
        limit_up_pct=config.limit_up_pct,
        traditional_limit_up_pct=config.traditional_limit_up_pct,
    )
    data["date"] = pd.to_datetime(data["date"])
    data["sid"] = data["sid"].astype(str)

    short_returns = compute_short_returns(
        data,
        transaction_cost_pct=config.transaction_cost_pct,
        limit_up_delay_enabled=config.limit_up_delay_enabled,
    )[["sid", "date", "short_return"]]

    factor_engine = PolarsFactorEngine(data)
    factors_df = factor_engine.generate_all_factors()
    factors_df["date"] = pd.to_datetime(factors_df["date"])
    factor_cols = _short_window_factors(factors_df)
    if not factor_cols:
        raise SystemExit("No short-window factors available")

    trading_dates = sorted(data["date"].unique())
    def _align(date: datetime) -> pd.Timestamp:
        if date in trading_dates:
            return pd.Timestamp(date)
        for d in trading_dates:
            if d >= date:
                return d
        return trading_dates[-1]

    oos_start = _align(oos_start)
    oos_end = _align(oos_end)

    oos_start_idx = trading_dates.index(oos_start)
    oos_end_idx = trading_dates.index(oos_end)
    if oos_start_idx < args.candidate_window:
        raise SystemExit("Not enough history for candidate window")

    base_backtester = Phase5Backtester(project_root, config)
    aggregated_returns = []
    aggregated_pnls = []
    aggregated_daily = []
    total_signals = 0
    total_cost = 0.0
    total_delay = 0
    segments = []

    for idx in range(oos_start_idx, oos_end_idx + 1, args.update_frequency):
        window_start = trading_dates[idx - args.candidate_window]
        window_end = trading_dates[idx - 1]
        window_mask = (factors_df["date"] >= window_start) & (factors_df["date"] <= window_end)
        merged = factors_df.loc[window_mask, ["sid", "date"] + factor_cols].merge(
            short_returns,
            on=["sid", "date"],
            how="inner",
        )
        selected = _select_factors(
            merged,
            factor_cols,
            min_samples=args.min_samples,
            min_ic_days=args.min_ic_days,
            ic_min_abs=args.ic_min_abs,
            ic_ir_min=args.ic_ir_min,
            corr_threshold=args.corr_threshold,
        )
        if not selected:
            continue

        segment_end_idx = min(idx + args.update_frequency - 1, oos_end_idx)
        segment_end = trading_dates[segment_end_idx]

        segment_config = replace(
            config,
            factor_names=selected,
            train_window_days=args.weight_window,
            ic_update_frequency_days=1,
            ic_top_n=0,
            ic_min_abs=0.0,
        )
        segment_backtester = Phase5Backtester(project_root, segment_config)
        backtest_start_idx = max(0, idx - args.weight_window)
        summary, daily_results, _, trade_returns, trade_pnls = segment_backtester.run_with_data(
            data,
            trading_dates[backtest_start_idx].to_pydatetime(),
            segment_end.to_pydatetime(),
            save_results=False,
            factors_df=factors_df,
            factor_cols=selected,
            return_details=True,
        )

        aggregated_returns.extend(trade_returns)
        aggregated_pnls.extend(trade_pnls)
        aggregated_daily.extend(daily_results)
        total_signals += summary["total_signals"]
        total_cost += summary["total_cost_amount"]
        total_delay += summary["limit_up_delay_trades"]

        segments.append({
            "start": trading_dates[idx].strftime("%Y-%m-%d"),
            "end": segment_end.strftime("%Y-%m-%d"),
            "selected": selected,
            **summary,
        })

    if not aggregated_daily:
        raise SystemExit("No trades executed in walk-forward")

    final_summary = base_backtester._summarize(
        aggregated_returns,
        aggregated_pnls,
        aggregated_daily,
        total_signals,
        total_delay,
        total_cost,
    )

    output_dir = project_root / "logs" / "research"
    output_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{oos_start.strftime('%Y%m%d')}_{oos_end.strftime('%Y%m%d')}"

    json_path = output_dir / f"phase5_walkforward_research_{tag}.json"
    with json_path.open("w", encoding="utf-8") as f:
        json.dump({
            "segments": segments,
            "final_summary": final_summary,
            "candidate_window": args.candidate_window,
            "weight_window": args.weight_window,
            "update_frequency": args.update_frequency,
            "ic_min_abs": args.ic_min_abs,
            "ic_ir_min": args.ic_ir_min,
            "corr_threshold": args.corr_threshold,
        }, f, indent=2)

    md_path = output_dir / f"phase5_walkforward_research_{tag}.md"
    with md_path.open("w", encoding="utf-8") as f:
        f.write("# Phase 5 Walk-forward 研究（嚴格不偷看）\n\n")
        f.write(f"- OOS 期間：{oos_start.date()} ~ {oos_end.date()}\n")
        f.write(f"- 候選池視窗：{args.candidate_window} 交易日\n")
        f.write(f"- 權重視窗：{args.weight_window} 交易日（每日更新）\n")
        f.write(f"- 更新頻率：每 {args.update_frequency} 交易日\n")
        f.write(f"- IC 門檻：abs(IC) >= {args.ic_min_abs}, IC_IR >= {args.ic_ir_min}\n")
        f.write(f"- 多樣性過濾：相關係數 < {args.corr_threshold}\n\n")
        f.write("## 分段結果\n")
        for segment in segments:
            f.write(
                f"- {segment['start']} ~ {segment['end']}: annual {segment['annual_return_pct']:.2f}%, sharpe {segment['sharpe_ratio']:.2f}, factors {len(segment['selected'])}\n"
            )
        f.write("\n## 最終績效\n")
        f.write(json.dumps(final_summary, indent=2, ensure_ascii=False))

    logger.info("Saved walk-forward report: %s", md_path)
    logger.info("Saved walk-forward summary: %s", json_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
