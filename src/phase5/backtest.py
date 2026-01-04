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

        return self.run_with_data(data, start_date, end_date, save_results=True)

    def run_with_data(
        self,
        data: pd.DataFrame,
        start_date: datetime,
        end_date: datetime,
        save_results: bool = True,
        ic_cache: Dict[pd.Timestamp, Dict[str, float]] | None = None,
        factors_df: pd.DataFrame | None = None,
        factor_cols: List[str] | None = None,
    ) -> Dict:
        data = data.copy()
        data['date'] = pd.to_datetime(data['date'])
        data['sid'] = data['sid'].astype(str)
        data_by_date = {date: df.set_index('sid') for date, df in data.groupby('date')}
        trading_dates = sorted(data_by_date.keys())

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

        actual_start_date = trading_dates[start_idx]
        daily_results = []
        trade_returns = []
        trade_pnls = []
        trade_records = []
        limit_up_delay_trades = 0
        total_signals = 0
        total_cost_amount = 0.0

        cost_per_side = self.config.transaction_cost_pct / 2
        ic_cache = ic_cache or {}
        last_weight_date = None
        last_weights = None
        capital_mode = self.config.capital_mode
        use_total_capital = capital_mode == "total_capital"

        if factors_df is not None:
            factor_cols = factor_cols or self.engine._resolve_factor_columns(factors_df)

        for idx in range(start_idx, end_idx):
            current_date = trading_dates[idx]
            next_date = trading_dates[idx + 1]

            if factors_df is None:
                current_factors_df = self.engine._load_factors_with_cache(data, current_date)
                current_factor_cols = self.engine._resolve_factor_columns(current_factors_df)
            else:
                current_factors_df = factors_df
                current_factor_cols = factor_cols

            weight_date = self.engine._resolve_weight_date(data, current_date)
            if weight_date in ic_cache:
                weights = self.engine._weights_from_ics(current_factor_cols, ic_cache[weight_date])
            elif last_weight_date == weight_date and last_weights is not None:
                weights = last_weights
            else:
                weights = self.engine._calculate_ic_weights(
                    data,
                    current_factors_df,
                    current_factor_cols,
                    weight_date.to_pydatetime(),
                )
                last_weights = weights
                last_weight_date = weight_date
            signals_df = self.engine._generate_signals(
                data,
                current_factors_df,
                current_factor_cols,
                weights,
                current_date,
            )

            if signals_df.empty:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': 0,
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                    'avg_trade_return_pct': 0.0,
                    'limit_up_delay_trades': 0,
                    'daily_cost': 0.0,
                })
                continue

            signals = signals_df[signals_df['final_signal']].copy()
            total_signals += int(len(signals))
            if signals.empty:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': int(len(signals_df)),
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                    'avg_trade_return_pct': 0.0,
                    'limit_up_delay_trades': 0,
                    'daily_cost': 0.0,
                })
                continue

            next_day = data_by_date.get(next_date)
            if next_day is None:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': int(len(signals)),
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                    'avg_trade_return_pct': 0.0,
                    'limit_up_delay_trades': 0,
                    'daily_cost': 0.0,
                })
                continue

            sort_ascending = self.config.signal_side != "top"
            signals = signals.sort_values('combined_score', ascending=sort_ascending).copy()
            position_cap = self.config.max_position_value
            if use_total_capital:
                position_cap = min(position_cap, self.config.max_portfolio_value)

            candidates = []
            for _, row in signals.iterrows():
                sid = str(row['sid'])
                if sid not in next_day.index:
                    continue
                entry_open = float(next_day.loc[sid]['open'])
                if np.isnan(entry_open) or entry_open <= 0:
                    continue
                min_lot_cost = entry_open * self.config.shares_per_position
                if min_lot_cost > position_cap:
                    continue
                candidates.append((row, sid, entry_open, min_lot_cost))

            if not candidates:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': int(len(signals)),
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                    'avg_trade_return_pct': 0.0,
                    'limit_up_delay_trades': 0,
                    'daily_cost': 0.0,
                })
                continue

            if use_total_capital:
                costs = [c[3] for c in candidates]
                prefix_max = []
                current_max = 0.0
                for cost in costs:
                    current_max = max(current_max, cost)
                    prefix_max.append(current_max)

                selected_count = 0
                for k in range(len(costs), 0, -1):
                    budget = self.config.max_portfolio_value / k
                    if prefix_max[k - 1] <= budget:
                        selected_count = k
                        break

                if selected_count == 0:
                    daily_results.append({
                        'date': current_date.strftime('%Y-%m-%d'),
                        'num_signals': int(len(signals)),
                        'num_trades': 0,
                        'win_rate': 0.0,
                        'daily_return_pct': 0.0,
                        'avg_trade_return_pct': 0.0,
                        'limit_up_delay_trades': 0,
                        'daily_cost': 0.0,
                    })
                    continue

                candidates = candidates[:selected_count]
                budget_per_signal = self.config.max_portfolio_value / selected_count
            else:
                budget_per_signal = None

            allocations = []
            if use_total_capital:
                min_lot_cost = min(c[3] for c in candidates)
                position_cap = min(self.config.max_position_value, self.config.max_portfolio_value)
                for row, sid, entry_open, lot_cost in candidates:
                    max_lots = int(position_cap / lot_cost)
                    base_lots = int(budget_per_signal / lot_cost)
                    if base_lots < 1:
                        continue
                    base_lots = min(base_lots, max_lots)
                    allocations.append({
                        'row': row,
                        'sid': sid,
                        'entry_open': entry_open,
                        'lot_cost': lot_cost,
                        'max_lots': max_lots,
                        'lots': base_lots,
                    })

                total_base_cost = sum(a['lots'] * a['lot_cost'] for a in allocations)
                remaining_budget = self.config.max_portfolio_value - total_base_cost

                if remaining_budget >= min_lot_cost:
                    made_purchase = True
                    while made_purchase:
                        made_purchase = False
                        for allocation in allocations:
                            if allocation['lots'] >= allocation['max_lots']:
                                continue
                            if remaining_budget < allocation['lot_cost']:
                                continue
                            allocation['lots'] += 1
                            remaining_budget -= allocation['lot_cost']
                            made_purchase = True
            else:
                position_cap = self.config.max_position_value
                for row, sid, entry_open, lot_cost in candidates:
                    max_lots = int(position_cap / lot_cost)
                    if max_lots < 1:
                        continue
                    allocations.append({
                        'row': row,
                        'sid': sid,
                        'entry_open': entry_open,
                        'lot_cost': lot_cost,
                        'max_lots': max_lots,
                        'lots': max_lots,
                    })

            if not allocations:
                daily_results.append({
                    'date': current_date.strftime('%Y-%m-%d'),
                    'num_signals': int(len(signals)),
                    'num_trades': 0,
                    'win_rate': 0.0,
                    'daily_return_pct': 0.0,
                    'avg_trade_return_pct': 0.0,
                    'limit_up_delay_trades': 0,
                    'daily_cost': 0.0,
                })
                continue

            total_cost = 0.0
            daily_total_cost = 0.0
            daily_trade_returns = []
            daily_limit_up_delays = 0
            daily_pnl = 0.0

            selected_count = len(allocations)
            for rank, allocation in enumerate(allocations, start=1):
                row = allocation['row']
                sid = allocation['sid']
                entry_open = allocation['entry_open']
                num_lots = allocation['lots']
                if num_lots < 1:
                    continue

                shares = num_lots * self.config.shares_per_position
                position_cost = entry_open * shares

                cover_price, cover_date, delay_count = self._find_cover_price(
                    data_by_date,
                    sid,
                    idx + 1,
                    trading_dates,
                )
                if cover_price is None:
                    continue

                total_cost += position_cost
                daily_total_cost += position_cost
                total_cost_amount += position_cost
                entry_effective = entry_open * (1 - cost_per_side)
                cover_effective = cover_price * (1 + cost_per_side)
                net_return = (entry_effective - cover_effective) / entry_open
                pnl = net_return * entry_open * shares

                trade_returns.append(net_return)
                trade_pnls.append(pnl)
                daily_trade_returns.append(net_return)
                daily_pnl += pnl
                trade_records.append({
                    'signal_date': current_date.strftime('%Y-%m-%d'),
                    'entry_date': next_date.strftime('%Y-%m-%d'),
                    'cover_date': cover_date.strftime('%Y-%m-%d') if cover_date is not None else None,
                    'sid': sid,
                    'name': row.get('name', ''),
                    'combined_score': float(row['combined_score']),
                    'signal_rank_pct': float(row.get('signal_rank_pct', np.nan)),
                    'entry_open': entry_open,
                    'cover_price': cover_price,
                    'shares': shares,
                    'position_cost': position_cost,
                    'net_return_pct': net_return * 100,
                    'pnl': pnl,
                    'delay_days': delay_count,
                    'budget_per_signal': budget_per_signal if use_total_capital else self.config.max_position_value,
                    'selected_rank': rank,
                    'selected_count': selected_count,
                })

                if delay_count > 0:
                    limit_up_delay_trades += 1
                    daily_limit_up_delays += 1

            if daily_trade_returns:
                if use_total_capital:
                    denom = self.config.max_portfolio_value
                else:
                    denom = daily_total_cost if daily_total_cost > 0 else 0.0
                daily_return_pct = float(daily_pnl / denom * 100) if denom > 0 else 0.0
                win_rate = float((np.array(daily_trade_returns) > 0).mean() * 100)
                avg_trade_return_pct = float(np.mean(daily_trade_returns) * 100)
            else:
                daily_return_pct = 0.0
                win_rate = 0.0
                avg_trade_return_pct = 0.0

            daily_results.append({
                'date': current_date.strftime('%Y-%m-%d'),
                'num_signals': int(len(signals)),
                'num_trades': int(len(daily_trade_returns)),
                'win_rate': win_rate,
                'daily_return_pct': daily_return_pct,
                'avg_trade_return_pct': avg_trade_return_pct,
                'limit_up_delay_trades': daily_limit_up_delays,
                'daily_cost': daily_total_cost,
            })

        summary = self._summarize(
            trade_returns,
            trade_pnls,
            daily_results,
            total_signals,
            limit_up_delay_trades,
            total_cost_amount,
        )
        if save_results:
            self._save_results(actual_start_date.to_pydatetime(), end_date, summary, daily_results, trade_records)

        return summary

    def _summarize(
        self,
        trade_returns: List[float],
        trade_pnls: List[float],
        daily_results: List[Dict],
        total_signals: int,
        limit_up_delay_trades: int,
        total_cost_amount: float,
    ) -> Dict:
        if not daily_results:
            return {}

        daily_returns = np.array([d['daily_return_pct'] / 100 for d in daily_results])
        total_trades = len(trade_returns)
        win_rate = float((np.array(trade_returns) > 0).mean() * 100) if trade_returns else 0.0
        total_pnl_amount = float(np.sum(trade_pnls)) if trade_pnls else 0.0
        total_cost_amount = float(total_cost_amount)

        total_pnl_pct = float(np.sum([d['daily_return_pct'] for d in daily_results])) if daily_results else 0.0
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

        avg_daily_trades = float(np.mean([d['num_trades'] for d in daily_results])) if daily_results else 0.0
        avg_daily_signals = float(np.mean([d['num_signals'] for d in daily_results])) if daily_results else 0.0
        avg_trade_return_pct = float(np.mean(trade_returns) * 100) if trade_returns else 0.0
        limit_up_rate = float(limit_up_delay_trades / total_trades * 100) if total_trades > 0 else 0.0
        if self.config.capital_mode == "position_cap":
            if total_cost_amount > 0:
                total_pnl_pct = float(total_pnl_amount / total_cost_amount * 100)
            else:
                total_pnl_pct = 0.0
        else:
            total_pnl_amount = float(total_pnl_pct / 100 * self.config.max_portfolio_value)

        return {
            'total_signals': total_signals,
            'total_trades': total_trades,
            'win_rate_pct': win_rate,
            'total_pnl_pct': total_pnl_pct,
            'total_pnl_amount': total_pnl_amount,
            'total_cost_amount': total_cost_amount,
            'annual_return_pct': annual_return,
            'sharpe_ratio': sharpe,
            'max_drawdown_pct': max_drawdown,
            'avg_daily_trades': avg_daily_trades,
            'avg_daily_signals': avg_daily_signals,
            'avg_trade_return_pct': avg_trade_return_pct,
            'limit_up_delay_trades': limit_up_delay_trades,
            'limit_up_delay_rate_pct': limit_up_rate,
        }

    def _find_cover_price(
        self,
        data_by_date: Dict[pd.Timestamp, pd.DataFrame],
        sid: str,
        start_idx: int,
        trading_dates: List[pd.Timestamp],
    ):
        cover_idx = start_idx
        delay_count = 0

        while cover_idx < len(trading_dates):
            date = trading_dates[cover_idx]
            day_df = data_by_date.get(date)
            if day_df is None or sid not in day_df.index:
                return None, None, delay_count
            row = day_df.loc[sid]
            is_limit_up = bool(row.get('is_limit_up', False))
            if is_limit_up and self.config.limit_up_delay_enabled:
                delay_count += 1
                cover_idx += 1
                continue
            return float(row['close']), date, delay_count

        return None, None, delay_count

    def _save_results(
        self,
        start_date: datetime,
        end_date: datetime,
        summary: Dict,
        daily_results: List[Dict],
        trade_records: List[Dict],
    ) -> None:
        date_tag = f"{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}"
        year_span = f"{start_date.strftime('%Y')}-{end_date.strftime('%Y')}"
        output_dir = self.output_dir / year_span
        output_dir.mkdir(parents=True, exist_ok=True)
        summary_path = output_dir / f"phase5_backtest_summary_{date_tag}.json"
        daily_path = output_dir / f"phase5_backtest_daily_{date_tag}.csv"
        trades_path = output_dir / f"phase5_backtest_trades_{date_tag}.csv"

        with open(summary_path, 'w', encoding='utf-8') as f:
            json.dump({
                'start_date': start_date.strftime('%Y-%m-%d'),
                'end_date': end_date.strftime('%Y-%m-%d'),
                'config': asdict(self.config),
                'summary': summary,
            }, f, indent=2, default=str)

        pd.DataFrame(daily_results).to_csv(daily_path, index=False)
        pd.DataFrame(trade_records).to_csv(trades_path, index=False)
        logger.info("Saved backtest summary: %s", summary_path)
        logger.info("Saved backtest daily results: %s", daily_path)
        logger.info("Saved backtest trades: %s", trades_path)
