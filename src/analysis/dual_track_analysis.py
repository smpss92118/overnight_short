#!/usr/bin/env python3
"""
Phase 3: 雙軌分析 (Dual-Track Analysis)
主要功能：
1. 讀取 `factor_zoo.parquet`
2. 區分 Training (2023-2024) 與 Testing Set
3. Track A: 全樣本 IC/IR 分析 (Scoring 因子篩選)
4. Track B: 極端樣態挖掘 (Filtering 因子篩選)
5. 輸出分析報告與 JSON 結果
"""

import logging
import json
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
OUTPUT_JSON = DATA_DIR / "reports" / "analysis_results.json"
OUTPUT_REPORT = REPORT_DIR / "phase3_analysis_report.md"

# 訓練集區間
TRAIN_START_DATE = "2023-01-01"
TRAIN_END_DATE = "2024-12-31"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def load_and_split_data() -> pl.DataFrame:
    """載入並切分 Training Set"""
    if not INPUT_FILE.exists():
        logger.error(f"找不到檔案: {INPUT_FILE}")
        return pl.DataFrame()
    
    df = pl.read_parquet(INPUT_FILE)
    
    # 時間濾網
    df_train = df.filter(
        (pl.col("date") >= TRAIN_START_DATE) & 
        (pl.col("date") <= TRAIN_END_DATE)
    )
    
    logger.info(f"Training Set 筆數: {len(df_train)} ({TRAIN_START_DATE} ~ {TRAIN_END_DATE})")
    return df_train

def get_factor_columns(df: pl.DataFrame) -> list:
    """自動偵測因子欄位 (排除 ID, Date, Label 等)"""
    exclude_cols = {
        "stock_id", "date", "stock_name", "market", "is_disposition",
        "ret_raw", "ret_net", "rank_val", "target_rank", 
        "prev_close_price", "prev_trade_volume" # 排除部分原始欄位
    }
    # 簡單過濾: 排除 prev_ 開頭的原始特徵（除了因子化後的）, 以及 Label
    candidates = [
        c for c in df.columns 
        if c not in exclude_cols 
        and not c.startswith("prev_") 
        and not c.startswith("open_") 
        and not c.startswith("high_") 
        and not c.startswith("low_") 
        and not c.startswith("close_")
        and not c.startswith("trade_")
    ]
    return candidates

def track_a_ic_analysis(df: pl.DataFrame, factors: list):
    """Track A: 全樣本 IC/IR 統計"""
    logger.info("執行 Track A: IC/IR 分析...")
    results = {}
    
    # 確保 Target Rank 存在
    if "target_rank" not in df.columns:
        logger.error("Target Rank 不存在，無法計算 IC")
        return {}

    for factor in factors:
        try:
            # 每日計算 Spearman Correlation
            # 使用 Polars 的 groupBy -> corr (Spearman not directly supported in agg context easily in older polars, 
            # but rank correlation is Pearson of ranks. 'target_rank' is already a rank (0-1).
            # Factor needs to be ranked daily.
            
            daily_ic = df.select([
                "date", factor, "target_rank"
            ]).filter(
                pl.col(factor).is_not_null() & pl.col(factor).is_finite()
            ).with_columns([
                pl.col(factor).rank().over("date").alias("factor_rank")
            ]).group_by("date").agg([
                pl.corr("factor_rank", "target_rank", method="pearson").alias("ic")
            ])
            
            ic_series = daily_ic["ic"].drop_nulls()
            
            if len(ic_series) < 10:
                continue
                
            ic_mean = ic_series.mean()
            ic_std = ic_series.std()
            ic_ir = ic_mean / ic_std if ic_std != 0 else 0
            win_rate = (ic_series > 0).mean() # 正 IC 比例
            
            results[factor] = {
                "ic_mean": ic_mean,
                "ic_std": ic_std,
                "ic_ir": ic_ir,
                "win_rate": win_rate
            }
        except Exception as e:
            logger.warning(f"因子 {factor} IC 計算失敗: {e}")
            
    return results

def track_b_mining(df: pl.DataFrame, factors: list):
    """Track B: 極端樣態挖掘 (Big_Loss Risk Analysis)"""
    logger.info("執行 Track B: 極端樣態挖掘...")
    
    # 定義 Big_Loss (虧損最嚴重的後 10%，即 ret_net 最小的 10%)
    # 做空而言，Target Rank 越小代表獲利越好 (0 最賺, 1 虧最多) ? 
    # 回頭看 Phase 1 Define: target_rank = ret_net rank (asc) -> 0 is Min Ret (Max Loss for Short?), 1 is Max Ret (Max Profit) ?
    # Wait, Phase 1: ret_raw = (Open - Close)/Open. Short -> Close < Open -> Pos Ret.
    # rank(descending=False) -> 小到大. 
    # Min(Ret) = Max Loss. Rank 0 = Max Loss.  Rank 1 = Max Profit.
    # 讓我們重新確認: Phase 1: ret_net.rank(False) -> 最小的排前面.
    # 所以 Rank ~ 0 是虧損 (Big Loss). Rank ~ 1 是獲利 (Big Win).
    
    # 定義 Threshold
    # Big Loss: Rank <= 0.1
    # Big Win: Rank >= 0.9
    
    # 這裡我們專注於 "避雷" -> 找出導致 Big Loss 的條件
    big_loss_threshold = 0.1
    
    mining_results = {}
    
    # 全體 Big Loss 機率 (Baseline)
    total_count = len(df)
    big_loss_count = df.filter(pl.col("target_rank") <= big_loss_threshold).height
    baseline_prob = big_loss_count / total_count if total_count > 0 else 0
    
    for factor in factors:
        try:
            # 將因子切分為 10 等分 (Deciles)
            # qcut in polars can be done via qcut
            valid_df = df.select([factor, "target_rank"]).filter(
                pl.col(factor).is_not_null() & pl.col(factor).is_finite()
            )
            
            if valid_df.height < 100:
                continue
                
            # 建立分組
            # handle cases with too many duplicates (e.g. 0) by using method='random' or just simple rounding?
            # qcut 可能報錯 if distinct values < groups. 
            # 這裡用簡單的等頻分箱邏輯
            
            valid_df = valid_df.with_columns([
                pl.col(factor).qcut(10, labels=[str(i) for i in range(10)], allow_duplicates=True).alias("bucket")
            ])
            
            # 統計每個 Bucket 的 Big Loss 機率
            stats = valid_df.group_by("bucket").agg([
                pl.count().alias("n"),
                (pl.col("target_rank") <= big_loss_threshold).sum().alias("n_loss")
            ]).with_columns([
                (pl.col("n_loss") / pl.col("n")).alias("loss_prob")
            ]).sort("bucket")
            
            # 找出顯著高風險區間 (機率 > 2 * Baseline)
            risk_buckets = []
            for row in stats.iter_rows(named=True):
                if row["loss_prob"] > (baseline_prob * 1.5): # 門檻設 1.5 倍
                    risk_buckets.append({
                        "bucket": row["bucket"],
                        "loss_prob": row["loss_prob"],
                        "lift": row["loss_prob"] / baseline_prob if baseline_prob > 0 else 0
                    })
            
            if risk_buckets:
                mining_results[factor] = risk_buckets
                
        except Exception as e:
            # logger.warning(f"因子 {factor} Mining 失敗: {e}")
            pass
            
    return mining_results, baseline_prob

def generate_report(ic_results, mining_results, baseline_prob):
    """產出 Markdown 報告"""
    
    # 排序 IC 結果
    sorted_ic = sorted(ic_results.items(), key=lambda x: abs(x[1]["ic_ir"]), reverse=True)
    
    # 篩選 Alpha 候選 (Abs(IC) > 0.02 & IR > 0.3)
    alpha_candidates = [
        (k, v) for k, v in sorted_ic 
        if abs(v["ic_mean"]) > 0.02 and v["ic_ir"] > 0.3
    ]
    
    ic_rows = []
    for k, v in sorted_ic:
        mark = "Result: **PASS**" if (k, v) in alpha_candidates else ""
        ic_rows.append(
            f"| {k} | {v['ic_mean']:.4f} | {v['ic_std']:.4f} | **{v['ic_ir']:.4f}** | {v['win_rate']:.2%} | {mark} |"
        )
        
    # 整理 Mining 結果
    mining_rows = []
    for k, buckets in mining_results.items():
        # 找出 Lift 最高的區間
        best_risk = max(buckets, key=lambda x: x["lift"])
        mining_rows.append(
            f"| {k} | Avg Loss Prob: {baseline_prob:.2%} | Bucket {best_risk['bucket']}: **{best_risk['loss_prob']:.2%}** (Lift: {best_risk['lift']:.2f}x) |"
        )

    content = f"""# Phase 3: 雙軌分析報告

## 1. 執行概況
- **Training Period**: {TRAIN_START_DATE} ~ {TRAIN_END_DATE}
- **Baseline Big Loss Prob**: {baseline_prob:.2%} (隨機做空踩雷機率)

## 2. Track A: Alpha 因子篩選 (IC/IR)
篩選標準：`Abs(IC) > 0.02` 且 `IR > 0.3`

| Factor | IC Mean | IC Std | IC IR | Win Rate | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
{chr(10).join(ic_rows)}

## 3. Track B: 風險濾網挖掘 (Risk Mining)
尋找導致大賠 (Ret Rank < 10%) 機率顯著提升的因子區間 (Lift > 1.5x)

| Factor | Baseline | High Risk Segment |
| :--- | :--- | :--- |
{chr(10).join(mining_rows)}

## 4. 結論與策略建議
- **Alpha 因子**: 共選出 {len(alpha_candidates)} 個合格因子，可用於 Phase 4 評分模型。
- **Filter 規則**: 建議針對 Risk Lift 最高的因子（如土洋對作或跳空）設定過濾門檻。
"""
    
    with open(OUTPUT_REPORT, "w", encoding="utf-8") as f:
        f.write(content)
        
    # JSON Dump
    final_data = {
        "alpha_factors": [k for k, v in alpha_candidates],
        "ic_stats": ic_results,
        "mining_risks": mining_results,
        "baseline_prob": baseline_prob
    }
    
    # Convert for JSON serialization
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(final_data, f, indent=2, default=lambda x: float(x) if isinstance(x, np.floating) else x)
        
    logger.info(f"✓ 分析報告已產出: {OUTPUT_REPORT}")
    logger.info(f"✓ 分析結果 JSON: {OUTPUT_JSON}")

def main():
    df = load_and_split_data()
    if df.is_empty(): 
        return
        
    factors = get_factor_columns(df)
    logger.info(f"待分析因子 ({len(factors)}): {factors}")
    
    # Track A
    ic_results = track_a_ic_analysis(df, factors)
    
    # Track B
    mining_results, baseline_prob = track_b_mining(df, factors)
    
    # 產出報告
    generate_report(ic_results, mining_results, baseline_prob)

if __name__ == "__main__":
    main()
