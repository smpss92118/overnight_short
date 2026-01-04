import json
import logging
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from phase5.config import Phase5Config
from phase5.engine import Phase5SignalEngine


logger = logging.getLogger(__name__)


class Phase5Backtester:
    """Phase 5 T+1 簡化回測器（含處置股過濾）"""

    def __init__(self, project_root: Path, config: Phase5Config):
        self.project_root = project_root
        self.config = config
        self.engine = Phase5SignalEngine(project_root, config)
        self.output_dir = project_root / "logs" / "backtests"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def run(self, start_date: datetime, end_date: datetime) -> Dict:
        data = self.engine._load_data(end_date)
        if data.empty:
            raise ValueError("No data loaded for backtest")

        data['date'] = pd.to_datetime(data['date'])
        trading_dates = sorted(data['date'].unique())

        start_ts = pd.Timestamp(start_date.date())
        end_ts = pd.Timestamp(end_date.date())

        if start_ts not in trading_dates or end_ts not in trading_dates:
            raise ValueError("Backtest date range not fully covered by data")

        start_idx = trading_dates.index(start_ts)
        end_idx = trading_dates.index(end_ts)

        if end_idx <= start_idx:
            raise ValueError("End date must be after start date")

        min_start_idx = start_idx + self.config.train_window_days
        if min_start_idx >= end_idx:
            raise ValueError(
                "Backtest range too short for IC weighting window"
            )

        if min_start_idx > start_idx:
            logger.warning(
                "Adjusting start date to satisfy IC window: %s -> %s",
                trading_dates[start_idx].date(),
                trading_dates[min_start_idx].date(),
            )
            start_idx = min_start_idx

        daily_results = []
        trade_returns = []

        for idx in range(start_idx, end_idx):
            current_date = trading_dates[idx]
            next_date = trading_dates[idx + 1]

            factors_df = self.engine._load_factors_with_cache(data, current_date)
            factor_cols = self.engine._resolve_factor_columns(factors_df)
            weights = self.engine._calculate_ic_weights(data, factors_df, factor_cols, current_date)
            signals_df = self.engine._generate_signals(data, factors_df, factor_cols, weights, current_date)

            if signals_df.empty:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': 0,
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                })
                continue

            signals = signals_df[signals_df['final_signal']].copy()
            if signals.empty:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': int(len(signals_df)),
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                })
                continue

            next_day = data[data['date'] == next_date][['sid', 'open', 'close']].copy()
            next_day['sid'] = next_day['sid'].astype(str)

            merged = signals.merge(next_day, on='sid', how='inner', suffixes=('_signal', '_next'))
            if merged.empty:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': int(len(signals_df)),
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                })
                continue

            close_col = 'close_next' if 'close_next' in merged.columns else 'close'
            if close_col not in merged.columns:
                logger.warning("Missing close column in merged data for %s", current_date.date())
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': int(len(signals_df)),
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                })
                continue

            merged['return'] = (merged['open'] - merged[close_col]) / merged['open']
            returns = merged['return'].dropna()

            if returns.empty:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': int(len(signals_df)),
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                })
                continue

            daily_return = returns.mean() * 100
            trade_returns.extend(returns.tolist())

            daily_results.append({
                'date': current_date.strftime('%Y-%m-%d'),
                'num_signals': int(len(signals_df)),
                'num_trades': int(len(returns)),
                'win_rate': float((returns > 0).mean() * 100),
                'daily_return_pct': float(daily_return),
            })

        summary = self._summarize(trade_returns, daily_results)
        self._save_results(start_date, end_date, summary, daily_results)

        return summary

    def _summarize(self, trade_returns: List[float], daily_results: List[Dict]) -> Dict:
        if not daily_results:
            return {}

        daily_returns = np.array([d['daily_return_pct'] / 100 for d in daily_results if d['num_trades'] > 0])
        total_trades = len(trade_returns)
        win_rate = float((np.array(trade_returns) > 0).mean() * 100) if trade_returns else 0.0

        total_pnl_pct = float(np.sum(trade_returns) * 100) if trade_returns else 0.0
        if len(daily_returns) > 1:
            sharpe = float(np.mean(daily_returns) / (np.std(daily_returns) + 1e-8) * np.sqrt(252))
        else:
            sharpe = 0.0

        if daily_returns.size > 0:
            annual_return = float(np.mean(daily_returns) * 252 * 100)
        else:
            annual_return = 0.0

        cumulative = np.cumsum(daily_returns)
        if cumulative.size > 0:
            running_max = np.maximum.accumulate(cumulative)
            drawdown = cumulative - running_max
            max_drawdown = float(drawdown.min() * 100)
        else:
            max_drawdown = 0.0

        return {
            'total_trades': total_trades,
            'win_rate_pct': win_rate,
            'total_pnl_pct': total_pnl_pct,
            'annual_return_pct': annual_return,
            'sharpe_ratio': sharpe,
            'max_drawdown_pct': max_drawdown,
        }

    def _save_results(
        self,
        start_date: datetime,
        end_date: datetime,
        summary: Dict,
        daily_results: List[Dict],
    ) -> None:
        date_tag = f"{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}"
        summary_path = self.output_dir / f"phase5_backtest_summary_{date_tag}.json"
        daily_path = self.output_dir / f"phase5_backtest_daily_{date_tag}.csv"

        with open(summary_path, 'w', encoding='utf-8') as f:
            json.dump({
                'start_date': start_date.strftime('%Y-%m-%d'),
                'end_date': end_date.strftime('%Y-%m-%d'),
                'config': asdict(self.config),
                'summary': summary,
            }, f, indent=2, default=str)

        pd.DataFrame(daily_results).to_csv(daily_path, index=False)
        logger.info("Saved backtest summary: %s", summary_path)
        logger.info("Saved backtest daily results: %s", daily_path)
