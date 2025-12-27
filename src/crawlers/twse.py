"""
TWSE 台灣證券交易所爬蟲
日行情 API: https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX
"""
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
import pandas as pd

from .utils import (
    safe_request,
    to_twse_date,
    parse_number,
    parse_int,
    extract_sign,
)

logger = logging.getLogger(__name__)

# TWSE API 基礎 URL
TWSE_BASE_URL = "https://www.twse.com.tw/rwd/zh"


def fetch_daily_quotes(date: str) -> Optional[pd.DataFrame]:
    """
    獲取 TWSE 上市股票日行情

    API: https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY_ALL

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        包含日行情的 DataFrame，欄位：
        - stock_id: 證券代號
        - stock_name: 證券名稱
        - trade_volume: 成交股數
        - trade_value: 成交金額
        - open_price: 開盤價
        - high_price: 最高價
        - low_price: 最低價
        - close_price: 收盤價
        - change: 漲跌價差
        - transaction: 成交筆數
        - avg_price: 平均成交價 (成交金額 / 成交股數)
        - date: 日期
        - market: 市場別 (TWSE)
    """
    url = f"{TWSE_BASE_URL}/afterTrading/STOCK_DAY_ALL"
    params = {
        'response': 'json',
        'date': to_twse_date(date),
    }

    logger.info(f"正在獲取 TWSE {date} 日行情...")

    response = safe_request(url, params=params)
    if not response:
        logger.error(f"TWSE {date} 日行情請求失敗")
        return None

    try:
        data = response.json()

        if data.get('stat') != 'OK':
            logger.warning(f"TWSE {date} 無資料: {data.get('stat')}")
            return None

        # 解析資料
        records = []
        for row in data.get('data', []):
            if len(row) < 10:
                continue

            record = {
                'stock_id': row[0].strip(),
                'stock_name': row[1].strip(),
                'trade_volume': parse_int(row[2]),
                'trade_value': parse_int(row[3]),
                'open_price': parse_number(row[4]),
                'high_price': parse_number(row[5]),
                'low_price': parse_number(row[6]),
                'close_price': parse_number(row[7]),
                'change': parse_number(row[8]) if row[8] not in ['X', ' '] else 0,
                'transaction': parse_int(row[9]),
                'date': date,
                'market': 'TWSE',
            }
            records.append(record)

        if not records:
            logger.warning(f"TWSE {date} 解析後無資料")
            return None

        df = pd.DataFrame(records)

        # 計算平均成交價 (均價 = 成交金額 / 成交股數)
        df['avg_price'] = df.apply(
            lambda row: round(row['trade_value'] / row['trade_volume'], 2)
            if row['trade_volume'] > 0 else 0,
            axis=1
        )
        logger.info(f"TWSE {date} 取得 {len(df)} 筆資料")
        return df

    except Exception as e:
        logger.error(f"TWSE {date} 解析失敗: {e}")
        return None


def fetch_stock_info() -> Optional[pd.DataFrame]:
    """
    獲取 TWSE 上市公司基本資訊（股本、發行股數）

    Returns:
        包含股本資訊的 DataFrame
    """
    url = "https://isin.twse.com.tw/isin/C_public.jsp"
    params = {'strMode': '2'}

    response = safe_request(url, params=params)
    if not response:
        return None

    try:
        # 解析 HTML 表格
        from io import StringIO
        dfs = pd.read_html(StringIO(response.text), encoding='big5')

        if not dfs:
            return None

        df = dfs[0]
        # 處理表格格式
        # 這個表格較複雜，需要進一步處理
        return df

    except Exception as e:
        logger.error(f"獲取股票資訊失敗: {e}")
        return None


def fetch_shares_outstanding(stock_id: str) -> Optional[int]:
    """
    獲取特定股票的發行股數

    Args:
        stock_id: 股票代號

    Returns:
        發行股數
    """
    # TWSE 沒有直接提供發行股數的 API
    # 可以從財報或公開資訊觀測站獲取
    # 這裡暫時返回 None，之後可以擴充
    return None


def fetch_pe_ratio(date: str) -> Optional[pd.DataFrame]:
    """
    獲取本益比資料（含殖利率、股價淨值比）

    API: https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        本益比資料 DataFrame
    """
    url = f"{TWSE_BASE_URL}/afterTrading/BWIBBU_d"
    params = {
        'response': 'json',
        'date': to_twse_date(date),
        'selectType': 'ALL',
    }

    response = safe_request(url, params=params)
    if not response:
        return None

    try:
        data = response.json()

        if data.get('stat') != 'OK':
            return None

        records = []
        for row in data.get('data', []):
            if len(row) < 7:
                continue

            record = {
                'stock_id': row[0].strip(),
                'stock_name': row[1].strip(),
                'close_price': parse_number(row[2]),
                'dividend_yield': parse_number(row[3]),
                'dividend_year': row[4].strip() if row[4] else None,
                'pe_ratio': parse_number(row[5]),
                'pb_ratio': parse_number(row[6]),
                'date': date,
            }
            records.append(record)

        return pd.DataFrame(records) if records else None

    except Exception as e:
        logger.error(f"獲取本益比資料失敗: {e}")
        return None


def fetch_detailed_quotes(date: str) -> Optional[pd.DataFrame]:
    """
    獲取詳細日行情（包含更多欄位）

    API: https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        詳細行情 DataFrame
    """
    url = f"{TWSE_BASE_URL}/afterTrading/MI_INDEX"
    params = {
        'response': 'json',
        'date': to_twse_date(date),
        'type': 'ALLBUT0999',
    }

    response = safe_request(url, params=params)
    if not response:
        return None

    try:
        data = response.json()

        if data.get('stat') != 'OK':
            return None

        # 找到個股行情表格（通常是最後一個或倒數第二個 tables）
        tables = data.get('tables', [])

        for table in tables:
            fields = table.get('fields', [])
            # 尋找包含 "證券代號" 的表格
            if '證券代號' in fields:
                field_mapping = {f: i for i, f in enumerate(fields)}

                records = []
                for row in table.get('data', []):
                    try:
                        # 提取漲跌資訊
                        change_str = row[field_mapping.get('漲跌(+/-)', 9)]
                        sign, change = extract_sign(change_str)

                        record = {
                            'stock_id': row[field_mapping.get('證券代號', 0)].strip(),
                            'stock_name': row[field_mapping.get('證券名稱', 1)].strip(),
                            'trade_volume': parse_int(row[field_mapping.get('成交股數', 2)]),
                            'transaction': parse_int(row[field_mapping.get('成交筆數', 3)]),
                            'trade_value': parse_int(row[field_mapping.get('成交金額', 4)]),
                            'open_price': parse_number(row[field_mapping.get('開盤價', 5)]),
                            'high_price': parse_number(row[field_mapping.get('最高價', 6)]),
                            'low_price': parse_number(row[field_mapping.get('最低價', 7)]),
                            'close_price': parse_number(row[field_mapping.get('收盤價', 8)]),
                            'change_sign': sign,
                            'change': change if sign == '+' else -change if sign == '-' else 0,
                            'date': date,
                            'market': 'TWSE',
                        }
                        records.append(record)
                    except (IndexError, KeyError) as e:
                        continue

                return pd.DataFrame(records) if records else None

        return None

    except Exception as e:
        logger.error(f"獲取詳細行情失敗: {e}")
        return None
