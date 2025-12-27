"""
Phase 1: 基礎統計分析 (Baseline)
計算「開盤做空、收盤回補」策略的全市場統計
只使用 Train 數據 (2023-01-02 ~ 2024-09-30)
"""
import polars as pl
from pathlib import Path
import json
import logging
from datetime import datetime
import numpy as np

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

DATA_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/raw')
DAILY_DIR = DATA_DIR / 'daily_quotes_parquet'
REPORT_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/reports')
REPORT_DIR.mkdir(exist_ok=True)

TRAIN_START = '2023-01-02'
TRAIN_END = '2024-09-30'
TRANSACTION_COST = 0.00207  # 0.207% 手續費 + 交易稅

def load_train_data():
    """載入 Train 期間的所有日行情數據"""
    daily_dates = sorted([f.stem for f in DAILY_DIR.glob('*.parquet')])
    train_dates = [d for d in daily_dates if TRAIN_START <= d <= TRAIN_END]

    logger.info(f"載入 {len(train_dates)} 個交易日的數據")

    dfs = []
    for date in train_dates:
        df = pl.read_parquet(DAILY_DIR / f'{date}.parquet')
        dfs.append(df)

    combined = pl.concat(dfs)
    logger.info(f"總共 {len(combined)} 筆交易")
    return combined

def calculate_short_returns(df):
    """計算做空報酬"""
    # 過濾掉沒有 open_price 或 close_price 的記錄
    df = df.filter((pl.col('open_price') > 0) & (pl.col('close_price') > 0))

    return df.with_columns([
        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price'))
        .alias('gross_return'),

        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price') - TRANSACTION_COST)
        .alias('net_return')
    ])

def overall_statistics(df):
    """全市場統計"""
    logger.info("\n[全市場統計]")

    # 使用 Polars 計算，避免 NaN
    stats_df = df.select([
        pl.col('gross_return').mean().alias('gross_mean'),
        pl.col('gross_return').std().alias('gross_std'),
        pl.col('gross_return').median().alias('gross_median'),
        pl.col('gross_return').min().alias('gross_min'),
        pl.col('gross_return').max().alias('gross_max'),
        pl.col('net_return').mean().alias('net_mean'),
        pl.col('net_return').std().alias('net_std'),
        pl.col('net_return').median().alias('net_median'),
        pl.col('net_return').min().alias('net_min'),
        pl.col('net_return').max().alias('net_max'),
        ((pl.col('gross_return') > 0).sum() / pl.len()).alias('gross_win_rate'),
        ((pl.col('net_return') > 0).sum() / pl.len()).alias('net_win_rate'),
    ])

    row = stats_df.row(0)

    stats = {
        'total_trades': len(df),
        'total_days': df.select(pl.col('date').unique()).shape[0],
        'total_stocks': df.select(pl.col('stock_id').unique()).shape[0],

        'gross_return': {
            'mean': float(row[0]),
            'std': float(row[1]),
            'median': float(row[2]),
            'min': float(row[3]),
            'max': float(row[4]),
        },

        'net_return': {
            'mean': float(row[5]),
            'std': float(row[6]),
            'median': float(row[7]),
            'min': float(row[8]),
            'max': float(row[9]),
        },

        'win_rate': {
            'gross': float(row[10]),
            'net': float(row[11]),
        },
    }

    # 計算 profit factor
    gross_win_sum = df.filter(pl.col('gross_return') > 0).select(pl.col('gross_return').sum()).item()
    gross_loss_sum = df.filter(pl.col('gross_return') < 0).select(pl.col('gross_return').sum()).item()
    net_win_sum = df.filter(pl.col('net_return') > 0).select(pl.col('net_return').sum()).item()
    net_loss_sum = df.filter(pl.col('net_return') < 0).select(pl.col('net_return').sum()).item()

    if gross_loss_sum != 0:
        stats['profit_factor'] = {
            'gross': float(gross_win_sum / abs(gross_loss_sum)),
            'net': float(net_win_sum / abs(net_loss_sum)) if net_loss_sum != 0 else 0,
        }

    logger.info(f"總交易筆數：{stats['total_trades']}")
    logger.info(f"交易日數：{stats['total_days']}")
    logger.info(f"不同股票數：{stats['total_stocks']}")
    logger.info(f"Gross 平均報酬：{stats['gross_return']['mean']:.4%}")
    logger.info(f"Net 平均報酬：{stats['net_return']['mean']:.4%}")
    logger.info(f"Net 勝率：{stats['win_rate']['net']:.2%}")

    return stats

def by_market_statistics(df):
    """按市場別統計"""
    logger.info("\n[按市場別統計]")

    result = {}
    for market in ['TWSE', 'TPEX']:
        market_df = df.filter(pl.col('market') == market)
        if len(market_df) == 0:
            continue

        gross_ret = market_df['gross_return'].to_numpy()
        net_ret = market_df['net_return'].to_numpy()

        result[market] = {
            'trades': len(market_df),
            'stocks': market_df.select(pl.col('stock_id').unique()).shape[0],
            'net_return_mean': float(np.mean(net_ret)),
            'net_return_std': float(np.std(net_ret)),
            'win_rate': float((net_ret > 0).sum() / len(net_ret)),
        }

        logger.info(f"{market}: {len(market_df)} 筆交易，{result[market]['stocks']} 支股票，"
                   f"平均報酬 {result[market]['net_return_mean']:.4%}，勝率 {result[market]['win_rate']:.2%}")

    return result

def by_year_statistics(df):
    """按年度統計"""
    logger.info("\n[按年度統計]")

    result = {}
    df_with_year = df.with_columns(
        pl.col('date').str.slice(0, 4).alias('year')
    )

    for year in ['2023', '2024']:
        year_df = df_with_year.filter(pl.col('year') == year)
        if len(year_df) == 0:
            continue

        net_ret = year_df['net_return'].to_numpy()
        result[year] = {
            'trades': len(year_df),
            'net_return_mean': float(np.mean(net_ret)),
            'net_return_std': float(np.std(net_ret)),
            'win_rate': float((net_ret > 0).sum() / len(net_ret)),
            'sharpe': float(np.mean(net_ret) / np.std(net_ret) * np.sqrt(252)) if np.std(net_ret) > 0 else 0,
        }

        logger.info(f"{year}: 平均報酬 {result[year]['net_return_mean']:.4%}，"
                   f"勝率 {result[year]['win_rate']:.2%}，Sharpe {result[year]['sharpe']:.2f}")

    return result

def by_month_statistics(df):
    """按月度統計"""
    logger.info("\n[按月度統計]")

    result = {}
    df_with_month = df.with_columns(
        pl.col('date').str.slice(5, 2).alias('month')
    )

    for month in range(1, 13):
        month_str = f'{month:02d}'
        month_df = df_with_month.filter(pl.col('month') == month_str)
        if len(month_df) == 0:
            continue

        net_ret = month_df['net_return'].to_numpy()
        result[month_str] = {
            'trades': len(month_df),
            'net_return_mean': float(np.mean(net_ret)),
            'win_rate': float((net_ret > 0).sum() / len(net_ret)) if len(net_ret) > 0 else 0,
        }

    return result

def by_weekday_statistics(df):
    """按星期統計"""
    logger.info("\n[按星期統計]")

    result = {}
    df_with_weekday = df.with_columns(
        pl.col('date').str.to_date().cast(pl.Date).dt.weekday().alias('weekday')
    )

    weekday_names = {1: 'Monday', 2: 'Tuesday', 3: 'Wednesday', 4: 'Thursday', 5: 'Friday'}

    for weekday in range(1, 6):
        weekday_df = df_with_weekday.filter(pl.col('weekday') == weekday)
        if len(weekday_df) == 0:
            continue

        net_ret = weekday_df['net_return'].to_numpy()
        result[weekday_names[weekday]] = {
            'trades': len(weekday_df),
            'net_return_mean': float(np.mean(net_ret)),
            'win_rate': float((net_ret > 0).sum() / len(net_ret)),
        }

    return result

def main():
    """主程式"""
    logger.info("=" * 60)
    logger.info("Phase 1: 基礎統計分析 (Baseline)")
    logger.info(f"Train 期間：{TRAIN_START} ~ {TRAIN_END}")
    logger.info("=" * 60)

    # 載入數據
    df = load_train_data()
    df = calculate_short_returns(df)

    report = {
        'period': {'start': TRAIN_START, 'end': TRAIN_END},
        'transaction_cost': TRANSACTION_COST,
        'overall': overall_statistics(df),
        'by_market': by_market_statistics(df),
        'by_year': by_year_statistics(df),
        'by_month': by_month_statistics(df),
        'by_weekday': by_weekday_statistics(df),
    }

    # 保存報告
    report_file = REPORT_DIR / 'phase1_baseline_statistics.json'
    with open(report_file, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    logger.info(f"\n報告已保存：{report_file}")

    # 關鍵結論
    logger.info("\n" + "=" * 60)
    logger.info("關鍵結論")
    logger.info("=" * 60)

    net_mean = report['overall']['net_return']['mean']
    net_std = report['overall']['net_return']['std']
    win_rate = report['overall']['win_rate']['net']

    sharpe = (net_mean / net_std * np.sqrt(252)) if net_std > 0 else 0

    logger.info(f"淨報酬均值：{net_mean:.4%}")
    logger.info(f"淨報酬標準差：{net_std:.4%}")
    logger.info(f"勝率：{win_rate:.2%}")
    logger.info(f"年化 Sharpe Ratio：{sharpe:.2f}")

    if net_mean < -TRANSACTION_COST:
        logger.warning("⚠️  警告：平均報酬低於交易成本，策略基本不可行")
    else:
        logger.info("✓ 策略有基本可行性")

    return report

if __name__ == '__main__':
    main()
