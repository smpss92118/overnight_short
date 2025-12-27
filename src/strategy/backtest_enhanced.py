"""
Phase 3-4 增強版：每支股票的 Sharpe 評分過濾
基於 prev_return 因子 + 單支股票 Sharpe 評分閾值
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

def calculate_stock_sharpe_scores(df, prev_return_threshold=-0.01):
    """
    計算每支股票的 Sharpe 評分

    基於：
    - 預期報酬：該股票滿足進場條件時的平均報酬
    - 預期風險：該股票報酬的標準差（有下限限制，避免過度夸大）
    - Sharpe：年化報酬 / 年化波動率
    - 勝率：做空時獲利的比例

    改進點：
    - 加入最小風險下限，避免 std=0 導致 Sharpe 無限大
    - 使用加權評分：(avg_return × win_rate) / std_return
    """
    # 計算做空報酬
    df = df.with_columns([
        ((pl.col('close_price') - pl.col('open_price')) / pl.col('open_price'))
        .alias('intraday_return'),
        (((pl.col('close_price') - pl.col('open_price')) / pl.col('open_price')) >= 0.098)
        .alias('is_limit_up'),
        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price'))
        .alias('gross_return'),
        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price') - TRANSACTION_COST)
        .alias('net_return'),
    ])

    # 篩選進場信號
    df = df.with_columns([
        (pl.col('prev_return') < prev_return_threshold).alias('signal'),
    ])

    # 按股票分組，計算每支股票的統計
    stock_sharpe = []
    MIN_STD = 0.0001  # 最小標準差下限，避免 Sharpe 被夸大

    for stock_id in df.select(pl.col('stock_id').unique()).to_series():
        stock_df = df.filter((pl.col('stock_id') == stock_id) & (pl.col('signal')))

        if len(stock_df) < 5:  # 最少 5 筆交易
            continue

        returns = stock_df['net_return'].to_numpy()

        # 計算統計指標
        avg_return = np.mean(returns)
        std_return = np.std(returns)
        win_rate = np.sum(returns > 0) / len(returns)

        # 應用最小標準差限制
        adjusted_std = max(std_return, MIN_STD)

        # Sharpe 評分：年化報酬 / 年化波動率
        annual_return = avg_return * 252
        annual_std = adjusted_std * np.sqrt(252)
        sharpe_score = annual_return / annual_std if annual_std > 0 else 0

        # 加權評分：考慮勝率（勝率低的股票評分降低）
        weighted_sharpe = sharpe_score * win_rate

        stock_sharpe.append({
            'stock_id': stock_id,
            'samples': len(stock_df),
            'avg_return': float(avg_return),
            'daily_std': float(std_return),
            'annual_return': float(annual_return),
            'annual_std': float(annual_std),
            'win_rate': float(win_rate),
            'sharpe': float(sharpe_score),
            'weighted_sharpe': float(weighted_sharpe),
        })

    return sorted(stock_sharpe, key=lambda x: x['weighted_sharpe'], reverse=True)

def backtest_strategy_with_stock_filter(df, prev_return_threshold=-0.01, max_positions=50,
                                       stock_sharpe_list=None, min_stock_sharpe=0.0):
    """
    增強版回測：基於股票 Sharpe 評分過濾

    參數：
    - prev_return_threshold: 進場條件（前日報酬 < 此值）
    - max_positions: 每日最多持股數
    - stock_sharpe_list: 從 Train 期間計算的股票 Sharpe 評分字典
    - min_stock_sharpe: 進場時的最小 Sharpe 閾值
    """
    # 如果提供了股票評分，轉為字典格式（使用加權 Sharpe）
    stock_sharpe_dict = {}
    if stock_sharpe_list:
        for item in stock_sharpe_list:
            stock_sharpe_dict[item['stock_id']] = item.get('weighted_sharpe', item.get('sharpe', 0))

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

    # 按日期追蹤交易
    daily_stats = []
    held_positions = {}

    all_dates = sorted(df.select(pl.col('date').unique()).to_series().to_list())
    date_to_idx = {d: i for i, d in enumerate(all_dates)}

    for idx, date_val in enumerate(all_dates):
        day_df = df.filter(pl.col('date') == date_val)

        # 計算當日回報：新進場頭寸 + 前日漲停回補
        daily_pnl = []
        opened_positions = 0
        closed_positions = 0
        filtered_out = 0  # 被 Sharpe 過濾掉的股票數

        # 1. 回補前日漲停的頭寸
        prev_date = all_dates[idx - 1] if idx > 0 else None
        if prev_date and prev_date in held_positions:
            for stock_id, pos_info in held_positions[prev_date].items():
                cover_price = day_df.filter(pl.col('stock_id') == stock_id)
                if len(cover_price) > 0:
                    cover_price_val = cover_price['open_price'][0]
                    open_price = pos_info['open_price']
                    pnl_pct = (open_price - cover_price_val) / open_price - TRANSACTION_COST
                    daily_pnl.append(pnl_pct)
                    closed_positions += 1

            del held_positions[prev_date]

        # 2. 篩選有信號的股票
        signals = day_df.filter(pl.col('signal'))

        # 3. 按 Sharpe 評分和 prev_return 排序
        if len(signals) > 0:
            signals_list = signals.to_dicts()

            # 為每支股票附加 Sharpe 評分
            for sig in signals_list:
                sig['stock_sharpe'] = stock_sharpe_dict.get(sig['stock_id'], 0)

            # 過濾：只保留 Sharpe >= min_stock_sharpe 的股票
            filtered_signals = [s for s in signals_list if s['stock_sharpe'] >= min_stock_sharpe]
            filtered_out = len(signals_list) - len(filtered_signals)

            # 按 prev_return 排序並選擇最多 max_positions 支
            if len(filtered_signals) > max_positions:
                filtered_signals = sorted(filtered_signals, key=lambda x: x['prev_return'])[:max_positions]
        else:
            filtered_signals = []

        # 4. 計算新進場頭寸的回報
        new_held = {}
        for sig in filtered_signals:
            stock_id = sig['stock_id']
            open_price = sig['open_price']
            close_price = sig['close_price']
            is_limit_up = sig['is_limit_up']

            if is_limit_up:
                if date_val not in held_positions:
                    held_positions[date_val] = {}
                held_positions[date_val][stock_id] = {'open_price': open_price}
            else:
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
            'opened': opened_positions,
            'closed': closed_positions,
            'count': daily_count,
            'return': float(daily_return) if daily_return else 0,
            'win_rate': float(daily_win_rate) if daily_win_rate else 0,
            'filtered_out': filtered_out,
        })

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
    logger.info("=" * 80)
    logger.info("Phase 3-4 增強版：基於股票 Sharpe 評分的進場過濾")
    logger.info("=" * 80)

    # ============ TRAIN 期間 ============
    logger.info(f"\n[Train 期間：{TRAIN_START} ~ {TRAIN_END}]")
    train_df = load_data(TRAIN_START, TRAIN_END)
    train_df = calculate_prev_return(train_df)
    logger.info(f"Train 數據：{len(train_df)} 筆")

    # 計算每支股票的 Sharpe 評分
    logger.info("\n[計算每支股票的 Sharpe 評分]")
    stock_sharpe_list = calculate_stock_sharpe_scores(train_df, prev_return_threshold=-0.01)
    logger.info(f"有效股票數（樣本 >= 5）：{len(stock_sharpe_list)}")

    # 顯示評分分佈
    sharpe_values = [s['sharpe'] for s in stock_sharpe_list]
    logger.info(f"Sharpe 平均值：{np.mean(sharpe_values):.4f}")
    logger.info(f"Sharpe 中位數：{np.median(sharpe_values):.4f}")
    logger.info(f"Sharpe 最大值：{np.max(sharpe_values):.4f}")
    logger.info(f"Sharpe 最小值：{np.min(sharpe_values):.4f}")

    # 保存股票評分
    stock_sharpe_file = REPORT_DIR / 'train_stock_sharpe_scores.json'
    with open(stock_sharpe_file, 'w', encoding='utf-8') as f:
        json.dump(stock_sharpe_list[:100], f, ensure_ascii=False, indent=2)  # 保存前 100 支
    logger.info(f"股票評分已保存：{stock_sharpe_file}")

    # 測試不同的加權 Sharpe 過濾閾值
    logger.info("\n[測試不同的加權 Sharpe 閾值]")
    threshold_results = []

    for sharpe_threshold in [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.5, 2.0]:
        logger.info(f"\n  測試加權 Sharpe >= {sharpe_threshold}")

        daily_stats = backtest_strategy_with_stock_filter(
            train_df.clone(),
            prev_return_threshold=-0.01,
            max_positions=50,
            stock_sharpe_list=stock_sharpe_list,
            min_stock_sharpe=sharpe_threshold
        )

        metrics = calculate_performance_metrics(daily_stats)

        threshold_results.append({
            'sharpe_threshold': sharpe_threshold,
            'metrics': metrics,
        })

        logger.info(f"  → Sharpe={metrics['sharpe']:.2f}, 年化報酬={metrics['avg_return']*252:.2%}")

    # 找最優閾值
    best_threshold = max(threshold_results, key=lambda x: x['metrics']['sharpe'])
    logger.info(f"\n✓ 最優 Sharpe 閾值：{best_threshold['sharpe_threshold']}, "
                f"Train Sharpe={best_threshold['metrics']['sharpe']:.2f}")

    # ============ VALIDATION 期間 ============
    logger.info(f"\n[Validation 期間：{VAL_START} ~ {VAL_END}]")
    val_df = load_data(VAL_START, VAL_END)
    val_df = calculate_prev_return(val_df)
    logger.info(f"Validation 數據：{len(val_df)} 筆")

    # 用 Train 計算的最優閾值在 Validation 上測試
    optimal_sharpe_threshold = best_threshold['sharpe_threshold']

    logger.info(f"\n[應用 Train 得到的最優閾值：Sharpe >= {optimal_sharpe_threshold}]")
    val_daily_stats = backtest_strategy_with_stock_filter(
        val_df,
        prev_return_threshold=-0.01,
        max_positions=50,
        stock_sharpe_list=stock_sharpe_list,
        min_stock_sharpe=optimal_sharpe_threshold
    )

    val_metrics = calculate_performance_metrics(val_daily_stats)

    logger.info(f"\n[Validation 績效指標]")
    logger.info(f"平均日報酬：{val_metrics['avg_return']:.4%}")
    logger.info(f"年化報酬：{val_metrics['avg_return'] * 252:.2%}")
    logger.info(f"年化 Sharpe：{val_metrics['sharpe']:.2f}")
    logger.info(f"最大回撤：{val_metrics['max_drawdown']:.2%}")

    # ============ 跨期對比 ============
    train_best_metrics = best_threshold['metrics']

    logger.info(f"\n[Train vs Validation 對比]")
    logger.info(f"Train Sharpe：{train_best_metrics['sharpe']:.2f}")
    logger.info(f"Val Sharpe：{val_metrics['sharpe']:.2f}")
    logger.info(f"差異：{train_best_metrics['sharpe'] - val_metrics['sharpe']:.2f}")

    # ============ 保存報告 ============
    report = {
        'strategy': {
            'name': '前日報酬因子 + 股票 Sharpe 過濾策略',
            'parameters': {
                'prev_return_threshold': -0.01,
                'max_positions': 50,
                'transaction_cost': TRANSACTION_COST,
            },
        },
        'stock_sharpe_filter': {
            'optimal_threshold': optimal_sharpe_threshold,
            'total_stocks_analyzed': len(stock_sharpe_list),
            'threshold_test_results': threshold_results,
        },
        'train': {
            'period': {'start': TRAIN_START, 'end': TRAIN_END},
            'metrics': train_best_metrics,
        },
        'validation': {
            'period': {'start': VAL_START, 'end': VAL_END},
            'metrics': val_metrics,
        },
        'comparison': {
            'sharpe_difference': float(train_best_metrics['sharpe'] - val_metrics['sharpe']),
            'consistency': 'GOOD' if abs(train_best_metrics['sharpe'] - val_metrics['sharpe']) < 2 else 'POOR',
        },
    }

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

    report_file = REPORT_DIR / 'phase3_4_enhanced_strategy.json'
    with open(report_file, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    logger.info(f"\n報告已保存：{report_file}")

    logger.info("\n" + "=" * 80)
    logger.info("完成")
    logger.info("=" * 80)

    return report

if __name__ == '__main__':
    main()
