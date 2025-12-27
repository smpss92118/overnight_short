"""
Phase 3-4: 策略開發、優化與績效評估
基於 prev_return 因子的當沖做空策略回測
"""
import polars as pl
from pathlib import Path
import json
import logging
import numpy as np
from datetime import datetime

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

DATA_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/raw')
DAILY_DIR = DATA_DIR / 'daily_quotes_parquet'
REPORT_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/reports')
REPORT_DIR.mkdir(exist_ok=True)

TRAIN_START = '2023-01-02'
TRAIN_END = '2024-09-30'
VAL_START = '2024-10-01'
VAL_END = '2025-12-26'

TRANSACTION_COST = 0.00207

def load_data(start_date, end_date):
    """載入數據"""
    daily_dates = sorted([f.stem for f in DAILY_DIR.glob('*.parquet')])
    dates = [d for d in daily_dates if start_date <= d <= end_date]

    dfs = []
    for date in dates:
        df = pl.read_parquet(DAILY_DIR / f'{date}.parquet')
        dfs.append(df)

    combined = pl.concat(dfs)
    combined = combined.filter((pl.col('open_price') > 0) & (pl.col('close_price') > 0))
    return combined.sort(['stock_id', 'date'])

def calculate_prev_return(df):
    """計算前日報酬"""
    return df.with_columns([
        (pl.col('close_price').shift(1).over('stock_id') / pl.col('open_price').shift(1).over('stock_id') - 1)
        .alias('prev_return'),
    ]).filter(pl.col('prev_return').is_not_null())

def backtest_strategy(df, prev_return_threshold=-0.005, max_positions=20, initial_capital=1000000):
    """
    回測策略 - 處理漲停隔日回補

    參數：
    prev_return_threshold: 做空閾值（前日報酬 < 此值時做空）
    max_positions: 每日最多持股數
    initial_capital: 初始本金（默認 100 萬）

    邏輯：
    - 開盤做空：以開盤價進場
    - 當日漲停（漲幅 >= 10%）：保持頭寸到隔日開盤回補
    - 正常情況：收盤回補
    - 資金分配：平均分配給每支持股（100萬 / max_positions）
    """
    # 計算漲停狀態
    df = df.with_columns([
        ((pl.col('close_price') - pl.col('open_price')) / pl.col('open_price'))
        .alias('intraday_return'),
        (((pl.col('close_price') - pl.col('open_price')) / pl.col('open_price')) >= 0.098)
        .alias('is_limit_up'),  # 漲停狀態（>= 9.8%）
    ])

    # 篩選做空信號
    df = df.with_columns([
        (pl.col('prev_return') < prev_return_threshold).alias('signal'),
    ])

    # 按日期和股票追蹤每筆交易
    daily_stats = []
    held_positions = {}  # 記錄漲停後持有的頭寸：{date: {stock_id: {open_price, open_date}}}

    all_dates = sorted(df.select(pl.col('date').unique()).to_series().to_list())
    date_to_idx = {d: i for i, d in enumerate(all_dates)}

    for idx, date_val in enumerate(all_dates):
        day_df = df.filter(pl.col('date') == date_val)

        # 計算當日回報：新進場頭寸 + 前日漲停回補
        daily_pnl = []
        opened_positions = 0
        closed_positions = 0

        # 1. 回補前日漲停的頭寸
        prev_date = all_dates[idx - 1] if idx > 0 else None
        if prev_date and prev_date in held_positions:
            for stock_id, pos_info in held_positions[prev_date].items():
                # 用當日開盤價回補
                cover_price = day_df.filter(pl.col('stock_id') == stock_id)
                if len(cover_price) > 0:
                    cover_price_val = cover_price['open_price'][0]
                    open_price = pos_info['open_price']
                    pnl_pct = (open_price - cover_price_val) / open_price - TRANSACTION_COST
                    daily_pnl.append(pnl_pct)
                    closed_positions += 1

            # 清除前日持倉
            del held_positions[prev_date]

        # 2. 篩選有信號的股票（新進場）
        signals = day_df.filter(pl.col('signal'))

        # 排序並選擇最多 max_positions 支
        if len(signals) > max_positions:
            signals = signals.sort('prev_return').head(max_positions)

        # 3. 計算新進場頭寸的回報
        new_held = {}
        for row in signals.iter_rows(named=True):
            stock_id = row['stock_id']
            open_price = row['open_price']
            close_price = row['close_price']
            is_limit_up = row['is_limit_up']

            if is_limit_up:
                # 漲停：保持頭寸到隔日開盤
                if date_val not in held_positions:
                    held_positions[date_val] = {}
                held_positions[date_val][stock_id] = {'open_price': open_price, 'open_date': date_val}
            else:
                # 正常情況：當日收盤回補
                pnl_pct = (open_price - close_price) / open_price - TRANSACTION_COST
                daily_pnl.append(pnl_pct)
                closed_positions += 1

            opened_positions += 1

        # 計算該日統計
        if len(daily_pnl) > 0:
            daily_return = np.mean(daily_pnl)
            daily_win_rate = sum(1 for r in daily_pnl if r > 0) / len(daily_pnl)
            daily_count = len(daily_pnl)
        else:
            daily_return = 0
            daily_win_rate = 0
            daily_count = 0

        daily_stats.append({
            'date': date_val,
            'opened': opened_positions,  # 當日開倉數
            'closed': closed_positions,  # 當日回補數
            'count': daily_count,        # 當日實現損益的頭寸數
            'return': float(daily_return) if daily_return else 0,
            'win_rate': float(daily_win_rate) if daily_win_rate else 0,
            'held_overnight': len(new_held),  # 隔夜持倉數
        })

    # 最後一天清除所有剩餘頭寸（按隔日開盤價）
    last_date = all_dates[-1]
    if last_date in held_positions:
        next_idx = date_to_idx.get(last_date, len(all_dates) - 1) + 1
        if next_idx < len(all_dates):
            next_date = all_dates[next_idx]
            next_day_df = df.filter(pl.col('date') == next_date)
            for stock_id, pos_info in held_positions[last_date].items():
                cover_df = next_day_df.filter(pl.col('stock_id') == stock_id)
                if len(cover_df) > 0:
                    cover_price = cover_df['open_price'][0]
                    open_price = pos_info['open_price']
                    pnl_pct = (open_price - cover_price) / open_price - TRANSACTION_COST
                    daily_pnl.append(pnl_pct)

    return daily_stats

def calculate_performance_metrics(daily_stats):
    """計算績效指標"""
    if not daily_stats:
        return {
            'total_days': 0, 'signal_days': 0, 'avg_return': 0,
            'total_return': 0, 'std_return': 0, 'sharpe': 0, 'max_drawdown': 0,
        }

    returns = np.array([s['return'] for s in daily_stats])
    signal_days = sum(1 for s in daily_stats if s['count'] > 0)

    cumulative = np.cumprod(1 + returns)
    max_drawdown = 0
    for i in range(len(cumulative)):
        dd = (np.max(cumulative[:i+1]) - cumulative[i]) / np.max(cumulative[:i+1])
        if dd > max_drawdown:
            max_drawdown = dd

    sharpe = (np.mean(returns) / np.std(returns) * np.sqrt(252)) if np.std(returns) > 0 else 0

    return {
        'total_days': len(daily_stats),
        'signal_days': signal_days,
        'avg_return': float(np.mean(returns)),
        'total_return': float(np.sum(returns)),
        'std_return': float(np.std(returns)),
        'sharpe': float(sharpe),
        'max_drawdown': float(max_drawdown),
    }

def main():
    """主程式"""
    logger.info("=" * 60)
    logger.info("Phase 3-4: 策略開發、優化與績效評估")
    logger.info("=" * 60)

    # Train 數據：參數優化
    logger.info(f"\n[Train 期間：{TRAIN_START} ~ {TRAIN_END}]")
    train_df = load_data(TRAIN_START, TRAIN_END)
    train_df = calculate_prev_return(train_df)
    logger.info(f"Train 數據：{len(train_df)} 筆")

    # 測試不同參數組合
    logger.info("\n[參數優化（在 Train 上）]")
    best_params = {'threshold': -0.005, 'max_pos': 20, 'sharpe': -99}
    param_results = []

    for threshold in [-0.010, -0.005, -0.002, 0]:
        for max_pos in [10, 20, 50]:
            daily_stats = backtest_strategy(train_df, threshold, max_pos)
            metrics = calculate_performance_metrics(daily_stats)

            param_results.append({
                'threshold': threshold,
                'max_positions': max_pos,
                'metrics': metrics,
            })

            if metrics['sharpe'] > best_params['sharpe']:
                best_params = {
                    'threshold': threshold,
                    'max_pos': max_pos,
                    'sharpe': metrics['sharpe'],
                }

            logger.info(f"Threshold={threshold:.3f}, MaxPos={max_pos}: "
                       f"Sharpe={metrics['sharpe']:.2f}, Return={metrics['avg_return']:.4%}")

    logger.info(f"\n✓ 最優參數：threshold={best_params['threshold']:.3f}, "
               f"max_pos={best_params['max_pos']}, Sharpe={best_params['sharpe']:.2f}")

    # Train 最終績效
    train_daily_stats = backtest_strategy(train_df, best_params['threshold'], best_params['max_pos'])
    train_metrics = calculate_performance_metrics(train_daily_stats)

    logger.info(f"\n[Train 績效指標]")
    logger.info(f"平均日報酬：{train_metrics['avg_return']:.4%}")
    logger.info(f"年化報酬：{train_metrics['avg_return'] * 252:.2%}")
    logger.info(f"年化 Sharpe：{train_metrics['sharpe']:.2f}")
    logger.info(f"最大回撤：{train_metrics['max_drawdown']:.2%}")

    # Validation 數據：評估
    logger.info(f"\n[Validation 期間：{VAL_START} ~ {VAL_END}]")
    val_df = load_data(VAL_START, VAL_END)
    val_df = calculate_prev_return(val_df)
    logger.info(f"Validation 數據：{len(val_df)} 筆")

    # 用最優參數評估 Validation
    val_daily_stats = backtest_strategy(val_df, best_params['threshold'], best_params['max_pos'])
    val_metrics = calculate_performance_metrics(val_daily_stats)

    logger.info(f"\n[Validation 績效指標]")
    logger.info(f"平均日報酬：{val_metrics['avg_return']:.4%}")
    logger.info(f"年化報酬：{val_metrics['avg_return'] * 252:.2%}")
    logger.info(f"年化 Sharpe：{val_metrics['sharpe']:.2f}")
    logger.info(f"最大回撤：{val_metrics['max_drawdown']:.2%}")

    # 檢查 Overfitting
    logger.info(f"\n[Overfitting 檢查]")
    sharpe_diff = train_metrics['sharpe'] - val_metrics['sharpe']
    logger.info(f"Train Sharpe - Val Sharpe = {sharpe_diff:.2f}")

    if sharpe_diff > 0.5:
        logger.warning("⚠️  警告：可能存在 Overfitting（Train-Val Sharpe 差異 > 0.5）")
    else:
        logger.info("✓ Overfitting 控制良好")

    # 生成報告
    report = {
        'strategy': {
            'name': '前日報酬因子當沖做空策略',
            'parameters': {
                'prev_return_threshold': best_params['threshold'],
                'max_positions': best_params['max_pos'],
                'transaction_cost': TRANSACTION_COST,
            },
        },
        'train': {
            'period': {'start': TRAIN_START, 'end': TRAIN_END},
            'metrics': train_metrics,
        },
        'validation': {
            'period': {'start': VAL_START, 'end': VAL_END},
            'metrics': val_metrics,
        },
        'overfitting_analysis': {
            'sharpe_difference': float(sharpe_diff),
            'overfitting_risk': 'HIGH' if sharpe_diff > 0.5 else 'LOW',
        },
    }

    # 保存報告
    report_file = REPORT_DIR / 'phase3_4_strategy_backtest.json'

    def convert_types(obj):
        if isinstance(obj, dict):
            return {k: convert_types(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [convert_types(item) for item in obj]
        elif isinstance(obj, (np.integer, np.floating)):
            return float(obj) if isinstance(obj, np.floating) else int(obj)
        else:
            return obj

    report = convert_types(report)

    with open(report_file, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    logger.info(f"\n報告已保存：{report_file}")

    # 最終結論
    logger.info("\n" + "=" * 60)
    logger.info("最終結論")
    logger.info("=" * 60)

    if val_metrics['sharpe'] > 0.8 and val_metrics['avg_return'] > 0:
        logger.info("✓ 策略可行！Validation Sharpe > 0.8，年化報酬為正")
    elif val_metrics['sharpe'] > 0 and val_metrics['avg_return'] > 0:
        logger.info("△ 策略基本可行，但需要進一步優化")
    else:
        logger.warning("✗ 策略未達目標，需要重新考慮")

    return report

if __name__ == '__main__':
    main()
