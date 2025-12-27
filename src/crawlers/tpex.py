"""
TPEX 櫃買中心爬蟲
日行情 API: https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes
"""
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
import pandas as pd

from .utils import (
    safe_request,
    to_roc_date,
    parse_number,
    parse_int,
)

logger = logging.getLogger(__name__)

# TPEX API 基礎 URL
TPEX_BASE_URL = "https://www.tpex.org.tw/www/zh-tw"
TPEX_WEB_URL = "https://www.tpex.org.tw/web/stock"


def fetch_daily_quotes(date: str) -> Optional[pd.DataFrame]:
    """
    獲取 TPEX 上櫃股票日行情

    API: https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        包含日行情的 DataFrame，欄位：
        - stock_id: 證券代號
        - stock_name: 證券名稱
        - close_price: 收盤價
        - change: 漲跌
        - open_price: 開盤價
        - high_price: 最高價
        - low_price: 最低價
        - avg_price: 均價
        - trade_volume: 成交股數
        - trade_value: 成交金額
        - transaction: 成交筆數
        - date: 日期
        - market: 市場別 (TPEX)
    """
    # 轉換日期格式
    dt = datetime.strptime(date, '%Y-%m-%d')
    roc_date = f"{dt.year - 1911}/{dt.month:02d}/{dt.day:02d}"

    url = f"{TPEX_BASE_URL}/afterTrading/dailyQuotes"
    params = {
        'date': roc_date,
        'response': 'json',
    }

    logger.info(f"正在獲取 TPEX {date} 日行情...")

    response = safe_request(url, params=params)
    if not response:
        logger.error(f"TPEX {date} 日行情請求失敗")
        return None

    try:
        data = response.json()

        # TPEX API 格式
        tables = data.get('tables', [])
        if not tables:
            logger.warning(f"TPEX {date} 無資料")
            return None

        records = []
        for table in tables:
            table_data = table.get('data', [])
            fields = table.get('fields', [])

            # 找到包含股票資料的表格
            if not fields or '代號' not in fields:
                continue

            field_mapping = {f: i for i, f in enumerate(fields)}

            for row in table_data:
                try:
                    stock_id = row[field_mapping.get('代號', 0)]
                    if not stock_id or not stock_id.strip():
                        continue

                    trade_volume = parse_int(row[field_mapping.get('成交股數', 8)])

                    record = {
                        'stock_id': stock_id.strip(),
                        'stock_name': row[field_mapping.get('名稱', 1)].strip(),
                        'close_price': parse_number(row[field_mapping.get('收盤', 2)]),
                        'change': parse_number(row[field_mapping.get('漲跌', 3)]),
                        'open_price': parse_number(row[field_mapping.get('開盤', 4)]),
                        'high_price': parse_number(row[field_mapping.get('最高', 5)]),
                        'low_price': parse_number(row[field_mapping.get('最低', 6)]),
                        'avg_price': parse_number(row[field_mapping.get('均價', 7)]),
                        'trade_volume': trade_volume,
                        'trade_value': parse_int(row[field_mapping.get('成交金額(元)', 9)]),
                        'transaction': parse_int(row[field_mapping.get('成交筆數', 10)]),
                        'date': date,
                        'market': 'TPEX',
                    }
                    records.append(record)

                except (IndexError, KeyError, TypeError) as e:
                    logger.debug(f"解析資料列失敗: {e}")
                    continue

        if not records:
            logger.warning(f"TPEX {date} 解析後無資料")
            return None

        df = pd.DataFrame(records)
        logger.info(f"TPEX {date} 取得 {len(df)} 筆資料")
        return df

    except Exception as e:
        logger.error(f"TPEX {date} 解析失敗: {e}")
        return None


def fetch_detailed_quotes_old_api(date: str) -> Optional[pd.DataFrame]:
    """
    使用舊版 API 獲取詳細日行情（備用方案）

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        詳細行情 DataFrame
    """
    dt = datetime.strptime(date, '%Y-%m-%d')
    roc_date = f"{dt.year - 1911}/{dt.month:02d}/{dt.day:02d}"

    url = f"{TPEX_WEB_URL}/aftertrading/daily_close_quotes/stk_quote_result.php"
    params = {
        'l': 'zh-tw',
        'd': roc_date,
        's': '0,asc,0',
    }

    response = safe_request(url, params=params)
    if not response:
        return None

    try:
        data = response.json()
        if not data.get('aaData'):
            return None

        records = []
        for row in data['aaData']:
            record = {
                'stock_id': row[0].strip() if row[0] else None,
                'stock_name': row[1].strip() if row[1] else None,
                'close_price': parse_number(row[2]),
                'change': parse_number(row[3]),
                'open_price': parse_number(row[4]),
                'high_price': parse_number(row[5]),
                'low_price': parse_number(row[6]),
                'trade_volume': parse_int(row[7]),
                'trade_value': parse_int(row[8]),
                'transaction': parse_int(row[9]),
                'date': date,
                'market': 'TPEX',
            }
            if record['stock_id']:
                records.append(record)

        return pd.DataFrame(records) if records else None

    except Exception as e:
        logger.error(f"使用舊版 API 獲取 TPEX 行情失敗: {e}")
        return None
