#!/usr/bin/env python3
"""
Phase 5 資金分配實驗（最多 5 組）

Usage:
  python src/pipeline/phase5_allocation_experiments.py --start-date 2024-10-04 --end-date 2026-01-02
"""

import argparse
import json
import logging
from dataclasses import replace
from datetime import datetime
from pathlib import Path
import sys
from typing import Dict, List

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


def _resolve_actual_start_date(
    data: pd.DataFrame,
    start_date: datetime,
    end_date: datetime,
    train_window_days: int,
) -> datetime:
    data_dates = sorted(pd.to_datetime(data['date']).unique())
    start_ts = pd.Timestamp(start_date.date())
    end_ts = pd.Timestamp(end_date.date())
    if start_ts not in data_dates or end_ts not in data_dates:
        raise ValueError("Date range not fully covered by data")

    start_idx = data_dates.index(start_ts)
    end_idx = data_dates.index(end_ts)
    if end_idx <= start_idx:
        raise ValueError("End date must be after start date")

    min_start_idx = start_idx + train_window_days
    if min_start_idx >= end_idx:
        raise ValueError("Backtest range too short for IC weighting window")

    if min_start_idx > start_idx:
        logger.warning(
            "Adjusting start date to satisfy IC window: %s -> %s",
            data_dates[start_idx].date(),
            data_dates[min_start_idx].date(),
        )
        start_idx = min_start_idx

    return pd.Timestamp(data_dates[start_idx]).to_pydatetime()


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 5 allocation experiments")
    parser.add_argument('--start-date', required=True, help='Start date (YYYY-MM-DD)')
    parser.add_argument('--end-date', required=True, help='End date (YYYY-MM-DD)')
    parser.add_argument('--config', type=str, help='Path to phase5 runtime config YAML')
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
    base_config = load_phase5_config(project_root, config_path=config_path)
    engine = Phase5SignalEngine(project_root, base_config)
    data = engine._load_data(end_date)
    if data.empty:
        logger.error("No data loaded for range")
        return 1

    actual_start = _resolve_actual_start_date(
        data,
        start_date,
        end_date,
        base_config.train_window_days,
    )

    experiments = [
        {
            "name": "equal_budget_greedy",
            "allocation_mode": "equal_budget_greedy",
            "max_positions": None,
        },
        {
            "name": "equal_budget_greedy_top8",
            "allocation_mode": "equal_budget_greedy",
            "max_positions": 8,
        },
        {
            "name": "equal_budget_greedy_top5",
            "allocation_mode": "equal_budget_greedy",
            "max_positions": 5,
        },
        {
            "name": "rank_weighted",
            "allocation_mode": "rank_weighted",
            "max_positions": None,
        },
        {
            "name": "score_weighted",
            "allocation_mode": "score_weighted",
            "max_positions": None,
        },
    ]

    results: List[Dict] = []
    for exp in experiments:
        cfg = replace(
            base_config,
            allocation_mode=exp["allocation_mode"],
            max_positions=exp["max_positions"],
        )
        logger.info("Running allocation experiment: %s", exp["name"])
        backtester = Phase5Backtester(project_root, cfg)
        summary = backtester.run_with_data(
            data,
            start_date,
            end_date,
            save_results=False,
        )
        results.append({
            "name": exp["name"],
            "allocation_mode": exp["allocation_mode"],
            "max_positions": exp["max_positions"],
            "summary": summary,
        })

    output_dir = project_root / "logs" / "research"
    output_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{actual_start.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}"
    json_path = output_dir / f"phase5_allocation_experiments_{tag}.json"
    md_path = output_dir / f"phase5_allocation_experiments_{tag}.md"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "start_date": actual_start.strftime('%Y-%m-%d'),
            "end_date": end_date.strftime('%Y-%m-%d'),
            "experiments": results,
        }, f, indent=2, default=str)

    def _score(summary: Dict) -> float:
        return float(summary.get("sharpe_ratio", 0)) * 1000 + float(summary.get("annual_return_pct", 0))

    ranked = sorted(
        results,
        key=lambda r: (_score(r["summary"]), r["summary"].get("annual_return_pct", 0)),
        reverse=True,
    )

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Phase 5 資金分配實驗報告（繁體中文）\n\n")
        f.write(f"- 期間：{actual_start.date()} ~ {end_date.date()}\n")
        f.write(f"- 基準設定檔：`{config_path}`\n\n")
        f.write("| 模式 | max_positions | 年化報酬(%) | Sharpe | MDD(%) | 總交易 | 每日平均交易 |\n")
        f.write("| --- | --- | --- | --- | --- | --- | --- |\n")
        for item in ranked:
            summary = item["summary"]
            f.write(
                f"| {item['name']} | {item['max_positions']} | "
                f"{summary.get('annual_return_pct', 0):.2f} | {summary.get('sharpe_ratio', 0):.2f} | "
                f"{summary.get('max_drawdown_pct', 0):.2f} | {summary.get('total_trades', 0)} | "
                f"{summary.get('avg_daily_trades', 0):.2f} |\n"
            )

    logger.info("Saved allocation experiments: %s", md_path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
