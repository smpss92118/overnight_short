"""
Phase 0: 數據品質驗證
檢查日行情與法人數據的完整性、正確性、一致性
"""
import polars as pl
from pathlib import Path
from datetime import datetime, timedelta
import json
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

DATA_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/raw')
DAILY_DIR = DATA_DIR / 'daily_quotes_parquet'
INST_DIR = DATA_DIR / 'institutional_parquet'
REPORT_DIR = Path('/Users/sony/ml_stock/dilsy_short/data/reports')
REPORT_DIR.mkdir(exist_ok=True)

def get_all_dates(directory):
    """取得目錄中所有日期"""
    return sorted([f.stem for f in directory.glob('*.parquet')])

def validate_date_continuity():
    """檢查交易日連續性"""
    daily_dates = get_all_dates(DAILY_DIR)
    inst_dates = get_all_dates(INST_DIR)

    logger.info(f"日行情檔案數：{len(daily_dates)}")
    logger.info(f"法人數據檔案數：{len(inst_dates)}")
    logger.info(f"日行情日期範圍：{daily_dates[0]} ~ {daily_dates[-1]}")
    logger.info(f"法人數據日期範圍：{inst_dates[0]} ~ {inst_dates[-1]}")

    missing_in_inst = set(daily_dates) - set(inst_dates)
    missing_in_daily = set(inst_dates) - set(daily_dates)

    logger.info(f"日行情有但法人沒有的日期：{len(missing_in_inst)}")
    logger.info(f"法人有但日行情沒有的日期：{len(missing_in_daily)}")

    return {
        'daily_dates': daily_dates,
        'inst_dates': inst_dates,
        'missing_in_inst': list(missing_in_inst),
        'missing_in_daily': list(missing_in_daily)
    }

def validate_price_logic():
    """檢查價格邏輯（high >= max(open, close)，low <= min(open, close)）"""
    daily_dates = get_all_dates(DAILY_DIR)
    violations = []

    for date in daily_dates[:10]:  # 先檢查前 10 日
        path = DAILY_DIR / f'{date}.parquet'
        df = pl.read_parquet(path)

        # 檢查價格邏輯
        violations_in_date = df.filter(
            (pl.col('high_price') < pl.col('open_price')) |
            (pl.col('high_price') < pl.col('close_price')) |
            (pl.col('low_price') > pl.col('open_price')) |
            (pl.col('low_price') > pl.col('close_price')) |
            (pl.col('high_price') < pl.col('low_price'))
        )

        if len(violations_in_date) > 0:
            violations.extend([
                {'date': date, 'count': len(violations_in_date)}
            ])

    logger.info(f"價格邏輯違反數：{len(violations)}")
    return violations

def validate_avg_price():
    """檢查平均成交價 = trade_value / trade_volume"""
    daily_dates = get_all_dates(DAILY_DIR)
    anomalies = []

    for date in daily_dates[:10]:
        path = DAILY_DIR / f'{date}.parquet'
        df = pl.read_parquet(path)

        # 計算應該的 avg_price
        df_check = df.with_columns([
            (pl.col('trade_value') / pl.col('trade_volume')).alias('calc_avg_price')
        ])

        # 找出偏差 > 0.01 的
        diff = df_check.filter(
            (pl.col('trade_volume') > 0) &
            ((pl.col('avg_price') - pl.col('calc_avg_price')).abs() > 0.01)
        )

        if len(diff) > 0:
            anomalies.append({'date': date, 'count': len(diff)})

    logger.info(f"平均成交價異常數：{len(anomalies)}")
    return anomalies

def validate_join_consistency():
    """檢查日行情與法人數據的 join 一致性"""
    # 使用共同日期
    daily_dates = set(get_all_dates(DAILY_DIR))
    inst_dates = set(get_all_dates(INST_DIR))
    common_dates = sorted(daily_dates & inst_dates)

    logger.info(f"共同日期數：{len(common_dates)}")

    join_success = 0
    join_partial = 0

    for date in common_dates[:5]:  # 檢查前 5 日
        daily_df = pl.read_parquet(DAILY_DIR / f'{date}.parquet')
        inst_df = pl.read_parquet(INST_DIR / f'{date}.parquet')

        # Join
        joined = daily_df.select(['stock_id', 'date']).join(
            inst_df.select(['stock_id', 'date']),
            on=['stock_id', 'date'],
            how='inner'
        )

        join_rate = len(joined) / max(len(daily_df), len(inst_df))
        if join_rate > 0.95:
            join_success += 1
        else:
            join_partial += 1
            logger.warning(f"{date} join 成功率：{join_rate:.1%}")

    logger.info(f"join 成功率 > 95%：{join_success}/5")
    return {'join_success': join_success, 'join_partial': join_partial}

def main():
    """主程式"""
    logger.info("=" * 60)
    logger.info("Phase 0: 數據品質驗證")
    logger.info("=" * 60)

    report = {}

    # 1. 日期連續性
    logger.info("\n[檢查 1] 日期連續性")
    date_report = validate_date_continuity()
    report['date_continuity'] = date_report

    # 2. 價格邏輯
    logger.info("\n[檢查 2] 價格邏輯")
    price_violations = validate_price_logic()
    report['price_violations'] = price_violations

    # 3. 平均成交價
    logger.info("\n[檢查 3] 平均成交價")
    avg_price_anomalies = validate_avg_price()
    report['avg_price_anomalies'] = avg_price_anomalies

    # 4. Join 一致性
    logger.info("\n[檢查 4] Join 一致性")
    join_consistency = validate_join_consistency()
    report['join_consistency'] = join_consistency

    # 5. 統計資訊
    logger.info("\n[統計] 數據規模")
    daily_dates = date_report['daily_dates']
    inst_dates = date_report['inst_dates']

    # 取樣檢查股票數
    sample_daily = pl.read_parquet(DAILY_DIR / f'{daily_dates[0]}.parquet')
    logger.info(f"樣本日期 {daily_dates[0]} 的股票數：{len(sample_daily)}")

    # 生成報告
    logger.info("\n" + "=" * 60)
    logger.info("驗證結果")
    logger.info("=" * 60)

    completeness = {
        'daily_count': len(daily_dates),
        'inst_count': len(inst_dates),
        'common_count': len(set(daily_dates) & set(inst_dates)),
        'daily_range': f"{daily_dates[0]} ~ {daily_dates[-1]}",
        'inst_range': f"{inst_dates[0]} ~ {inst_dates[-1]}"
    }

    quality_score = {
        'price_logic_ok': len(price_violations) == 0,
        'avg_price_ok': len(avg_price_anomalies) == 0,
        'join_ok': join_consistency['join_success'] == 5
    }

    report['completeness'] = completeness
    report['quality_score'] = quality_score

    # 保存報告
    report_file = REPORT_DIR / 'phase0_data_quality_report.json'
    with open(report_file, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    logger.info(f"\n報告已保存：{report_file}")
    logger.info(f"數據完整性：{completeness}")
    logger.info(f"質量檢查：{quality_score}")

    return report

if __name__ == '__main__':
    main()
