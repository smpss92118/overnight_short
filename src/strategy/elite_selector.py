"""
Phase 5: 精選股票策略研究
從每日 ~50 支信號股票中精選 5 支最強做空標的

測試方案：
- A: 純排名法（按 prev_return 排序）
- B: 多因子加權評分
- C: 條件過濾法
- D: 動態閾值法

目標：
- 勝率 >= 75%
- 日均報酬 >= 4.0%
- Sharpe >= 150
"""
import polars as pl
from pathlib import Path
import json
import logging
import numpy as np
from datetime import datetime
from typing import List, Dict, Optional, Tuple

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
MIN_STOCK_SHARPE = 2.0  # 基礎 Sharpe 閾值
PREV_RETURN_THRESHOLD = -0.01  # 進場條件


def load_data(start_date: str, end_date: str) -> pl.DataFrame:
    """載入數據"""
    daily_dates = sorted([f.stem for f in DAILY_DIR.glob('*.parquet')])
    dates = [d for d in daily_dates if start_date <= d <= end_date]

    # 核心欄位（確保所有檔案都有）
    core_columns = [
        'stock_id', 'stock_name', 'trade_volume', 'trade_value',
        'open_price', 'high_price', 'low_price', 'close_price',
        'change', 'transaction', 'date', 'market'
    ]

    dfs = []
    for date in dates:
        df = pl.read_parquet(DAILY_DIR / f'{date}.parquet')
        # 只選核心欄位（避免欄位數量不一致）
        df = df.select([c for c in core_columns if c in df.columns])
        dfs.append(df)

    combined = pl.concat(dfs)
    combined = combined.filter((pl.col('open_price') > 0) & (pl.col('close_price') > 0))
    return combined.sort(['stock_id', 'date'])


def load_stock_sharpe_scores() -> Dict[str, float]:
    """載入 Train 期間計算的股票 Sharpe 評分"""
    sharpe_file = REPORT_DIR / 'train_stock_sharpe_scores.json'
    if not sharpe_file.exists():
        logger.warning(f"找不到股票評分檔案：{sharpe_file}")
        return {}

    with open(sharpe_file, 'r', encoding='utf-8') as f:
        sharpe_list = json.load(f)

    return {item['stock_id']: item['weighted_sharpe'] for item in sharpe_list}


def calculate_factors(df: pl.DataFrame, stock_sharpe_dict: Dict[str, float]) -> pl.DataFrame:
    """計算所有候選因子"""

    # 1. 前日報酬
    df = df.with_columns([
        (pl.col('close_price').shift(1).over('stock_id') /
         pl.col('open_price').shift(1).over('stock_id') - 1).alias('prev_return'),
    ])

    # 2. 做空報酬（當日）
    df = df.with_columns([
        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price')).alias('gross_return'),
        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price') - TRANSACTION_COST).alias('net_return'),
        (((pl.col('close_price') - pl.col('open_price')) / pl.col('open_price')) >= 0.098).alias('is_limit_up'),
    ])

    # 3. 日內波動
    df = df.with_columns([
        ((pl.col('high_price') - pl.col('low_price')) / pl.col('open_price')).alias('intraday_vol'),
    ])

    # 4. 成交金額（流動性）
    df = df.with_columns([
        pl.col('trade_value').alias('liquidity'),
    ])

    # 5. 動量強度
    df = df.with_columns([
        pl.col('prev_return').abs().alias('momentum_strength'),
    ])

    # 6. 5日移動平均成交量
    df = df.with_columns([
        pl.col('trade_volume').rolling_mean(5).over('stock_id').alias('vol_ma5'),
    ])

    # 7. 成交量放大倍數
    df = df.with_columns([
        (pl.col('trade_volume') / pl.col('vol_ma5')).alias('volume_surge'),
    ])

    # 8. 連續下跌天數（簡化版：看前一天是否也下跌）
    df = df.with_columns([
        (pl.col('prev_return') < 0).cast(pl.Int32).alias('is_down'),
    ])

    # 9. 附加股票 Sharpe 評分
    df = df.with_columns([
        pl.col('stock_id').map_elements(
            lambda x: stock_sharpe_dict.get(x, 0.0),
            return_dtype=pl.Float64
        ).alias('weighted_sharpe'),
    ])

    # 過濾無效數據
    df = df.filter(pl.col('prev_return').is_not_null())

    return df


def get_daily_signals(day_df: pl.DataFrame) -> pl.DataFrame:
    """篩選當日符合條件的信號股票"""
    return day_df.filter(
        (pl.col('prev_return') < PREV_RETURN_THRESHOLD) &
        (pl.col('weighted_sharpe') >= MIN_STOCK_SHARPE)
    )


# ============================================================
# 方案 A: 純排名法
# ============================================================
def scheme_a_pure_ranking(signals: pl.DataFrame, top_n: int = 5) -> pl.DataFrame:
    """
    方案 A: 純排名法
    按 prev_return 排序（最低優先），選 Top N
    """
    if len(signals) == 0:
        return signals

    return signals.sort('prev_return').head(top_n)


# ============================================================
# 方案 B: 多因子加權評分
# ============================================================
def scheme_b_multi_factor(signals: pl.DataFrame, top_n: int = 5,
                          w_prev_return: float = 0.4,
                          w_sharpe: float = 0.3,
                          w_momentum: float = 0.2,
                          w_liquidity: float = 0.1) -> pl.DataFrame:
    """
    方案 B: 多因子加權評分
    score = w1 × prev_return_rank + w2 × sharpe_rank + w3 × momentum_rank + w4 × liquidity_rank
    """
    if len(signals) == 0:
        return signals

    n = len(signals)

    # 計算各因子排名（排名越低越好）
    signals = signals.with_columns([
        # prev_return: 越低越好，排名 1 最好
        pl.col('prev_return').rank().alias('prev_return_rank'),
        # weighted_sharpe: 越高越好，反轉排名
        (n + 1 - pl.col('weighted_sharpe').rank()).alias('sharpe_rank'),
        # momentum_strength: 越高越好（動量強度）
        (n + 1 - pl.col('momentum_strength').rank()).alias('momentum_rank'),
        # liquidity: 越高越好
        (n + 1 - pl.col('liquidity').rank()).alias('liquidity_rank'),
    ])

    # 計算綜合評分（越低越好）
    signals = signals.with_columns([
        (
            w_prev_return * pl.col('prev_return_rank') +
            w_sharpe * pl.col('sharpe_rank') +
            w_momentum * pl.col('momentum_rank') +
            w_liquidity * pl.col('liquidity_rank')
        ).alias('composite_score')
    ])

    return signals.sort('composite_score').head(top_n)


# ============================================================
# 方案 C: 條件過濾法
# ============================================================
def scheme_c_condition_filter(signals: pl.DataFrame, top_n: int = 5) -> pl.DataFrame:
    """
    方案 C: 條件過濾法（多層過濾）
    Layer 1: prev_return < -1% AND weighted_sharpe >= 2.0 (已滿足)
    Layer 2: weighted_sharpe >= 100 (頂級評分)
    Layer 3: prev_return < -2% (強動量)
    Layer 4: trade_value > 中位數 (高流動性)

    逐層過濾，若某層結果不足 top_n 則停止
    """
    if len(signals) == 0:
        return signals

    # Layer 2: 頂級 Sharpe
    layer2 = signals.filter(pl.col('weighted_sharpe') >= 100)
    if len(layer2) < top_n:
        # 不夠，退回 Layer 1
        return signals.sort('prev_return').head(top_n)

    # Layer 3: 強動量
    layer3 = layer2.filter(pl.col('prev_return') < -0.02)
    if len(layer3) < top_n:
        # 不夠，用 Layer 2
        return layer2.sort('prev_return').head(top_n)

    # Layer 4: 高流動性
    median_liquidity = layer3['liquidity'].median()
    layer4 = layer3.filter(pl.col('liquidity') >= median_liquidity)
    if len(layer4) < top_n:
        # 不夠，用 Layer 3
        return layer3.sort('prev_return').head(top_n)

    return layer4.sort('prev_return').head(top_n)


# ============================================================
# 方案 D: 動態閾值法
# ============================================================
def scheme_d_dynamic_threshold(signals: pl.DataFrame, day_df: pl.DataFrame,
                               top_n: int = 5) -> pl.DataFrame:
    """
    方案 D: 動態閾值法
    根據市場狀態調整選股數量和標準

    - 大盤普跌（下跌股 > 70%）：選多一點（min(8, 可選數)）
    - 大盤偏多（下跌股 < 50%）：選少一點（min(3, 可選數)）
    - 其他情況：固定 top_n
    """
    if len(signals) == 0:
        return signals

    # 計算市場狀態
    total_stocks = len(day_df)
    down_stocks = len(day_df.filter(pl.col('prev_return') < 0))
    down_ratio = down_stocks / total_stocks if total_stocks > 0 else 0.5

    # 動態調整選股數量
    if down_ratio > 0.7:
        select_n = min(8, len(signals))
    elif down_ratio < 0.5:
        select_n = min(3, len(signals))
    else:
        select_n = min(top_n, len(signals))

    # 按 prev_return 排序選取
    return signals.sort('prev_return').head(select_n)


# ============================================================
# 回測框架
# ============================================================
def backtest_elite_scheme(df: pl.DataFrame,
                          scheme_name: str,
                          scheme_func,
                          top_n: int = 5,
                          **scheme_kwargs) -> Dict:
    """
    回測精選方案

    返回：
    - 每日統計
    - 總體績效指標
    """
    all_dates = sorted(df.select(pl.col('date').unique()).to_series().to_list())

    daily_stats = []
    held_positions = {}  # 處理漲停無法平倉的情況

    for idx, date_val in enumerate(all_dates):
        day_df = df.filter(pl.col('date') == date_val)
        signals = get_daily_signals(day_df)

        # 使用指定的方案選股
        if scheme_name == 'D':
            selected = scheme_func(signals, day_df, top_n=top_n, **scheme_kwargs)
        else:
            selected = scheme_func(signals, top_n=top_n, **scheme_kwargs)

        # 計算當日回報
        daily_pnl = []

        # 1. 處理前日漲停的持倉
        prev_date = all_dates[idx - 1] if idx > 0 else None
        if prev_date and prev_date in held_positions:
            for stock_id, pos_info in held_positions[prev_date].items():
                cover_row = day_df.filter(pl.col('stock_id') == stock_id)
                if len(cover_row) > 0:
                    cover_price = cover_row['open_price'][0]
                    open_price = pos_info['open_price']
                    pnl = (open_price - cover_price) / open_price - TRANSACTION_COST
                    daily_pnl.append(pnl)
            del held_positions[prev_date]

        # 2. 處理當日精選股票
        selected_count = len(selected)
        for row in selected.iter_rows(named=True):
            stock_id = row['stock_id']
            open_price = row['open_price']
            close_price = row['close_price']
            is_limit_up = row['is_limit_up']

            if is_limit_up:
                # 漲停無法平倉，持有到隔日
                if date_val not in held_positions:
                    held_positions[date_val] = {}
                held_positions[date_val][stock_id] = {'open_price': open_price}
            else:
                pnl = (open_price - close_price) / open_price - TRANSACTION_COST
                daily_pnl.append(pnl)

        # 計算當日統計
        if len(daily_pnl) > 0:
            daily_return = np.mean(daily_pnl)
            daily_win_rate = sum(1 for r in daily_pnl if r > 0) / len(daily_pnl)
            trade_count = len(daily_pnl)
        else:
            daily_return = 0
            daily_win_rate = 0
            trade_count = 0

        daily_stats.append({
            'date': date_val,
            'signal_count': len(signals),
            'selected_count': selected_count,
            'trade_count': trade_count,
            'return': float(daily_return),
            'win_rate': float(daily_win_rate),
        })

    # 計算總體績效
    returns = np.array([s['return'] for s in daily_stats])
    trade_counts = [s['trade_count'] for s in daily_stats]
    win_rates = [s['win_rate'] for s in daily_stats if s['trade_count'] > 0]

    # 累積報酬和最大回撤
    cumulative = np.cumprod(1 + returns)
    max_drawdown = 0
    for i in range(len(cumulative)):
        dd = (np.max(cumulative[:i+1]) - cumulative[i]) / np.max(cumulative[:i+1])
        if dd > max_drawdown:
            max_drawdown = dd

    sharpe = (np.mean(returns) / np.std(returns) * np.sqrt(252)) if np.std(returns) > 0 else 0

    metrics = {
        'scheme': scheme_name,
        'top_n': top_n,
        'total_days': len(daily_stats),
        'trading_days': sum(1 for s in daily_stats if s['trade_count'] > 0),
        'coverage': sum(1 for s in daily_stats if s['trade_count'] > 0) / len(daily_stats),
        'avg_daily_return': float(np.mean(returns)),
        'annual_return': float(np.mean(returns) * 252),
        'std_return': float(np.std(returns)),
        'sharpe': float(sharpe),
        'max_drawdown': float(max_drawdown),
        'avg_win_rate': float(np.mean(win_rates)) if win_rates else 0,
        'avg_trades_per_day': float(np.mean(trade_counts)),
    }

    return {
        'metrics': metrics,
        'daily_stats': daily_stats,
    }


def run_all_schemes(df: pl.DataFrame, top_n: int = 5) -> Dict:
    """運行所有方案並比較"""
    results = {}

    logger.info("\n" + "=" * 60)
    logger.info("Phase 5: 精選股票策略比較")
    logger.info("=" * 60)

    # 方案 A
    logger.info("\n[方案 A: 純排名法]")
    results['A'] = backtest_elite_scheme(df, 'A', scheme_a_pure_ranking, top_n=top_n)
    m = results['A']['metrics']
    logger.info(f"  Sharpe: {m['sharpe']:.2f}, 勝率: {m['avg_win_rate']:.2%}, 日均報酬: {m['avg_daily_return']:.4%}")

    # 方案 B
    logger.info("\n[方案 B: 多因子加權評分]")
    results['B'] = backtest_elite_scheme(df, 'B', scheme_b_multi_factor, top_n=top_n)
    m = results['B']['metrics']
    logger.info(f"  Sharpe: {m['sharpe']:.2f}, 勝率: {m['avg_win_rate']:.2%}, 日均報酬: {m['avg_daily_return']:.4%}")

    # 方案 C
    logger.info("\n[方案 C: 條件過濾法]")
    results['C'] = backtest_elite_scheme(df, 'C', scheme_c_condition_filter, top_n=top_n)
    m = results['C']['metrics']
    logger.info(f"  Sharpe: {m['sharpe']:.2f}, 勝率: {m['avg_win_rate']:.2%}, 日均報酬: {m['avg_daily_return']:.4%}")

    # 方案 D
    logger.info("\n[方案 D: 動態閾值法]")
    results['D'] = backtest_elite_scheme(df, 'D', scheme_d_dynamic_threshold, top_n=top_n)
    m = results['D']['metrics']
    logger.info(f"  Sharpe: {m['sharpe']:.2f}, 勝率: {m['avg_win_rate']:.2%}, 日均報酬: {m['avg_daily_return']:.4%}")

    return results


def compare_with_baseline(elite_results: Dict, baseline_sharpe: float = 143.77,
                         baseline_return: float = 0.0326) -> Dict:
    """與 Baseline（50 支策略）比較"""
    comparison = {
        'baseline': {
            'sharpe': baseline_sharpe,
            'avg_daily_return': baseline_return,
        },
        'schemes': {},
    }

    logger.info("\n" + "=" * 60)
    logger.info("與 Baseline（50 支）比較")
    logger.info("=" * 60)
    logger.info(f"Baseline: Sharpe={baseline_sharpe:.2f}, 日均報酬={baseline_return:.4%}")

    for scheme_name, result in elite_results.items():
        m = result['metrics']
        sharpe_diff = m['sharpe'] - baseline_sharpe
        return_diff = m['avg_daily_return'] - baseline_return

        comparison['schemes'][scheme_name] = {
            'sharpe': m['sharpe'],
            'sharpe_diff': sharpe_diff,
            'avg_daily_return': m['avg_daily_return'],
            'return_diff': return_diff,
            'avg_win_rate': m['avg_win_rate'],
            'coverage': m['coverage'],
        }

        status = "✓ 改善" if sharpe_diff > 0 else "✗ 退步"
        logger.info(f"\n方案 {scheme_name}:")
        logger.info(f"  Sharpe: {m['sharpe']:.2f} ({sharpe_diff:+.2f}) {status}")
        logger.info(f"  日均報酬: {m['avg_daily_return']:.4%} ({return_diff:+.4%})")
        logger.info(f"  勝率: {m['avg_win_rate']:.2%}")
        logger.info(f"  信號覆蓋率: {m['coverage']:.2%}")

    return comparison


def main():
    """主程式"""
    logger.info("=" * 80)
    logger.info("Phase 5: 精選股票策略研究")
    logger.info("目標：從每日 ~50 支精選 5 支最強做空標的")
    logger.info("=" * 80)

    # 載入股票 Sharpe 評分
    logger.info("\n[Step 1] 載入股票 Sharpe 評分")
    stock_sharpe_dict = load_stock_sharpe_scores()
    logger.info(f"載入 {len(stock_sharpe_dict)} 支股票的評分")

    # 載入 Train 數據
    logger.info(f"\n[Step 2] 載入 Train 數據 ({TRAIN_START} ~ {TRAIN_END})")
    train_df = load_data(TRAIN_START, TRAIN_END)
    logger.info(f"原始數據：{len(train_df)} 筆")

    # 計算因子
    logger.info("\n[Step 3] 計算候選因子")
    train_df = calculate_factors(train_df, stock_sharpe_dict)
    logger.info(f"因子計算完成，有效數據：{len(train_df)} 筆")

    # 運行所有方案
    logger.info("\n[Step 4] 回測各精選方案 (Train)")
    train_results = run_all_schemes(train_df, top_n=5)

    # 與 Baseline 比較
    train_comparison = compare_with_baseline(train_results)

    # 找最優方案
    best_scheme = max(train_results.items(), key=lambda x: x[1]['metrics']['sharpe'])
    best_name = best_scheme[0]
    logger.info(f"\n✓ Train 期間最優方案：{best_name}")

    # ============ Validation ============
    logger.info(f"\n[Step 5] 載入 Validation 數據 ({VAL_START} ~ {VAL_END})")
    val_df = load_data(VAL_START, VAL_END)
    val_df = calculate_factors(val_df, stock_sharpe_dict)
    logger.info(f"Validation 數據：{len(val_df)} 筆")

    logger.info("\n[Step 6] 回測各精選方案 (Validation)")
    val_results = run_all_schemes(val_df, top_n=5)

    val_comparison = compare_with_baseline(val_results)

    # ============ 最終報告 ============
    logger.info("\n" + "=" * 80)
    logger.info("最終報告")
    logger.info("=" * 80)

    report = {
        'config': {
            'top_n': 5,
            'min_stock_sharpe': MIN_STOCK_SHARPE,
            'prev_return_threshold': PREV_RETURN_THRESHOLD,
            'transaction_cost': TRANSACTION_COST,
        },
        'train': {
            'period': {'start': TRAIN_START, 'end': TRAIN_END},
            'results': {k: v['metrics'] for k, v in train_results.items()},
            'comparison': train_comparison,
        },
        'validation': {
            'period': {'start': VAL_START, 'end': VAL_END},
            'results': {k: v['metrics'] for k, v in val_results.items()},
            'comparison': val_comparison,
        },
    }

    # 選擇 Validation 表現最好的方案
    val_best = max(val_results.items(), key=lambda x: x[1]['metrics']['sharpe'])
    val_best_name = val_best[0]
    val_best_metrics = val_best[1]['metrics']

    report['recommendation'] = {
        'best_scheme': val_best_name,
        'metrics': val_best_metrics,
        'reasoning': f"方案 {val_best_name} 在 Validation 期間 Sharpe 最高 ({val_best_metrics['sharpe']:.2f})",
    }

    logger.info(f"\n推薦方案：{val_best_name}")
    logger.info(f"  Validation Sharpe: {val_best_metrics['sharpe']:.2f}")
    logger.info(f"  Validation 勝率: {val_best_metrics['avg_win_rate']:.2%}")
    logger.info(f"  Validation 日均報酬: {val_best_metrics['avg_daily_return']:.4%}")

    # 保存報告
    report_file = REPORT_DIR / 'phase5_elite_selection.json'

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

    return report


if __name__ == '__main__':
    main()
