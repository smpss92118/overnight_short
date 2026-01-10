#!/usr/bin/env python3
"""
Factor IC/IR research with strict no-lookahead split.

Usage:
  python src/pipeline/phase5_factor_ic_research.py \
    --train-start 2023-01-03 --train-end 2025-01-01 \
    --test-start 2025-01-01 --test-end 2026-01-10
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import replace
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


def _ic_ir_table(ic_series: Dict[str, List[float]], min_days: int) -> pd.DataFrame:
    records = []
    for factor, values in ic_series.items():
        if len(values) < min_days:
            continue
        series = np.array(values, dtype=float)
        ic_mean = float(np.nanmean(series))
        ic_std = float(np.nanstd(series))
        ic_ir = float(ic_mean / (ic_std + 1e-8))
        ic_pos_ratio = float((series > 0).mean() * 100)
        records.append({
            "factor": factor,
            "ic_mean": ic_mean,
            "ic_ir": ic_ir,
            "ic_pos_ratio_pct": ic_pos_ratio,
            "ic_days": len(series),
        })
    return pd.DataFrame(records).sort_values("ic_ir", ascending=False)


def _diversity_filter(
    merged: pd.DataFrame,
    candidates: pd.DataFrame,
    factor_cols: List[str],
    corr_threshold: float,
) -> List[str]:
    if candidates.empty:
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

    selected = []
    for factor in candidates["factor"]:
        if not selected:
            selected.append(factor)
            continue
        if all(corr.loc[factor, sel] < corr_threshold for sel in selected):
            selected.append(factor)
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 5 IC/IR research (no lookahead)")
    parser.add_argument("--train-start", required=True)
    parser.add_argument("--train-end", required=True)
    parser.add_argument("--test-start", required=True)
    parser.add_argument("--test-end", required=True)
    parser.add_argument("--ic-min-abs", type=float, default=0.02)
    parser.add_argument("--ic-ir-min", type=float, default=0.2)
    parser.add_argument("--min-samples", type=int, default=30)
    parser.add_argument("--min-ic-days", type=int, default=30)
    parser.add_argument("--corr-threshold", type=float, default=0.85)
    parser.add_argument("--lookback-days", type=int, default=60)
    args = parser.parse_args()

    train_start = datetime.strptime(args.train_start, "%Y-%m-%d")
    train_end = datetime.strptime(args.train_end, "%Y-%m-%d")
    test_start = datetime.strptime(args.test_start, "%Y-%m-%d")
    test_end = datetime.strptime(args.test_end, "%Y-%m-%d")

    config = load_phase5_config(project_root)
    load_start = (train_start - timedelta(days=args.lookback_days)).strftime("%Y-%m-%d")
    data = prepare_backtest_data(
        str(config.data_dir),
        start_date=load_start,
        end_date=test_end.strftime("%Y-%m-%d"),
        limit_up_pct=config.limit_up_pct,
        traditional_limit_up_pct=config.traditional_limit_up_pct,
    )
    data["date"] = pd.to_datetime(data["date"])
    data["sid"] = data["sid"].astype(str)

    trading_dates = sorted(data["date"].unique())
    if not trading_dates:
        raise SystemExit("No trading dates available")

    def _align(date: datetime) -> pd.Timestamp:
        if date in trading_dates:
            return pd.Timestamp(date)
        for d in trading_dates:
            if d >= date:
                return d
        return trading_dates[-1]

    train_start = _align(train_start).to_pydatetime()
    train_end = _align(train_end).to_pydatetime()
    test_start = _align(test_start).to_pydatetime()
    test_end = _align(test_end).to_pydatetime()

    if train_end >= test_start:
        train_end = (pd.Timestamp(test_start) - pd.Timedelta(days=1)).to_pydatetime()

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

    train_mask = (factors_df["date"] >= train_start) & (factors_df["date"] <= train_end)
    merged = factors_df.loc[train_mask, ["sid", "date"] + factor_cols].merge(
        short_returns,
        on=["sid", "date"],
        how="inner",
    )
    if merged.empty:
        raise SystemExit("No training data after merge")

    ic_series = _daily_ic_series(merged, factor_cols, args.min_samples)
    stats_df = _ic_ir_table(ic_series, args.min_ic_days)
    if stats_df.empty:
        raise SystemExit("No factors meet minimum IC day count")

    stats_df["ic_abs"] = stats_df["ic_mean"].abs()
    filtered = stats_df[
        (stats_df["ic_abs"] >= args.ic_min_abs) & (stats_df["ic_ir"] >= args.ic_ir_min)
    ].copy()
    filtered = filtered.sort_values("ic_abs", ascending=False)
    selected = _diversity_filter(merged, filtered, factor_cols, args.corr_threshold)

    output_dir = project_root / "logs" / "research"
    output_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{train_start.strftime('%Y%m%d')}_{test_end.strftime('%Y%m%d')}"

    stats_path = output_dir / f"phase5_ic_ir_train_{tag}.csv"
    filtered_path = output_dir / f"phase5_ic_ir_selected_{tag}.csv"
    report_path = output_dir / f"phase5_ic_ir_report_{tag}.md"

    stats_df.to_csv(stats_path, index=False)
    filtered.to_csv(filtered_path, index=False)

    with report_path.open("w", encoding="utf-8") as f:
        f.write("# Phase 5 IC/IR 研究（嚴格不偷看）\n\n")
        f.write(f"- 訓練期：{train_start.date()} ~ {train_end.date()}\n")
        f.write(f"- 測試期：{test_start.date()} ~ {test_end.date()}\n")
        f.write(f"- 候選池：短視窗因子（含 supply_demand_*）\n")
        f.write(f"- IC 門檻：abs(IC) >= {args.ic_min_abs}, IC_IR >= {args.ic_ir_min}\n")
        f.write(f"- 多樣性過濾：相關係數 < {args.corr_threshold}\n\n")
        f.write("## 入選因子\n")
        for factor in selected:
            f.write(f"- {factor}\n")

    if not selected:
        raise SystemExit("No factors selected after filtering")

    test_config = replace(
        config,
        factor_names=selected,
        train_window_days=20,
        ic_update_frequency_days=1,
        ic_top_n=0,
        ic_min_abs=0.0,
    )

    backtester = Phase5Backtester(project_root, test_config)
    summary = backtester.run_with_data(
        data,
        test_start,
        test_end,
        save_results=True,
        factors_df=factors_df,
        factor_cols=selected,
    )

    summary_path = output_dir / f"phase5_ic_ir_backtest_{tag}.json"
    with summary_path.open("w", encoding="utf-8") as f:
        json.dump({
            "train_start": train_start.strftime("%Y-%m-%d"),
            "train_end": train_end.strftime("%Y-%m-%d"),
            "test_start": test_start.strftime("%Y-%m-%d"),
            "test_end": test_end.strftime("%Y-%m-%d"),
            "selected_factors": selected,
            "summary": summary,
        }, f, indent=2)

    logger.info("Saved IC/IR stats: %s", stats_path)
    logger.info("Saved selected factors: %s", filtered_path)
    logger.info("Saved report: %s", report_path)
    logger.info("Saved backtest summary: %s", summary_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
