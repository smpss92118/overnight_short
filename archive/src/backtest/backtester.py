"""
回測引擎 - T+1 執行邏輯、漲停延遲處理、成本計算
"""
import pandas as pd
import numpy as np
from datetime import timedelta
from typing import Dict, List, Tuple
import logging

from .cost_model import CostModel, create_default_cost_model
from .metrics import PerformanceMetrics

logger = logging.getLogger(__name__)


class ShortTradeRecord:
    """單筆做空交易記錄"""

    def __init__(self, entry_date: pd.Timestamp, sid: str, name: str, entry_price: float):
        self.entry_date = entry_date
        self.sid = sid
        self.name = name
        self.entry_price = entry_price

        self.exit_date = None
        self.exit_price = None
        self.days_held = None
        self.gross_return = None
        self.net_return = None
        self.cost_pct = None
        self.limit_up_delays = 0  # 漲停延遲次數
        self.exit_reason = None  # "normal" 或 "limit_up_delayed"

    def close(self, exit_date: pd.Timestamp, exit_price: float, cost_model: CostModel):
        """平倉交易"""
        self.exit_date = exit_date
        self.exit_price = exit_price
        self.days_held = (exit_date - self.entry_date).days

        # 做空報酬: (進場價 - 出場價) / 出場價
        self.gross_return = (self.entry_price - self.exit_price) / self.exit_price

        # 扣除成本
        self.cost_pct = cost_model.get_total_cost_pct()
        self.net_return = self.gross_return - self.cost_pct

    def to_dict(self) -> Dict:
        """轉換為字典"""
        return {
            'entry_date': self.entry_date,
            'sid': self.sid,
            'name': self.name,
            'entry_price': self.entry_price,
            'exit_date': self.exit_date,
            'exit_price': self.exit_price,
            'gross_return': self.gross_return,
            'net_return': self.net_return,
            'cost_pct': self.cost_pct,
            'days_held': self.days_held,
            'limit_up_delays': self.limit_up_delays,
            'exit_reason': self.exit_reason,
        }


class Backtester:
    """
    回測引擎

    策略規則:
    - T日信號: 成交值 > 2000萬元
    - T+1日執行: 開盤做空，當日收盤平倉
    - 漲停處理: 若漲幅 ≥ 9.7%，延遲到下一日收盤平倉
    - 停損機制: 可選的固定或動態停損 (e.g., -2% for short)
    """

    def __init__(self, data_df: pd.DataFrame, cost_model: CostModel = None, limit_up_pct: float = 0.097,
                 stop_loss_pct: float = None):
        """
        Args:
            data_df: 包含以下欄位的 DataFrame:
                    [sid, name, date, open, high, low, close, volume, turnover, is_limit_up]
            cost_model: 交易成本模型 (default: 0.2% 總成本)
            limit_up_pct: 漲停標準 (default: 9.7%)
            stop_loss_pct: 停損百分比 (short positions, e.g. 0.02 for -2%)
                          None = no stop-loss (default)
        """
        self.data = data_df.copy()
        self.cost_model = cost_model or create_default_cost_model()
        self.limit_up_pct = limit_up_pct
        self.stop_loss_pct = stop_loss_pct

        self.trades: List[ShortTradeRecord] = []
        self.daily_returns = {}
        self.active_positions = {}  # 持倉中的交易 {date: {sid: trade}}

        logger.info(f"Backtester initialized with {len(data_df)} records")
        logger.info(f"Cost model: {self.cost_model}")
        if stop_loss_pct:
            logger.info(f"Stop-loss enabled: {stop_loss_pct*100:.1f}%")

    def run(self, turnover_threshold: float = 20.0) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        執行回測

        Args:
            turnover_threshold: 成交值門檻（百萬元），default: 20 = 2000萬

        Returns:
            (trades_df, daily_returns_df)
        """
        logger.info(f"Running backtest with turnover threshold {turnover_threshold}M")

        # 準備資料
        self.data['turnover'] = (self.data['volume'] * self.data['close']) / 1_000_000
        self.data['pct_change'] = (self.data['close'] - self.data['open']) / self.data['open']
        self.data['is_limit_up'] = self.data['pct_change'] >= self.limit_up_pct

        # 生成信號: T日成交值 > 門檻
        self.data['signal'] = self.data['turnover'] > turnover_threshold

        # 按股票和日期排序
        self.data = self.data.sort_values(['sid', 'date']).reset_index(drop=True)

        # 取得所有交易日期
        trading_dates = sorted(self.data['date'].unique())

        logger.info(f"Trading dates: {trading_dates[0].date()} to {trading_dates[-1].date()}")
        logger.info(f"Total trading days: {len(trading_dates)}")

        # 逐日處理
        for i, current_date in enumerate(trading_dates):
            current_data = self.data[self.data['date'] == current_date]

            # 1. 檢查是否有漲停延遲的持倉需要平倉
            self._close_delayed_positions(current_date)

            # 2. 檢查今日是否有漲停的持倉（延遲平倉）
            self._handle_limit_up(current_date)

            # 3. T日信號 → T+1日開倉
            if i + 1 < len(trading_dates):
                next_date = trading_dates[i + 1]
                self._enter_new_positions(current_data, next_date)

        logger.info(f"Completed {len(self.trades)} trades")

        # 轉換為 DataFrame
        trades_df = self._trades_to_dataframe()
        daily_returns_df = self._daily_returns_to_dataframe()

        return trades_df, daily_returns_df

    def _enter_new_positions(self, signal_data: pd.DataFrame, entry_date: pd.Timestamp):
        """
        進入新持倉 (T日信號 → T+1日開倉)

        Args:
            signal_data: T日信號數據
            entry_date: T+1日（執行日期）
        """
        # 找出 T+1日的數據
        entry_data = self.data[self.data['date'] == entry_date]
        entry_dict = {row['sid']: row for _, row in entry_data.iterrows()}

        # 過濾出有 T+1日數據且符合信號的股票
        for _, row in signal_data.iterrows():
            if not row['signal']:
                continue

            sid = row['sid']
            if sid not in entry_dict:
                continue  # T+1日沒有數據，跳過

            entry_row = entry_dict[sid]

            # 建立做空交易 (用 T+1 開盤價進場)
            trade = ShortTradeRecord(
                entry_date=entry_date,
                sid=sid,
                name=row['name'],
                entry_price=entry_row['open'],
            )

            # 儲存到活躍持倉
            if entry_date not in self.active_positions:
                self.active_positions[entry_date] = {}
            self.active_positions[entry_date][sid] = trade

    def _handle_limit_up(self, current_date: pd.Timestamp):
        """
        處理今日漲停的持倉 (延遲平倉)
        同時檢查停損條件

        Args:
            current_date: 當前日期（應該是 T+1日）
        """
        if current_date not in self.active_positions:
            return

        active_sids = list(self.active_positions[current_date].keys())

        for sid in active_sids:
            trade = self.active_positions[current_date][sid]

            # 找出當日的股票數據
            current_row = self.data[(self.data['date'] == current_date) & (self.data['sid'] == sid)]

            if len(current_row) == 0:
                continue

            current_row = current_row.iloc[0]

            # 先檢查停損條件
            if self.stop_loss_pct and self._check_stop_loss(trade, current_row):
                # 停損觸發，用高點平倉 (short position)
                trade.close(current_date, current_row['high'], self.cost_model)
                trade.exit_reason = "stop_loss"
                self.trades.append(trade)

                # 計算當日報酬
                daily_pnl = trade.net_return
                if current_date not in self.daily_returns:
                    self.daily_returns[current_date] = 0
                self.daily_returns[current_date] += daily_pnl

                logger.info(
                    f"{current_date.date()} {sid} 停損觸發 (high: {current_row['high']:.2f}), "
                    f"報酬: {trade.net_return*100:.4f}%"
                )

                # 移出活躍持倉
                del self.active_positions[current_date][sid]
            # 檢查是否漲停
            elif current_row['is_limit_up']:
                trade.limit_up_delays += 1
                logger.info(
                    f"{current_date.date()} {sid} 漲停 ({current_row['pct_change']*100:.2f}%), "
                    f"延遲平倉 (累計 {trade.limit_up_delays} 次)"
                )
                # 不平倉，繼續持倉
            else:
                # 不是漲停，可以用收盤價平倉
                trade.close(current_date, current_row['close'], self.cost_model)
                trade.exit_reason = "normal"
                self.trades.append(trade)

                # 計算當日報酬
                daily_pnl = trade.net_return
                if current_date not in self.daily_returns:
                    self.daily_returns[current_date] = 0
                self.daily_returns[current_date] += daily_pnl

                # 移出活躍持倉
                del self.active_positions[current_date][sid]

    def _check_stop_loss(self, trade: ShortTradeRecord, current_row: pd.Series) -> bool:
        """
        檢查是否觸發停損

        For short positions:
        - 停損觸發當 high > entry_price * (1 + stop_loss_pct)
        - 此時 gross_return < -stop_loss_pct

        Args:
            trade: 持倉記錄
            current_row: 當日股票數據

        Returns:
            True if stop-loss triggered, False otherwise
        """
        stop_loss_level = trade.entry_price * (1 + self.stop_loss_pct)
        return current_row['high'] >= stop_loss_level

    def _close_delayed_positions(self, current_date: pd.Timestamp):
        """
        平倉延遲的持倉 (之前漲停，現在可以平倉)
        同時檢查停損條件

        Args:
            current_date: 當前日期
        """
        # 檢查所有過去的活躍持倉
        dates_to_remove = []

        for entry_date, sids in self.active_positions.items():
            if entry_date >= current_date:
                continue  # 只檢查過去的持倉

            for sid in list(sids.keys()):
                trade = sids[sid]

                # 找出當日的股票數據
                current_row = self.data[(self.data['date'] == current_date) & (self.data['sid'] == sid)]

                if len(current_row) == 0:
                    continue

                current_row = current_row.iloc[0]

                # 先檢查停損條件
                if self.stop_loss_pct and self._check_stop_loss(trade, current_row):
                    # 停損觸發
                    trade.close(current_date, current_row['high'], self.cost_model)
                    trade.exit_reason = f"stop_loss (delayed, waited {trade.limit_up_delays} days)"
                    self.trades.append(trade)

                    # 計算當日報酬
                    daily_pnl = trade.net_return
                    if current_date not in self.daily_returns:
                        self.daily_returns[current_date] = 0
                    self.daily_returns[current_date] += daily_pnl

                    logger.info(
                        f"{current_date.date()} {sid} 延遲停損觸發 (high: {current_row['high']:.2f}), "
                        f"報酬: {trade.net_return*100:.4f}%"
                    )

                    # 移出活躍持倉
                    del sids[sid]
                # 今日是否漲停
                elif current_row['is_limit_up']:
                    trade.limit_up_delays += 1
                    logger.debug(f"{current_date.date()} {sid} 仍漲停，繼續延遲")
                    continue

                else:
                    # 可以平倉
                    trade.close(current_date, current_row['close'], self.cost_model)
                    trade.exit_reason = f"delayed_close (waited {trade.limit_up_delays} days)"
                    self.trades.append(trade)

                    # 計算當日報酬
                    daily_pnl = trade.net_return
                    if current_date not in self.daily_returns:
                        self.daily_returns[current_date] = 0
                    self.daily_returns[current_date] += daily_pnl

                    logger.info(
                        f"{current_date.date()} {sid} 平倉 (延遲 {trade.limit_up_delays} 天), "
                        f"報酬: {trade.net_return*100:.4f}%"
                    )

                    # 移出活躍持倉
                    del sids[sid]

            # 清理空的日期
            if len(sids) == 0:
                dates_to_remove.append(entry_date)

        for date in dates_to_remove:
            del self.active_positions[date]

    def _trades_to_dataframe(self) -> pd.DataFrame:
        """將交易轉換為 DataFrame"""
        trades_list = [trade.to_dict() for trade in self.trades]
        trades_df = pd.DataFrame(trades_list)
        return trades_df

    def _daily_returns_to_dataframe(self) -> pd.DataFrame:
        """將日報酬轉換為 DataFrame"""
        daily_returns = pd.DataFrame(
            [{'date': date, 'daily_return': pnl} for date, pnl in sorted(self.daily_returns.items())]
        )
        daily_returns = daily_returns.sort_values('date').reset_index(drop=True)
        daily_returns['cumulative_return'] = (1 + daily_returns['daily_return']).cumprod() - 1
        return daily_returns

    def get_performance_metrics(self, trades_df: pd.DataFrame, daily_returns_df: pd.DataFrame) -> PerformanceMetrics:
        """計算績效指標"""
        return PerformanceMetrics(trades_df, daily_returns_df)

    def run_with_signals(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        執行回測，使用預生成的信號

        要求: data_df 需要包含 'final_signal' 列

        Returns:
            (trades_df, daily_returns_df)
        """
        if 'final_signal' not in self.data.columns:
            raise ValueError("Data must contain 'final_signal' column for run_with_signals()")

        logger.info("Running backtest with pre-computed signals")

        # 準備資料
        self.data['pct_change'] = (self.data['close'] - self.data['open']) / self.data['open']
        self.data['is_limit_up'] = self.data['pct_change'] >= self.limit_up_pct

        # 使用預生成的信號 (重命名為 'signal' 以與現有邏輯相容)
        self.data['signal'] = self.data['final_signal']

        # 按股票和日期排序
        self.data = self.data.sort_values(['sid', 'date']).reset_index(drop=True)

        # 取得所有交易日期
        trading_dates = sorted(self.data['date'].unique())

        logger.info(f"Trading dates: {trading_dates[0].date()} to {trading_dates[-1].date()}")
        logger.info(f"Total trading days: {len(trading_dates)}")
        logger.info(f"Total signals: {self.data['final_signal'].sum()}")

        # 逐日處理
        for i, current_date in enumerate(trading_dates):
            current_data = self.data[self.data['date'] == current_date]

            # 1. 檢查是否有漲停延遲的持倉需要平倉
            self._close_delayed_positions(current_date)

            # 2. 檢查今日是否有漲停的持倉（延遲平倉）
            self._handle_limit_up(current_date)

            # 3. T日信號 → T+1日開倉
            if i + 1 < len(trading_dates):
                next_date = trading_dates[i + 1]
                self._enter_new_positions(current_data, next_date)

        logger.info(f"Completed {len(self.trades)} trades")

        # 轉換為 DataFrame
        trades_df = self._trades_to_dataframe()
        daily_returns_df = self._daily_returns_to_dataframe()

        return trades_df, daily_returns_df

    def get_summary(self) -> Dict:
        """獲取回測摘要"""
        if len(self.trades) == 0:
            return {'error': 'No trades executed'}

        trades_df = self._trades_to_dataframe()
        daily_returns_df = self._daily_returns_to_dataframe()
        metrics = self.get_performance_metrics(trades_df, daily_returns_df)

        return metrics.to_json()
