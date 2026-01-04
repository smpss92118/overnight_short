import itertools
import json
import logging
import random
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
import yaml

from phase5.config import Phase5Config
from phase5.engine import Phase5SignalEngine
from phase5.backtest import Phase5Backtester


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Phase5OptimizeConfig:
    start_date: datetime
    end_date: datetime
    bottom_percentile_list: List[float]
    min_turnover_millions_list: List[float]
    train_window_days_list: List[int]
    ic_top_n_list: List[int]
    ic_min_abs_list: List[float]
    target_annual_return_pct: float
    target_sharpe: float
    max_candidates: int
    random_seed: int
    results_dir: Path
    report_encoding: str


def load_phase5_optimize_config(project_root: Path, config_path: Path = None) -> Phase5OptimizeConfig:
    resolved_path = config_path or (project_root / "config" / "phase5_optimize.yaml")
    with open(resolved_path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    root = raw.get("phase5_optimize", {})
    date_cfg = root.get("date_range", {})
    search_cfg = root.get("search", {})
    objective_cfg = root.get("objective", {})
    output_cfg = root.get("output", {})

    return Phase5OptimizeConfig(
        start_date=datetime.strptime(date_cfg.get("start_date"), "%Y-%m-%d"),
        end_date=datetime.strptime(date_cfg.get("end_date"), "%Y-%m-%d"),
        bottom_percentile_list=list(search_cfg.get("bottom_percentile", [20])),
        min_turnover_millions_list=list(search_cfg.get("min_turnover_millions", [10])),
        train_window_days_list=list(search_cfg.get("train_window_days", [180])),
        ic_top_n_list=list(search_cfg.get("ic_top_n", [0])),
        ic_min_abs_list=list(search_cfg.get("ic_min_abs", [0.0])),
        target_annual_return_pct=float(objective_cfg.get("target_annual_return_pct", 0.0)),
        target_sharpe=float(objective_cfg.get("target_sharpe", 0.0)),
        max_candidates=int(objective_cfg.get("max_candidates", 0)),
        random_seed=int(objective_cfg.get("random_seed", 42)),
        results_dir=Path(output_cfg.get("results_dir", "logs/research")),
        report_encoding=str(output_cfg.get("report_encoding", "utf-8")),
    )


class Phase5Optimizer:
    """Parameter search for Phase 5 under real trading constraints."""

    def __init__(self, project_root: Path, base_config: Phase5Config, opt_config: Phase5OptimizeConfig):
        self.project_root = project_root
        self.base_config = base_config
        self.opt_config = opt_config
        self.output_dir = project_root / opt_config.results_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def run(self) -> Dict:
        engine = Phase5SignalEngine(self.project_root, self.base_config)
        data = engine._load_data(self.opt_config.end_date)
        if data.empty:
            raise ValueError("No data loaded for optimization")

        data = self._prepare_data(data)

        max_window = max(self.opt_config.train_window_days_list) if self.opt_config.train_window_days_list else self.base_config.train_window_days
        factors_df = self._load_factors_for_range(
            engine,
            data,
            self.opt_config.start_date,
            self.opt_config.end_date,
            max_window,
        )
        factor_cols = engine._resolve_factor_columns(factors_df)
        if not factor_cols:
            raise ValueError("No configured factors available in factor cache")

        factors_df = factors_df[['sid', 'date'] + factor_cols].copy()

        candidates = self._build_candidates()
        if not candidates:
            raise ValueError("No optimization candidates configured")

        logger.info("Optimization candidates: %s", len(candidates))

        results = []
        best = None
        ic_cache_by_key: Dict[Tuple[int, float], Dict[pd.Timestamp, Dict[str, float]]] = {}

        for idx, params in enumerate(candidates, start=1):
            cache_key = (int(params["train_window_days"]), float(params["min_turnover_millions"]))
            if cache_key not in ic_cache_by_key:
                ic_cache_by_key[cache_key] = self._build_ic_cache(
                    data,
                    factors_df,
                    factor_cols,
                    train_window_days=cache_key[0],
                    min_turnover_millions=cache_key[1],
                )

            candidate_config = replace(
                self.base_config,
                bottom_percentile=float(params["bottom_percentile"]),
                min_turnover_millions=float(params["min_turnover_millions"]),
                train_window_days=int(params["train_window_days"]),
                ic_top_n=int(params["ic_top_n"]),
                ic_min_abs=float(params["ic_min_abs"]),
            )
            backtester = Phase5Backtester(self.project_root, candidate_config)
            try:
                summary = backtester.run_with_data(
                    data,
                    self.opt_config.start_date,
                    self.opt_config.end_date,
                    save_results=False,
                    ic_cache=ic_cache_by_key[cache_key],
                    factors_df=factors_df,
                    factor_cols=factor_cols,
                )
            except Exception as exc:
                logger.warning("Candidate %s failed: %s", idx, exc)
                continue

            score = self._score(summary)
            result = {
                "params": params,
                "summary": summary,
                "score": score,
            }
            results.append(result)

            if best is None or score > best["score"]:
                best = result

            if self._meets_target(summary):
                logger.info("Target achieved; stopping early at candidate %s", idx)
                break

        report = self._save_results(results, best)
        return report

    def _build_candidates(self) -> List[Dict]:
        grid = list(itertools.product(
            self.opt_config.bottom_percentile_list,
            self.opt_config.min_turnover_millions_list,
            self.opt_config.train_window_days_list,
            self.opt_config.ic_top_n_list,
            self.opt_config.ic_min_abs_list,
        ))

        if not grid:
            return []

        if self.opt_config.max_candidates and len(grid) > self.opt_config.max_candidates:
            rng = random.Random(self.opt_config.random_seed)
            grid = rng.sample(grid, self.opt_config.max_candidates)

        return [
            {
                "bottom_percentile": bottom,
                "min_turnover_millions": turnover,
                "train_window_days": window,
                "ic_top_n": top_n,
                "ic_min_abs": ic_min_abs,
            }
            for bottom, turnover, window, top_n, ic_min_abs in grid
        ]

    def _prepare_data(self, data: pd.DataFrame) -> pd.DataFrame:
        data = data.copy()
        data['date'] = pd.to_datetime(data['date'])
        if 'next_return' not in data.columns:
            data = data.sort_values(['sid', 'date'])
            data['next_return'] = data.groupby('sid')['close'].shift(-1) / data['close'] - 1
        return data

    def _load_factors_for_range(
        self,
        engine: Phase5SignalEngine,
        data: pd.DataFrame,
        start_date: datetime,
        end_date: datetime,
        max_train_window: int,
    ) -> pd.DataFrame:
        data_dates = sorted(pd.to_datetime(data['date']).unique())
        start_ts = pd.Timestamp(start_date.date())
        end_ts = pd.Timestamp(end_date.date())

        if start_ts not in data_dates or end_ts not in data_dates:
            raise ValueError("Optimization date range not fully covered by data")

        start_idx = data_dates.index(start_ts)
        end_idx = data_dates.index(end_ts)
        required_start_idx = max(0, start_idx - max_train_window)
        required_dates = data_dates[required_start_idx:end_idx + 1]

        missing_dates = [d for d in required_dates if not engine._cache_path(pd.Timestamp(d)).exists()]
        if missing_dates:
            engine._compute_and_cache_factors(data, missing_dates)

        frames = []
        for date in required_dates:
            path = engine._cache_path(pd.Timestamp(date))
            if not path.exists():
                logger.warning("Missing factor cache: %s", path)
                continue
            frames.append(pd.read_parquet(path))

        if not frames:
            raise ValueError("No factor cache available for optimization range")

        factors_df = pd.concat(frames, ignore_index=True)
        factors_df['date'] = pd.to_datetime(factors_df['date'])
        return factors_df

    def _build_ic_cache(
        self,
        data: pd.DataFrame,
        factors_df: pd.DataFrame,
        factor_cols: List[str],
        train_window_days: int,
        min_turnover_millions: float,
    ) -> Dict[pd.Timestamp, Dict[str, float]]:
        logger.info(
            "Precomputing IC cache: train_window_days=%s min_turnover_millions=%s",
            train_window_days,
            min_turnover_millions,
        )

        config = replace(
            self.base_config,
            train_window_days=train_window_days,
            min_turnover_millions=min_turnover_millions,
        )
        engine = Phase5SignalEngine(self.project_root, config)
        data = data.copy()
        data['date'] = pd.to_datetime(data['date'])

        data_by_date = {date: df for date, df in data.groupby('date')}
        trading_dates = sorted(data_by_date.keys())

        start_ts = pd.Timestamp(self.opt_config.start_date.date())
        end_ts = pd.Timestamp(self.opt_config.end_date.date())

        if start_ts not in trading_dates or end_ts not in trading_dates:
            raise ValueError("Optimization date range not fully covered by data")

        start_idx = trading_dates.index(start_ts)
        end_idx = trading_dates.index(end_ts)
        min_start_idx = start_idx + train_window_days
        if min_start_idx >= end_idx:
            raise ValueError("Optimization range too short for IC window")

        start_idx = max(start_idx, min_start_idx)

        ic_cache: Dict[pd.Timestamp, Dict[str, float]] = {}
        for idx in range(start_idx, end_idx):
            current_date = trading_dates[idx]
            ics = engine._calculate_ic_values(data, factors_df, factor_cols, current_date)
            ic_cache[current_date] = ics
            if (idx - start_idx) % 20 == 0:
                logger.info("IC cache progress: %s/%s", idx - start_idx + 1, end_idx - start_idx)

        return ic_cache

    def _score(self, summary: Dict) -> float:
        if not summary:
            return float("-inf")
        return float(summary.get("sharpe_ratio", 0.0)) * 100.0 + float(summary.get("annual_return_pct", 0.0))

    def _meets_target(self, summary: Dict) -> bool:
        if not summary:
            return False
        return (
            summary.get("annual_return_pct", 0.0) >= self.opt_config.target_annual_return_pct and
            summary.get("sharpe_ratio", 0.0) >= self.opt_config.target_sharpe
        )

    def _save_results(self, results: List[Dict], best: Dict) -> Dict:
        date_tag = f"{self.opt_config.start_date.strftime('%Y%m%d')}_{self.opt_config.end_date.strftime('%Y%m%d')}"
        summary_path = self.output_dir / f"phase5_optimize_results_{date_tag}.json"
        report_path = self.output_dir / f"phase5_optimize_report_{date_tag}.md"
        csv_path = self.output_dir / f"phase5_optimize_top_{date_tag}.csv"

        with open(summary_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "timestamp": datetime.now().isoformat(),
                    "date_range": {
                        "start_date": self.opt_config.start_date.strftime("%Y-%m-%d"),
                        "end_date": self.opt_config.end_date.strftime("%Y-%m-%d"),
                    },
                    "target": {
                        "annual_return_pct": self.opt_config.target_annual_return_pct,
                        "sharpe": self.opt_config.target_sharpe,
                    },
                    "results": results,
                },
                f,
                indent=2,
                default=str,
            )

        rows = []
        for result in results:
            row = {}
            row.update(result["params"])
            row.update(result.get("summary", {}))
            row["score"] = result.get("score", 0.0)
            rows.append(row)

        if rows:
            df = pd.DataFrame(rows).sort_values("score", ascending=False)
            df.to_csv(csv_path, index=False)

        self._write_report(report_path, results, best)

        logger.info("Saved optimization results: %s", summary_path)
        logger.info("Saved optimization report: %s", report_path)
        if rows:
            logger.info("Saved optimization ranking: %s", csv_path)

        return {
            "summary_path": str(summary_path),
            "report_path": str(report_path),
            "csv_path": str(csv_path) if rows else "",
            "best": best,
        }

    def _write_report(self, path: Path, results: List[Dict], best: Dict) -> None:
        total = len(results)
        achieved = best is not None and self._meets_target(best.get("summary", {}))

        with open(path, "w", encoding=self.opt_config.report_encoding) as f:
            f.write("# Phase 5 參數搜尋報告\n\n")
            f.write(f"日期區間：{self.opt_config.start_date:%Y-%m-%d} ~ {self.opt_config.end_date:%Y-%m-%d}\n")
            f.write(f"候選組合數：{total}\n")
            f.write(f"達標狀態：{'達成' if achieved else '未達成'}\n")
            f.write("\n## 目標條件\n")
            f.write(f"- 年化報酬 >= {self.opt_config.target_annual_return_pct:.2f}%\n")
            f.write(f"- Sharpe >= {self.opt_config.target_sharpe:.2f}\n")
            f.write("\n## 搜尋條件\n")
            f.write(f"- 交易成本：來回 {self.base_config.transaction_cost_pct * 100:.2f}%\n")
            f.write(f"- 處置過濾：{'啟用' if self.base_config.disposition_filter_enabled else '停用'}\n")
            f.write(f"- 漲停延後回補：{'啟用' if self.base_config.limit_up_delay_enabled else '停用'}\n")
            f.write(f"- Universe：{self.base_config.sid_regex}\n")

            if best is None:
                f.write("\n## 最佳結果\n無可用結果\n")
                return

            summary = best.get("summary", {})
            params = best.get("params", {})
            f.write("\n## 最佳結果\n")
            f.write(f"- 年化報酬：{summary.get('annual_return_pct', 0.0):.2f}%\n")
            f.write(f"- 總報酬：{summary.get('total_pnl_pct', 0.0):.2f}%\n")
            f.write(f"- 總報酬金額：{summary.get('total_pnl_amount', 0.0):.2f}\n")
            f.write(f"- Sharpe：{summary.get('sharpe_ratio', 0.0):.2f}\n")
            f.write(f"- 勝率：{summary.get('win_rate_pct', 0.0):.2f}%\n")
            f.write(f"- 遇到漲停機率：{summary.get('limit_up_delay_rate_pct', 0.0):.2f}%\n")
            f.write(f"- Max Drawdown：{summary.get('max_drawdown_pct', 0.0):.2f}%\n")
            f.write(f"- 每日平均有效交易訊號：{summary.get('avg_daily_trades', 0.0):.2f}\n")
            f.write(f"- 交易平均獲利：{summary.get('avg_trade_return_pct', 0.0):.2f}%\n")
            f.write("\n### 最佳參數\n")
            f.write(f"- bottom_percentile：{params.get('bottom_percentile')}\n")
            f.write(f"- min_turnover_millions：{params.get('min_turnover_millions')}\n")
            f.write(f"- train_window_days：{params.get('train_window_days')}\n")
            f.write(f"- ic_top_n：{params.get('ic_top_n')}\n")
            f.write(f"- ic_min_abs：{params.get('ic_min_abs')}\n")
