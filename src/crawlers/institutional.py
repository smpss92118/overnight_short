"""
三大法人買賣超爬蟲
TWSE API: https://www.twse.com.tw/rwd/zh/fund/T86
TPEX API: https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php
"""
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
import pandas as pd

from .utils import (
    safe_request,
    to_twse_date,
    to_roc_date,
    parse_number,
    parse_int,
)

logger = logging.getLogger(__name__)


def fetch_twse_data(date: str) -> Optional[pd.DataFrame]:
    """
    獲取 TWSE 上市股票三大法人買賣超

    API: https://www.twse.com.tw/rwd/zh/fund/T86

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        包含法人買賣超的 DataFrame，欄位：
        - stock_id: 證券代號
        - stock_name: 證券名稱
        - foreign_buy: 外資買進
        - foreign_sell: 外資賣出
        - foreign_net: 外資買賣超
        - foreign_dealer_buy: 外資自營商買進
        - foreign_dealer_sell: 外資自營商賣出
        - foreign_dealer_net: 外資自營商買賣超
        - trust_buy: 投信買進
        - trust_sell: 投信賣出
        - trust_net: 投信買賣超
        - dealer_net: 自營商買賣超
        - dealer_self_buy: 自營商自行買賣買進
        - dealer_self_sell: 自營商自行買賣賣出
        - dealer_self_net: 自營商自行買賣買賣超
        - dealer_hedge_buy: 自營商避險買進
        - dealer_hedge_sell: 自營商避險賣出
        - dealer_hedge_net: 自營商避險買賣超
        - total_net: 三大法人合計買賣超
        - date: 日期
        - market: 市場別 (TWSE)
    """
    url = "https://www.twse.com.tw/rwd/zh/fund/T86"
    params = {
        'response': 'json',
        'date': to_twse_date(date),
        'selectType': 'ALLBUT0999',
    }

    logger.info(f"正在獲取 TWSE {date} 法人買賣超...")

    response = safe_request(url, params=params)
    if not response:
        logger.error(f"TWSE {date} 法人買賣超請求失敗")
        return None

    try:
        data = response.json()

        if data.get('stat') != 'OK':
            logger.warning(f"TWSE {date} 法人買賣超無資料: {data.get('stat')}")
            return None

        records = []
        for row in data.get('data', []):
            if len(row) < 19:
                continue

            record = {
                'stock_id': row[0].strip(),
                'stock_name': row[1].strip(),
                # 外陸資（不含外資自營商）
                'foreign_buy': parse_int(row[2]),
                'foreign_sell': parse_int(row[3]),
                'foreign_net': parse_int(row[4]),
                # 外資自營商
                'foreign_dealer_buy': parse_int(row[5]),
                'foreign_dealer_sell': parse_int(row[6]),
                'foreign_dealer_net': parse_int(row[7]),
                # 投信
                'trust_buy': parse_int(row[8]),
                'trust_sell': parse_int(row[9]),
                'trust_net': parse_int(row[10]),
                # 自營商（合計）
                'dealer_net': parse_int(row[11]),
                # 自營商（自行買賣）
                'dealer_self_buy': parse_int(row[12]),
                'dealer_self_sell': parse_int(row[13]),
                'dealer_self_net': parse_int(row[14]),
                # 自營商（避險）
                'dealer_hedge_buy': parse_int(row[15]),
                'dealer_hedge_sell': parse_int(row[16]),
                'dealer_hedge_net': parse_int(row[17]),
                # 三大法人合計
                'total_net': parse_int(row[18]),
                'date': date,
                'market': 'TWSE',
            }
            records.append(record)

        if not records:
            logger.warning(f"TWSE {date} 法人買賣超解析後無資料")
            return None

        df = pd.DataFrame(records)
        logger.info(f"TWSE {date} 法人買賣超取得 {len(df)} 筆資料")
        return df

    except Exception as e:
        logger.error(f"TWSE {date} 法人買賣超解析失敗: {e}")
        return None


def fetch_tpex_data(date: str) -> Optional[pd.DataFrame]:
    """
    獲取 TPEX 上櫃股票三大法人買賣超

    API: https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        包含法人買賣超的 DataFrame
    """
    dt = datetime.strptime(date, '%Y-%m-%d')
    roc_date = f"{dt.year - 1911}/{dt.month:02d}/{dt.day:02d}"

    # 使用新版 API
    url = "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade"
    params = {
        'response': 'json',
        'date': roc_date,
        'type': 'Daily',
    }

    logger.info(f"正在獲取 TPEX {date} 法人買賣超...")

    response = safe_request(url, params=params)
    if not response:
        logger.error(f"TPEX {date} 法人買賣超請求失敗")
        return None

    try:
        data = response.json()

        # 檢查是否有錯誤
        if data.get('stat') == '參數輸入錯誤':
            logger.warning(f"TPEX {date} 法人買賣超參數錯誤")
            return None

        # 新版 API 使用 tables 結構
        tables = data.get('tables', [])
        if not tables:
            logger.warning(f"TPEX {date} 法人買賣超無資料")
            return None

        records = []
        for table in tables:
            table_data = table.get('data', [])
            for row in table_data:
                if len(row) < 23:
                    continue

                record = {
                    'stock_id': str(row[0]).strip() if row[0] else None,
                    'stock_name': str(row[1]).strip() if row[1] else None,
                    # 外資及陸資（不含自營商）
                    'foreign_buy': parse_int(row[2]),
                    'foreign_sell': parse_int(row[3]),
                    'foreign_net': parse_int(row[4]),
                    # 外資自營商
                    'foreign_dealer_buy': parse_int(row[5]),
                    'foreign_dealer_sell': parse_int(row[6]),
                    'foreign_dealer_net': parse_int(row[7]),
                    # 投信
                    'trust_buy': parse_int(row[8]),
                    'trust_sell': parse_int(row[9]),
                    'trust_net': parse_int(row[10]),
                    # 自營商（自行買賣）
                    'dealer_self_buy': parse_int(row[11]),
                    'dealer_self_sell': parse_int(row[12]),
                    'dealer_self_net': parse_int(row[13]),
                    # 自營商（避險）
                    'dealer_hedge_buy': parse_int(row[14]),
                    'dealer_hedge_sell': parse_int(row[15]),
                    'dealer_hedge_net': parse_int(row[16]),
                    # 自營商合計
                    'dealer_buy': parse_int(row[17]),
                    'dealer_sell': parse_int(row[18]),
                    'dealer_net': parse_int(row[19]),
                    # 三大法人合計
                    'total_buy': parse_int(row[20]),
                    'total_sell': parse_int(row[21]),
                    'total_net': parse_int(row[22]),
                    'date': date,
                    'market': 'TPEX',
                }

                if record['stock_id']:
                    records.append(record)

        if not records:
            logger.warning(f"TPEX {date} 法人買賣超解析後無資料")
            return None

        df = pd.DataFrame(records)
        logger.info(f"TPEX {date} 法人買賣超取得 {len(df)} 筆資料")
        return df

    except Exception as e:
        logger.error(f"TPEX {date} 法人買賣超解析失敗: {e}")
        return None


def fetch_all_institutional(date: str) -> Optional[pd.DataFrame]:
    """
    獲取所有市場（上市+上櫃）的法人買賣超

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        合併後的 DataFrame
    """
    twse_df = fetch_twse_data(date)
    tpex_df = fetch_tpex_data(date)

    dfs = [df for df in [twse_df, tpex_df] if df is not None]

    if not dfs:
        return None

    return pd.concat(dfs, ignore_index=True)
