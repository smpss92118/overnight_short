"""
因子研究：探索日內做空（開盤賣、收盤回補）的有效因子

目標：找出能預測「今日開盤做空、收盤回補」獲利的因子
"""
import polars as pl
import numpy as np
import json
import logging
from pathlib import Path
from scipy import stats
from typing import Dict, List, Tuple

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ============ 配置 ============
DATA_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/raw/daily_quotes_parquet')
REPORT_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/reports')
REPORT_DIR.mkdir(exist_ok=True)

TRAIN_START = '2023-01-02'
TRAIN_END = '2024-09-30'
VAL_START = '2024-10-01'
VAL_END = '2025-12-26'

TRANSACTION_COST = 0.00207

# 數據品質過濾
MIN_TRADE_VALUE = 10_000_000
MIN_UNIQUE_PRICES = 50
MIN_PRICE_STD = 1.0


def load_clean_data(start_date: str, end_date: str) -> pl.DataFrame:
    """載入並清理數據"""
    dates = sorted([f.stem for f in DATA_DIR.glob('*.parquet')
                   if start_date <= f.stem <= end_date])

    core_cols = ['stock_id', 'stock_name', 'trade_volume', 'trade_value',
                 'open_price', 'high_price', 'low_price', 'close_price', 'date', 'market']

    dfs = []
    for d in dates:
        df = pl.read_parquet(DATA_DIR / f'{d}.parquet')
        df = df.select([c for c in core_cols if c in df.columns])
        df = df.unique(subset=['stock_id', 'date'], keep='first')
        dfs.append(df)

    combined = pl.concat(dfs)
    combined = combined.filter(
        (pl.col('open_price') > 0) &
        (pl.col('close_price') > 0) &
        (pl.col('trade_value') >= MIN_TRADE_VALUE)
    )

    # 識別健康股票
    stock_quality = combined.group_by('stock_id').agg([
        pl.col('open_price').std().alias('open_std'),
        pl.col('open_price').n_unique().alias('unique_opens'),
        pl.col('trade_value').filter(pl.col('trade_value') >= MIN_TRADE_VALUE).len().alias('valid_days'),
    ])

    healthy_stocks = stock_quality.filter(
        (pl.col('unique_opens') >= MIN_UNIQUE_PRICES) &
        (pl.col('open_std') >= MIN_PRICE_STD) &
        (pl.col('valid_days') >= 20)
    )['stock_id'].to_list()

    combined = combined.filter(pl.col('stock_id').is_in(healthy_stocks))

    return combined.sort(['stock_id', 'date'])


def calculate_all_factors(df: pl.DataFrame) -> pl.DataFrame:
    """計算所有候選因子"""

    # ========== 基本報酬 ==========
    # 做空報酬（目標變量）
    df = df.with_columns([
        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price') - TRANSACTION_COST)
        .alias('short_return'),
    ])

    # ========== 價格動量因子 ==========
    # 前日報酬（開盤到收盤）
    df = df.with_columns([
        ((pl.col('close_price').shift(1).over('stock_id') -
          pl.col('open_price').shift(1).over('stock_id')) /
         pl.col('open_price').shift(1).over('stock_id')).alias('prev_intraday_return'),
    ])

    # 前日總報酬（收盤到收盤）
    df = df.with_columns([
        (pl.col('close_price').shift(1).over('stock_id') /
         pl.col('close_price').shift(2).over('stock_id') - 1).alias('prev_close_return'),
    ])

    # 跳空缺口（今開 vs 昨收）
    df = df.with_columns([
        ((pl.col('open_price') - pl.col('close_price').shift(1).over('stock_id')) /
         pl.col('close_price').shift(1).over('stock_id')).alias('gap'),
    ])

    # 累積報酬（3日、5日）
    df = df.with_columns([
        (pl.col('close_price') / pl.col('close_price').shift(3).over('stock_id') - 1).alias('return_3d'),
        (pl.col('close_price') / pl.col('close_price').shift(5).over('stock_id') - 1).alias('return_5d'),
    ])

    # ========== 成交量因子 ==========
    # 成交量變化
    df = df.with_columns([
        pl.col('trade_volume').rolling_mean(5).over('stock_id').alias('vol_ma5'),
        pl.col('trade_volume').rolling_mean(20).over('stock_id').alias('vol_ma20'),
    ])

    df = df.with_columns([
        (pl.col('trade_volume') / pl.col('vol_ma5')).alias('volume_ratio_5d'),
        (pl.col('trade_volume') / pl.col('vol_ma20')).alias('volume_ratio_20d'),
        (pl.col('trade_volume').shift(1).over('stock_id') / pl.col('vol_ma5')).alias('prev_volume_ratio'),
    ])

    # ========== 波動性因子 ==========
    # 日內波動
    df = df.with_columns([
        ((pl.col('high_price') - pl.col('low_price')) / pl.col('open_price')).alias('intraday_range'),
        ((pl.col('high_price').shift(1).over('stock_id') - pl.col('low_price').shift(1).over('stock_id')) /
         pl.col('open_price').shift(1).over('stock_id')).alias('prev_intraday_range'),
    ])

    # 5日波動率
    df = df.with_columns([
        (pl.col('close_price') / pl.col('close_price').shift(1).over('stock_id') - 1).alias('daily_return'),
    ])
    df = df.with_columns([
        pl.col('daily_return').rolling_std(5).over('stock_id').alias('volatility_5d'),
    ])

    # ========== 價格位置因子 ==========
    # 相對於 5日/20日均線位置
    df = df.with_columns([
        pl.col('close_price').rolling_mean(5).over('stock_id').alias('ma5'),
        pl.col('close_price').rolling_mean(20).over('stock_id').alias('ma20'),
    ])

    df = df.with_columns([
        (pl.col('close_price').shift(1).over('stock_id') / pl.col('ma5').shift(1).over('stock_id') - 1).alias('prev_price_vs_ma5'),
        (pl.col('close_price').shift(1).over('stock_id') / pl.col('ma20').shift(1).over('stock_id') - 1).alias('prev_price_vs_ma20'),
    ])

    # ========== 價格區間因子 ==========
    # 昨日收盤在當日區間的位置
    df = df.with_columns([
        ((pl.col('close_price').shift(1).over('stock_id') - pl.col('low_price').shift(1).over('stock_id')) /
         (pl.col('high_price').shift(1).over('stock_id') - pl.col('low_price').shift(1).over('stock_id')))
        .alias('prev_close_position'),
    ])

    # ========== 成交金額因子 ==========
    df = df.with_columns([
        pl.col('trade_value').shift(1).over('stock_id').alias('prev_trade_value'),
    ])

    return df


def calculate_factor_ic(df: pl.DataFrame, factor_name: str) -> Dict:
    """計算單一因子的 IC 統計"""

    valid_df = df.filter(
        pl.col(factor_name).is_not_null() &
        pl.col('short_return').is_not_null() &
        pl.col(factor_name).is_finite()
    )

    if len(valid_df) < 1000:
        return None

    all_dates = sorted(valid_df.select('date').unique().to_series().to_list())
    daily_ics = []

    for date in all_dates:
        day_df = valid_df.filter(pl.col('date') == date)
        if len(day_df) < 30:
            continue

        factor_vals = day_df[factor_name].to_numpy()
        return_vals = day_df['short_return'].to_numpy()

        # 過濾極端值
        factor_valid = np.isfinite(factor_vals)
        return_valid = np.isfinite(return_vals)
        valid_mask = factor_valid & return_valid

        if np.sum(valid_mask) < 30:
            continue

        factor_vals = factor_vals[valid_mask]
        return_vals = return_vals[valid_mask]

        if np.std(factor_vals) > 0 and np.std(return_vals) > 0:
            ic, _ = stats.spearmanr(factor_vals, return_vals)
            if not np.isnan(ic):
                daily_ics.append(ic)

    if len(daily_ics) < 20:
        return None

    ic_array = np.array(daily_ics)
    ic_mean = np.mean(ic_array)
    ic_std = np.std(ic_array)
    ic_ir = ic_mean / ic_std if ic_std > 0 else 0

    return {
        'factor': factor_name,
        'ic_mean': float(ic_mean),
        'ic_std': float(ic_std),
        'ic_ir': float(ic_ir),
        'ic_positive_ratio': float(np.sum(ic_array > 0) / len(ic_array)),
        'sample_days': len(daily_ics),
        'direction': 'long' if ic_mean > 0 else 'short',  # IC > 0 表示因子值越大，做空報酬越高
    }


def analyze_factor_quantiles(df: pl.DataFrame, factor_name: str, n_groups: int = 5) -> List[Dict]:
    """因子分組回測"""

    valid_df = df.filter(
        pl.col(factor_name).is_not_null() &
        pl.col('short_return').is_not_null() &
        pl.col(factor_name).is_finite()
    )

    if len(valid_df) < 1000:
        return None

    factor_vals = valid_df[factor_name].to_numpy()
    returns = valid_df['short_return'].to_numpy()

    # 過濾極端值
    valid_mask = np.isfinite(factor_vals) & np.isfinite(returns)
    factor_vals = factor_vals[valid_mask]
    returns = returns[valid_mask]

    # 分組
    quantiles = np.linspace(0, 1, n_groups + 1)
    thresholds = np.quantile(factor_vals, quantiles)

    results = []
    for i in range(n_groups):
        if i < n_groups - 1:
            mask = (factor_vals >= thresholds[i]) & (factor_vals < thresholds[i+1])
        else:
            mask = (factor_vals >= thresholds[i]) & (factor_vals <= thresholds[i+1])

        group_returns = returns[mask]
        if len(group_returns) > 0:
            results.append({
                'group': f'Q{i+1}',
                'count': int(len(group_returns)),
                'avg_return': float(np.mean(group_returns)),
                'std_return': float(np.std(group_returns)),
                'win_rate': float(np.sum(group_returns > 0) / len(group_returns)),
                'sharpe': float(np.mean(group_returns) / np.std(group_returns) * np.sqrt(252)) if np.std(group_returns) > 0 else 0,
            })

    return results


def backtest_factor_strategy(df: pl.DataFrame, factor_name: str,
                            direction: str = 'short',  # 'short' = 因子值越小越好, 'long' = 越大越好
                            top_n: int = 5,
                            threshold_quantile: float = None) -> Dict:
    """回測因子策略"""

    valid_df = df.filter(
        pl.col(factor_name).is_not_null() &
        pl.col('short_return').is_not_null() &
        pl.col(factor_name).is_finite()
    )

    all_dates = sorted(valid_df.select('date').unique().to_series().to_list())

    daily_returns = []
    daily_win_rates = []
    daily_counts = []

    for date in all_dates:
        day_df = valid_df.filter(pl.col('date') == date)

        if len(day_df) < top_n:
            continue

        # 根據方向排序
        if direction == 'short':
            # 因子值越小越好
            selected = day_df.sort(factor_name).head(top_n)
        else:
            # 因子值越大越好
            selected = day_df.sort(factor_name, descending=True).head(top_n)

        returns = selected['short_return'].to_numpy()

        if len(returns) > 0:
            daily_returns.append(np.mean(returns))
            daily_win_rates.append(np.sum(returns > 0) / len(returns))
            daily_counts.append(len(returns))

    if len(daily_returns) < 20:
        return None

    returns = np.array(daily_returns)

    # 計算績效
    cumulative = np.cumprod(1 + returns)
    max_dd = 0
    for i in range(len(cumulative)):
        dd = (np.max(cumulative[:i+1]) - cumulative[i]) / np.max(cumulative[:i+1])
        if dd > max_dd:
            max_dd = dd

    sharpe = np.mean(returns) / np.std(returns) * np.sqrt(252) if np.std(returns) > 0 else 0

    return {
        'factor': factor_name,
        'direction': direction,
        'top_n': top_n,
        'trading_days': len(daily_returns),
        'avg_trades_per_day': float(np.mean(daily_counts)),
        'avg_daily_return': float(np.mean(returns)),
        'std_daily_return': float(np.std(returns)),
        'annual_return': float(np.mean(returns) * 252),
        'sharpe': float(sharpe),
        'max_drawdown': float(max_dd),
        'avg_win_rate': float(np.mean(daily_win_rates)),
        'total_return': float(np.prod(1 + returns) - 1),
    }


def find_best_factor_combination(df: pl.DataFrame, top_factors: List[str],
                                factor_directions: Dict[str, str],
                                top_n: int = 5) -> Dict:
    """嘗試因子組合"""

    valid_df = df.clone()

    # 標準化因子並計算綜合分數
    for factor in top_factors:
        if factor not in valid_df.columns:
            continue

        # Z-score 標準化
        valid_df = valid_df.with_columns([
            ((pl.col(factor) - pl.col(factor).mean()) / pl.col(factor).std())
            .alias(f'{factor}_zscore')
        ])

        # 根據方向調整符號
        if factor_directions.get(factor, 'short') == 'long':
            valid_df = valid_df.with_columns([
                (-pl.col(f'{factor}_zscore')).alias(f'{factor}_zscore')
            ])

    # 計算綜合分數（加權平均）
    zscore_cols = [f'{f}_zscore' for f in top_factors if f'{f}_zscore' in valid_df.columns]

    if len(zscore_cols) == 0:
        return None

    # 簡單等權重
    valid_df = valid_df.with_columns([
        sum([pl.col(c) for c in zscore_cols]).alias('composite_score')
    ])

    # 回測
    all_dates = sorted(valid_df.select('date').unique().to_series().to_list())

    daily_returns = []
    daily_win_rates = []

    for date in all_dates:
        day_df = valid_df.filter(
            (pl.col('date') == date) &
            pl.col('composite_score').is_not_null() &
            pl.col('composite_score').is_finite()
        )

        if len(day_df) < top_n:
            continue

        # 選分數最低的（因為已經調整過方向）
        selected = day_df.sort('composite_score').head(top_n)
        returns = selected['short_return'].to_numpy()

        if len(returns) > 0:
            daily_returns.append(np.mean(returns))
            daily_win_rates.append(np.sum(returns > 0) / len(returns))

    if len(daily_returns) < 20:
        return None

    returns = np.array(daily_returns)

    cumulative = np.cumprod(1 + returns)
    max_dd = 0
    for i in range(len(cumulative)):
        dd = (np.max(cumulative[:i+1]) - cumulative[i]) / np.max(cumulative[:i+1])
        if dd > max_dd:
            max_dd = dd

    sharpe = np.mean(returns) / np.std(returns) * np.sqrt(252) if np.std(returns) > 0 else 0

    return {
        'factors': top_factors,
        'trading_days': len(daily_returns),
        'avg_daily_return': float(np.mean(returns)),
        'annual_return': float(np.mean(returns) * 252),
        'sharpe': float(sharpe),
        'max_drawdown': float(max_dd),
        'avg_win_rate': float(np.mean(daily_win_rates)),
    }


def main():
    logger.info("=" * 80)
    logger.info("因子研究：探索日內做空有效因子")
    logger.info("=" * 80)

    # ========== 載入數據 ==========
    logger.info(f"\n[載入 Train 數據: {TRAIN_START} ~ {TRAIN_END}]")
    train_df = load_clean_data(TRAIN_START, TRAIN_END)
    logger.info(f"乾淨數據: {len(train_df):,} 筆")

    # 計算因子
    logger.info("\n[計算因子]")
    train_df = calculate_all_factors(train_df)

    # ========== 因子列表 ==========
    factors_to_test = [
        'prev_intraday_return',   # 前日日內報酬
        'prev_close_return',      # 前日總報酬
        'gap',                    # 跳空缺口
        'return_3d',              # 3日累積報酬
        'return_5d',              # 5日累積報酬
        'prev_volume_ratio',      # 前日成交量比
        'volume_ratio_5d',        # 5日成交量比
        'prev_intraday_range',    # 前日日內振幅
        'volatility_5d',          # 5日波動率
        'prev_price_vs_ma5',      # 價格相對 MA5
        'prev_price_vs_ma20',     # 價格相對 MA20
        'prev_close_position',    # 收盤位置
        'prev_trade_value',       # 前日成交金額
    ]

    # ========== Phase 1: IC 分析 ==========
    logger.info("\n" + "=" * 70)
    logger.info("Phase 1: 因子 IC 分析")
    logger.info("=" * 70)

    ic_results = []
    for factor in factors_to_test:
        result = calculate_factor_ic(train_df, factor)
        if result:
            ic_results.append(result)
            logger.info(f"\n{factor}:")
            logger.info(f"  IC Mean: {result['ic_mean']:+.4f}")
            logger.info(f"  IC IR: {result['ic_ir']:+.2f}")
            logger.info(f"  IC 正比例: {result['ic_positive_ratio']:.1%}")
            logger.info(f"  方向: {'因子值越大→做空越賺' if result['direction'] == 'long' else '因子值越小→做空越賺'}")

    # 按 IC IR 絕對值排序
    ic_results = sorted(ic_results, key=lambda x: abs(x['ic_ir']), reverse=True)

    logger.info("\n[因子 IC IR 排名]")
    for i, r in enumerate(ic_results[:10], 1):
        logger.info(f"  {i}. {r['factor']}: IC_IR={r['ic_ir']:+.2f}, IC_Mean={r['ic_mean']:+.4f}")

    # ========== Phase 2: 分組回測 ==========
    logger.info("\n" + "=" * 70)
    logger.info("Phase 2: 因子分組回測（Top 5 因子）")
    logger.info("=" * 70)

    top_factors = [r['factor'] for r in ic_results[:5]]
    factor_directions = {r['factor']: r['direction'] for r in ic_results}

    quantile_results = {}
    for factor in top_factors:
        result = analyze_factor_quantiles(train_df, factor)
        if result:
            quantile_results[factor] = result
            logger.info(f"\n{factor} 分組:")
            for g in result:
                logger.info(f"  {g['group']}: avg_ret={g['avg_return']:+.4%}, win_rate={g['win_rate']:.1%}, sharpe={g['sharpe']:.2f}")

            spread = result[0]['avg_return'] - result[-1]['avg_return']
            logger.info(f"  Q1-Q5 Spread: {spread:+.4%}")

    # ========== Phase 3: 單因子策略回測 (Train) ==========
    logger.info("\n" + "=" * 70)
    logger.info("Phase 3: 單因子策略回測 (Train, Top 5)")
    logger.info("=" * 70)

    single_factor_results = {}
    for factor in top_factors:
        direction = factor_directions.get(factor, 'short')
        # IC > 0 表示因子值越大，做空報酬越高，所以選因子值最大的
        # IC < 0 表示因子值越小，做空報酬越高，所以選因子值最小的
        actual_direction = 'long' if direction == 'long' else 'short'

        result = backtest_factor_strategy(train_df, factor, direction=actual_direction, top_n=5)
        if result:
            single_factor_results[factor] = result
            logger.info(f"\n{factor} (選 {actual_direction} 方向 Top 5):")
            logger.info(f"  年化報酬: {result['annual_return']:+.2%}")
            logger.info(f"  Sharpe: {result['sharpe']:.2f}")
            logger.info(f"  勝率: {result['avg_win_rate']:.1%}")
            logger.info(f"  最大回撤: {result['max_drawdown']:.1%}")

    # ========== Phase 4: 因子組合 (Train) ==========
    logger.info("\n" + "=" * 70)
    logger.info("Phase 4: 因子組合回測 (Train)")
    logger.info("=" * 70)

    # 嘗試不同因子組合
    combination_results = []

    # 最佳單因子
    best_single = max(single_factor_results.items(), key=lambda x: x[1]['sharpe'])
    logger.info(f"\n最佳單因子: {best_single[0]}, Sharpe={best_single[1]['sharpe']:.2f}")

    # Top 2 因子組合
    if len(top_factors) >= 2:
        for i in range(len(top_factors)):
            for j in range(i+1, len(top_factors)):
                factors = [top_factors[i], top_factors[j]]
                result = find_best_factor_combination(train_df, factors, factor_directions, top_n=5)
                if result:
                    combination_results.append(result)

    # Top 3 因子組合
    if len(top_factors) >= 3:
        for i in range(len(top_factors)):
            for j in range(i+1, len(top_factors)):
                for k in range(j+1, len(top_factors)):
                    factors = [top_factors[i], top_factors[j], top_factors[k]]
                    result = find_best_factor_combination(train_df, factors, factor_directions, top_n=5)
                    if result:
                        combination_results.append(result)

    # 排序組合結果
    combination_results = sorted(combination_results, key=lambda x: x['sharpe'], reverse=True)

    logger.info("\n[最佳因子組合 (Top 5)]")
    for i, r in enumerate(combination_results[:5], 1):
        logger.info(f"  {i}. {'+'.join(r['factors'])}")
        logger.info(f"     Sharpe={r['sharpe']:.2f}, 年化={r['annual_return']:+.2%}, 勝率={r['avg_win_rate']:.1%}")

    # ========== Phase 5: Validation ==========
    logger.info("\n" + "=" * 70)
    logger.info("Phase 5: Validation 驗證")
    logger.info("=" * 70)

    logger.info(f"\n[載入 Validation 數據: {VAL_START} ~ {VAL_END}]")
    val_df = load_clean_data(VAL_START, VAL_END)
    val_df = calculate_all_factors(val_df)
    logger.info(f"乾淨數據: {len(val_df):,} 筆")

    # 最佳單因子在 Validation
    logger.info("\n[最佳單因子 Validation]")
    best_factor = best_single[0]
    best_direction = factor_directions.get(best_factor, 'short')
    actual_direction = 'long' if best_direction == 'long' else 'short'

    val_single = backtest_factor_strategy(val_df, best_factor, direction=actual_direction, top_n=5)
    if val_single:
        logger.info(f"{best_factor} Validation:")
        logger.info(f"  年化報酬: {val_single['annual_return']:+.2%}")
        logger.info(f"  Sharpe: {val_single['sharpe']:.2f}")
        logger.info(f"  勝率: {val_single['avg_win_rate']:.1%}")
        logger.info(f"  最大回撤: {val_single['max_drawdown']:.1%}")

    # 最佳組合在 Validation
    logger.info("\n[最佳組合 Validation]")
    if combination_results:
        best_combo = combination_results[0]
        val_combo = find_best_factor_combination(val_df, best_combo['factors'], factor_directions, top_n=5)
        if val_combo:
            logger.info(f"{'+'.join(best_combo['factors'])} Validation:")
            logger.info(f"  年化報酬: {val_combo['annual_return']:+.2%}")
            logger.info(f"  Sharpe: {val_combo['sharpe']:.2f}")
            logger.info(f"  勝率: {val_combo['avg_win_rate']:.1%}")
            logger.info(f"  最大回撤: {val_combo['max_drawdown']:.1%}")

    # ========== 保存報告 ==========
    report = {
        'config': {
            'train_period': {'start': TRAIN_START, 'end': TRAIN_END},
            'val_period': {'start': VAL_START, 'end': VAL_END},
            'top_n': 5,
        },
        'ic_analysis': ic_results,
        'top_factors': top_factors,
        'factor_directions': factor_directions,
        'quantile_results': quantile_results,
        'single_factor_train': single_factor_results,
        'combinations_train': combination_results[:10],
        'best_single_validation': val_single,
        'best_combo_validation': val_combo if combination_results else None,
    }

    report_file = REPORT_DIR / 'factor_research_report.json'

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

    logger.info(f"\n報告已保存: {report_file}")

    # ========== 最終總結 ==========
    logger.info("\n" + "=" * 80)
    logger.info("研究總結")
    logger.info("=" * 80)

    logger.info("\n[最有效因子（按 IC IR 排序）]")
    for i, r in enumerate(ic_results[:5], 1):
        logger.info(f"  {i}. {r['factor']}: IC_IR={r['ic_ir']:+.2f}")

    logger.info(f"\n[推薦策略]")
    if val_single and val_single['sharpe'] > 0:
        logger.info(f"  單因子: {best_factor}")
        logger.info(f"    Train: Sharpe={best_single[1]['sharpe']:.2f}, 年化={best_single[1]['annual_return']:+.2%}")
        logger.info(f"    Val:   Sharpe={val_single['sharpe']:.2f}, 年化={val_single['annual_return']:+.2%}")

    if val_combo and val_combo['sharpe'] > 0:
        logger.info(f"\n  組合因子: {'+'.join(best_combo['factors'])}")
        logger.info(f"    Train: Sharpe={best_combo['sharpe']:.2f}, 年化={best_combo['annual_return']:+.2%}")
        logger.info(f"    Val:   Sharpe={val_combo['sharpe']:.2f}, 年化={val_combo['annual_return']:+.2%}")

    return report


if __name__ == '__main__':
    main()
