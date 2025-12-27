"""
處置股爬蟲
TWSE API: https://www.twse.com.tw/rwd/zh/announcement/punish
TPEX API: https://www.tpex.org.tw/web/bulletin/announcement/announcement.php
"""
import logging
import re
from datetime import datetime
from typing import Optional, List, Dict, Any, Set
import pandas as pd

from .utils import (
    safe_request,
    to_twse_date,
    to_roc_date,
)

logger = logging.getLogger(__name__)


def fetch_twse_disposition(date: str) -> Optional[pd.DataFrame]:
    """
    獲取 TWSE 處置股清單

    API: https://www.twse.com.tw/rwd/zh/announcement/punish

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        處置股 DataFrame，欄位：
        - stock_id: 證券代號
        - stock_name: 證券名稱
        - announce_date: 公布日期
        - disposition_count: 處置次數
        - disposition_condition: 處置條件
        - disposition_period: 處置期間
        - disposition_measure: 處置措施
        - disposition_content: 處置內容
        - date: 查詢日期
        - market: 市場別
    """
    url = "https://www.twse.com.tw/rwd/zh/announcement/punish"
    params = {
        'response': 'json',
        'date': to_twse_date(date),
    }

    logger.info(f"正在獲取 TWSE {date} 處置股...")

    response = safe_request(url, params=params)
    if not response:
        logger.error(f"TWSE {date} 處置股請求失敗")
        return None

    try:
        data = response.json()

        if data.get('stat') != 'OK':
            logger.warning(f"TWSE {date} 處置股無資料: {data.get('stat')}")
            return None

        records = []
        for row in data.get('data', []):
            if len(row) < 10:
                continue

            record = {
                'seq': row[0],
                'announce_date': row[1],
                'stock_id': row[2].strip(),
                'stock_name': row[3].strip(),
                'disposition_count': row[4],
                'disposition_condition': row[5],
                'disposition_period': row[6],
                'disposition_measure': row[7],
                'disposition_content': row[8],
                'note': row[9] if len(row) > 9 else None,
                'date': date,
                'market': 'TWSE',
            }
            records.append(record)

        if not records:
            logger.info(f"TWSE {date} 無處置股")
            return None

        df = pd.DataFrame(records)
        logger.info(f"TWSE {date} 取得 {len(df)} 筆處置股資料")
        return df

    except Exception as e:
        logger.error(f"TWSE {date} 處置股解析失敗: {e}")
        return None


def fetch_tpex_disposition(date: str) -> Optional[pd.DataFrame]:
    """
    獲取 TPEX 處置股清單

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        處置股 DataFrame
    """
    dt = datetime.strptime(date, '%Y-%m-%d')
    roc_date = f"{dt.year - 1911}/{dt.month:02d}/{dt.day:02d}"

    # TPEX 處置股公告 API (使用新版 API)
    url = "https://www.tpex.org.tw/www/zh-tw/bulletin/exDairy"
    params = {
        'response': 'json',
        'date': roc_date,
    }

    logger.debug(f"正在獲取 TPEX {date} 處置股...")

    response = safe_request(url, params=params)
    if not response:
        logger.debug(f"TPEX {date} 處置股請求失敗")
        return None

    try:
        # 檢查回應是否為 JSON
        content_type = response.headers.get('content-type', '')
        if 'json' not in content_type.lower():
            logger.debug(f"TPEX {date} 處置股回應非 JSON 格式")
            return None

        data = response.json()

        # 嘗試不同的資料結構
        table_data = None
        if 'tables' in data and data['tables']:
            for table in data['tables']:
                if 'data' in table:
                    table_data = table['data']
                    break
        elif 'aaData' in data:
            table_data = data['aaData']
        elif 'data' in data:
            table_data = data['data']

        if not table_data:
            logger.debug(f"TPEX {date} 無處置股")
            return None

        records = []
        for row in table_data:
            if not row or len(row) < 2:
                continue
            record = {
                'announce_date': row[0] if len(row) > 0 else None,
                'stock_id': str(row[1]).strip() if len(row) > 1 and row[1] else None,
                'stock_name': str(row[2]).strip() if len(row) > 2 and row[2] else None,
                'disposition_period': row[3] if len(row) > 3 else None,
                'disposition_content': row[4] if len(row) > 4 else None,
                'date': date,
                'market': 'TPEX',
            }

            if record['stock_id']:
                records.append(record)

        if not records:
            logger.debug(f"TPEX {date} 無處置股")
            return None

        df = pd.DataFrame(records)
        logger.info(f"TPEX {date} 取得 {len(df)} 筆處置股資料")
        return df

    except Exception as e:
        logger.debug(f"TPEX {date} 處置股解析失敗: {e}")
        return None


def fetch_disposition_stocks(date: str) -> Set[str]:
    """
    獲取指定日期的所有處置股代號集合

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        處置股代號集合
    """
    disposition_stocks = set()

    # 獲取 TWSE 處置股
    twse_df = fetch_twse_disposition(date)
    if twse_df is not None:
        # 解析處置期間，判斷該日期是否在處置期間內
        for _, row in twse_df.iterrows():
            period = row.get('disposition_period', '')
            stock_id = row.get('stock_id', '')

            if is_in_disposition_period(date, period):
                disposition_stocks.add(stock_id)

    # 獲取 TPEX 處置股
    tpex_df = fetch_tpex_disposition(date)
    if tpex_df is not None:
        for _, row in tpex_df.iterrows():
            period = row.get('disposition_period', '')
            stock_id = row.get('stock_id', '')

            if is_in_disposition_period(date, period):
                disposition_stocks.add(stock_id)

    return disposition_stocks


def is_in_disposition_period(date: str, period: str) -> bool:
    """
    判斷指定日期是否在處置期間內

    Args:
        date: 日期 YYYY-MM-DD
        period: 處置期間字串，格式如 "113/12/01~113/12/31"

    Returns:
        是否在處置期間內
    """
    if not period:
        return True  # 無法判斷時預設為處置中

    try:
        # 解析處置期間
        match = re.search(r'(\d+)/(\d+)/(\d+)~(\d+)/(\d+)/(\d+)', period)
        if not match:
            return True

        start_year = int(match.group(1)) + 1911
        start_month = int(match.group(2))
        start_day = int(match.group(3))
        end_year = int(match.group(4)) + 1911
        end_month = int(match.group(5))
        end_day = int(match.group(6))

        start_date = datetime(start_year, start_month, start_day)
        end_date = datetime(end_year, end_month, end_day)
        check_date = datetime.strptime(date, '%Y-%m-%d')

        return start_date <= check_date <= end_date

    except Exception:
        return True  # 解析失敗時預設為處置中


def fetch_all_disposition(date: str) -> Optional[pd.DataFrame]:
    """
    獲取所有市場的處置股

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        合併後的處置股 DataFrame
    """
    twse_df = fetch_twse_disposition(date)
    tpex_df = fetch_tpex_disposition(date)

    dfs = [df for df in [twse_df, tpex_df] if df is not None]

    if not dfs:
        return None

    return pd.concat(dfs, ignore_index=True)
