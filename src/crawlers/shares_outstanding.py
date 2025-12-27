"""
發行股數爬蟲
用於獲取上市股票的發行股數，以計算週轉率
"""
import logging
import re
from datetime import datetime
from typing import Optional, Dict
from pathlib import Path
import pandas as pd

from .utils import safe_request, to_twse_date

logger = logging.getLogger(__name__)


class SharesOutstandingCache:
    """發行股數快取"""

    def __init__(self):
        self._cache: Dict[str, int] = {}
        self._last_update: Optional[str] = None

    def get(self, stock_id: str) -> Optional[int]:
        """獲取股票發行股數"""
        return self._cache.get(stock_id)

    def update(self, data: Dict[str, int]):
        """更新快取"""
        self._cache.update(data)
        self._last_update = datetime.now().strftime('%Y-%m-%d')

    def load_from_file(self, filepath: str):
        """從檔案載入快取"""
        try:
            if not Path(filepath).exists():
                logger.debug(f"發行股數檔案不存在: {filepath}")
                return False

            df = pd.read_csv(filepath)
            for _, row in df.iterrows():
                stock_id = str(row['stock_id']).strip()
                shares = int(row['shares_outstanding'])
                self._cache[stock_id] = shares
            logger.info(f"載入 {len(self._cache)} 筆發行股數資料")
            return True
        except Exception as e:
            logger.warning(f"載入發行股數快取失敗: {e}")
            return False

    def save_to_file(self, filepath: str):
        """儲存快取到檔案"""
        try:
            Path(filepath).parent.mkdir(parents=True, exist_ok=True)
            df = pd.DataFrame([
                {'stock_id': k, 'shares_outstanding': v}
                for k, v in sorted(self._cache.items())
            ])
            df.to_csv(filepath, index=False)
            logger.info(f"儲存 {len(df)} 筆發行股數資料至 {filepath}")
        except Exception as e:
            logger.error(f"儲存發行股數快取失敗: {e}")


# 全域快取
_shares_cache = SharesOutstandingCache()
# 初始化時載入檔案
_shares_cache.load_from_file('data/raw/shares_outstanding.csv')


def get_shares_outstanding(stock_id: str) -> Optional[int]:
    """
    獲取股票發行股數

    Args:
        stock_id: 股票代號

    Returns:
        發行股數
    """
    return _shares_cache.get(stock_id)


def fetch_twse_shares_outstanding() -> Dict[str, int]:
    """
    從 TWSE 獲取所有上市股票的發行股數

    使用公開資訊觀測站的資料

    Returns:
        股票代號 -> 發行股數 的字典
    """
    # 這裡使用一個替代方案：從日行情中的成交資訊推算
    # 或者直接維護一個靜態的發行股數資料表

    result = {}

    # 嘗試從 TWSE 的股票列表獲取
    url = "https://isin.twse.com.tw/isin/C_public.jsp"
    params = {'strMode': '2'}

    response = safe_request(url, params=params)
    if not response:
        return result

    try:
        # 解析 HTML 表格
        from io import StringIO

        # 需要使用 lxml 或 html5lib 解析
        dfs = pd.read_html(StringIO(response.text))

        if dfs:
            df = dfs[0]
            # 進一步處理...
            logger.info("成功獲取 TWSE 股票列表")

    except Exception as e:
        logger.warning(f"獲取 TWSE 發行股數失敗: {e}")

    return result


def calculate_turnover_ratio(trade_volume: int, shares_outstanding: int) -> Optional[float]:
    """
    計算週轉率

    Args:
        trade_volume: 成交股數
        shares_outstanding: 發行股數

    Returns:
        週轉率 (%)
    """
    if not trade_volume or not shares_outstanding or shares_outstanding <= 0:
        return None

    return round((trade_volume / shares_outstanding) * 100, 4)


def init_shares_cache(filepath: str = None):
    """
    初始化發行股數快取

    Args:
        filepath: 快取檔案路徑
    """
    if filepath:
        _shares_cache.load_from_file(filepath)


def save_shares_cache(filepath: str):
    """
    儲存發行股數快取

    Args:
        filepath: 快取檔案路徑
    """
    _shares_cache.save_to_file(filepath)
