#!/usr/bin/env python3
"""
每日自動化 Pipeline (Phase 7 升級版)
功能：
1. 爬蟲：獲取每日最新行情與籌碼
2. 處理：執行 prepare_research_data.py 更新 research_data.parquet
3. 因子：執行 build_factor_zoo.py 更新 factor_zoo.parquet
4. 策略：執行 dynamic_portfolio.py 生成推薦清單
5. 輸出：顯示明日做空建議 (含預期 Sharpe 與資金配置)

排程：建議於每日收盤後 (如 20:00) 執行
"""

import sys
import logging
import argparse
import subprocess
import polars as pl
from pathlib import Path
from datetime import datetime

# 添加 src 到路徑
sys.path.insert(0, str(Path(__file__).parent / 'src'))

# 導入爬蟲模組 (沿用原有邏輯)
from crawlers.twse import fetch_daily_quotes as fetch_twse_quotes
from crawlers.tpex import fetch_daily_quotes as fetch_tpex_quotes
from crawlers.institutional import fetch_all_institutional

# ============ 配置 ============
PROJECT_ROOT = Path(__file__).parent
DATA_DIR = PROJECT_ROOT / 'data'
RAW_DIR = DATA_DIR / 'raw'
DAILY_DIR = RAW_DIR / 'daily_quotes_parquet'
INST_DIR = RAW_DIR / 'institutional_parquet'
REPORTS_DIR = DATA_DIR / 'reports'
LOGS_DIR = PROJECT_ROOT / 'logs'
RECOMMENDATION_CSV = REPORTS_DIR / "daily_recommendations_2025.csv"

# 建立目錄
DAILY_DIR.mkdir(parents=True, exist_ok=True)
INST_DIR.mkdir(parents=True, exist_ok=True)
REPORTS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# 日誌配置
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOGS_DIR / 'daily_pipeline.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("DailyPipeline")

def run_step(script_name, description):
    """執行子腳本"""
    logger.info(f"執行步驟: {description} ({script_name})...")
    script_path = PROJECT_ROOT / "src" / script_name
    try:
        # 這裡我們明確指定 python3
        # 使用 check=True 確保若子步驟失敗則中斷
        subprocess.run(["python3", str(script_path)], check=True)
        logger.info(f"✓ {description} 完成")
        return True
    except subprocess.CalledProcessError as e:
        logger.error(f"❌ {description} 失敗 (Exit Code: {e.returncode})")
        return False

def fetch_and_save_daily_data(date_str):
    """(沿用) 爬蟲邏輯"""
    logger.info(f"開始爬取 {date_str} 數據...")
    try:
        # 1. 行情
        twse_df = fetch_twse_quotes(date_str)
        tpex_df = fetch_tpex_quotes(date_str)
        
        dfs = []
        if twse_df is not None and not twse_df.empty: dfs.append(pl.from_pandas(twse_df))
        if tpex_df is not None and not tpex_df.empty: dfs.append(pl.from_pandas(tpex_df))
        
        if not dfs:
            logger.warning(f"{date_str} 無行情數據 (可能是假日)")
            return False
            
        # 合併並標準化欄位
        valid_cols = [
            'stock_id', 'stock_name', 'trade_volume', 'trade_value',
            'open_price', 'high_price', 'low_price', 'close_price',
            'change', 'transaction', 'avg_price', 'date', 'market'
        ]
        
        normalized_dfs = []
        for d in dfs:
            cols = [c for c in valid_cols if c in d.columns]
            normalized_dfs.append(d.select(cols))
            
        combined_df = pl.concat(normalized_dfs, how="diagonal")
        
        daily_file = DAILY_DIR / f'{date_str}.parquet'
        combined_df.write_parquet(daily_file)
        logger.info(f"✓ 日行情已存: {daily_file} ({len(combined_df)} 筆)")
        
        # 2. 籌碼
        inst_df = fetch_all_institutional(date_str)
        if inst_df is not None and not inst_df.empty:
            inst_file = INST_DIR / f'{date_str}.parquet'
            pl.from_pandas(inst_df).write_parquet(inst_file)
            logger.info(f"✓ 籌碼數據已存: {inst_file} ({len(inst_df)} 筆)")
        else:
            logger.warning("無法取得籌碼數據 (或無資料)")
            
        return True
        
    except Exception as e:
        logger.error(f"爬蟲異常: {e}", exc_info=True)
        return False

def print_recommendations(date_str):
    """讀取 CSV 並顯示明日建議"""
    if not RECOMMENDATION_CSV.exists():
        logger.error("找不到推薦清單 CSV")
        return
        
    try:
        df = pl.read_csv(RECOMMENDATION_CSV)
        # 篩選日期
        today_recs = df.filter(pl.col("date") == date_str)
        
        logger.info("\n" + "="*80)
        logger.info(f" 📅 明日做空推薦清單 (基於 {date_str} 收盤數據)")
        logger.info("="*80)
        
        if len(today_recs) == 0:
            logger.info("⚠️  本日策略建議：【空手觀望】 (無符合 Sharpe >= 1.0 的標的)")
            logger.info("="*80)
            return
            
        # 資金配置
        count = len(today_recs)
        capital_per_stock = 1_000_000 // count if count > 0 else 0
        exp_sharpe = today_recs["exp_sharpe"][0] # 整個組合 Sharpe 是一樣的? No, each stock has own metrics in CSV row?
        # Check dynamic_portfolio.py: It writes detailed rows.
        # But optimize_portfolio selects a Subset.
        # Ideally, detailed rows have same portfolio-level Sharpe? 
        # No, dynamic_portfolio writes individual STOCK metrics (Exp Ret, Risk).
        # Exp Sharpe in CSV is individual stock sharpe? Let's check:
        # Row: "exp_sharpe": s["exp_ret"] / s["exp_risk"]
        # Yes, it's individual score.
        
        # 顯示
        logger.info(f" 資金配置: 總資金 100萬, 分配予 {count} 檔, 每檔約 {capital_per_stock:,} 元")
        logger.info(f" 進場策略: 明日開盤做空 (Short at Open)")
        logger.info("-" * 80)
        logger.info(f"{'代號':<8} {'名稱':<10} {'預期回報 %':<12} {'預期風險 %':<12} {'個股 Sharpe':<12} {'Alpha Score':<12}")
        logger.info("-" * 80)
        
        for row in today_recs.iter_rows(named=True):
            logger.info(
                f"{row['stock_id']:<8} {row['stock_name']:<10} "
                f"{row['exp_return']*100:>10.2f}% "
                f"{row['exp_risk']*100:>10.2f}% "
                f"{row['exp_sharpe']:>12.2f} "
                f"{row['alpha_score']:>12.2f}"
            )
            
        logger.info("-" * 80)
        logger.info(" ★ 注意：此策略核心為捕捉【極端開高】的回補，若明日開盤未開高或大跌，請審慎執行。")
        logger.info("="*80 + "\n")
        
    except Exception as e:
        logger.error(f"讀取清單失敗: {e}")

def main():
    parser = argparse.ArgumentParser(description="每日自動化 Pipeline (Phase 7)")
    parser.add_argument("--date", type=str, help="執行日期 (YYYY-MM-DD), 預設今天")
    parser.add_argument("--skip-crawl", action="store_true", help="跳過爬蟲")
    args = parser.parse_args()
    
    target_date = args.date if args.date else datetime.now().strftime('%Y-%m-%d')
    
    logger.info(f"啟動 Pipeline, 目標日期: {target_date}")
    
    # 1. 爬蟲
    if not args.skip_crawl:
        success = fetch_and_save_daily_data(target_date)
        if not success:
            logger.error("爬蟲失敗或無數據，Pipeline 中止")
            sys.exit(1)
    else:
        logger.info("跳過爬蟲，使用現有數據")
        
    # 2. 處理數據 (Prepare Data)
    # 這一步會讀取所有 RAW Parquets 並生成 research_data.parquet
    if not run_step("data/prepare_research_data.py", "數據清洗與對齊 (Phase 1)"):
        sys.exit(1)
        
    # 3. 計算因子 (Build Factors)
    # 生成 factor_zoo.parquet
    if not run_step("factors/build_factor_zoo.py", "因子計算 (Phase 2)"):
        sys.exit(1)
        
    # 4. 動態選股 (Dynamic Portfolio)
    # 生成 daily_recommendations_2025.csv
    if not run_step("strategy/dynamic_portfolio.py", "動態優化選股 (Phase 7)"):
        sys.exit(1)
        
    # 5. 顯示結果
    print_recommendations(target_date)

if __name__ == "__main__":
    main()
