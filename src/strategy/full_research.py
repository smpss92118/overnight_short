"""
完整策略研究流程（Phase 0-5）
使用乾淨數據從頭開始

數據品質過濾：
1. 成交值 >= 1000萬
2. 價格變動次數 >= 50（排除暫停交易）
3. 價格標準差 >= 1（排除價格不動的股票）
4. 去除重複數據
"""
import polars as pl
import numpy as np
import json
import logging
from pathlib import Path
from datetime import datetime
from scipy import stats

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

# 數據品質過濾參數
MIN_TRADE_VALUE = 10_000_000  # 最小成交值 1000萬
MIN_UNIQUE_PRICES = 50  # 最少價格變動次數
MIN_PRICE_STD = 1.0  # 最小價格標準差


def load_and_clean_data(start_date: str, end_date: str) -> pl.DataFrame:
    """載入並清理數據"""
    logger.info(f"載入數據: {start_date} ~ {end_date}")

    dates = sorted([f.stem for f in DATA_DIR.glob('*.parquet')
                   if start_date <= f.stem <= end_date])

    # 核心欄位
    core_cols = ['stock_id', 'stock_name', 'trade_volume', 'trade_value',
                 'open_price', 'high_price', 'low_price', 'close_price',
                 'change', 'transaction', 'date', 'market']

    dfs = []
    for d in dates:
        df = pl.read_parquet(DATA_DIR / f'{d}.parquet')
        df = df.select([c for c in core_cols if c in df.columns])
        # 去重
        df = df.unique(subset=['stock_id', 'date'], keep='first')
        dfs.append(df)

    combined = pl.concat(dfs)

    # 基本過濾
    combined = combined.filter(
        (pl.col('open_price') > 0) &
        (pl.col('close_price') > 0) &
        (pl.col('trade_value') >= MIN_TRADE_VALUE)  # 成交值 >= 1000萬
    )

    logger.info(f"基本過濾後: {len(combined)} 筆")
    return combined.sort(['stock_id', 'date'])


def identify_healthy_stocks(df: pl.DataFrame) -> list:
    """識別健康股票（排除數據異常的股票）"""
    logger.info("識別健康股票...")

    # 計算每支股票的品質指標
    stock_quality = df.group_by('stock_id').agg([
        pl.col('open_price').std().alias('open_std'),
        pl.col('open_price').n_unique().alias('unique_opens'),
        pl.col('trade_value').mean().alias('avg_trade_value'),
        pl.col('trade_value').filter(pl.col('trade_value') >= MIN_TRADE_VALUE).len().alias('valid_days'),
        pl.len().alias('total_days'),
    ])

    # 過濾健康股票
    healthy = stock_quality.filter(
        (pl.col('unique_opens') >= MIN_UNIQUE_PRICES) &
        (pl.col('open_std') >= MIN_PRICE_STD) &
        (pl.col('valid_days') >= 20)  # 至少 20 個有效交易日
    )

    healthy_stocks = healthy['stock_id'].to_list()

    logger.info(f"健康股票: {len(healthy_stocks)} / {len(stock_quality)}")
    return healthy_stocks


def calculate_factors(df: pl.DataFrame) -> pl.DataFrame:
    """計算所有因子"""
    # 前日報酬
    df = df.with_columns([
        (pl.col('close_price').shift(1).over('stock_id') /
         pl.col('open_price').shift(1).over('stock_id') - 1).alias('prev_return'),
    ])

    # 做空報酬
    df = df.with_columns([
        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price')).alias('gross_return'),
        ((pl.col('open_price') - pl.col('close_price')) / pl.col('open_price') - TRANSACTION_COST).alias('net_return'),
        (((pl.col('close_price') - pl.col('open_price')) / pl.col('open_price')) >= 0.098).alias('is_limit_up'),
    ])

    # 日內波動
    df = df.with_columns([
        ((pl.col('high_price') - pl.col('low_price')) / pl.col('open_price')).alias('intraday_vol'),
    ])

    # 成交量相關
    df = df.with_columns([
        pl.col('trade_volume').rolling_mean(5).over('stock_id').alias('vol_ma5'),
    ])
    df = df.with_columns([
        (pl.col('trade_volume') / pl.col('vol_ma5')).alias('volume_ratio'),
    ])

    # 過濾無效數據
    df = df.filter(pl.col('prev_return').is_not_null())

    return df


# ============================================================
# Phase 0: 數據品質報告
# ============================================================
def phase0_data_quality(train_df: pl.DataFrame, healthy_stocks: list) -> dict:
    """Phase 0: 數據品質檢查"""
    logger.info("\n" + "=" * 70)
    logger.info("Phase 0: 數據品質檢查")
    logger.info("=" * 70)

    total_stocks = train_df.select('stock_id').unique().height
    total_records = len(train_df)
    total_dates = train_df.select('date').unique().height

    # 過濾後數據
    clean_df = train_df.filter(pl.col('stock_id').is_in(healthy_stocks))
    clean_records = len(clean_df)

    report = {
        'total_stocks': total_stocks,
        'healthy_stocks': len(healthy_stocks),
        'filtered_stocks': total_stocks - len(healthy_stocks),
        'total_records': total_records,
        'clean_records': clean_records,
        'total_dates': total_dates,
        'filter_criteria': {
            'min_trade_value': MIN_TRADE_VALUE,
            'min_unique_prices': MIN_UNIQUE_PRICES,
            'min_price_std': MIN_PRICE_STD,
        }
    }

    logger.info(f"總股票數: {total_stocks}")
    logger.info(f"健康股票數: {len(healthy_stocks)} ({len(healthy_stocks)/total_stocks*100:.1f}%)")
    logger.info(f"過濾掉: {total_stocks - len(healthy_stocks)} 支")
    logger.info(f"總記錄數: {total_records:,}")
    logger.info(f"乾淨記錄數: {clean_records:,} ({clean_records/total_records*100:.1f}%)")
    logger.info(f"交易日數: {total_dates}")

    return report


# ============================================================
# Phase 1: Baseline 統計
# ============================================================
def phase1_baseline(df: pl.DataFrame) -> dict:
    """Phase 1: Baseline 統計分析"""
    logger.info("\n" + "=" * 70)
    logger.info("Phase 1: Baseline 統計（開盤做空、收盤回補）")
    logger.info("=" * 70)

    # 計算所有交易的做空報酬
    returns = df['net_return'].to_numpy()

    baseline = {
        'total_trades': len(returns),
        'avg_return': float(np.mean(returns)),
        'std_return': float(np.std(returns)),
        'median_return': float(np.median(returns)),
        'win_rate': float(np.sum(returns > 0) / len(returns)),
        'avg_win': float(np.mean(returns[returns > 0])) if np.sum(returns > 0) > 0 else 0,
        'avg_loss': float(np.mean(returns[returns < 0])) if np.sum(returns < 0) > 0 else 0,
        'annual_return': float(np.mean(returns) * 252),
        'sharpe': float(np.mean(returns) / np.std(returns) * np.sqrt(252)) if np.std(returns) > 0 else 0,
    }

    logger.info(f"總交易數: {baseline['total_trades']:,}")
    logger.info(f"平均報酬: {baseline['avg_return']:.4%}")
    logger.info(f"報酬標準差: {baseline['std_return']:.4%}")
    logger.info(f"勝率: {baseline['win_rate']:.2%}")
    logger.info(f"平均獲利: {baseline['avg_win']:.4%}")
    logger.info(f"平均虧損: {baseline['avg_loss']:.4%}")
    logger.info(f"年化報酬: {baseline['annual_return']:.2%}")
    logger.info(f"Sharpe Ratio: {baseline['sharpe']:.2f}")

    # Baseline 結論
    if baseline['avg_return'] < -TRANSACTION_COST:
        logger.warning("⚠️ Baseline 淨報酬為負，策略基本不可行")
    else:
        logger.info("✓ Baseline 淨報酬為正，策略有基礎")

    return baseline


# ============================================================
# Phase 2: 因子分析
# ============================================================
def phase2_factor_analysis(df: pl.DataFrame) -> dict:
    """Phase 2: 因子探索與 IC/IR 分析"""
    logger.info("\n" + "=" * 70)
    logger.info("Phase 2: 因子分析（IC/IR）")
    logger.info("=" * 70)

    factors = ['prev_return', 'intraday_vol', 'volume_ratio']
    results = {}

    for factor in factors:
        if factor not in df.columns:
            continue

        # 過濾有效數據
        valid_df = df.filter(pl.col(factor).is_not_null())
        if len(valid_df) < 100:
            continue

        # 計算每日 IC (因子與次日報酬的相關性)
        daily_ics = []
        all_dates = sorted(valid_df.select('date').unique().to_series().to_list())

        for date in all_dates:
            day_df = valid_df.filter(pl.col('date') == date)
            if len(day_df) < 20:
                continue

            factor_vals = day_df[factor].to_numpy()
            return_vals = day_df['net_return'].to_numpy()

            # Spearman 相關係數
            if np.std(factor_vals) > 0 and np.std(return_vals) > 0:
                ic, _ = stats.spearmanr(factor_vals, return_vals)
                if not np.isnan(ic):
                    daily_ics.append(ic)

        if len(daily_ics) < 10:
            continue

        ic_mean = np.mean(daily_ics)
        ic_std = np.std(daily_ics)
        ic_ir = ic_mean / ic_std if ic_std > 0 else 0

        results[factor] = {
            'ic_mean': float(ic_mean),
            'ic_std': float(ic_std),
            'ic_ir': float(ic_ir),
            'ic_positive_ratio': float(np.sum(np.array(daily_ics) > 0) / len(daily_ics)),
            'sample_days': len(daily_ics),
        }

        logger.info(f"\n{factor}:")
        logger.info(f"  IC Mean: {ic_mean:.4f}")
        logger.info(f"  IC Std: {ic_std:.4f}")
        logger.info(f"  IC IR: {ic_ir:.2f}")
        logger.info(f"  IC 正比例: {results[factor]['ic_positive_ratio']:.2%}")

    # prev_return 分組回測
    logger.info("\n[prev_return 分組回測]")
    valid_df = df.filter(pl.col('prev_return').is_not_null())

    # 分成 5 組
    quantiles = [0, 0.2, 0.4, 0.6, 0.8, 1.0]
    prev_returns = valid_df['prev_return'].to_numpy()
    net_returns = valid_df['net_return'].to_numpy()

    thresholds = np.quantile(prev_returns, quantiles)

    group_results = []
    for i in range(5):
        mask = (prev_returns >= thresholds[i]) & (prev_returns < thresholds[i+1])
        if i == 4:  # 最後一組包含最大值
            mask = (prev_returns >= thresholds[i]) & (prev_returns <= thresholds[i+1])

        group_returns = net_returns[mask]
        if len(group_returns) > 0:
            group_results.append({
                'group': f'Q{i+1}',
                'count': len(group_returns),
                'avg_return': float(np.mean(group_returns)),
                'win_rate': float(np.sum(group_returns > 0) / len(group_returns)),
            })
            logger.info(f"  Q{i+1}: count={len(group_returns):,}, avg_ret={np.mean(group_returns):.4%}, win_rate={np.sum(group_returns > 0) / len(group_returns):.2%}")

    results['prev_return_groups'] = group_results

    # Q1 vs Q5 差異
    if len(group_results) >= 5:
        spread = group_results[0]['avg_return'] - group_results[4]['avg_return']
        logger.info(f"\n  Q1-Q5 Spread: {spread:.4%}")
        results['q1_q5_spread'] = float(spread)

    return results


# ============================================================
# Phase 3-4: 策略回測
# ============================================================
def phase3_4_backtest(df: pl.DataFrame, prev_return_threshold: float = -0.01) -> dict:
    """Phase 3-4: 策略回測"""
    logger.info("\n" + "=" * 70)
    logger.info(f"Phase 3-4: 策略回測 (prev_return < {prev_return_threshold*100}%)")
    logger.info("=" * 70)

    all_dates = sorted(df.select('date').unique().to_series().to_list())

    daily_stats = []
    held_positions = {}

    for idx, date_val in enumerate(all_dates):
        day_df = df.filter(pl.col('date') == date_val)

        # 篩選信號
        signals = day_df.filter(pl.col('prev_return') < prev_return_threshold)

        daily_pnl = []

        # 處理前日持倉（漲停）
        prev_date = all_dates[idx - 1] if idx > 0 else None
        if prev_date and prev_date in held_positions:
            for stock_id, pos in held_positions[prev_date].items():
                cover = day_df.filter(pl.col('stock_id') == stock_id)
                if len(cover) > 0:
                    pnl = (pos['open_price'] - cover['open_price'][0]) / pos['open_price'] - TRANSACTION_COST
                    daily_pnl.append(pnl)
            del held_positions[prev_date]

        # 處理當日信號
        for row in signals.iter_rows(named=True):
            if row['is_limit_up']:
                if date_val not in held_positions:
                    held_positions[date_val] = {}
                held_positions[date_val][row['stock_id']] = {'open_price': row['open_price']}
            else:
                daily_pnl.append(row['net_return'])

        if len(daily_pnl) > 0:
            daily_stats.append({
                'date': date_val,
                'count': len(daily_pnl),
                'return': float(np.mean(daily_pnl)),
                'win_rate': float(np.sum(np.array(daily_pnl) > 0) / len(daily_pnl)),
            })

    # 計算績效
    if not daily_stats:
        return {'error': 'No trades'}

    returns = np.array([s['return'] for s in daily_stats])
    win_rates = [s['win_rate'] for s in daily_stats]
    counts = [s['count'] for s in daily_stats]

    # 最大回撤
    cumulative = np.cumprod(1 + returns)
    max_dd = 0
    for i in range(len(cumulative)):
        dd = (np.max(cumulative[:i+1]) - cumulative[i]) / np.max(cumulative[:i+1])
        if dd > max_dd:
            max_dd = dd

    sharpe = np.mean(returns) / np.std(returns) * np.sqrt(252) if np.std(returns) > 0 else 0

    metrics = {
        'trading_days': len(daily_stats),
        'total_trades': sum(counts),
        'avg_trades_per_day': float(np.mean(counts)),
        'avg_daily_return': float(np.mean(returns)),
        'std_daily_return': float(np.std(returns)),
        'annual_return': float(np.mean(returns) * 252),
        'sharpe': float(sharpe),
        'max_drawdown': float(max_dd),
        'avg_win_rate': float(np.mean(win_rates)),
    }

    logger.info(f"交易日數: {metrics['trading_days']}")
    logger.info(f"總交易數: {metrics['total_trades']:,}")
    logger.info(f"平均每日交易: {metrics['avg_trades_per_day']:.1f}")
    logger.info(f"日均報酬: {metrics['avg_daily_return']:.4%}")
    logger.info(f"年化報酬: {metrics['annual_return']:.2%}")
    logger.info(f"Sharpe Ratio: {metrics['sharpe']:.2f}")
    logger.info(f"最大回撤: {metrics['max_drawdown']:.2%}")
    logger.info(f"平均勝率: {metrics['avg_win_rate']:.2%}")

    return metrics


# ============================================================
# Phase 5: 精選策略
# ============================================================
def phase5_elite_selection(df: pl.DataFrame, prev_return_threshold: float = -0.01, top_n: int = 5) -> dict:
    """Phase 5: 精選股票策略"""
    logger.info("\n" + "=" * 70)
    logger.info(f"Phase 5: 精選 Top {top_n} 策略")
    logger.info("=" * 70)

    all_dates = sorted(df.select('date').unique().to_series().to_list())

    daily_stats = []
    held_positions = {}

    for idx, date_val in enumerate(all_dates):
        day_df = df.filter(pl.col('date') == date_val)

        # 篩選信號
        signals = day_df.filter(pl.col('prev_return') < prev_return_threshold)

        # 按 prev_return 排序，選 Top N
        if len(signals) > 0:
            signals = signals.sort('prev_return').head(top_n)

        daily_pnl = []

        # 處理前日持倉
        prev_date = all_dates[idx - 1] if idx > 0 else None
        if prev_date and prev_date in held_positions:
            for stock_id, pos in held_positions[prev_date].items():
                cover = day_df.filter(pl.col('stock_id') == stock_id)
                if len(cover) > 0:
                    pnl = (pos['open_price'] - cover['open_price'][0]) / pos['open_price'] - TRANSACTION_COST
                    daily_pnl.append(pnl)
            del held_positions[prev_date]

        # 處理當日信號
        for row in signals.iter_rows(named=True):
            if row['is_limit_up']:
                if date_val not in held_positions:
                    held_positions[date_val] = {}
                held_positions[date_val][row['stock_id']] = {'open_price': row['open_price']}
            else:
                daily_pnl.append(row['net_return'])

        if len(daily_pnl) > 0:
            daily_stats.append({
                'date': date_val,
                'count': len(daily_pnl),
                'return': float(np.mean(daily_pnl)),
                'win_rate': float(np.sum(np.array(daily_pnl) > 0) / len(daily_pnl)),
            })

    if not daily_stats:
        return {'error': 'No trades'}

    returns = np.array([s['return'] for s in daily_stats])
    win_rates = [s['win_rate'] for s in daily_stats]

    # 最大回撤
    cumulative = np.cumprod(1 + returns)
    max_dd = 0
    for i in range(len(cumulative)):
        dd = (np.max(cumulative[:i+1]) - cumulative[i]) / np.max(cumulative[:i+1])
        if dd > max_dd:
            max_dd = dd

    sharpe = np.mean(returns) / np.std(returns) * np.sqrt(252) if np.std(returns) > 0 else 0

    metrics = {
        'top_n': top_n,
        'trading_days': len(daily_stats),
        'coverage': len(daily_stats) / len(all_dates),
        'avg_daily_return': float(np.mean(returns)),
        'annual_return': float(np.mean(returns) * 252),
        'sharpe': float(sharpe),
        'max_drawdown': float(max_dd),
        'avg_win_rate': float(np.mean(win_rates)),
    }

    logger.info(f"Top {top_n} 策略:")
    logger.info(f"  交易日覆蓋率: {metrics['coverage']:.2%}")
    logger.info(f"  日均報酬: {metrics['avg_daily_return']:.4%}")
    logger.info(f"  年化報酬: {metrics['annual_return']:.2%}")
    logger.info(f"  Sharpe: {metrics['sharpe']:.2f}")
    logger.info(f"  最大回撤: {metrics['max_drawdown']:.2%}")
    logger.info(f"  平均勝率: {metrics['avg_win_rate']:.2%}")

    return metrics


# ============================================================
# 主程式
# ============================================================
def main():
    logger.info("=" * 80)
    logger.info("完整策略研究（使用乾淨數據）")
    logger.info("=" * 80)
    logger.info(f"數據品質過濾條件:")
    logger.info(f"  - 成交值 >= {MIN_TRADE_VALUE/1e6:.0f}M")
    logger.info(f"  - 價格變動次數 >= {MIN_UNIQUE_PRICES}")
    logger.info(f"  - 價格標準差 >= {MIN_PRICE_STD}")

    # ============ 載入 Train 數據 ============
    logger.info(f"\n[載入 Train 數據: {TRAIN_START} ~ {TRAIN_END}]")
    train_raw = load_and_clean_data(TRAIN_START, TRAIN_END)

    # 識別健康股票
    healthy_stocks = identify_healthy_stocks(train_raw)

    # 只保留健康股票
    train_df = train_raw.filter(pl.col('stock_id').is_in(healthy_stocks))
    logger.info(f"乾淨 Train 數據: {len(train_df):,} 筆")

    # 計算因子
    train_df = calculate_factors(train_df)

    # ============ Phase 0 ============
    phase0_report = phase0_data_quality(train_raw, healthy_stocks)

    # ============ Phase 1 ============
    phase1_report = phase1_baseline(train_df)

    # ============ Phase 2 ============
    phase2_report = phase2_factor_analysis(train_df)

    # ============ Phase 3-4: Train ============
    logger.info("\n[Train 期間回測]")
    train_backtest = phase3_4_backtest(train_df, prev_return_threshold=-0.01)

    # ============ 載入 Validation 數據 ============
    logger.info(f"\n[載入 Validation 數據: {VAL_START} ~ {VAL_END}]")
    val_raw = load_and_clean_data(VAL_START, VAL_END)
    val_df = val_raw.filter(pl.col('stock_id').is_in(healthy_stocks))
    val_df = calculate_factors(val_df)
    logger.info(f"乾淨 Validation 數據: {len(val_df):,} 筆")

    # ============ Phase 3-4: Validation ============
    logger.info("\n[Validation 期間回測]")
    val_backtest = phase3_4_backtest(val_df, prev_return_threshold=-0.01)

    # ============ Phase 5: 精選策略比較 ============
    logger.info("\n[Phase 5: 精選策略比較 (Validation)]")
    elite_results = {}
    for top_n in [3, 5, 8, 10]:
        elite_results[f'top_{top_n}'] = phase5_elite_selection(val_df, top_n=top_n)

    # ============ 最終報告 ============
    report = {
        'config': {
            'train_period': {'start': TRAIN_START, 'end': TRAIN_END},
            'val_period': {'start': VAL_START, 'end': VAL_END},
            'filters': {
                'min_trade_value': MIN_TRADE_VALUE,
                'min_unique_prices': MIN_UNIQUE_PRICES,
                'min_price_std': MIN_PRICE_STD,
            },
            'transaction_cost': TRANSACTION_COST,
        },
        'phase0_data_quality': phase0_report,
        'phase1_baseline': phase1_report,
        'phase2_factors': phase2_report,
        'phase3_4_train': train_backtest,
        'phase3_4_validation': val_backtest,
        'phase5_elite': elite_results,
    }

    # 保存報告
    report_file = REPORT_DIR / 'full_research_report.json'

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

    # ============ 總結 ============
    logger.info("\n" + "=" * 80)
    logger.info("研究總結")
    logger.info("=" * 80)

    logger.info(f"\n[數據品質]")
    logger.info(f"  健康股票: {phase0_report['healthy_stocks']} / {phase0_report['total_stocks']}")

    logger.info(f"\n[Baseline（全市場做空）]")
    logger.info(f"  日均報酬: {phase1_report['avg_return']:.4%}")
    logger.info(f"  勝率: {phase1_report['win_rate']:.2%}")

    logger.info(f"\n[prev_return 因子]")
    if 'prev_return' in phase2_report:
        logger.info(f"  IC Mean: {phase2_report['prev_return']['ic_mean']:.4f}")
        logger.info(f"  IC IR: {phase2_report['prev_return']['ic_ir']:.2f}")
    if 'q1_q5_spread' in phase2_report:
        logger.info(f"  Q1-Q5 Spread: {phase2_report['q1_q5_spread']:.4%}")

    logger.info(f"\n[Validation 績效]")
    logger.info(f"  全部交易 Sharpe: {val_backtest['sharpe']:.2f}")
    logger.info(f"  全部交易勝率: {val_backtest['avg_win_rate']:.2%}")

    logger.info(f"\n[精選策略 (Validation)]")
    for k, v in elite_results.items():
        if 'sharpe' in v:
            logger.info(f"  {k}: Sharpe={v['sharpe']:.2f}, 勝率={v['avg_win_rate']:.2%}, 日均報酬={v['avg_daily_return']:.4%}")

    return report


if __name__ == '__main__':
    main()
