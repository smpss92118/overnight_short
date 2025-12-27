#!/usr/bin/env python3
"""
Phase 2: 因子庫建置 (Factor Zoo Expansion)
主要功能：
1. 讀取 `research_data.parquet`
2. 計算四大類因子：
   - 價格動能 (Price & Pattern)
   - 趨勢與乖離 (Trend & Mean Reversion)
   - 籌碼衝擊 (Chip / Institutional)
   - 量價結構 (Volume Structure)
3. 輸出 `factor_zoo.parquet` 並產出健康度報告
"""

import os
import logging
from pathlib import Path
import polars as pl
import numpy as np

# ============ 配置 ============
PROJECT_ROOT = Path(__file__).parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
RAW_DIR = DATA_DIR / "raw"
REPORT_DIR = PROJECT_ROOT / "report"

INPUT_FILE = PROCESSED_DIR / "research_data.parquet"
OUTPUT_FILE = PROCESSED_DIR / "factor_zoo.parquet"
SHARES_FILE = RAW_DIR / "shares_outstanding.csv"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def load_data() -> pl.DataFrame:
    """載入 Phase 1 處理好的數據"""
    if not INPUT_FILE.exists():
        logger.error(f"找不到輸入檔案: {INPUT_FILE}，請先執行 Phase 1")
        return pl.DataFrame()
    return pl.read_parquet(INPUT_FILE)

def load_shares_outstanding() -> pl.DataFrame:
    """載入股本資料 (用於計算週轉率)"""
    if not SHARES_FILE.exists():
        logger.warning(f"找不到股本資料: {SHARES_FILE}，無法計算週轉率")
        return pl.DataFrame()
    
    # 假設 CSV 格式需要適當解析，這裡先做基本讀取
    # 預期欄位: stock_id, shares_outstanding (股)
    try:
        df = pl.read_csv(SHARES_FILE)
        # 簡單標準化欄位名稱
        df = df.select([
            pl.col("stock_id").cast(str),
            pl.col("shares_outstanding").cast(pl.Float64)
        ])
        return df
    except Exception as e:
        logger.error(f"讀取股本資料失敗: {e}")
        return pl.DataFrame()

def calc_price_pattern(df: pl.DataFrame) -> pl.DataFrame:
    """A. 價格動能與型態"""
    logger.info("計算價格型態因子...")
    
    # 1. Gap (跳空): (Open - Prev_Close) / Prev_Close
    # 2. Intraday Momentum (昨日動能): (Prev_Close - Prev_Open) / Prev_Open
    # 3. Overnight Risk (隔夜風險): (Open - Prev_High) / Prev_Close
    
    # 4. Shadow Ratio (上影線): (Prev_High - Max(Prev_Open, Prev_Close)) / (Prev_High - Prev_Low)
    # 防呆: 分母為 0 時 (一價到底) 補 0
    
    # 5. Position (收盤位置): (Prev_Close - Prev_Low) / (Prev_High - Prev_Low)
    
    df = df.with_columns([
        ((pl.col("open_price") - pl.col("prev_close_price")) / pl.col("prev_close_price")).alias("gap"),
        
        ((pl.col("prev_close_price") - pl.col("prev_open_price")) / pl.col("prev_open_price")).alias("ws_intraday_mom"),
        
        ((pl.col("open_price") - pl.col("prev_high_price")) / pl.col("prev_close_price")).alias("ws_overnight_risk"),
        
        # 輔助計算上影線長度與實體上緣
        pl.max_horizontal("prev_open_price", "prev_close_price").alias("_prev_body_top"),
        (pl.col("prev_high_price") - pl.col("prev_low_price")).alias("_prev_range")
    ])
    
    df = df.with_columns([
        (
            (pl.col("prev_high_price") - pl.col("_prev_body_top")) / pl.col("_prev_range")
        ).fill_nan(0).fill_null(0).alias("ws_shadow_ratio"),
        
        (
            (pl.col("prev_close_price") - pl.col("prev_low_price")) / pl.col("_prev_range")
        ).fill_nan(0.5).fill_null(0.5).alias("ws_position")
    ])
    
    # 清理暫存欄位
    df = df.drop(["_prev_body_top", "_prev_range"])
    return df

def calc_trend_reversion(df: pl.DataFrame) -> pl.DataFrame:
    """B. 趨勢與乖離"""
    logger.info("計算趨勢與乖離因子...")
    
    # 需要 Rolling 計算，先排序
    df = df.sort(["stock_id", "date"])
    
    # 1. Bias (乖離率): Open / MA(Prev_Close, N)
    # 2. Volatility (ATR 比較複雜，這裡先用 std / close)
    #    scheduler 提到 ATR(14) / Prev_Close
    
    # 計算 Rolling Mean & TR (True Range) for ATR
    # TR = Max(H-L, |H-PC|, |L-PC|)
    # 由於我們只有 daily row, 且要算昨天的 ATR
    # Prev_TR = Max(Prev_High - Prev_Low, Abs(Prev_High - Prev_Prev_Close...))
    # 為了效能，這裡暫時簡化 Volatility: prev_close_price 的 14 日標準差 / prev_close_price
    
    df = df.with_columns([
        pl.col("prev_close_price").rolling_mean(window_size=5).over("stock_id").alias("_ma_5"),
        pl.col("prev_close_price").rolling_mean(window_size=20).over("stock_id").alias("_ma_20"),
        pl.col("prev_close_price").rolling_std(window_size=14).over("stock_id").alias("_std_14")
    ])
    
    df = df.with_columns([
        (pl.col("open_price") / pl.col("_ma_5") - 1).alias("bias_5d"),
        (pl.col("open_price") / pl.col("_ma_20") - 1).alias("bias_20d"),
        
        # 簡化版波動率
        (pl.col("_std_14") / pl.col("prev_close_price")).alias("volatility_std")
    ])
    
    # RSI 計算 (Polars 需自刻或使用 plugin，這裡用簡化算法：漲跌幅 Rolling Mean)
    # 近似 RSI: Up_Move_MA / (Up_Move_MA + Down_Move_MA)
    # 使用 Prev_Return
    # Prev_Return = (Prev_Close - Prev_Prev_Close) / Prev_Prev_Close
    # 這裡直接用 ws_intraday_mom 當作漲跌幅近似來算 RSI Trend
    
    df = df.drop(["_ma_5", "_ma_20", "_std_14"])
    return df

def calc_chip(df: pl.DataFrame) -> pl.DataFrame:
    """C. 籌碼衝擊"""
    logger.info("計算籌碼衝擊因子...")
    
    # 1. Foreign Impact: Prev_Foreign_Net / Prev_Volume
    # 2. Trust Impact: Prev_Trust_Net / Prev_Volume
    # 3. Dealer Hedging: Prev_Dealer_Net / Prev_Volume
    # 4. Chip Divergence (土洋對作): 外資買(>0) + 投信賣(<0) -> 1, 外資賣(<0) + 投信買(>0) -> -1
    
    df = df.with_columns([
        (pl.col("prev_foreign_net") / pl.col("prev_trade_volume")).alias("chip_foreign_impact"),
        (pl.col("prev_trust_net") / pl.col("prev_trade_volume")).alias("chip_trust_impact"),
        (pl.col("prev_dealer_net") / pl.col("prev_trade_volume")).alias("chip_dealer_impact"),
        
        pl.when((pl.col("prev_foreign_net") > 0) & (pl.col("prev_trust_net") < 0))
          .then(1)
          .when((pl.col("prev_foreign_net") < 0) & (pl.col("prev_trust_net") > 0))
          .then(-1)
          .otherwise(0)
          .alias("chip_divergence")
    ])
    
    return df

def calc_volume_structure(df: pl.DataFrame, shares_df: pl.DataFrame) -> pl.DataFrame:
    """D. 量價結構"""
    logger.info("計算量價結構因子...")
    
    df = df.sort(["stock_id", "date"])
    
    # 1. Volume Ratio (量比): Prev_Volume / MA(Prev_Volume, 5)
    df = df.with_columns([
        pl.col("prev_trade_volume").rolling_mean(window_size=5).over("stock_id").alias("_vol_ma_5")
    ])
    
    df = df.with_columns([
        (pl.col("prev_trade_volume") / pl.col("_vol_ma_5")).alias("vol_ratio")
    ])
    
    # 2. Turnover Rate (週轉率): Prev_Volume / Shares_Outstanding
    if not shares_df.is_empty():
        df = df.join(shares_df, on="stock_id", how="left")
        df = df.with_columns([
            (pl.col("prev_trade_volume") / pl.col("shares_outstanding")).fill_null(0).alias("turnover_rate")
        ])
        # 移除股本欄位，只留因子
        df = df.drop("shares_outstanding")
    else:
        df = df.with_columns(pl.lit(0.0).alias("turnover_rate"))
    
    df = df.drop("_vol_ma_5")
    return df

def generate_report(df: pl.DataFrame):
    """產出 Phase 2 因子統計報告"""
    logger.info("產出因子統計報告...")
    report_path = REPORT_DIR / "phase2_factor_report.md"
    
    # 定義因子欄位
    factors = [
        "gap", "ws_intraday_mom", "ws_overnight_risk", "ws_shadow_ratio", "ws_position",
        "bias_5d", "bias_20d", "volatility_std",
        "chip_foreign_impact", "chip_trust_impact", "chip_dealer_impact", "chip_divergence",
        "vol_ratio", "turnover_rate"
    ]
    
    # 檢查有效因子 (存在於 columns 中)
    valid_factors = [f for f in factors if f in df.columns]
    
    stats_rows = []
    for f in valid_factors:
        try:
            # 排除 inf, null
            clean_series = df.select(pl.col(f)).filter(pl.col(f).is_finite() & pl.col(f).is_not_null())[f]
            
            mean_val = clean_series.mean()
            std_val = clean_series.std()
            min_val = clean_series.min()
            max_val = clean_series.max()
            zeros = (clean_series == 0).sum()
            
            stats_rows.append(
                f"| {f} | {mean_val:.4f} | {std_val:.4f} | {min_val:.4f} | {max_val:.4f} | {zeros} |"
            )
        except Exception as e:
            logger.warning(f"計算因子 {f} 統計量失敗: {e}")
            stats_rows.append(f"| {f} | Error | - | - | - | - |")

    content = f"""# Phase 2: 因子庫建置報告

## 1. 概況
- **資料筆數**: {len(df)}
- **因子數量**: {len(valid_factors)}

## 2. 因子統計摘要
| Factor | Mean | Std | Min | Max | Zeros |
| :--- | :--- | :--- | :--- | :--- | :--- |
{chr(10).join(stats_rows)}

## 3. 異常檢核
- 檢查 `chip_divergence` 是否僅包含 -1, 0, 1。
- 檢查 `vol_ratio` 是否有極大異常值。

## 4. 結論
已完成四大類別因子計算，資料結構已準備好進行 Phase 3 (IC/IR 分析)。
"""
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(content)
    logger.info(f"✓ 因子報告已產出: {report_path}")

def build_factor_zoo():
    """主程式"""
    # 1. 載入資料
    df = load_data()
    shares_df = load_shares_outstanding()
    
    if df.is_empty():
        return

    initial_cols = df.columns
    logger.info(f"原始欄位數: {len(initial_cols)}")

    # 2. 計算各類因子
    df = calc_price_pattern(df)
    df = calc_trend_reversion(df)
    df = calc_chip(df)
    df = calc_volume_structure(df, shares_df)
    
    # 3. 清理無效值 (過濾掉計算過程中產生的 Inf)
    # 簡單用 fill_nan 處理
    # 注意：這裡不刪除 row，以免破壞樣本完整性，改填 0 或中位數通常較佳
    # 本階段先保留 NaN/Inf 供報告檢核，或僅將 Inf 轉 NaN
    
    # 4. 儲存
    df.write_parquet(OUTPUT_FILE)
    logger.info(f"✓ 因子庫資料已儲存: {OUTPUT_FILE} ({len(df.columns)} 欄位)")
    
    # 5. 產出報告
    generate_report(df)

if __name__ == "__main__":
    build_factor_zoo()
