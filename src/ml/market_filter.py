"""
市場狀態過濾器

基於實證分析：
- 做空策略在市場上漲時表現更好（反轉效應）
- 市場下跌時做空反而虧損（追跌殺跌）

過濾邏輯：
- 只在「適合做空」的市場環境交易
- 適合做空 = 市場有上漲動能 + 足夠股票上漲（可供做空反轉）
"""

import logging
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class MarketFilterConfig:
    """市場過濾配置"""
    # 市場動量閾值（高於此值時適合做空）
    momentum_threshold: float = 0.0
    # 市場寬度閾值（高於此值時適合做空）
    breadth_threshold: float = 0.5
    # 是否使用 ML 分類器（否則用規則）
    use_ml_classifier: bool = False


class MarketStateFilter:
    """
    市場狀態過濾器

    基於實證分析，識別適合做空的市場環境
    """

    def __init__(self, config: Optional[MarketFilterConfig] = None):
        self.config = config or MarketFilterConfig()
        self.market_stats: Optional[pd.DataFrame] = None

    def compute_market_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        計算市場狀態特徵

        Args:
            df: 包含所有股票的因子數據

        Returns:
            每日市場特徵 DataFrame
        """
        # 計算每日市場指標
        market_daily = df.groupby("date").agg({
            "momentum_momentum_1d": ["mean", "std", "median"],
            "volatility_volatility_intraday": ["mean", "std"],
            "volume_vol_ratio_5d": ["mean"],
        }).reset_index()

        # 扁平化欄位名
        market_daily.columns = [
            "date", "mkt_momentum", "mkt_momentum_std", "mkt_momentum_median",
            "mkt_volatility", "mkt_volatility_std", "mkt_volume_ratio"
        ]

        # 計算市場寬度（上漲股比例）
        breadth = df.groupby("date").apply(
            lambda x: (x["momentum_momentum_1d"] > 0).mean(),
            include_groups=False
        ).reset_index(name="mkt_breadth")

        market_daily = market_daily.merge(breadth, on="date")

        # 計算市場狀態
        # NOTE: 實證顯示做空在市場下跌時表現更好（追跌效應）
        # favorable = 市場下跌 OR 上漲股比例低
        market_daily["favorable"] = (
            (market_daily["mkt_momentum"] < self.config.momentum_threshold) |
            (market_daily["mkt_breadth"] < self.config.breadth_threshold)
        ).astype(int)

        self.market_stats = market_daily
        return market_daily

    def is_favorable(self, date: pd.Timestamp) -> bool:
        """
        判斷某日是否適合做空

        Args:
            date: 日期

        Returns:
            True = 適合做空，False = 不適合
        """
        if self.market_stats is None:
            raise ValueError("請先調用 compute_market_features()")

        row = self.market_stats[self.market_stats["date"] == date]
        if row.empty:
            return False

        return row["favorable"].iloc[0] == 1

    def filter_signals(
        self,
        signals_df: pd.DataFrame,
        market_features: pd.DataFrame
    ) -> pd.DataFrame:
        """
        過濾不適合做空的日期

        Args:
            signals_df: 信號 DataFrame（包含 date 欄位）
            market_features: 市場特徵 DataFrame

        Returns:
            過濾後的信號 DataFrame
        """
        # 合併市場狀態
        signals_with_market = signals_df.merge(
            market_features[["date", "favorable"]],
            on="date",
            how="left"
        )

        # 過濾
        favorable_signals = signals_with_market[
            signals_with_market["favorable"] == 1
        ].drop(columns=["favorable"])

        original_count = len(signals_df)
        filtered_count = len(favorable_signals)
        removed_count = original_count - filtered_count

        logger.info(
            "市場狀態過濾: %d -> %d 信號 (移除 %d, %.1f%%)",
            original_count, filtered_count, removed_count,
            removed_count / original_count * 100 if original_count > 0 else 0
        )

        return favorable_signals

    def get_statistics(self) -> dict:
        """獲取市場狀態統計"""
        if self.market_stats is None:
            return {}

        stats = self.market_stats.dropna()
        total_days = len(stats)
        favorable_days = stats["favorable"].sum()

        return {
            "total_days": total_days,
            "favorable_days": int(favorable_days),
            "unfavorable_days": int(total_days - favorable_days),
            "favorable_ratio": favorable_days / total_days if total_days > 0 else 0,
            "avg_momentum_favorable": stats[stats["favorable"] == 1]["mkt_momentum"].mean(),
            "avg_momentum_unfavorable": stats[stats["favorable"] == 0]["mkt_momentum"].mean(),
            "avg_breadth_favorable": stats[stats["favorable"] == 1]["mkt_breadth"].mean(),
            "avg_breadth_unfavorable": stats[stats["favorable"] == 0]["mkt_breadth"].mean(),
        }


def simulate_market_filter_impact(df: pd.DataFrame) -> dict:
    """
    模擬市場過濾對策略的影響

    Args:
        df: 完整的因子數據（包含 short_return）

    Returns:
        過濾前後的績效比較
    """
    # 計算做空報酬
    df = df.sort_values(["sid", "date"]).copy()
    if "short_return" not in df.columns:
        df["daily_return"] = df.groupby("sid")["close"].pct_change()
        df["short_return"] = -df.groupby("sid")["daily_return"].shift(-1)

    # 計算市場特徵
    filter_obj = MarketStateFilter()
    market_features = filter_obj.compute_market_features(df)

    # 合併
    df_with_market = df.merge(market_features[["date", "favorable"]], on="date")

    # 計算績效
    # 假設：選擇每日信號分數最高的 Top 10%
    def calc_daily_performance(group):
        threshold = group["short_return"].quantile(0.9)  # Top 10%
        selected = group[group["short_return"] >= threshold]
        return selected["short_return"].mean() if len(selected) > 0 else 0

    # 不過濾
    daily_returns_all = df_with_market.groupby("date").apply(
        calc_daily_performance, include_groups=False
    )

    # 過濾後
    df_favorable = df_with_market[df_with_market["favorable"] == 1]
    daily_returns_filtered = df_favorable.groupby("date").apply(
        calc_daily_performance, include_groups=False
    )

    # 計算績效指標
    def calc_metrics(returns):
        returns = returns.dropna()
        if len(returns) == 0:
            return {"mean": 0, "sharpe": 0, "win_rate": 0, "n_days": 0}
        mean_ret = returns.mean()
        std_ret = returns.std() + 1e-8
        return {
            "mean": mean_ret,
            "sharpe": mean_ret / std_ret * np.sqrt(252),
            "win_rate": (returns > 0).mean(),
            "n_days": len(returns),
        }

    metrics_all = calc_metrics(daily_returns_all)
    metrics_filtered = calc_metrics(daily_returns_filtered)

    return {
        "without_filter": metrics_all,
        "with_filter": metrics_filtered,
        "improvement": {
            "mean_change": metrics_filtered["mean"] - metrics_all["mean"],
            "sharpe_change": metrics_filtered["sharpe"] - metrics_all["sharpe"],
            "win_rate_change": metrics_filtered["win_rate"] - metrics_all["win_rate"],
        },
        "market_stats": filter_obj.get_statistics(),
    }


if __name__ == "__main__":
    # 測試
    from pathlib import Path

    # 讀取因子數據
    factor_cache_dir = Path("logs/factor_cache")
    parquet_files = sorted(factor_cache_dir.glob("factors_*.parquet"))
    dfs = [pd.read_parquet(f) for f in parquet_files]
    df = pd.concat(dfs, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])

    # 模擬過濾影響
    results = simulate_market_filter_impact(df)

    print("=" * 60)
    print("市場過濾影響模擬")
    print("=" * 60)
    print(f"\n不過濾:")
    print(f"  平均日報酬: {results['without_filter']['mean']*100:.4f}%")
    print(f"  Sharpe: {results['without_filter']['sharpe']:.4f}")
    print(f"  勝率: {results['without_filter']['win_rate']*100:.2f}%")
    print(f"  交易日: {results['without_filter']['n_days']}")

    print(f"\n過濾後:")
    print(f"  平均日報酬: {results['with_filter']['mean']*100:.4f}%")
    print(f"  Sharpe: {results['with_filter']['sharpe']:.4f}")
    print(f"  勝率: {results['with_filter']['win_rate']*100:.2f}%")
    print(f"  交易日: {results['with_filter']['n_days']}")

    print(f"\n改善:")
    print(f"  日報酬變化: {results['improvement']['mean_change']*100:+.4f}%")
    print(f"  Sharpe 變化: {results['improvement']['sharpe_change']:+.4f}")
    print(f"  勝率變化: {results['improvement']['win_rate_change']*100:+.2f}%")

    print(f"\n市場統計:")
    stats = results['market_stats']
    print(f"  適合做空日: {stats['favorable_days']} / {stats['total_days']} ({stats['favorable_ratio']*100:.1f}%)")
