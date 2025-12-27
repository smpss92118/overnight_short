#!/usr/bin/env python3
"""
Phase 7: 動態投資組合優化 (Dynamic Portfolio Optimization)
主要功能：
1. 讀取與預處理：使用 Phase 6 找出的最佳 5 因子。
2. 校準 (Calibration): 使用 2023-2024 數據建立 Score -> (Exp_Ret, Exp_Risk) 的分位數映射表。
3. 動態選股 (2025):
   - 每日選出 Alpha Score 最高的 Top 15 候選股。
   - 遍歷 3~8 檔的所有組合，找出預期 Sharpe 最高的子集。
   - 若最佳子集 Sharpe < 1.0，則當日空手。
4. 輸出：每日推薦清單 CSV 與績效報告。
"""

import logging
import numpy as np
import polars as pl
from pathlib import Path
import itertools

# ============ 配置 ============
PROJECT_ROOT = Path(__file__).parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
REPORT_DIR = PROJECT_ROOT / "report"

INPUT_FILE = PROCESSED_DIR / "factor_zoo.parquet"
OUTPUT_CSV = DATA_DIR / "reports" / "daily_recommendations_2025.csv"
OUTPUT_REPORT = REPORT_DIR / "phase7_final_algo_report.md"

TRAIN_START = "2023-01-01"
TRAIN_END = "2024-12-31"
TEST_START = "2025-01-01"

# 最佳因子組合 (來自 Phase 6)
BEST_FACTORS = ['gap', 'ws_intraday_mom', 'ws_overnight_risk', 'ws_shadow_ratio', 'volatility_std']

# 資金設定
CAPITAL = 1_000_000 
COST_RATE = 0.0025

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def load_and_preprocess():
    """載入並計算 Alpha Score"""
    df = pl.read_parquet(INPUT_FILE)
    
    # 應用 Risk 濾網
    df = df.filter(
        (pl.col("gap") > -0.02) & 
        (pl.col("ws_intraday_mom") < 0.06) & 
        (pl.col("bias_5d") > -0.05)
    )
    
    # 計算 Z-Score
    score_cols = []
    for f in BEST_FACTORS:
        z_col = f"{f}_z"
        # Clip & Z-Score
        df = df.with_columns(
            pl.col(f).fill_nan(0).fill_null(0).clip(pl.col(f).quantile(0.01), pl.col(f).quantile(0.99))
        )
        df = df.with_columns(
            ((pl.col(f) - pl.col(f).mean().over("date")) / (pl.col(f).std().over("date") + 1e-9)).alias(z_col)
        )
        score_cols.append(z_col)
        
    return df, score_cols

def determine_directions(df_train: pl.DataFrame):
    """計算因子方向"""
    directions = {}
    for f in BEST_FACTORS:
        ic = df_train.select(pl.corr(f"{f}_z", "target_rank")).item()
        directions[f] = 1 if ic > 0 else -1
        logger.info(f"Factor {f}: IC={ic:.4f} -> Dir={directions[f]}")
    return directions

def build_calibration_table(df_train: pl.DataFrame, score_col="alpha_score", bins=50):
    """建立分數映射表 (Quantile Mapping)"""
    logger.info(f"建立 Calibration Table (Bins={bins})...")
    
    # 建立分位數 Bucket
    # 使用 qcut (Polars)
    df_train = df_train.with_columns(
        pl.col(score_col).qcut(bins, labels=[str(i) for i in range(bins)]).alias("score_bucket")
    )
    
    # 統計每個 Bucket 的表現
    calibration = df_train.group_by("score_bucket").agg([
        pl.col(score_col).min().alias("min_score"),
        pl.col(score_col).max().alias("max_score"),
        pl.col("ret_net").mean().alias("exp_ret"),
        pl.col("ret_net").std().alias("exp_risk"),
        pl.len().alias("count")
    ]).sort("min_score")
    
    # 轉換為查找列表 (List of Dicts)
    table = calibration.to_dicts()
    return table

def map_expectations(score, table):
    """查表函式"""
    # 簡單線性查找 (因為 Bins 不多)
    # 若分數超出範圍，使用邊界值
    
    if score < table[0]["min_score"]:
        return table[0]["exp_ret"], table[0]["exp_risk"]
    if score > table[-1]["max_score"]:
        return table[-1]["exp_ret"], table[-1]["exp_risk"]
        
    for row in table:
        if row["min_score"] <= score <= row["max_score"]:
            return row["exp_ret"], row["exp_risk"]
            
    return 0.0, 0.0 #Fallback

def optimize_portfolio(candidates):
    """
    針對候選股 (List of Dicts)，窮舉 3~8 檔組合找出 Max Exp Sharpe
    candidates: [{stock_id, exp_ret, exp_risk, ...}]
    """
    n_candidates = len(candidates)
    if n_candidates < 3:
        return []
        
    best_sharpe = -999
    best_subset = []
    
    # 遍歷組合大小 (3 ~ min(8, n))
    max_size = min(8, n_candidates)
    
    # 為了效能，若 N > 12 窮舉會太慢 (C(15,8)=6435 还行)
    # 假設 candidates 是依 Exp Ret 排序的前 15 名
    
    for r in range(3, max_size + 1):
        for subset in itertools.combinations(candidates, r):
            # 計算 Portfolio Metrics (假設等權重)
            # Exp P_Ret = Mean(Asset Rets)
            # Exp P_Risk = Mean(Asset Risks) (保守估計，忽略相關性抵銷)
            
            p_ret = sum(x["exp_ret"] for x in subset) / r
            p_risk = sum(x["exp_risk"] for x in subset) / r
            
            if p_risk <= 1e-6: p_risk = 1e-6
                
            p_sharpe = p_ret / p_risk
            
            if p_sharpe > best_sharpe:
                best_sharpe = p_sharpe
                best_subset = subset
                
    # 門檻檢查
    if best_sharpe < 1.0:
        return [] # 空手
        
    return best_subset

def run_simulation(df_test, calibration_table, directions):
    """執行 2025 模擬"""
    logger.info("開始 2025 動態模擬...")
    
    dates = sorted(df_test["date"].unique())
    daily_results = []
    recommendations = []
    
    for d in dates:
        day_df = df_test.filter(pl.col("date") == d)
        if len(day_df) == 0: continue
        
        # 1. 準備候選 (依 Alpha Score 排序)
        # Note: Score 已經在 df_test 中算好了? 還沒，要在外面算好或這裡算
        # 這裡假設 df_test 已經包含 alpha_score
        
        # 轉為 Dicts 以利處理
        rows = day_df.to_dicts()
        
        # 2. 映射期望值
        candidates = []
        for row in rows:
            exp_ret, exp_risk = map_expectations(row["alpha_score"], calibration_table)
            
            # 只有正期望值的才考慮
            if exp_ret > 0:
                row["exp_ret"] = exp_ret
                row["exp_risk"] = exp_risk
                row["exp_sharpe"] = exp_ret / exp_risk if exp_risk > 0 else 0
                candidates.append(row)
                
        # 3. 初選 (Top 15 Exp Ret)
        # 這樣可以確保這 15 檔都是正期望值最高的
        candidates.sort(key=lambda x: x["exp_ret"], reverse=True)
        top_candidates = candidates[:15]
        
        # 4. 組合優化
        selected = optimize_portfolio(top_candidates)
        
        # 5. 紀錄
        count = len(selected)
        realized_pnl = 0
        realized_ret = 0
        
        if count > 0:
            # 處理即時預測模式 (ret_net 可能為 None/NaN)
            realized_values = [x["ret_net"] for x in selected if x["ret_net"] is not None]
            if realized_values:
                avg_realized_ret = np.mean(realized_values)
            else:
                avg_realized_ret = 0.0 # 推論模式：無已實現損益
            
            realized_pnl = avg_realized_ret * CAPITAL # 全倉
            realized_ret = avg_realized_ret
            
            # 紀錄清單
            for s in selected:
                recommendations.append({
                    "date": d,
                    "stock_id": s["stock_id"],
                    "stock_name": s["stock_name"],
                    "alpha_score": s["alpha_score"],
                    "exp_return": s["exp_ret"],
                    "exp_risk": s["exp_risk"],
                    "exp_sharpe": s["exp_ret"] / s["exp_risk"] if s["exp_risk"] > 0 else 0,
                    "realized_return": s["ret_net"] if s["ret_net"] is not None else 0.0
                })
        
        daily_results.append({
            "date": d,
            "count": count,
            "pnl": realized_pnl,
            "ret": realized_ret
        })
        
    return daily_results, recommendations

def generate_report(daily_stats, recommendations):
    stats_df = pl.DataFrame(daily_stats)
    rec_df = pl.DataFrame(recommendations)
    
    # 儲存清單
    rec_df.write_csv(OUTPUT_CSV)
    logger.info(f"每日推薦清單已儲存: {OUTPUT_CSV}")
    
    # 績效統計
    total_ret = stats_df["ret"].sum() # 單利
    daily_avg = stats_df["ret"].mean()
    daily_std = stats_df["ret"].std()
    sharpe = (daily_avg / daily_std) * (252**0.5) if daily_std > 0 else 0
    win_rate = (stats_df["pnl"] > 0).mean()
    avg_count = stats_df["count"].mean()
    empty_days = (stats_df["count"] == 0).sum()
    
    content = f"""# Phase 7: 動態投資組合優化報告

## 1. 算法邏輯
- **核心**: 結合「歷史分位數映射 (Quantile Mapping)」與「Sharpe Maximization」。
- **動態持股**: 每日動態選擇 **3~8 檔**，若最佳組合預期 Sharpe < 1.0 則空手。
- **預期指標**: 每一檔推薦股票均附帶基於歷史大數據校準的 `Exp_Return` 與 `Exp_Risk`。

## 2. 2025 模擬績效
- **總回報率**: {total_ret:.2%}
- **Sharpe Ratio**: {sharpe:.2f}
- **日勝率**: {win_rate:.2%}
- **平均持股數**: {avg_count:.1f} 檔
- **空手天數**: {empty_days} 天 (避險機制啟動)

## 3. 每日清單範例 (Top 5 Rows)
| Date | Stock | Name | Exp Return | Exp Risk | Exp Sharpe | Realized Ret |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
"""
    # 加入範例
    if len(rec_df) > 0:
        sample = rec_df.head(5).to_dicts()
        for r in sample:
            content += f"| {r['date']} | {r['stock_id']} | {r['stock_name']} | {r['exp_return']:.2%} | {r['exp_risk']:.2%} | {r['exp_sharpe']:.2f} | {r['realized_return']:.2%} |\n"

    with open(OUTPUT_REPORT, "w", encoding="utf-8") as f:
        f.write(content)
    logger.info(f"績效報告已產出: {OUTPUT_REPORT}")

def main():
    # 1. 載入
    df, score_cols = load_and_preprocess()
    
    # 2. 準備 Train
    df_train = df.filter(pl.col("date") <= TRAIN_END)
    
    # 3. 決定方向 & 計算總分
    directions = determine_directions(df_train)
    
    # 組合總分
    df = df.with_columns(
        sum([pl.col(f"{f}_z") * directions[f] for f in BEST_FACTORS]).alias("alpha_score")
    )
    
    # 重新切分含 Score 的 Train/Test
    df_train = df.filter(pl.col("date") <= TRAIN_END)
    df_test = df.filter(pl.col("date") >= TEST_START)
    
    # 4. 建立 Calibration Table
    table = build_calibration_table(df_train)
    
    # 5. 執行 2025 模擬
    daily_stats, recommendations = run_simulation(df_test, table, directions)
    
    # 6. 產出報告
    generate_report(daily_stats, recommendations)

if __name__ == "__main__":
    main()
