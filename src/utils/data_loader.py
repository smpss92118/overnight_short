"""
資料加載工具 - 用於加載和驗證回測所需的數據
"""
import pandas as pd
import polars as pl
from pathlib import Path
from typing import Tuple, Optional
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class DataLoader:
    """統一的資料加載介面"""

    def __init__(self, data_dir: str):
        self.data_dir = Path(data_dir)
        if not self.data_dir.exists():
            raise ValueError(f"Data directory {data_dir} does not exist")

    def load_daily_quotes(self, start_date: str = None, end_date: str = None) -> pd.DataFrame:
        """
        從 parquet 檔案加載每日行情數據

        Args:
            start_date: 開始日期 (YYYY-MM-DD)
            end_date: 結束日期 (YYYY-MM-DD)

        Returns:
            DataFrame with columns: [sid, name, date, open, high, low, close, volume]
        """
        parquet_dir = self.data_dir / "raw" / "daily_quotes_parquet"

        if not parquet_dir.exists():
            raise ValueError(f"Parquet directory {parquet_dir} does not exist")

        logger.info(f"Loading parquet files from {parquet_dir}")

        # 讀取所有 parquet 檔案
        parquet_files = sorted(parquet_dir.glob("*.parquet"))

        if not parquet_files:
            raise ValueError(f"No parquet files found in {parquet_dir}")

        dfs = []
        for f in parquet_files:
            try:
                df = pd.read_parquet(f)
                dfs.append(df)
            except Exception as e:
                logger.warning(f"Failed to read {f.name}: {e}")
                continue

        if not dfs:
            raise ValueError("No parquet files could be loaded")

        df_all = pd.concat(dfs, ignore_index=True)
        df_all['date'] = pd.to_datetime(df_all['date'])
        df_all = df_all.sort_values(['sid', 'date']).reset_index(drop=True)

        # 日期篩選
        if start_date:
            df_all = df_all[df_all['date'] >= pd.to_datetime(start_date)]
        if end_date:
            df_all = df_all[df_all['date'] <= pd.to_datetime(end_date)]

        logger.info(f"Loaded {len(df_all)} records from {len(parquet_files)} files")
        logger.info(f"Date range: {df_all['date'].min().date()} to {df_all['date'].max().date()}")
        logger.info(f"Unique stocks: {df_all['sid'].nunique()}")

        return df_all

    def load_research_data(self) -> pd.DataFrame:
        """加載研究數據 (已處理的特徵數據)"""
        research_file = self.data_dir / "processed" / "research_data.parquet"

        if not research_file.exists():
            logger.warning(f"Research data not found at {research_file}")
            return None

        df = pd.read_parquet(research_file)
        df['date'] = pd.to_datetime(df['date'])
        logger.info(f"Loaded research data: {df.shape}")

        return df

    def validate_data_quality(self, df: pd.DataFrame, limit_up_pct: float = 0.097) -> dict:
        """
        檢查數據品質

        Returns:
            dict with quality metrics
        """
        issues = {}

        # 檢查必需欄位
        required_cols = ['sid', 'name', 'date', 'open', 'high', 'low', 'close', 'volume']
        missing_cols = [col for col in required_cols if col not in df.columns]
        if missing_cols:
            issues['missing_columns'] = missing_cols

        # 檢查空值
        null_counts = df.isnull().sum()
        if null_counts.sum() > 0:
            issues['null_values'] = null_counts[null_counts > 0].to_dict()

        # 檢查數據類型
        type_issues = {}
        if df['date'].dtype != 'datetime64[ns]':
            type_issues['date'] = f"Expected datetime64, got {df['date'].dtype}"
        if not all(df[['open', 'high', 'low', 'close', 'volume']].dtypes == 'float64'):
            type_issues['numeric'] = "Price and volume should be float64"

        if type_issues:
            issues['type_issues'] = type_issues

        # 檢查異常值 (漲幅 > 20% 或 < -20%)
        df_temp = df.copy()
        df_temp['pct_change'] = (df_temp['close'] - df_temp['open']) / df_temp['open']
        extreme_moves = (abs(df_temp['pct_change']) > 0.20).sum()
        if extreme_moves > 0:
            issues['extreme_moves'] = f"{extreme_moves} records with >20% intraday move"

        # 檢查漲停標記 (漲幅門檻)
        limit_ups = (df_temp['pct_change'] >= limit_up_pct).sum()
        issues['limit_up_count'] = limit_ups

        # 檢查跌停標記 (跌幅 <= -10%)
        limit_downs = (df_temp['pct_change'] <= -0.10).sum()
        issues['limit_down_count'] = limit_downs

        logger.info(f"Data quality report: {issues}")

        return issues


def prepare_backtest_data(
    data_dir: str,
    start_date: Optional[str],
    end_date: str,
    limit_up_pct: float = 0.09,
    traditional_limit_up_pct: float = 0.097,
) -> pd.DataFrame:
    """
    準備回測所需的數據

    Args:
        data_dir: 資料目錄路徑
        start_date: 開始日期
        end_date: 結束日期
        limit_up_pct: 日內漲停門檻（用於過濾訊號）
        traditional_limit_up_pct: 傳統漲停門檻（用於回測延後回補）

    Returns:
        準備好的回測數據 DataFrame
    """
    loader = DataLoader(data_dir)

    # 加載原始數據
    df = loader.load_daily_quotes(start_date, end_date)

    # 驗證數據品質
    quality = loader.validate_data_quality(df, limit_up_pct=limit_up_pct)

    # 計算成交值（百萬元）；volume 為「張」（1000股）
    df['turnover'] = (df['volume'] * 1_000 * df['close']) / 1_000_000

    # 計算漲停標記
    df['pct_change'] = (df['close'] - df['open']) / df['open']

    # 日內漲停：用於過濾訊號（當日開盤到收盤的漲幅）
    df['is_limit_up_intraday'] = df['pct_change'] >= limit_up_pct

    # 計算前一日收盤價（用於計算隔日開盤缺口和傳統漲停）
    df['prev_close'] = df.groupby('sid')['close'].shift(1)

    # 傳統漲停：用於回測延後回補判斷（相對前一日收盤價的漲幅）
    df['traditional_pct_change'] = (df['close'] - df['prev_close']) / df['prev_close']
    df['is_limit_up_traditional'] = df['traditional_pct_change'] >= traditional_limit_up_pct

    # 保留舊欄位名稱作為向後相容（指向日內漲停）
    df['is_limit_up'] = df['is_limit_up_intraday']

    # 檢查交易日期連續性（按股票）
    df['date_diff'] = df.groupby('sid')['date'].diff().dt.days

    logger.info(f"Prepared backtest data with shape {df.shape}")
    logger.info(f"Turnover range: {df['turnover'].min():.2f}M - {df['turnover'].max():.2f}M")

    return df
