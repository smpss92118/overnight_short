#!/usr/bin/env python3
"""
每日自動化 Pipeline：爬蟲 + 計算 + 統計 + 回測
在收盤後執行，生成隔天做空清單

用法：
    # 手動執行
    python daily_pipeline.py --date 2025-12-27

    # 加入 crontab（每天收盤後，例如 15:30）
    30 15 * * 1-5 cd /Users/sony/ml_stock/dilsy_short && python daily_pipeline.py

輸出：
    - data/daily_short_signals/{date}.json （當天做空信號）
    - logs/daily_pipeline.log （執行日誌）
"""

import sys
import json
import logging
import argparse
from pathlib import Path
from datetime import datetime, timedelta
import numpy as np
import polars as pl

# 添加 src 到路径
sys.path.insert(0, str(Path(__file__).parent / 'src'))

# 导入爬蟲
from crawlers.twse import fetch_daily_quotes as fetch_twse_quotes
from crawlers.tpex import fetch_daily_quotes as fetch_tpex_quotes
from crawlers.institutional import fetch_all_institutional

# ============ 配置 ============
DATA_DIR = Path(__file__).parent / 'data'
RAW_DIR = DATA_DIR / 'raw'
DAILY_DIR = RAW_DIR / 'daily_quotes_parquet'
INST_DIR = RAW_DIR / 'institutional_parquet'
REPORTS_DIR = DATA_DIR / 'reports'
SIGNALS_DIR = DATA_DIR / 'daily_short_signals'
LOGS_DIR = Path(__file__).parent / 'logs'

DAILY_DIR.mkdir(parents=True, exist_ok=True)
INST_DIR.mkdir(parents=True, exist_ok=True)
SIGNALS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# 配置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOGS_DIR / 'daily_pipeline.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ============ 常數 ============
TRANSACTION_COST = 0.00207
PREV_RETURN_THRESHOLD = -0.01  # 前日報酬 < -1%
MIN_WEIGHTED_SHARPE = 1.5  # 最小加權 Sharpe 評分（修正後數據，閾值降低）
MAX_POSITIONS = 50  # 每日最多持倉數（初篩）

# Phase 5 精選設定
ELITE_TOP_N = 5  # 精選股票數量
ELITE_WEIGHTS = {  # 多因子權重（方案 B）
    'prev_return': 0.4,
    'sharpe': 0.3,
    'momentum': 0.2,
    'liquidity': 0.1,
}

# Train 期間計算的股票評分（從 JSON 讀取）
STOCK_SHARPE_FILE = REPORTS_DIR / 'train_stock_sharpe_scores.json'


def load_stock_sharpe_scores():
    """載入 Train 期間計算的股票 Sharpe 評分

    注意：會過濾掉勝率 >= 90% 的股票（可能是數據異常）
    """
    if not STOCK_SHARPE_FILE.exists():
        logger.error(f"找不到股票評分文件：{STOCK_SHARPE_FILE}")
        logger.info("需要先執行 backtest_enhanced.py 計算股票評分")
        return {}

    with open(STOCK_SHARPE_FILE, 'r', encoding='utf-8') as f:
        stock_list = json.load(f)

    # 過濾數據異常的股票：勝率 >= 90% 可能是暫停交易或價格不動的股票
    filtered_list = [
        item for item in stock_list
        if item.get('win_rate', 0) < 0.90
    ]

    # 轉為字典：{stock_id: weighted_sharpe}
    stock_sharpe_dict = {
        item['stock_id']: item.get('weighted_sharpe', 0)
        for item in filtered_list
    }

    logger.info(f"已載入 {len(stock_sharpe_dict)} 支股票的 Sharpe 評分（過濾掉勝率>=90%的異常股票）")
    return stock_sharpe_dict


def fetch_and_save_daily_data(date_str: str):
    """爬蟲：獲取當日數據並保存"""
    logger.info(f"[爬蟲] 開始爬取 {date_str} 的數據")

    try:
        # 爬取 TWSE
        logger.info("  爬取 TWSE 日行情...")
        twse_df = fetch_twse_quotes(date_str)
        if twse_df is None or len(twse_df) == 0:
            logger.warning(f"  TWSE 無數據（可能是假日或交易所未開市）")
            twse_df = None
        else:
            logger.info(f"  TWSE 取得 {len(twse_df)} 筆")

        # 爬取 TPEX
        logger.info("  爬取 TPEX 日行情...")
        tpex_df = fetch_tpex_quotes(date_str)
        if tpex_df is None or len(tpex_df) == 0:
            logger.warning(f"  TPEX 無數據")
            tpex_df = None
        else:
            logger.info(f"  TPEX 取得 {len(tpex_df)} 筆")

        # 合併 TWSE + TPEX
        if twse_df is not None and tpex_df is not None:
            twse_pl = pl.from_pandas(twse_df)
            tpex_pl = pl.from_pandas(tpex_df)

            # 標準化列順序（TWSE 和 TPEX 可能列順序不同）
            standard_columns = [
                'stock_id', 'stock_name', 'trade_volume', 'trade_value',
                'open_price', 'high_price', 'low_price', 'close_price',
                'change', 'transaction', 'avg_price', 'date', 'market'
            ]

            # 只保留共同列
            common_cols = [col for col in standard_columns if col in twse_pl.columns and col in tpex_pl.columns]
            twse_pl = twse_pl.select(common_cols)
            tpex_pl = tpex_pl.select(common_cols)

            combined_df = twse_pl.vstack(tpex_pl)
        elif twse_df is not None:
            combined_df = pl.from_pandas(twse_df)
        elif tpex_df is not None:
            combined_df = pl.from_pandas(tpex_df)
        else:
            logger.error(f"無法獲取 {date_str} 的任何市場數據")
            return None, None

        # 保存為 Parquet
        daily_file = DAILY_DIR / f'{date_str}.parquet'
        combined_df.write_parquet(daily_file)
        logger.info(f"✓ 日行情已保存：{daily_file} ({len(combined_df)} 筆)")

        # 爬取法人數據
        logger.info("  爬取法人籌碼數據...")
        inst_df = fetch_all_institutional(date_str)
        if inst_df is None or len(inst_df) == 0:
            logger.warning(f"  法人數據無結果")
            inst_file = None
        else:
            inst_file = INST_DIR / f'{date_str}.parquet'
            pl.from_pandas(inst_df).write_parquet(inst_file)
            logger.info(f"✓ 法人數據已保存：{inst_file} ({len(inst_df)} 筆)")

        return combined_df, inst_df if inst_df is not None else None

    except Exception as e:
        logger.error(f"爬蟲失敗：{e}", exc_info=True)
        return None, None


def calculate_prev_return(today_df, yesterday_df):
    """計算前日報酬 (prev_return)

    前日報酬 = (昨日收盤 - 昨日開盤) / 昨日開盤
    """
    if yesterday_df is None:
        logger.warning("無昨日數據，無法計算 prev_return")
        return today_df

    # 計算昨日報酬
    yesterday = yesterday_df.with_columns([
        ((pl.col('close_price') - pl.col('open_price')) / pl.col('open_price'))
        .alias('prev_return')
    ]).select(['stock_id', 'prev_return'])

    # Join 到今日數據
    today_with_prev = today_df.join(yesterday, on='stock_id', how='left')

    logger.info(f"✓ 已計算 prev_return")
    return today_with_prev


def select_elite_stocks(signals: list, top_n: int = 5) -> list:
    """Phase 5 精選策略：多因子加權評分（方案 B）

    綜合評分 = w1 × prev_return_rank + w2 × sharpe_rank + w3 × momentum_rank + w4 × liquidity_rank
    分數越低越好（排名越前面）

    Args:
        signals: 初篩後的信號列表
        top_n: 精選數量

    Returns:
        精選後的股票列表
    """
    if len(signals) <= top_n:
        return signals

    n = len(signals)

    # 計算各因子排名
    # prev_return: 越低越好（做空），排名 1 = 最低
    sorted_by_prev = sorted(signals, key=lambda x: x['prev_return'])
    for rank, sig in enumerate(sorted_by_prev, 1):
        sig['prev_return_rank'] = rank

    # weighted_sharpe: 越高越好（歷史表現好）
    sorted_by_sharpe = sorted(signals, key=lambda x: x['weighted_sharpe'], reverse=True)
    for rank, sig in enumerate(sorted_by_sharpe, 1):
        sig['sharpe_rank'] = rank

    # momentum_strength: 越高越好（動量強度 = |prev_return|）
    sorted_by_momentum = sorted(signals, key=lambda x: abs(x['prev_return']), reverse=True)
    for rank, sig in enumerate(sorted_by_momentum, 1):
        sig['momentum_rank'] = rank

    # liquidity: 越高越好（trade_value）
    # 如果沒有 trade_value，使用 open_price * 假設成交量作為近似
    for sig in signals:
        sig['liquidity'] = sig.get('trade_value', sig['open_price'] * 1000000)
    sorted_by_liquidity = sorted(signals, key=lambda x: x['liquidity'], reverse=True)
    for rank, sig in enumerate(sorted_by_liquidity, 1):
        sig['liquidity_rank'] = rank

    # 計算綜合評分
    w = ELITE_WEIGHTS
    for sig in signals:
        sig['elite_score'] = (
            w['prev_return'] * sig['prev_return_rank'] +
            w['sharpe'] * sig['sharpe_rank'] +
            w['momentum'] * sig['momentum_rank'] +
            w['liquidity'] * sig['liquidity_rank']
        )

    # 按綜合評分排序（越低越好）
    sorted_by_score = sorted(signals, key=lambda x: x['elite_score'])

    return sorted_by_score[:top_n]


def generate_short_signals(today_df, stock_sharpe_dict):
    """生成做空信號

    篩選條件：
    1. 前日報酬 < -1% （prev_return < -0.01）
    2. 加權 Sharpe >= 2.0
    3. 排序：按 prev_return 從最低到最高（最看空優先）
    4. 限制：最多 50 支
    5. Phase 5 精選：從 50 支中選出 Top 5（多因子評分）
    """
    logger.info(f"[信號生成] 篩選做空目標")

    # 過濾有效數據
    valid_df = today_df.filter(pl.col('prev_return').is_not_null())

    # 篩選條件 1：prev_return < -1%
    signal_df = valid_df.filter(pl.col('prev_return') < PREV_RETURN_THRESHOLD)
    logger.info(f"  滿足 prev_return < {PREV_RETURN_THRESHOLD*100}% 的股票：{len(signal_df)} 支")

    # 篩選條件 2：加權 Sharpe >= 2.0
    filtered = []
    for row in signal_df.iter_rows(named=True):
        stock_id = row['stock_id']
        weighted_sharpe = stock_sharpe_dict.get(stock_id, 0)

        if weighted_sharpe >= MIN_WEIGHTED_SHARPE:
            filtered.append({
                'stock_id': stock_id,
                'stock_name': row.get('stock_name', ''),
                'prev_return': row['prev_return'],
                'open_price': row['open_price'],
                'close_price': row['close_price'],
                'trade_value': row.get('trade_value', 0),
                'weighted_sharpe': weighted_sharpe,
                'intraday_return': (row['close_price'] - row['open_price']) / row['open_price'],
            })

    logger.info(f"  滿足 weighted_sharpe >= {MIN_WEIGHTED_SHARPE} 的股票：{len(filtered)} 支")

    # 排序：按 prev_return 升序（最低優先）
    filtered = sorted(filtered, key=lambda x: x['prev_return'])

    # 限制：最多 MAX_POSITIONS 支（初篩）
    initial_signals = filtered[:MAX_POSITIONS]
    logger.info(f"  初篩做空清單：{len(initial_signals)} 支")

    # ============ Phase 5 精選 ============
    elite_signals = select_elite_stocks(initial_signals, top_n=ELITE_TOP_N)
    logger.info(f"✓ 精選做空清單（Top {ELITE_TOP_N}）：{len(elite_signals)} 支")

    return elite_signals, initial_signals  # 返回精選和初篩兩個清單


def save_signals(date_str: str, elite_signals: list, all_signals: list):
    """保存做空信號到 JSON（包含精選和完整清單）"""
    output_file = SIGNALS_DIR / f'{date_str}.json'

    signal_data = {
        'date': date_str,
        'generated_at': datetime.now().isoformat(),
        'strategy': {
            'name': 'Phase 5 精選做空策略（多因子評分）',
            'parameters': {
                'prev_return_threshold': PREV_RETURN_THRESHOLD,
                'min_weighted_sharpe': MIN_WEIGHTED_SHARPE,
                'max_positions': MAX_POSITIONS,
                'elite_top_n': ELITE_TOP_N,
                'elite_weights': ELITE_WEIGHTS,
            },
        },
        # 精選清單（主要使用）
        'elite_signals': elite_signals,
        'elite_count': len(elite_signals),
        # 完整清單（參考用）
        'all_signals': all_signals,
        'all_count': len(all_signals),
    }

    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(signal_data, f, ensure_ascii=False, indent=2)

    logger.info(f"✓ 信號已保存：{output_file}")
    return output_file


def print_signal_summary(elite_signals: list, all_signals: list):
    """打印做空清單總結"""
    if not elite_signals:
        logger.warning("無做空信號！")
        return

    logger.info("\n" + "=" * 90)
    logger.info("隔日做空清單（Phase 5 精選策略）")
    logger.info("=" * 90)

    # 精選清單
    logger.info(f"\n★ 精選 Top {len(elite_signals)} 支（推薦交易）：\n")
    logger.info(f"{'排序':<4} {'股票代號':<10} {'股票名稱':<12} {'前日報酬':<12} {'Sharpe':<10} {'評分':<8} {'今日開盤':<10}")
    logger.info("-" * 90)

    for idx, sig in enumerate(elite_signals, 1):
        logger.info(f"{idx:<4} {sig['stock_id']:<10} {sig['stock_name']:<12} "
                   f"{sig['prev_return']*100:>10.2f}% {sig['weighted_sharpe']:>8.2f} "
                   f"{sig.get('elite_score', 0):>6.2f} {sig['open_price']:>10.2f}")

    # 資金配置
    per_stock = 1000000 // len(elite_signals)
    logger.info("\n" + "-" * 90)
    logger.info(f"資金配置：100萬 / {len(elite_signals)} 支 = {per_stock:,} 元/支")
    logger.info("進場策略：開盤做空")
    logger.info("出場策略：收盤回補（或漲停隔日開盤回補）")

    # 備選清單
    if len(all_signals) > len(elite_signals):
        logger.info(f"\n備選清單（{len(all_signals) - len(elite_signals)} 支，僅供參考）：")
        elite_ids = {s['stock_id'] for s in elite_signals}
        backup = [s for s in all_signals if s['stock_id'] not in elite_ids][:10]
        for sig in backup:
            logger.info(f"  {sig['stock_id']} {sig['stock_name']:<12} prev_return={sig['prev_return']*100:.2f}%")

    logger.info("=" * 90 + "\n")


def get_yesterday_date(today_str: str):
    """獲取昨日日期（排除假日）"""
    today = datetime.strptime(today_str, '%Y-%m-%d')

    # 往前查找最近的交易日
    for days_back in range(1, 10):
        yesterday = today - timedelta(days=days_back)
        yesterday_str = yesterday.strftime('%Y-%m-%d')
        yesterday_file = DAILY_DIR / f'{yesterday_str}.parquet'

        if yesterday_file.exists():
            return yesterday_str

    logger.warning(f"找不到昨日交易數據")
    return None


def main(date_str: str = None, skip_crawl: bool = False):
    """主程式

    Args:
        date_str: 執行日期 (YYYY-MM-DD)，默認為今天
        skip_crawl: 跳過爬蟲，直接讀取現有的 parquet 數據
    """
    if date_str is None:
        # 如果未指定日期，使用今天
        date_str = datetime.now().strftime('%Y-%m-%d')

    logger.info("=" * 90)
    logger.info(f"每日做空信號生成 Pipeline - {date_str}")
    if skip_crawl:
        logger.info("模式：跳過爬蟲，使用現有數據")
    logger.info("=" * 90)

    # ============ 驗證日期是否為交易日 ============
    date_obj = datetime.strptime(date_str, '%Y-%m-%d')
    weekday = date_obj.weekday()  # 0=Monday, 5=Saturday, 6=Sunday

    # 只有在進行爬蟲時才檢查週末
    if not skip_crawl and weekday >= 5:  # Saturday or Sunday
        day_names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
        logger.error(f"❌ 無法執行：{date_str} 是 {day_names[weekday]}，非交易日")
        logger.info("提示：Pipeline 只應在交易日（Monday-Friday）執行")
        logger.info("      如需使用現有數據生成清單，使用 --skip-crawl 參數")
        return

    # ============ Step 1: 爬蟲 或 讀取現有數據 ============
    if skip_crawl:
        logger.info("\n[Step 1/4] 讀取現有數據（跳過爬蟲）")
        daily_file = DAILY_DIR / f'{date_str}.parquet'

        if not daily_file.exists():
            logger.error(f"找不到 {date_str} 的 parquet 數據：{daily_file}")
            logger.info("可用的數據日期：")
            if DAILY_DIR.exists():
                for f in sorted(DAILY_DIR.glob('*.parquet'))[-5:]:
                    logger.info(f"  - {f.stem}")
            return

        today_df = pl.read_parquet(daily_file)
        logger.info(f"✓ 已讀取現有數據：{daily_file} ({len(today_df)} 筆)")
        inst_df = None
    else:
        logger.info("\n[Step 1/4] 爬蟲")
        today_df, inst_df = fetch_and_save_daily_data(date_str)

        if today_df is None:
            logger.error(f"無法獲取 {date_str} 的數據，程式終止")
            return

    # 轉換為 Polars DataFrame
    if not isinstance(today_df, pl.DataFrame):
        import pandas as pd
        if isinstance(today_df, pd.DataFrame):
            today_df = pl.from_pandas(today_df)

    # ============ 驗證返回的數據日期 ============
    # 檢查爬蟲是否返回了正確日期的數據
    if 'date' in today_df.columns:
        unique_dates = today_df.select('date').unique().to_series().to_list()
        if len(unique_dates) == 1 and unique_dates[0] != date_str:
            logger.warning(f"⚠️  爬蟲返回的日期不符：要求 {date_str}，但獲得 {unique_dates[0]}")
            logger.warning(f"這可能是 API 返回了「最新可用數據」而非指定日期的數據")
        elif len(unique_dates) > 1:
            logger.warning(f"⚠️  爬蟲返回多個日期的數據：{unique_dates}")

    # ============ Step 2: 計算前日報酬 ============
    logger.info("\n[Step 2/4] 計算因子")
    yesterday_str = get_yesterday_date(date_str)
    if yesterday_str:
        yesterday_file = DAILY_DIR / f'{yesterday_str}.parquet'
        yesterday_df = pl.read_parquet(yesterday_file)
        today_df = calculate_prev_return(today_df, yesterday_df)
    else:
        logger.warning("無昨日數據，無法計算 prev_return")
        today_df = today_df.with_columns(pl.lit(None).alias('prev_return'))

    # ============ Step 3: 載入股票評分 ============
    logger.info("\n[Step 3/4] 載入股票評分")
    stock_sharpe_dict = load_stock_sharpe_scores()
    if not stock_sharpe_dict:
        logger.error("股票評分字典為空，程式終止")
        return

    # ============ Step 4: 生成信號 ============
    logger.info("\n[Step 4/4] 生成信號")
    elite_signals, all_signals = generate_short_signals(today_df, stock_sharpe_dict)

    # ============ 保存和輸出 ============
    output_file = save_signals(date_str, elite_signals, all_signals)
    print_signal_summary(elite_signals, all_signals)

    logger.info(f"✓ Pipeline 執行完成！")
    logger.info(f"  精選清單：{len(elite_signals)} 支")
    logger.info(f"  完整清單：{len(all_signals)} 支")
    logger.info(f"  輸出檔案：{output_file}")

    return {
        'date': date_str,
        'elite_count': len(elite_signals),
        'all_count': len(all_signals),
        'output_file': str(output_file),
        'elite_signals': elite_signals,
        'all_signals': all_signals,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='每日做空信號生成 Pipeline'
    )
    parser.add_argument(
        '--date',
        type=str,
        default=None,
        help='執行日期 (YYYY-MM-DD)，默認為今天'
    )
    parser.add_argument(
        '--skip-crawl',
        action='store_true',
        help='跳過爬蟲，直接使用現有的 parquet 數據（用於週末重新生成清單）'
    )

    args = parser.parse_args()
    result = main(args.date, skip_crawl=args.skip_crawl)

    if result is None:
        sys.exit(1)
