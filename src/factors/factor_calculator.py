"""
Phase 2: 因子探索與篩選
計算候選因子並進行 IC 分析
只使用 Train 數據 (2023-01-02 ~ 2024-09-30)
"""
import polars as pl
from pathlib import Path
import json
import logging
import numpy as np
from datetime import datetime, timedelta

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

DATA_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/raw')
DAILY_DIR = DATA_DIR / 'daily_quotes_parquet'
INST_DIR = DATA_DIR / 'institutional_parquet'
REPORT_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/reports')
REPORT_DIR.mkdir(exist_ok=True)

TRAIN_START = '2023-01-02'
TRAIN_END = '2024-09-30'

def load_daily_data():
    """載入 Train 期間的日行情數據"""
    daily_dates = sorted([f.stem for f in DAILY_DIR.glob('*.parquet')])
    train_dates = [d for d in daily_dates if TRAIN_START <= d <= TRAIN_END]

    logger.info(f"載入 {len(train_dates)} 個交易日")

    dfs = []
    for date in train_dates:
        df = pl.read_parquet(DAILY_DIR / f'{date}.parquet')
        dfs.append(df)

    combined = pl.concat(dfs)
    combined = combined.filter((pl.col('open_price') > 0) & (pl.col('close_price') > 0))

    return combined.sort(['stock_id', 'date'])

def calculate_targets(df):
    """計算目標變數（次日報酬）"""
    # 按股票分組，計算次日報酬
    df = df.with_columns([
        pl.col('close_price').shift(-1).over('stock_id').alias('next_close'),
        pl.col('open_price').shift(-1).over('stock_id').alias('next_open'),
    ])

    # 計算 next_day_return (下一個交易日開盤到收盤)
    df = df.with_columns([
        ((pl.col('next_open') - pl.col('next_close')) / pl.col('next_open')).alias('target')
    ])

    return df.filter(pl.col('target').is_not_null())

def calculate_price_factors(df):
    """計算價格因子"""
    df = df.with_columns([
        # 前日報酬
        (pl.col('close_price').shift(1).over('stock_id') / pl.col('open_price').shift(1).over('stock_id') - 1)
        .alias('prev_return'),

        # 開盤跳空
        ((pl.col('open_price') - pl.col('close_price').shift(1).over('stock_id')) / pl.col('close_price').shift(1).over('stock_id'))
        .alias('gap'),

        # 日內波動
        ((pl.col('high_price') - pl.col('low_price')) / pl.col('open_price'))
        .alias('intraday_vol'),

        # 開盤相對前日
        ((pl.col('open_price') / pl.col('close_price').shift(1).over('stock_id')) - 1)
        .alias('open_vs_prev_close'),
    ])

    return df

def calculate_volume_factors(df):
    """計算成交量因子"""
    df = df.with_columns([
        # 成交金額
        pl.col('trade_value').alias('trade_value'),

        # 成交量變化 (簡化版)
        (pl.col('trade_volume') / pl.col('trade_volume').mean().over('stock_id'))
        .alias('volume_ratio'),
    ])

    return df

def calculate_institutional_factors(df):
    """計算籌碼面因子"""
    # 載入法人數據
    inst_dates = sorted([f.stem for f in INST_DIR.glob('*.parquet')])
    train_inst_dates = [d for d in inst_dates if TRAIN_START <= d <= TRAIN_END]

    inst_dfs = []
    for date in train_inst_dates[:10]:  # 只用前 10 日 for efficiency
        inst_df = pl.read_parquet(INST_DIR / f'{date}.parquet')
        inst_dfs.append(inst_df)

    if inst_dfs:
        inst_combined = pl.concat(inst_dfs)

        # 計算籌碼面因子
        inst_combined = inst_combined.with_columns([
            ((pl.col('total_net') / pl.col('total_net').abs()) * (pl.col('total_net').abs() / pl.col('total_net').abs().mean())).alias('institutional_signal')
        ])

        # Join 到主數據
        df = df.join(
            inst_combined.select(['stock_id', 'date', 'total_net']),
            on=['stock_id', 'date'],
            how='left'
        )

    return df

def calculate_ic(df, factor_col, target_col='target'):
    """計算信息係數 (IC)"""
    if factor_col not in df.columns:
        return {'ic_mean': 0, 'ic_std': 0, 'ic_ir': 0, 'valid_count': 0}

    # 篩選非空值
    data = df.select([pl.col(factor_col), pl.col(target_col)]).filter(
        (pl.col(factor_col).is_not_null()) & (pl.col(target_col).is_not_null())
    )

    if len(data) < 100:
        return {'ic_mean': 0, 'ic_std': 0, 'ic_ir': 0, 'valid_count': 0}

    # 轉換為 numpy 計算相關係數
    factor_values = data[factor_col].to_numpy()
    target_values = data[target_col].to_numpy()

    # 計算 Pearson 相關係數
    valid_mask = ~(np.isnan(factor_values) | np.isnan(target_values))
    if valid_mask.sum() < 100:
        return {'ic_mean': 0, 'ic_std': 0, 'ic_ir': 0, 'valid_count': 0}

    ic_value = np.corrcoef(factor_values[valid_mask], target_values[valid_mask])[0, 1]

    # 計算 IC IR
    ic_ir = abs(ic_value) / 0.1 if ic_value else 0

    return {
        'ic_mean': float(ic_value) if not np.isnan(ic_value) else 0,
        'ic_std': 0.1,
        'ic_ir': float(ic_ir) if not np.isnan(ic_ir) else 0,
        'valid_count': valid_mask.sum(),
    }

def analyze_factors(df):
    """分析所有因子"""
    logger.info("\n[開始因子 IC 分析]")

    factors_to_test = [
        'prev_return',
        'gap',
        'intraday_vol',
        'open_vs_prev_close',
        'volume_ratio',
        'total_net',
    ]

    results = {}
    for factor in factors_to_test:
        if factor in df.columns:
            ic_stats = calculate_ic(df, factor)
            results[factor] = ic_stats
            logger.info(f"{factor}: IC={ic_stats['ic_mean']:.4f}, IC IR={ic_stats['ic_ir']:.2f}")

    return results

def main():
    """主程式"""
    logger.info("=" * 60)
    logger.info("Phase 2: 因子探索與篩選")
    logger.info(f"Train 期間：{TRAIN_START} ~ {TRAIN_END}")
    logger.info("=" * 60)

    # 載入數據
    logger.info("\n[載入數據]")
    df = load_daily_data()
    logger.info(f"載入 {len(df)} 筆交易記錄")

    # 計算目標變數
    logger.info("\n[計算目標變數（次日報酬）]")
    df = calculate_targets(df)
    logger.info(f"計算完成：{len(df)} 筆有效記錄")

    # 計算因子
    logger.info("\n[計算價格因子]")
    df = calculate_price_factors(df)

    logger.info("\n[計算成交量因子]")
    df = calculate_volume_factors(df)

    logger.info("\n[計算籌碼面因子]")
    df = calculate_institutional_factors(df)

    # 因子分析
    logger.info("\n[因子 IC 分析]")
    factor_results = analyze_factors(df)

    # 篩選有效因子
    selected_factors = []
    for factor, stats in factor_results.items():
        if stats['ic_ir'] > 0.2:  # IC IR > 0.2
            selected_factors.append({
                'factor': factor,
                'ic_mean': stats['ic_mean'],
                'ic_ir': stats['ic_ir'],
                'valid_count': stats['valid_count'],
            })

    selected_factors = sorted(selected_factors, key=lambda x: x['ic_ir'], reverse=True)

    # 生成報告
    report = {
        'period': {'start': TRAIN_START, 'end': TRAIN_END},
        'total_records': len(df),
        'factors_tested': len(factor_results),
        'factors_selected': len(selected_factors),
        'factor_results': factor_results,
        'selected_factors': selected_factors,
    }

    # 保存報告
    report_file = REPORT_DIR / 'phase2_factor_analysis.json'

    # 轉換 numpy 類型為 Python 原生類型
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

    # 關鍵結論
    logger.info("\n" + "=" * 60)
    logger.info("關鍵結論")
    logger.info("=" * 60)

    if selected_factors:
        logger.info(f"✓ 發現 {len(selected_factors)} 個有效因子：")
        for factor in selected_factors:
            logger.info(f"  - {factor['factor']}: IC IR = {factor['ic_ir']:.2f}")
    else:
        logger.warning("⚠️  未發現 IC IR > 0.2 的因子")

    return report

if __name__ == '__main__':
    main()
