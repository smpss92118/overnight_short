#!/usr/bin/env python3
"""
轉換工具：CSV → Parquet
將現有的 CSV 資料轉換為 Parquet 格式（使用 Polars）
"""
import logging
from pathlib import Path
import polars as pl

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')
logger = logging.getLogger(__name__)

DATA_DIR = Path('data/raw')


def convert_daily_quotes():
    """轉換日行情資料"""
    input_dir = DATA_DIR / 'daily_quotes'
    output_dir = DATA_DIR / 'daily_quotes_parquet'

    if not input_dir.exists():
        logger.error(f"目錄不存在: {input_dir}")
        return False

    output_dir.mkdir(exist_ok=True)

    csv_files = sorted(input_dir.glob('*.csv'))
    if not csv_files:
        logger.warning("找不到任何 CSV 檔案")
        return False

    logger.info(f"找到 {len(csv_files)} 個日行情 CSV 檔案")

    for csv_file in csv_files:
        try:
            # 讀取 CSV
            df = pl.read_csv(csv_file)

            # 生成輸出路徑
            parquet_file = output_dir / f"{csv_file.stem}.parquet"

            # 寫入 Parquet（使用 snappy 壓縮）
            df.write_parquet(parquet_file, compression='snappy')

            # 計算節省空間
            csv_size = csv_file.stat().st_size / (1024 * 1024)  # MB
            parquet_size = parquet_file.stat().st_size / (1024 * 1024)  # MB
            savings = (1 - parquet_size / csv_size) * 100 if csv_size > 0 else 0

            logger.info(
                f"✓ {csv_file.name}: "
                f"{csv_size:.1f}MB → {parquet_size:.1f}MB "
                f"(節省 {savings:.0f}%)"
            )

        except Exception as e:
            logger.error(f"轉換 {csv_file.name} 失敗: {e}")
            return False

    logger.info(f"✓ 日行情轉換完成")
    return True


def convert_institutional():
    """轉換法人買賣超資料"""
    input_dir = DATA_DIR / 'institutional'
    output_dir = DATA_DIR / 'institutional_parquet'

    if not input_dir.exists():
        logger.error(f"目錄不存在: {input_dir}")
        return False

    output_dir.mkdir(exist_ok=True)

    csv_files = sorted(input_dir.glob('*.csv'))
    if not csv_files:
        logger.warning("找不到任何 CSV 檔案")
        return False

    logger.info(f"找到 {len(csv_files)} 個法人資料 CSV 檔案")

    for csv_file in csv_files:
        try:
            df = pl.read_csv(csv_file)

            parquet_file = output_dir / f"{csv_file.stem}.parquet"
            df.write_parquet(parquet_file, compression='snappy')

            csv_size = csv_file.stat().st_size / (1024 * 1024)
            parquet_size = parquet_file.stat().st_size / (1024 * 1024)
            savings = (1 - parquet_size / csv_size) * 100 if csv_size > 0 else 0

            logger.info(
                f"✓ {csv_file.name}: "
                f"{csv_size:.1f}MB → {parquet_size:.1f}MB "
                f"(節省 {savings:.0f}%)"
            )

        except Exception as e:
            logger.error(f"轉換 {csv_file.name} 失敗: {e}")
            return False

    logger.info(f"✓ 法人資料轉換完成")
    return True


def merge_all_parquet(data_type: str = 'daily'):
    """合併所有 Parquet 檔案"""
    if data_type == 'daily':
        input_dir = DATA_DIR / 'daily_quotes_parquet'
        output_file = DATA_DIR / 'all_daily_quotes.parquet'
    else:
        input_dir = DATA_DIR / 'institutional_parquet'
        output_file = DATA_DIR / 'all_institutional.parquet'

    if not input_dir.exists():
        logger.error(f"目錄不存在: {input_dir}")
        return False

    parquet_files = sorted(input_dir.glob('*.parquet'))
    if not parquet_files:
        logger.warning("找不到任何 Parquet 檔案")
        return False

    logger.info(f"合併 {len(parquet_files)} 個 {data_type} Parquet 檔案...")

    try:
        # 使用 Polars 的 scan_parquet 進行延遲載入
        dfs = [pl.scan_parquet(f) for f in parquet_files]

        # 連接所有資料框
        combined = pl.concat(dfs, how='vertical')

        # 排序
        combined = combined.sort(['date', 'stock_id'])

        # 收集並寫入
        combined.collect().write_parquet(output_file, compression='snappy')

        output_size = output_file.stat().st_size / (1024 * 1024)
        logger.info(f"✓ 合併完成: {output_file} ({output_size:.1f}MB)")
        return True

    except Exception as e:
        logger.error(f"合併失敗: {e}")
        return False


def main():
    logger.info("開始轉換 CSV 為 Parquet...")
    logger.info("=" * 50)

    # 轉換日行情
    success = convert_daily_quotes()
    if not success:
        logger.error("日行情轉換失敗")
        return False

    logger.info()

    # 轉換法人資料
    success = convert_institutional()
    if not success:
        logger.error("法人資料轉換失敗")
        return False

    logger.info()
    logger.info("=" * 50)
    logger.info("✓ 所有檔案轉換完成")
    logger.info()

    # 合併
    logger.info("開始合併檔案...")
    if merge_all_parquet('daily'):
        merge_all_parquet('institutional')
        logger.info()
        logger.info("✓ 轉換並合併完成！")
        logger.info(f"✓ 輸出位置: {DATA_DIR}")
        return True

    return False


if __name__ == '__main__':
    import sys
    success = main()
    sys.exit(0 if success else 1)
