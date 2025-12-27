#!/usr/bin/env python3
"""
合併日行情資料工具
將每日的 CSV 檔案合併成一個大檔案（只包含普通股）
"""
import os
import sys
import logging
import argparse
from pathlib import Path
from datetime import datetime

import pandas as pd

# 導入工具函式
sys.path.insert(0, str(Path(__file__).parent))
from src.crawlers.utils import is_common_stock

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

DATA_DIR = Path('data')
RAW_DIR = DATA_DIR / 'raw'
PROCESSED_DIR = DATA_DIR / 'processed'


def merge_daily_quotes(output_file: str = None):
    """
    合併所有日行情資料（只保留普通股）

    Args:
        output_file: 輸出檔案路徑
    """
    input_dir = RAW_DIR / 'daily_quotes'

    if not input_dir.exists():
        logger.error(f"目錄不存在: {input_dir}")
        return

    # 找出所有 CSV 檔案
    csv_files = sorted(input_dir.glob('*.csv'))

    if not csv_files:
        logger.warning("找不到任何 CSV 檔案")
        return

    logger.info(f"找到 {len(csv_files)} 個 CSV 檔案")

    # 合併所有檔案
    dfs = []
    for f in csv_files:
        try:
            df = pd.read_csv(f)
            # 檔案已經過濾過普通股，但再次確認
            df = df[df['stock_id'].apply(is_common_stock)]
            dfs.append(df)
        except Exception as e:
            logger.warning(f"讀取 {f} 失敗: {e}")

    if not dfs:
        logger.error("沒有成功讀取任何檔案")
        return

    # 合併
    combined = pd.concat(dfs, ignore_index=True)

    # 排序
    combined = combined.sort_values(['date', 'stock_id'])

    # 輸出
    if output_file is None:
        output_file = PROCESSED_DIR / 'all_daily_quotes.csv'

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output_file, index=False, encoding='utf-8-sig')
    logger.info(f"合併完成：{output_file}")
    logger.info(f"共 {len(combined)} 筆資料，日期範圍 {combined['date'].min()} ~ {combined['date'].max()}")


def merge_institutional(output_file: str = None):
    """
    合併所有法人買賣超資料（只保留普通股）

    Args:
        output_file: 輸出檔案路徑
    """
    input_dir = RAW_DIR / 'institutional'

    if not input_dir.exists():
        logger.error(f"目錄不存在: {input_dir}")
        return

    # 找出所有 CSV 檔案
    csv_files = sorted(input_dir.glob('*.csv'))

    if not csv_files:
        logger.warning("找不到任何 CSV 檔案")
        return

    logger.info(f"找到 {len(csv_files)} 個 CSV 檔案")

    # 合併所有檔案
    dfs = []
    for f in csv_files:
        try:
            df = pd.read_csv(f)
            # 檔案已經過濾過普通股，但再次確認
            df = df[df['stock_id'].apply(is_common_stock)]
            dfs.append(df)
        except Exception as e:
            logger.warning(f"讀取 {f} 失敗: {e}")

    if not dfs:
        logger.error("沒有成功讀取任何檔案")
        return

    # 合併
    combined = pd.concat(dfs, ignore_index=True)

    # 排序
    combined = combined.sort_values(['date', 'stock_id'])

    # 輸出
    if output_file is None:
        output_file = PROCESSED_DIR / 'all_institutional.csv'

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output_file, index=False, encoding='utf-8-sig')
    logger.info(f"合併完成：{output_file}")
    logger.info(f"共 {len(combined)} 筆資料，日期範圍 {combined['date'].min()} ~ {combined['date'].max()}")


def main():
    parser = argparse.ArgumentParser(description='合併資料工具')
    parser.add_argument('--type', choices=['daily', 'institutional', 'all'],
                        default='all', help='合併類型')
    args = parser.parse_args()

    if args.type in ['daily', 'all']:
        merge_daily_quotes()

    if args.type in ['institutional', 'all']:
        merge_institutional()


if __name__ == '__main__':
    main()
