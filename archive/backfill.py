#!/usr/bin/env python3
"""
台股歷史資料回補程式
回補範圍：2001-01-01 ~ 2025-12-26

功能：
1. 日行情資料（TWSE + TPEX）
2. 法人買賣超
3. 處置股標記
4. 週轉率計算

注意事項：
- TWSE API 資料約從 2004 年開始有完整資料
- TPEX API 資料約從 2007 年開始有完整資料
- 法人買賣超資料約從 2012 年開始有完整資料
- 程式具有斷點續傳功能，可以中斷後繼續執行
"""
import os
import sys
import time
import json
import random
import logging
import argparse
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Set

import polars as pl

# 將 src 加入路徑
sys.path.insert(0, str(Path(__file__).parent))

from src.crawlers.twse import fetch_daily_quotes as fetch_twse_daily
from src.crawlers.tpex import fetch_daily_quotes as fetch_tpex_daily
from src.crawlers.institutional import fetch_twse_data, fetch_tpex_data
from src.crawlers.disposition import fetch_disposition_stocks
from src.crawlers.utils import get_trading_days, is_common_stock, random_sleep

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('logs/backfill.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 資料目錄
DATA_DIR = Path('data')
RAW_DIR = DATA_DIR / 'raw'
PROCESSED_DIR = DATA_DIR / 'processed'
CHECKPOINT_FILE = DATA_DIR / 'checkpoint.json'

# Parquet 目錄
DAILY_QUOTES_DIR = RAW_DIR / 'daily_quotes_parquet'
INSTITUTIONAL_DIR = RAW_DIR / 'institutional_parquet'


def setup_directories():
    """建立必要的目錄結構"""
    for d in [DATA_DIR, RAW_DIR, PROCESSED_DIR, Path('logs')]:
        d.mkdir(parents=True, exist_ok=True)

    # 建立 Parquet 子目錄
    for subdir in [DAILY_QUOTES_DIR, INSTITUTIONAL_DIR]:
        subdir.mkdir(parents=True, exist_ok=True)


def load_checkpoint() -> dict:
    """載入檢查點"""
    if CHECKPOINT_FILE.exists():
        try:
            with open(CHECKPOINT_FILE, 'r') as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"載入檢查點失敗: {e}")
    return {
        'last_date': None,
        'completed_dates': [],
        'failed_dates': [],
    }


def save_checkpoint(checkpoint: dict):
    """儲存檢查點"""
    try:
        with open(CHECKPOINT_FILE, 'w') as f:
            json.dump(checkpoint, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"儲存檢查點失敗: {e}")


def fetch_and_save_daily_quotes(date: str) -> bool:
    """
    獲取並儲存日行情資料（只保存普通股，使用 Parquet 格式）

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        是否成功
    """
    output_file = DAILY_QUOTES_DIR / f'{date}.parquet'

    # 如果已經存在就跳過
    if output_file.exists():
        logger.debug(f"{date} 日行情已存在，跳過")
        return True

    dfs = []

    # 定義標準列順序
    standard_columns = [
        'stock_id', 'stock_name', 'trade_volume', 'trade_value',
        'open_price', 'high_price', 'low_price', 'close_price',
        'change', 'transaction', 'avg_price', 'date', 'market'
    ]

    # 獲取 TWSE 資料
    twse_df = fetch_twse_daily(date)
    if twse_df is not None and not twse_df.empty:
        twse_pl = pl.from_pandas(twse_df)
        # 確保列順序一致
        twse_pl = twse_pl.select(standard_columns)
        dfs.append(twse_pl)

    # 隨機延遲
    random_sleep(0.1, 0.3)

    # 獲取 TPEX 資料
    tpex_df = fetch_tpex_daily(date)
    if tpex_df is not None and not tpex_df.empty:
        tpex_pl = pl.from_pandas(tpex_df)
        # 確保列順序一致
        tpex_pl = tpex_pl.select(standard_columns)
        dfs.append(tpex_pl)

    if not dfs:
        logger.warning(f"{date} 無日行情資料（可能是休市日）")
        return True  # 休市日視為成功

    # 合併資料
    combined_df = pl.concat(dfs, how='vertical')

    # 過濾普通股（1-9開頭且4位數）
    combined_df = combined_df.filter(
        pl.col('stock_id').map_elements(is_common_stock, return_dtype=pl.Boolean)
    )

    if combined_df.is_empty():
        logger.warning(f"{date} 無普通股資料")
        return True

    # 獲取處置股標記
    disposition_stocks = fetch_disposition_stocks(date)
    random_sleep(0.1, 0.3)

    # 新增處置股欄位
    disposition_list = list(disposition_stocks)
    combined_df = combined_df.with_columns(
        pl.col('stock_id').is_in(disposition_list).alias('is_disposition')
    )

    # 儲存為 Parquet（使用 snappy 壓縮）
    combined_df.write_parquet(output_file, compression='snappy')
    logger.info(f"{date} 日行情儲存完成，共 {len(combined_df)} 筆普通股 -> {output_file.name}")

    return True


def fetch_and_save_institutional(date: str) -> bool:
    """
    獲取並儲存法人買賣超資料（只保存普通股，使用 Parquet 格式）

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        是否成功
    """
    output_file = INSTITUTIONAL_DIR / f'{date}.parquet'

    # 如果已經存在就跳過
    if output_file.exists():
        logger.debug(f"{date} 法人資料已存在，跳過")
        return True

    dfs = []

    # 定義標準列（兩個市場的共同欄位）
    standard_columns = [
        'stock_id', 'stock_name',
        'foreign_buy', 'foreign_sell', 'foreign_net',
        'trust_buy', 'trust_sell', 'trust_net',
        'dealer_net', 'total_net',
        'date', 'market'
    ]

    # 獲取 TWSE 法人資料
    twse_df = fetch_twse_data(date)
    if twse_df is not None and not twse_df.empty:
        twse_pl = pl.from_pandas(twse_df)
        # 選擇標準列
        twse_pl = twse_pl.select(standard_columns)
        dfs.append(twse_pl)

    # 隨機延遲
    random_sleep(0.1, 0.3)

    # 獲取 TPEX 法人資料
    tpex_df = fetch_tpex_data(date)
    if tpex_df is not None and not tpex_df.empty:
        tpex_pl = pl.from_pandas(tpex_df)
        # 選擇標準列
        tpex_pl = tpex_pl.select(standard_columns)
        dfs.append(tpex_pl)

    if not dfs:
        logger.warning(f"{date} 無法人資料（可能是休市日）")
        return True

    # 合併資料
    combined_df = pl.concat(dfs, how='vertical')

    # 過濾普通股（1-9開頭且4位數）
    combined_df = combined_df.filter(
        pl.col('stock_id').map_elements(is_common_stock, return_dtype=pl.Boolean)
    )

    if combined_df.is_empty():
        logger.warning(f"{date} 無普通股法人資料")
        return True

    # 儲存為 Parquet（使用 snappy 壓縮）
    combined_df.write_parquet(output_file, compression='snappy')
    logger.info(f"{date} 法人資料儲存完成，共 {len(combined_df)} 筆普通股 -> {output_file.name}")

    return True


def backfill_date(date: str) -> bool:
    """
    回補單一日期的所有資料

    Args:
        date: 日期 YYYY-MM-DD

    Returns:
        是否成功
    """
    logger.info(f"========== 處理 {date} ==========")

    success = True

    # 獲取日行情
    if not fetch_and_save_daily_quotes(date):
        success = False

    # 隨機延遲
    random_sleep(0.1, 0.3)

    # 獲取法人買賣超
    if not fetch_and_save_institutional(date):
        success = False

    return success


def get_dates_to_process(start_date: str, end_date: str, checkpoint: dict) -> List[str]:
    """
    獲取需要處理的日期列表

    Args:
        start_date: 開始日期
        end_date: 結束日期
        checkpoint: 檢查點資料

    Returns:
        需要處理的日期列表
    """
    # 生成所有交易日
    all_dates = get_trading_days(start_date, end_date)

    # 排除已完成的日期
    completed = set(checkpoint.get('completed_dates', []))
    dates = [d for d in all_dates if d not in completed]

    # 如果有 last_date，從 last_date 之後開始
    last_date = checkpoint.get('last_date')
    if last_date:
        dates = [d for d in dates if d > last_date]

    return dates


def main():
    """主程式"""
    parser = argparse.ArgumentParser(description='台股歷史資料回補程式')
    parser.add_argument('--start', type=str, default='2001-01-01',
                        help='開始日期 (預設: 2001-01-01)')
    parser.add_argument('--end', type=str, default='2025-12-26',
                        help='結束日期 (預設: 2025-12-26)')
    parser.add_argument('--reset', action='store_true',
                        help='重置檢查點，從頭開始')
    parser.add_argument('--delay', type=float, default=5.0,
                        help='每日處理間隔秒數 (預設: 5)')
    parser.add_argument('--daily-limit', type=int, default=0,
                        help='每日處理上限，0 表示無限制')
    args = parser.parse_args()

    # 建立目錄
    setup_directories()

    # 載入或重置檢查點
    if args.reset:
        checkpoint = {
            'last_date': None,
            'completed_dates': [],
            'failed_dates': [],
        }
        save_checkpoint(checkpoint)
        logger.info("已重置檢查點")
    else:
        checkpoint = load_checkpoint()

    # 獲取需要處理的日期
    dates = get_dates_to_process(args.start, args.end, checkpoint)

    if not dates:
        logger.info("沒有需要處理的日期")
        return

    logger.info(f"共需處理 {len(dates)} 個交易日")
    logger.info(f"日期範圍：{dates[0]} ~ {dates[-1]}")

    # 處理計數
    processed_count = 0
    success_count = 0
    failed_count = 0

    try:
        for date in dates:
            # 檢查每日限制
            if args.daily_limit > 0 and processed_count >= args.daily_limit:
                logger.info(f"達到每日處理上限 ({args.daily_limit})")
                break

            # 處理日期
            try:
                if backfill_date(date):
                    checkpoint['completed_dates'].append(date)
                    success_count += 1
                else:
                    checkpoint['failed_dates'].append(date)
                    failed_count += 1

                checkpoint['last_date'] = date
                processed_count += 1

                # 定期儲存檢查點
                if processed_count % 10 == 0:
                    save_checkpoint(checkpoint)
                    logger.info(f"進度：已處理 {processed_count} 天，成功 {success_count}，失敗 {failed_count}")

            except KeyboardInterrupt:
                logger.info("收到中斷信號，正在儲存檢查點...")
                raise
            except Exception as e:
                logger.error(f"處理 {date} 時發生錯誤: {e}")
                checkpoint['failed_dates'].append(date)
                failed_count += 1

            # 延遲以避免被偵測（每日爬取間隔 + 隨機延遲）
            delay = args.delay + random.uniform(0.5, 2)
            logger.debug(f"等待 {delay:.1f} 秒...")
            time.sleep(delay)

    except KeyboardInterrupt:
        logger.info("使用者中斷")
    finally:
        # 儲存最終檢查點
        save_checkpoint(checkpoint)
        logger.info("=" * 50)
        logger.info("回補程式結束")
        logger.info(f"總共處理：{processed_count} 天")
        logger.info(f"成功：{success_count} 天")
        logger.info(f"失敗：{failed_count} 天")
        logger.info("=" * 50)


if __name__ == '__main__':
    main()
