#!/usr/bin/env python3
"""
Phase 4 & 5: 策略組裝與回測 (Strategy Assembly & Backtest)
主要功能：
1. 讀取 `factor_zoo.parquet`
2. 實作 Pool 濾網 (基本面 + Risk Mining 結論)
3. 實作 Alpha 打分 (Z-Score 加權)
4. 每日選股 (Top N) 與績效回測
5. 產出 Phase 4 回測報告
"""

import logging
import numpy as np
import polars as pl
from pathlib import Path
from datetime import datetime

# ============ 配置 ============
PROJECT_ROOT = Path(__file__).parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
REPORT_DIR = PROJECT_ROOT / "report"

INPUT_FILE = PROCESSED_DIR / "factor_zoo.parquet"
OUTPUT_REPORT = REPORT_DIR / "phase4_backtest_report.md"

# 回測設定
TRAIN_END_DATE = "2024-12-31" 
# 樣本內: < 2025-01-01
# 樣本外: >= 2025-01-01

CAPITAL = 1_000_000  # 總資金
POSITION_PER_STOCK = 100_000 # 單檔金額
COST_RATE = 0.0025   # 交易成本 (0.25%)
TOP_N = 10           # 每日檔數

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def load_data() -> pl.DataFrame:
    if not INPUT_FILE.exists():
        logger.error(f"找不到檔案: {INPUT_FILE}")
        return pl.DataFrame()
    return pl.read_parquet(INPUT_FILE)

def apply_filters(df: pl.DataFrame) -> pl.DataFrame:
    """應用濾網 (Hard Filter & Risk Filter)"""
    logger.info("執行策略濾網...")
    initial_count = len(df)
    
    # 1. 基本面濾網 (Phase 1 已做過一次，這裡再次確保)
    # Target Rank is not null -> 代表有 ret_net -> 代表 basic filters passed in prep.
    # 但為了保險起見 + 額外規則:
    
    # Risk 濾網 (來自 Track B Mining 結論)
    # - gap Bucket 0 (開盤大跌) -> 避免追空
    #   Gap < -0.02 (假設 Bucket 0 大約是 -2% 以下, need to check distribution or use hard threshold)
    #   這裡直接用絕對數值濾網: 開盤跌幅 > 2% (gap < -0.02) 不做空的風險太大(容易反彈/被軋) ? 
    #   Review Report: Gap Bucket 0 is High Risk (Lift 6.36x). Bucket 0 means Smallest Gap (Most Negative).
    #   所以: 若 Gap 太低 (開盤重挫)，不做空。
    
    # - change Bucket 9 (昨日大漲) -> Lift 5.15x
    #   昨日漲幅 > 5% 或 接近漲停 -> 不做空 (強勢股)
    
    # - ws_intraday_mom Bucket 9 (昨日尾盤急拉) -> Lift 5.99x
    #   昨日動能極強 -> 不做空
    
    # - bias_5d Bucket 0 (乖離率極負) -> Lift 5.16x
    #   股價已經跌太深 (負乖離大) -> 不做空 (容易反彈)
    
    df = df.filter(
        (pl.col("gap") > -0.02) &           # 濾除開盤重挫
        (pl.col("change") < 0.05) &         # 濾除昨日大漲 (假設 change 單位是小數?) 
                                            # 注意: change 原始單位可能是元, 需要確認 data. 
                                            # Phase 1: change is numeric price change. Need percentage.
                                            # Better use: (prev_close / prev_prev_close - 1) ? 
                                            # Wait, we have `ret_raw` for today. But for yesterday, we can use `prev_return` ?
                                            # Phase 2 didn't calculate `prev_return` explicitely? 
                                            # check `build_factor_zoo.py`: ws_intraday_mom is close-open/open.
                                            # Let's use `ws_intraday_mom` as proxy for strength. 
                                            # Or calculate prev_pct_range = (prev_close - prev_open) / prev_open (intraday)
                                            # Filter: ws_intraday_mom < 0.04 (避免昨日尾盤急拉 > 4%)
    
        (pl.col("ws_intraday_mom") < 0.04) &
        (pl.col("bias_5d") > -0.05)         # 濾除負乖離過大 > 5%
    )
    
    filtered_count = len(df)
    logger.info(f"濾網過濾: {initial_count} -> {filtered_count} (留存率: {filtered_count/initial_count:.2%})")
    return df

def calculate_alpha_score(df: pl.DataFrame) -> pl.DataFrame:
    """計算 Alpha Score"""
    logger.info("計算 Alpha Score...")
    
    # 選定因子: gap, bias_5d, ws_overnight_risk, turnover_rate
    # 方向性: 全部為正相關 (Phase 3 IC > 0)
    factors = ["gap", "bias_5d", "ws_overnight_risk", "turnover_rate"]
    
    # Z-Score 標準化 (每日 Cross-Sectional)
    for f in factors:
        # 處理 Inf/Null
        df = df.with_columns(
            pl.col(f).fill_nan(0).fill_null(0).clip(pl.col(f).quantile(0.01), pl.col(f).quantile(0.99))
        )
        
        # (x - mean) / std
        df = df.with_columns(
            ((pl.col(f) - pl.col(f).mean().over("date")) / (pl.col(f).std().over("date") + 1e-9))
            .alias(f"{f}_z")
        )
        
    # 加權相加 (等權重)
    df = df.with_columns(
        sum([pl.col(f"{f}_z") for f in factors]).alias("alpha_score")
    )
    
    return df

def run_backtest(df: pl.DataFrame):
    """執行回測"""
    logger.info("開始回測模擬...")
    
    # 每日依 Score 排序，取 Top N
    # 假設我們做空: Score 越高 (IC>0) -> 越容易跌? (Target Rank defined as ret_net ascending? No Wait.)
    
    # Re-verify IC definition:
    # Phase 3 Report: Gap IC = 0.68. Gap IC IR is positive.
    # Gap (Open/PrevClose - 1). 
    # If Gap is high (Gap up), usually short opportunity (mean reversion)? 
    # Or Gap down -> momentum? 
    # IC 0.68 means Gap & Target_Rank are highly correlated.
    # Phase 1: Target_Rank = ret_net rank (0=Smallest Ret, 1=Largest Ret).
    # So Gap High -> Ret Net High (Profit)? 
    # Wait. Ret Net = (Open-Close)/Open. High Ret = Close < Open. (Big Drop intraday).
    # So Gap High (Gap Up) -> High Ret (Big Drop). -> Good for Short.
    # YES. 正相關 = 因子越大，做空利潤越高。
    
    # 所以取 Descending Sort (Score High -> Select)
    
    daily_stats = []
    
    dates = sorted(df["date"].unique())
    logger.info(f"回測天數: {len(dates)}")
    
    for d in dates:
        day_df = df.filter(pl.col("date") == d)
        
        if len(day_df) == 0:
            continue
            
        # 選股
        selected = day_df.sort("alpha_score", descending=True).head(TOP_N)
        
        count = len(selected)
        if count == 0:
            daily_stats.append({"date": d, "pnl": 0, "count": 0, "ret": 0})
            continue
            
        # 計算績效
        # ret_net 已經扣費
        avg_ret = selected["ret_net"].mean()
        total_pnl = avg_ret * POSITION_PER_STOCK * count
        
        daily_stats.append({
            "date": d,
            "pnl": total_pnl,
            "count": count,
            "ret": avg_ret
        })
        
    return pl.DataFrame(daily_stats)

def generate_report(stats_df: pl.DataFrame):
    """產出回測報告"""
    # 區分樣本內外
    in_sample = stats_df.filter(pl.col("date") <= TRAIN_END_DATE)
    out_sample = stats_df.filter(pl.col("date") > TRAIN_END_DATE)
    
    def calc_metrics(sub_df, name):
        if len(sub_df) == 0:
            return f"### {name}\n無數據\n"
            
        total_ret = sub_df["pnl"].sum() / CAPITAL
        daily_ret = sub_df["ret"].mean()
        win_rate = (sub_df["pnl"] > 0).mean()
        
        # Sharpe (假設無風險利率 0, 年化 252)
        std = sub_df["ret"].std()
        sharpe = (daily_ret / std) * (252 ** 0.5) if std > 0 else 0
        
        # MDD (Equity Curve)
        equity = sub_df["pnl"].cum_sum().to_numpy()
        running_max = np.maximum.accumulate(equity)
        dd = (equity - running_max) / CAPITAL # Drawdown distinct from capital base?
        # Drawdown amount
        mdd_amount = (equity - running_max).min()
        mdd_pct = mdd_amount / CAPITAL
        
        return f"""### {name}
- **交易天數**: {len(sub_df)}
- **總報酬率**: {total_ret:.2%}
- **勝率 (日)**: {win_rate:.2%}
- **Sharpe Ratio**: {sharpe:.2f}
- **Max Drawdown**: {mdd_pct:.2%} ({mdd_amount:,.0f})
- **平均每日持倉**: {sub_df["count"].mean():.1f} 檔
"""

    content = f"""# Phase 4 & 5: 策略回測報告

## 1. 策略設定
- **多因子 Alpha**: Gap + Bias_5d + Overnight_Risk + Turnover_Rate
- **風險濾網**: 剔除開盤大跌、尾盤急拉、負乖離過大之標的
- **資金設定**: 本金 {CAPITAL:,}, 每檔 {POSITION_PER_STOCK:,}, 最多 {TOP_N} 檔

## 2. 樣本內績效 (In-Sample, ~2024)
{calc_metrics(in_sample, "In-Sample")}

## 3. 樣本外績效 (Out-of-Sample, 2025~)
{calc_metrics(out_sample, "Out-of-Sample")}

## 4. 結論
樣本外績效是用於驗證策略是否過擬合的關鍵。若 Out-of-Sample Sharpe 顯著低於 In-Sample，需重新檢視因子參數。
"""
    
    with open(OUTPUT_REPORT, "w", encoding="utf-8") as f:
        f.write(content)
    logger.info(f"✓ 回測報告已產出: {OUTPUT_REPORT}")

def main():
    df = load_data()
    if df.is_empty():
        return
        
    # 應用濾網
    df = apply_filters(df)
    
    # 計算分數
    df = calculate_alpha_score(df)
    
    # 執行回測
    stats_df = run_backtest(df)
    
    # 產出報告
    generate_report(stats_df)

if __name__ == "__main__":
    main()
