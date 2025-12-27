"""
共用工具函式
"""
import time
import random
import logging
from datetime import datetime, timedelta
from typing import Optional, List, Tuple
import requests

logger = logging.getLogger(__name__)


def get_trading_days(start_date: str, end_date: str) -> List[str]:
    """
    生成日期範圍內的所有交易日（週一到週五）

    Args:
        start_date: 開始日期 YYYY-MM-DD
        end_date: 結束日期 YYYY-MM-DD

    Returns:
        交易日列表
    """
    start = datetime.strptime(start_date, '%Y-%m-%d')
    end = datetime.strptime(end_date, '%Y-%m-%d')

    trading_days = []
    current = start

    while current <= end:
        # 排除週六(5)和週日(6)
        if current.weekday() < 5:
            trading_days.append(current.strftime('%Y-%m-%d'))
        current += timedelta(days=1)

    return trading_days


def to_roc_date(date_str: str) -> str:
    """
    將西元日期轉換為民國日期格式

    Args:
        date_str: 西元日期 YYYY-MM-DD

    Returns:
        民國日期 YYY/MM/DD
    """
    dt = datetime.strptime(date_str, '%Y-%m-%d')
    roc_year = dt.year - 1911
    return f"{roc_year}/{dt.month:02d}/{dt.day:02d}"


def to_twse_date(date_str: str) -> str:
    """
    將日期轉換為 TWSE API 格式

    Args:
        date_str: 日期 YYYY-MM-DD

    Returns:
        TWSE 格式 YYYYMMDD
    """
    return date_str.replace('-', '')


def parse_number(value: str) -> Optional[float]:
    """
    解析數字字串（處理千分位逗號）

    Args:
        value: 數字字串，可能包含逗號

    Returns:
        解析後的浮點數，或 None（如果無法解析）
    """
    if not value or value == '--' or value == '-':
        return None
    try:
        # 移除千分位逗號
        cleaned = value.replace(',', '').strip()
        if cleaned == '':
            return None
        return float(cleaned)
    except (ValueError, AttributeError):
        return None


def parse_int(value: str) -> Optional[int]:
    """
    解析整數字串

    Args:
        value: 數字字串

    Returns:
        解析後的整數，或 None
    """
    num = parse_number(value)
    return int(num) if num is not None else None


def safe_request(url: str, params: dict = None, headers: dict = None,
                 retries: int = 3, delay: float = 3.0) -> Optional[requests.Response]:
    """
    帶有重試機制的 HTTP 請求

    Args:
        url: 請求 URL
        params: 請求參數
        headers: 請求標頭
        retries: 重試次數
        delay: 請求間隔（秒）

    Returns:
        Response 物件或 None
    """
    default_headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7',
    }

    if headers:
        default_headers.update(headers)

    for attempt in range(retries):
        try:
            # 加入隨機延遲避免被偵測
            if attempt > 0:
                sleep_time = delay * (attempt + 1) + random.uniform(0, 1)
                logger.debug(f"重試 {attempt + 1}/{retries}，等待 {sleep_time:.1f} 秒")
                time.sleep(sleep_time)

            response = requests.get(url, params=params, headers=default_headers, timeout=30)
            response.raise_for_status()
            return response

        except requests.exceptions.RequestException as e:
            logger.warning(f"請求失敗: {url}, 錯誤: {e}")
            if attempt == retries - 1:
                logger.error(f"請求最終失敗: {url}")
                return None

    return None


def random_sleep(min_time: float = 0.1, max_time: float = 0.3):
    """
    隨機延遲（避免被偵測為自動爬蟲）

    Args:
        min_time: 最小延遲秒數（預設 0.1）
        max_time: 最大延遲秒數（預設 0.3）
    """
    sleep_time = random.uniform(min_time, max_time)
    time.sleep(sleep_time)


def is_common_stock(stock_id: str) -> bool:
    """
    判斷是否為普通股（1-9開頭且4位數）

    Args:
        stock_id: 股票代號

    Returns:
        是否為普通股
    """
    if not stock_id or len(stock_id) != 4:
        return False
    return stock_id[0] in '123456789' and stock_id.isdigit()


def extract_sign(html_value: str) -> Tuple[str, float]:
    """
    從 TWSE 的 HTML 格式漲跌值中提取符號和數值

    Args:
        html_value: 包含 HTML 標籤的漲跌值

    Returns:
        (符號, 數值) 元組
    """
    if not html_value:
        return ('', 0.0)

    # 移除 HTML 標籤
    import re
    clean = re.sub(r'<[^>]+>', '', html_value)

    if '+' in clean:
        return ('+', parse_number(clean.replace('+', '')) or 0.0)
    elif '-' in clean:
        return ('-', parse_number(clean.replace('-', '')) or 0.0)
    else:
        return ('', parse_number(clean) or 0.0)


# 台灣股市休市日（需定期更新）
TAIWAN_HOLIDAYS = {
    # 可以從政府行政機關辦公日曆表更新
    # 這裡只列出主要節日
}


def is_trading_day(date_str: str) -> bool:
    """
    判斷是否為交易日

    Args:
        date_str: 日期 YYYY-MM-DD

    Returns:
        是否為交易日
    """
    dt = datetime.strptime(date_str, '%Y-%m-%d')

    # 週末不交易
    if dt.weekday() >= 5:
        return False

    # 檢查是否為休市日
    if date_str in TAIWAN_HOLIDAYS:
        return False

    return True
