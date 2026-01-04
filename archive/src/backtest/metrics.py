"""
績效指標計算 - 計算各種交易和投資組合績效指標
"""
import numpy as np
import pandas as pd
from typing import Dict, Tuple
import logging

logger = logging.getLogger(__name__)


class PerformanceMetrics:
    """計算交易和投資組合績效指標"""

    def __init__(self, trades_df: pd.DataFrame, daily_returns_df: pd.DataFrame = None):
        """
        Args:
            trades_df: 交易記錄 DataFrame，必須包含欄位: [entry_date, exit_date, net_return, ...]
            daily_returns_df: 日報酬 DataFrame，包含欄位: [date, daily_return]
        """
        self.trades_df = trades_df.copy()
        self.daily_returns_df = daily_returns_df

        if daily_returns_df is not None:
            self.daily_returns = daily_returns_df['daily_return'].values
        else:
            # 從交易記錄計算日報酬
            self.daily_returns = self._calculate_daily_returns()

        self.num_trades = len(trades_df)
        self.risk_free_rate = 0.015  # 年化無風險利率 1.5%

    def _calculate_daily_returns(self) -> np.ndarray:
        """從交易記錄計算日報酬"""
        if 'entry_date' not in self.trades_df.columns or 'net_return' not in self.trades_df.columns:
            logger.warning("Cannot calculate daily returns from trades_df")
            return np.array([])

        daily_ret = self.trades_df.groupby('entry_date')['net_return'].sum().values
        return daily_ret

    def calculate_all_metrics(self) -> Dict[str, float]:
        """計算所有績效指標"""
        metrics = {}

        # 交易層級指標
        metrics.update(self._trade_level_metrics())

        # 日報酬層級指標
        metrics.update(self._daily_return_metrics())

        return metrics

    def _trade_level_metrics(self) -> Dict[str, float]:
        """計算交易層級指標"""
        if self.num_trades == 0:
            return {}

        returns = self.trades_df['net_return'].values
        winning_trades = (returns > 0).sum()
        losing_trades = (returns < 0).sum()

        metrics = {
            'num_trades': self.num_trades,
            'winning_trades': winning_trades,
            'losing_trades': losing_trades,
            'win_rate': winning_trades / self.num_trades if self.num_trades > 0 else 0,
            'avg_return': returns.mean(),
            'median_return': np.median(returns),
            'std_return': returns.std(),
            'min_return': returns.min(),
            'max_return': returns.max(),
            'avg_win': returns[returns > 0].mean() if winning_trades > 0 else 0,
            'avg_loss': returns[returns < 0].mean() if losing_trades > 0 else 0,
        }

        # 利潤因子
        total_win = returns[returns > 0].sum() if winning_trades > 0 else 0
        total_loss = abs(returns[returns < 0].sum()) if losing_trades > 0 else 0

        if total_loss > 0:
            metrics['profit_factor'] = total_win / total_loss
        else:
            metrics['profit_factor'] = float('inf') if total_win > 0 else 0

        return metrics

    def _daily_return_metrics(self) -> Dict[str, float]:
        """計算日報酬層級指標"""
        if len(self.daily_returns) == 0:
            return {}

        daily_ret = self.daily_returns
        num_days = len(daily_ret)
        daily_std = np.std(daily_ret)

        # 年化報酬和 Sharpe
        annualized_return = np.sum(daily_ret)  # 假設每天複利
        annualized_volatility = daily_std * np.sqrt(252)

        daily_excess = daily_ret.mean() - self.risk_free_rate / 252
        sharpe_ratio = (daily_excess / daily_std * np.sqrt(252)) if daily_std > 0 else 0

        # 最大回落
        cumulative_returns = (1 + daily_ret).cumprod() - 1
        running_max = np.maximum.accumulate(cumulative_returns)
        drawdown = (cumulative_returns - running_max) / (1 + running_max)
        max_drawdown = np.min(drawdown)

        # Sortino Ratio (只考慮下方波動)
        downside_returns = daily_ret[daily_ret < 0]
        downside_std = np.std(downside_returns) if len(downside_returns) > 0 else 0
        sortino_ratio = (daily_excess / downside_std * np.sqrt(252)) if downside_std > 0 else 0

        # Calmar Ratio
        calmar_ratio = annualized_return / abs(max_drawdown) if max_drawdown != 0 else 0

        # 月度績效
        if self.daily_returns_df is not None:
            monthly_returns = self.daily_returns_df.set_index('date')['daily_return'].resample('M').sum()
            monthly_win_rate = (monthly_returns > 0).sum() / len(monthly_returns) if len(monthly_returns) > 0 else 0
        else:
            monthly_win_rate = 0

        metrics = {
            'num_trading_days': num_days,
            'annualized_return': annualized_return,
            'annualized_volatility': annualized_volatility,
            'sharpe_ratio': sharpe_ratio,
            'sortino_ratio': sortino_ratio,
            'calmar_ratio': calmar_ratio,
            'max_drawdown': max_drawdown,
            'cumulative_return': cumulative_returns[-1] if len(cumulative_returns) > 0 else 0,
            'daily_return_mean': daily_ret.mean(),
            'daily_return_std': daily_std,
            'monthly_win_rate': monthly_win_rate,
        }

        return metrics

    def get_summary(self) -> pd.DataFrame:
        """以表格形式返回績效摘要"""
        metrics = self.calculate_all_metrics()

        summary_df = pd.DataFrame([metrics]).T
        summary_df.columns = ['Value']

        return summary_df

    def print_summary(self):
        """打印績效摘要"""
        metrics = self.calculate_all_metrics()

        print("\n" + "=" * 60)
        print("【績效指標摘要】")
        print("=" * 60)

        # 交易層級
        print("\n【交易統計】")
        print(f"總交易筆數: {metrics.get('num_trades', 0):.0f}")
        print(f"獲利筆數: {metrics.get('winning_trades', 0):.0f}")
        print(f"虧損筆數: {metrics.get('losing_trades', 0):.0f}")
        print(f"勝率: {metrics.get('win_rate', 0)*100:.2f}%")
        print(f"平均報酬: {metrics.get('avg_return', 0)*100:.4f}%")
        print(f"最大單筆獲利: {metrics.get('max_return', 0)*100:.4f}%")
        print(f"最大單筆虧損: {metrics.get('min_return', 0)*100:.4f}%")
        print(f"利潤因子: {metrics.get('profit_factor', 0):.2f}")

        # 日報酬層級
        print("\n【年化績效】")
        print(f"年化報酬: {metrics.get('annualized_return', 0)*100:.2f}%")
        print(f"年化波動率: {metrics.get('annualized_volatility', 0)*100:.2f}%")
        print(f"Sharpe Ratio: {metrics.get('sharpe_ratio', 0):.4f}")
        print(f"Sortino Ratio: {metrics.get('sortino_ratio', 0):.4f}")
        print(f"Calmar Ratio: {metrics.get('calmar_ratio', 0):.4f}")
        print(f"最大回落: {metrics.get('max_drawdown', 0)*100:.2f}%")
        print(f"累計報酬: {metrics.get('cumulative_return', 0)*100:.2f}%")
        print(f"月度勝率: {metrics.get('monthly_win_rate', 0)*100:.2f}%")
        print("=" * 60 + "\n")

    def to_json(self) -> Dict:
        """轉換為 JSON 格式"""
        metrics = self.calculate_all_metrics()
        # 轉換 numpy types 為 Python native types
        for key, value in metrics.items():
            if isinstance(value, (np.floating, np.integer)):
                metrics[key] = float(value)
        return metrics


def calculate_returns_statistics(returns: np.ndarray) -> Dict[str, float]:
    """計算報酬序列的統計"""
    return {
        'mean': np.mean(returns),
        'std': np.std(returns),
        'min': np.min(returns),
        'max': np.max(returns),
        'skewness': pd.Series(returns).skew(),
        'kurtosis': pd.Series(returns).kurtosis(),
    }
