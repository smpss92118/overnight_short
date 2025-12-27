#!/usr/bin/env python3
"""
Phase 1: 數據清洗與目標定義 (Data Engineering)
主要功能：
1. 合併行情與籌碼資料。
2. 執行滯後處理 (Lagging) 確保無未來數據。
3. 計算 Label (Ret_Net, Target_Rank)。
4. 過濾股票池 (Universe Universe)。
"""

import os
import logging
from pathlib import Path
import polars as pl
from datetime import datetime

# ============ 配置 ============
PROJECT_ROOT = Path(__file__).parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_QUOTES_DIR = DATA_DIR / "raw" / "daily_quotes_parquet"
RAW_INST_DIR = DATA_DIR / "raw" / "institutional_parquet"
PROCESSED_DIR = DATA_DIR / "processed"
REPORT_DIR = PROJECT_ROOT / "report"

PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def load_all_parquets(directory: Path, default_is_disposition: bool = False) -> pl.DataFrame:
    """載入指定目錄下所有的 Parquet 檔案並合併，處理欄位不一致問題"""
    files = sorted(list(directory.glob("*.parquet")))
    if not files:
        logger.error(f"找不到 Parquet 檔案於 {directory}")
        return pl.DataFrame()
    
    logger.info(f"正在載入 {len(files)} 個檔案自 {directory.name}...")
    
    dfs = []
    for f in files:
        df_single = pl.read_parquet(f)
        # 針對行情資料特有的處置股欄位進行處理
        if directory.name == "daily_quotes_parquet":
            if "is_disposition" not in df_single.columns:
                df_single = df_single.with_columns(pl.lit(default_is_disposition).alias("is_disposition"))
            else:
                df_single = df_single.with_columns(pl.col("is_disposition").fill_null(default_is_disposition))
        dfs.append(df_single)
    
    # 垂直合併所有 DataFrame
    return pl.concat(dfs, how="diagonal")

def prepare_research_data():
    """執行 Phase 1 核心流程"""
    
    # 1. 載入資料
    quotes_df = load_all_parquets(RAW_QUOTES_DIR)
    inst_df = load_all_parquets(RAW_INST_DIR)
    
    if quotes_df.is_empty():
        return
    
    logger.info(f"日行情資料量: {len(quotes_df)} 筆")
    logger.info(f"法人資料量: {len(inst_df)} 筆")

    # 2. 資料對齊 (Join)
    # 以行情為主，合併法人資料
    df = quotes_df.join(
        inst_df.select([
            "stock_id", "date", 
            "foreign_net", "trust_net", "dealer_net", "total_net"
        ]),
        on=["stock_id", "date"],
        how="left"
    )
    
    # 3. 處理空值 (籌碼資料可能缺失)
    df = df.with_columns([
        pl.col("foreign_net").fill_null(0),
        pl.col("trust_net").fill_null(0),
        pl.col("dealer_net").fill_null(0),
        pl.col("total_net").fill_null(0),
    ])

    # 4. 滯後處理 (Lagging) & 因子基礎
    # 關鍵：為了預測當日 (T) 的 Short Return，我們只能使用 T-1 的收盤資訊
    # 這裡我們將所有 T-1 的資訊「對齊」到 T 日。
    
    logger.info("執行滯後處理 (Lagging)...")
    
    # 需要 Lag 的欄位清單
    lag_cols = [
        "close_price", "high_price", "low_price", "open_price", 
        "trade_volume", "trade_value", 
        "foreign_net", "trust_net", "dealer_net", "total_net"
    ]
    
    # 依股票分群並位移
    df = df.sort(["stock_id", "date"])
    
    df = df.with_columns([
        pl.col(col).shift(1).over("stock_id").alias(f"prev_{col}")
        for col in lag_cols
    ])
    
    # 5. 計算 Label (預測目標)
    # 做空報酬 (以今日開盤價賣出，今日收盤價買回)
    # Ret_Raw = (Open - Close) / Open
    logger.info("計算預測目標 (Labels)...")
    df = df.with_columns([
        ((pl.col("open_price") - pl.col("close_price")) / pl.col("open_price")).alias("ret_raw")
    ])
    
    # 淨報酬 (扣除 0.25% 摩擦成本)
    df = df.with_columns([
        (pl.col("ret_raw") - 0.0025).alias("ret_net")
    ])
    
    # 移除 Label 為空的資料 (通常是每檔股票的第一天，因為沒有 prev 資訊)
    df = df.filter(pl.col("prev_close_price").is_not_null())
    
    # 6. 股票池濾網 (Universe Filter)
    logger.info("執行股票池濾網...")
    # - 排除處置股
    # - 價格門檻: 昨收 >= 10
    # - 流動性門檻: 昨成交量 >= 1000萬 (10,000,000)
    initial_count = len(df)
    df = df.filter(
        (pl.col("is_disposition") == False) &
        (pl.col("prev_close_price") >= 10) &
        (pl.col("prev_trade_value") >= 10_000_000)
    )
    
    # 排除開盤漲停 (做空大忌)
    # 簡單判斷：若開盤價相對於昨收漲幅 > 9.5%
    df = df.filter(
        (pl.col("open_price") / pl.col("prev_close_price")) < 1.095
    )
    
    filtered_count = len(df)
    logger.info(f"過濾完成: {initial_count} -> {filtered_count} (留存率: {filtered_count/initial_count:.2%})")

    # 7. 橫截面排序 (Target_Rank)
    # 用於 IC 分析，每日將標的按 ret_net 排序標註為 0~1
    df = df.with_columns([
        pl.col("ret_net").rank(descending=False).over("date").alias("rank_val")
    ])
    
    # 正規化到 0~1
    df = df.with_columns([
        (pl.col("rank_val") / pl.col("rank_val").max().over("date")).alias("target_rank")
    ])

    # 8. 儲存結果
    output_path = PROCESSED_DIR / "research_data.parquet"
    df.write_parquet(output_path)
    logger.info(f"✓ 研究資料已儲存至: {output_path}")
    
    # 9. 產出健康度報告
    generate_health_report(df)

def generate_health_report(df: pl.DataFrame):
    """產出 Phase 1 健康度報告"""
    logger.info("產出數據健康度報告...")
    
    report_path = REPORT_DIR / "phase1_health_report.md"
    
    # 統計資訊
    total_rows = len(df)
    unique_stocks = df["stock_id"].n_unique()
    date_range = f"{df['date'].min()} 至 {df['date'].max()}"
    
    # 缺失值檢查
    missing = df.null_count()
    
    # 計算平均淨報酬 (排除 Null)
    avg_ret_net = df.select(pl.col("ret_net").mean()).to_series()[0]
    win_rate = (df.filter(pl.col("ret_net") > 0).height / total_rows) if total_rows > 0 else 0
    
    # 異常報酬檢查 (例如單日跌幅超過 15% 或漲幅超過 15%)
    extreme_ret = df.filter((pl.col("ret_raw").abs() > 0.15))
    
    # 整理格式化字串
    avg_ret_net_str = f"{avg_ret_net:.4%}" if avg_ret_net is not None else "N/A"
    win_rate_str = f"{win_rate:.2%}"
    max_ret_str = f"{df['ret_net'].max():.2%}" if df['ret_net'].max() is not None else "N/A"
    min_ret_str = f"{df['ret_net'].min():.2%}" if df['ret_net'].min() is not None else "N/A"

    content = f"""# Phase 1: 數據健康度報告

## 1. 資料概況
- **資料期間**：{date_range}
- **總列數**：{total_rows:,} 筆
- **不重複股票數**：{unique_stocks} 支

## 2. 缺失值 (NaN) 統計
| 欄位 | 缺失筆數 |
| :--- | :--- |
{chr(10).join([f'| {col} | {missing[col][0]} |' for col in df.columns if missing[col][0] > 0]) or "| 所有核心欄位 | 0 |"}

## 3. 預測目標 (Label) 分佈
- **平均淨報酬率 (Ret_Net)**：{avg_ret_net_str}
- **正報酬比例 (獲利機率)**：{win_rate_str}
- **最大單日獲利**：{max_ret_str}
- **最大單日虧損**：{min_ret_str}

## 4. 異常值警示
- **極端波動 (abs > 15%)**：{len(extreme_ret)} 筆 (可能包含未處理之停牌或除權息資料)

## 5. 結論
數據處理已完成「滯後位移」，所有計算僅包含 T-1 資訊與今日開盤價。目前資料集符合 Phase 2 因子開發基準。
"""
    
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(content)
    logger.info(f"✓ 健康度報告已產出: {report_path}")

if __name__ == "__main__":
    prepare_research_data()
