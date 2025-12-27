#!/usr/bin/env python3
"""
獲取上市公司發行股數
從 TWSE 公開資訊取得所有上市公司的股本資訊
"""
import sys
import logging
from pathlib import Path
from typing import Dict, Optional
import pandas as pd
import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')
logger = logging.getLogger(__name__)


def fetch_shares_from_twse() -> Dict[str, int]:
    """
    從 TWSE 公開資訊取得股本資訊

    Returns:
        股票代號 -> 發行股數 的字典
    """
    result = {}

    # 從 TWSE 的股票列表頁面使用 pandas read_html
    url = "https://isin.twse.com.tw/isin/C_public.jsp"
    params = {'strMode': '2'}

    logger.info("正在從 TWSE 獲取股本資訊...")

    try:
        # 使用 pandas 讀取 HTML 表格
        full_url = f"{url}?{'&'.join(f'{k}={v}' for k, v in params.items())}"
        dfs = pd.read_html(full_url, encoding='utf-8')

        if not dfs:
            logger.warning("無法讀取 HTML 表格")
            return result

        df = dfs[0]
        logger.info(f"讀取表格，共 {len(df)} 行")

        for idx, row in df.iterrows():
            try:
                # 通常第一列是代號，找發行股數欄位
                stock_id = str(row.iloc[0]).strip()

                # 尋找包含數字且看起來像股本數的欄位
                for col_idx in range(1, len(row)):
                    val = row.iloc[col_idx]
                    if pd.isna(val):
                        continue

                    val_str = str(val).replace(',', '').strip()

                    # 檢查是否為有效的股本數（大於 1 百萬）
                    if val_str.isdigit() and int(val_str) > 1000000:
                        if stock_id.isdigit() and len(stock_id) == 4:
                            shares = int(val_str)
                            result[stock_id] = shares
                            if len(result) % 100 == 0:
                                logger.info(f"已獲取 {len(result)} 家公司")
                        break

            except (ValueError, IndexError, TypeError) as e:
                continue

        logger.info(f"成功獲取 {len(result)} 家公司的股本資訊")
        return result

    except Exception as e:
        logger.error(f"獲取股本資訊失敗: {e}")
        return result


def fetch_shares_from_alternative() -> Dict[str, int]:
    """
    從替代來源獲取股本資訊（備用方案）
    """
    result = {}

    # 嘗試從公開資訊觀測站
    # 注意：需要使用正確的 API 端點或爬蟲技術

    # 這裡可以添加其他數據源

    return result


def merge_shares_data(primary: Dict[str, int], secondary: Dict[str, int]) -> Dict[str, int]:
    """合併來自多個源的股本資訊"""
    result = primary.copy()
    for stock_id, shares in secondary.items():
        if stock_id not in result:
            result[stock_id] = shares
    return result


def save_shares_to_csv(shares: Dict[str, int], output_file: str = 'data/raw/shares_outstanding.csv'):
    """儲存股本資訊到 CSV"""
    try:
        Path(output_file).parent.mkdir(parents=True, exist_ok=True)

        df = pd.DataFrame([
            {'stock_id': stock_id, 'shares_outstanding': shares_count}
            for stock_id, shares_count in sorted(shares.items())
        ])

        df.to_csv(output_file, index=False)
        logger.info(f"已儲存 {len(df)} 筆股本資訊至 {output_file}")
        return True

    except Exception as e:
        logger.error(f"儲存股本資訊失敗: {e}")
        return False


def main():
    logger.info("開始獲取上市公司股本資訊...")

    # 主要方案：從 TWSE 公開資訊
    shares = fetch_shares_from_twse()

    if not shares:
        logger.warning("未能取得任何股本資訊")
        return False

    # 嘗試合併其他來源（如果有的話）
    alt_shares = fetch_shares_from_alternative()
    shares = merge_shares_data(shares, alt_shares)

    # 儲存到 CSV
    if save_shares_to_csv(shares):
        logger.info("✓ 股本資訊已成功取得並儲存")
        return True
    else:
        logger.error("✗ 儲存股本資訊失敗")
        return False


if __name__ == '__main__':
    success = main()
    sys.exit(0 if success else 1)
