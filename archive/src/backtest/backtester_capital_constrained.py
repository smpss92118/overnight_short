"""
資本約束回測引擎

支持以下約束：
1. 固定資本上限（不複利）
2. 最小購買單位 (1張 = 1000股)
3. 動態位置數量計算
4. 資本使用追蹤
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
import logging
from datetime import timedelta

from .cost_model import CostModel, create_default_cost_model
from .metrics import PerformanceMetrics
from .backtester import ShortTradeRecord, Backtester

logger = logging.getLogger(__name__)


class CapitalConstrainedBacktester:
    """
    資本約束回測引擎

    在標準 Backtester 的基礎上，添加：
    - 資本上限：固定資本，不複利
    - 最小購買單位：1張 = 1000股
    - 部位數量限制：基於資本和股價
    """

    def __init__(
        self,
        data_df: pd.DataFrame,
        capital_limit: float,
        min_position_size_shares: int = 1000,
        use_compounding: bool = False,
        cost_model: CostModel = None,
        limit_up_pct: float = 0.097,
        stop_loss_pct: Optional[float] = None,
    ):
        """
        Args:
            data_df: 回測數據
            capital_limit: 固定資本上限 (CNY)
            min_position_size_shares: 最小購買單位 (default: 1000 = 1張)
            use_compounding: 是否使用複利 (default: False)
            cost_model: 交易成本模型
            limit_up_pct: 漲停判定 (default: 9.7%)
            stop_loss_pct: 停損百分比
        """
        self.data = data_df.copy()
        self.capital_limit = capital_limit
        self.min_position_size_shares = min_position_size_shares
        self.use_compounding = use_compounding
        self.cost_model = cost_model or create_default_cost_model()
        self.limit_up_pct = limit_up_pct
        self.stop_loss_pct = stop_loss_pct

        # 狀態追蹤
        self.trades: List[ShortTradeRecord] = []
        self.daily_returns = {}  # {date: return_value}
        self.active_positions = {}  # {date: {sid: trade}}

        # 資本追蹤
        self.current_capital = capital_limit  # 當前可用資本
        self.capital_history = []  # [(date, used_capital, available_capital)]
        self.daily_position_info = []  # 每日部位詳情

        logger.info(f"CapitalConstrainedBacktester initialized")
        logger.info(f"  Capital limit: {capital_limit:,.0f}")
        logger.info(f"  Min position size: {min_position_size_shares} shares")
        logger.info(f"  Use compounding: {use_compounding}")
        logger.info(f"  Cost model: {cost_model}")

    def run_with_signals(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        使用預生成的信號執行回測

        假設 data_df 已包含 'final_signal' 欄位
        """
        logger.info("Running backtest with capital constraints...")

        # 按股票和日期排序
        self.data = self.data.sort_values(['sid', 'date']).reset_index(drop=True)

        # 取得所有交易日期
        trading_dates = sorted(self.data['date'].unique())

        logger.info(f"Trading dates: {trading_dates[0].date()} to {trading_dates[-1].date()}")
        logger.info(f"Total trading days: {len(trading_dates)}")

        # 逐日處理
        for i, current_date in enumerate(trading_dates):
            current_data = self.data[self.data['date'] == current_date]

            # 1. 平倉延遲持倉
            self._close_delayed_positions(current_date)

            # 2. 處理今日漲停
            self._handle_limit_up(current_date)

            # 3. 生成新持倉 (T日信號 → T+1日開倉)
            if i + 1 < len(trading_dates):
                next_date = trading_dates[i + 1]
                self._enter_new_positions_with_capital_constraint(
                    current_data, next_date
                )

            # 4. 記錄每日資本使用狀況
            self._log_daily_capital_status(current_date)

        logger.info(f"Completed {len(self.trades)} trades")
        logger.info(f"Current available capital: {self.current_capital:,.0f}")

        # 轉換為 DataFrame
        trades_df = self._trades_to_dataframe()
        daily_returns_df = self._daily_returns_to_dataframe()

        return trades_df, daily_returns_df

    def _enter_new_positions_with_capital_constraint(
        self,
        signal_data: pd.DataFrame,
        entry_date: pd.Timestamp
    ):
        """
        在資本約束下進入新持倉

        邏輯：
        1. 過濾有信號的股票
        2. 按股價和資本計算最多能開幾個部位
        3. 優先開設資本效率最高的部位（低股價優先）
        """
        # 找出 T+1日的數據
        entry_data = self.data[self.data['date'] == entry_date]
        entry_dict = {row['sid']: row for _, row in entry_data.iterrows()}

        # 過濾出有信號且有 T+1日數據的股票
        candidates = []
        for _, row in signal_data.iterrows():
            if not row['final_signal']:
                continue

            sid = row['sid']
            if sid not in entry_dict:
                continue  # T+1日沒有數據

            entry_row = entry_dict[sid]

            # 計算需要的資本 (股價 × 最小購買單位)
            capital_needed = entry_row['open'] * self.min_position_size_shares

            candidates.append({
                'sid': sid,
                'name': row['name'],
                'entry_price': entry_row['open'],
                'capital_needed': capital_needed,
                'entry_date': entry_date
            })

        # 按股價排序（低股價優先，資本效率最高）
        candidates.sort(key=lambda x: x['capital_needed'])

        # 貪心開倉：優先開資本小的部位
        positions_opened = 0
        for candidate in candidates:
            if candidate['capital_needed'] <= self.current_capital:
                # 可以開倉
                trade = ShortTradeRecord(
                    entry_date=entry_date,
                    sid=candidate['sid'],
                    name=candidate['name'],
                    entry_price=candidate['entry_price']
                )

                # 記錄部位
                if entry_date not in self.active_positions:
                    self.active_positions[entry_date] = {}
                self.active_positions[entry_date][candidate['sid']] = trade

                # 扣減可用資本
                self.current_capital -= candidate['capital_needed']
                positions_opened += 1
            # else: 資本不足，跳過此部位

        logger.debug(
            f"{entry_date.date()}: 信號 {len(candidates)} 個, 開倉 {positions_opened} 個, "
            f"剩餘資本 {self.current_capital:,.0f}"
        )

    def _close_delayed_positions(self, current_date: pd.Timestamp):
        """平倉延遲持倉"""
        dates_to_remove = []

        for entry_date, positions in self.active_positions.items():
            # 找出今日應該強制平倉的部位（延遲 1 日）
            days_delayed = (current_date - entry_date).days

            if days_delayed >= 2:  # 延遲 2 天以上強制平倉
                logger.debug(f"Closing delayed positions from {entry_date.date()}")

                for sid, trade in positions.items():
                    # 用當日收盤價平倉
                    exit_row = self.data[
                        (self.data['sid'] == sid) & (self.data['date'] == current_date)
                    ]

                    if len(exit_row) > 0:
                        exit_row = exit_row.iloc[0]
                        trade.close(
                            exit_date=current_date,
                            exit_price=exit_row['close'],
                            cost_model=self.cost_model
                        )
                        trade.exit_reason = "delayed_forced_close"
                        self.trades.append(trade)

                        # 返還資本
                        capital_returned = (
                            trade.entry_price * self.min_position_size_shares
                        )
                        self.current_capital += capital_returned

                dates_to_remove.append(entry_date)

        for date in dates_to_remove:
            del self.active_positions[date]

    def _handle_limit_up(self, current_date: pd.Timestamp):
        """
        處理今日漲停的持倉（延遲平倉）
        同時檢查停損條件
        """
        if current_date not in self.active_positions:
            return

        positions = self.active_positions[current_date]
        sids_to_remove = []

        for sid, trade in list(positions.items()):
            # 找出今日的股票數據
            today_data = self.data[
                (self.data['sid'] == sid) & (self.data['date'] == current_date)
            ]

            if len(today_data) == 0:
                continue

            today_row = today_data.iloc[0]

            # 檢查今日是否漲停
            pct_change = (today_row['close'] - today_row['open']) / today_row['open']
            is_limit_up_today = pct_change >= self.limit_up_pct

            if is_limit_up_today:
                # 延遲平倉：記錄為延遲交易
                trade.limit_up_delays += 1
                logger.debug(f"{sid} hit limit-up on {current_date.date()}, delaying...")
            elif self.stop_loss_pct and pct_change <= -self.stop_loss_pct:
                # 觸發停損
                trade.close(
                    exit_date=current_date,
                    exit_price=today_row['close'],
                    cost_model=self.cost_model
                )
                trade.exit_reason = "stop_loss"
                self.trades.append(trade)

                # 返還資本
                capital_returned = trade.entry_price * self.min_position_size_shares
                self.current_capital += capital_returned

                sids_to_remove.append(sid)
            else:
                # 當日無漲停，正常平倉 (T+1日執行邏輯)
                trade.close(
                    exit_date=current_date,
                    exit_price=today_row['close'],
                    cost_model=self.cost_model
                )
                trade.exit_reason = "normal"
                self.trades.append(trade)

                # 返還資本
                capital_returned = trade.entry_price * self.min_position_size_shares
                self.current_capital += capital_returned

                sids_to_remove.append(sid)

        # 移除已平倉的部位
        for sid in sids_to_remove:
            del positions[sid]

    def _log_daily_capital_status(self, current_date: pd.Timestamp):
        """記錄每日資本使用狀況"""
        used_capital = self.capital_limit - self.current_capital

        # 計算每日持倉詳情
        active_count = sum(
            len(positions) for positions in self.active_positions.values()
        )

        self.capital_history.append({
            'date': current_date,
            'used_capital': used_capital,
            'available_capital': self.current_capital,
            'active_positions': active_count,
            'used_pct': used_capital / self.capital_limit * 100 if self.capital_limit > 0 else 0
        })

    def _trades_to_dataframe(self) -> pd.DataFrame:
        """轉換交易記錄為 DataFrame"""
        if not self.trades:
            return pd.DataFrame()

        trades_list = [trade.to_dict() for trade in self.trades]
        return pd.DataFrame(trades_list)

    def _daily_returns_to_dataframe(self) -> pd.DataFrame:
        """轉換每日報酬為 DataFrame"""
        # 計算每日報酬
        for trade in self.trades:
            entry_date = trade.entry_date
            exit_date = trade.exit_date

            # 記錄平倉日的報酬
            if exit_date not in self.daily_returns:
                self.daily_returns[exit_date] = 0

            self.daily_returns[exit_date] += trade.net_return

        # 轉換為 DataFrame
        if not self.daily_returns:
            return pd.DataFrame(columns=['date', 'daily_return'])

        daily_returns_list = [
            {'date': date, 'daily_return': ret}
            for date, ret in sorted(self.daily_returns.items())
        ]

        return pd.DataFrame(daily_returns_list)

    def get_capital_usage_report(self) -> pd.DataFrame:
        """取得資本使用報告"""
        return pd.DataFrame(self.capital_history)

    def get_performance_metrics(self, trades_df: pd.DataFrame, daily_returns_df: pd.DataFrame):
        """計算績效指標"""
        metrics = PerformanceMetrics(trades_df, daily_returns_df)
        return metrics
