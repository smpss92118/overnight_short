#!/usr/bin/env python3
"""
Phase 6: 最佳策略窮舉搜尋 (Exhaustive Strategy Search)
主要功能：
1. 讀取 `factor_zoo.parquet`，切分 Train/Test Set。
2. 預處理：方向性校正 (IC Direction) 與 標準化 (Z-Score)。
3. 應用 Risk 濾網剔除高風險標的。
4. 網格搜尋 (Grid Search)：遍歷 C(N, 1~5) 所有因子組合。
5. 評估指標：Train Set Sharpe Ratio。
6. 驗證：輸出最佳組合在 Test Set 的績效。
"""

import logging
import itertools
import json
import numpy as np
import polars as pl
from pathlib import Path
from tqdm import tqdm
import multiprocessing
from functools import partial

# ============ 配置 ============
PROJECT_ROOT = Path(__file__).parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
REPORT_DIR = PROJECT_ROOT / "report"

INPUT_FILE = PROCESSED_DIR / "factor_zoo.parquet"
OUTPUT_REPORT = REPORT_DIR / "phase6_best_strategy.md"

TRAIN_START = "2023-01-01"
TRAIN_END = "2024-12-31"
TEST_START = "2025-01-01"

CAPITAL = 1_000_000
TOP_N = 5 # 每日只挑選 5 檔
COST_RATE = 0.0025

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def load_and_preprocess():
    """載入並預處理數據"""
    if not INPUT_FILE.exists():
        logger.error(f"找不到檔案: {INPUT_FILE}")
        return None, None
    
    df = pl.read_parquet(INPUT_FILE)
    
    # 1. 識別候選因子 (使用白名單以避免未來數據洩漏)
    factors = [
        "gap", "ws_intraday_mom", "ws_overnight_risk", "ws_shadow_ratio", "ws_position",
        "bias_5d", "bias_20d", "volatility_std",
        "chip_foreign_impact", "chip_trust_impact", "chip_dealer_impact", "chip_divergence",
        "vol_ratio", "turnover_rate"
    ]
    
    # 驗證欄位是否存在
    missing = [f for f in factors if f not in df.columns]
    if missing:
        logger.error(f"缺少因子欄位: {missing}")
        return None, None
    
    # 2. Risk 濾網 (根據 Phase 5 修正後的合規濾網)
    # - Gap > -2% (避開盤重挫)
    # - Intraday Mom < 6% (避昨日急拉)
    # - Bias 5d > -5% (避負乖離過大)
    
    logger.info("應用 Risk 濾網...")
    initial_len = len(df)
    
    # 確保欄位存在
    required_cols = {"gap", "ws_intraday_mom", "bias_5d"}
    if not required_cols.issubset(df.columns):
        logger.error(f"缺少必要濾網欄位: {required_cols - set(df.columns)}")
        return None, None

    df = df.filter(
        (pl.col("gap") > -0.02) & 
        (pl.col("ws_intraday_mom") < 0.06) & 
        (pl.col("bias_5d") > -0.05)
    )
    logger.info(f"濾網留存率: {len(df)/initial_len:.2%}")
    
    # 3. Z-Score 標準化 (全樣本一起做，每日 Cross-Sectional)
    logger.info("計算 Z-Score...")
    score_cols = []
    for f in factors:
        # Clip Outliers first
        df = df.with_columns(
            pl.col(f).fill_nan(0).fill_null(0).clip(pl.col(f).quantile(0.01), pl.col(f).quantile(0.99))
        )
        # Z-Score
        z_col = f"{f}_z"
        df = df.with_columns(
            ((pl.col(f) - pl.col(f).mean().over("date")) / (pl.col(f).std().over("date") + 1e-9))
            .alias(z_col)
        )
        score_cols.append(z_col)
        
    return df, factors

def determine_directions(df_train: pl.DataFrame, factors: list):
    """計算 Train Set 單因子 IC，決定方向 (+1 or -1)"""
    logger.info("計算因子方向性...")
    directions = {}
    
    # Target Rank: 0=Loss, 1=Profit (Phase 1 Logic: ret_net.rank(descending=False))
    # Wait, Phase 4 validation: High Score -> Select.
    # We want High Profit.
    # If Factor is positively correlated with Profit (Target Rank), then Direction = 1.
    
    for f in factors:
        # 簡單計算 Pearson Correlation
        ic = df_train.select(pl.corr(f"{f}_z", "target_rank")).item()
        
        # 若 IC > 0，方向為 1 (因子越大越好)
        # 若 IC < 0，方向為 -1 (因子越小越好)
        direction = 1 if ic > 0 else -1
        directions[f] = direction
        logger.info(f"  Factor {f}: IC={ic:.4f} -> Dir={direction}")
        
    return directions

def evaluate_strategy(combo_indices, factor_names, directions, df_lazy, train_dates_set):
    """
    評估單一策略組合 (設計為可並行運算)
    combo_indices: 因子的索引列表
    """
    selected_factors = [factor_names[i] for i in combo_indices]
    
    # 建立表達式: Sum(Z * Dir)
    score_expr = sum([pl.col(f"{f}_z") * directions[f] for f in selected_factors])
    
    # 為了效能，我們只取出需要的欄位進行運算
    # 在 Polars Lazy 模式下操作
    
    # 這裡直接操作 Eager DataFrame 可能更快，因為數據量不大 (70萬筆)
    # 但為了 multiprocess，傳遞大 DF 開銷大。
    # 實務上窮舉適合用向量化：先算出所有 Weighted Z，然後組合相加。
    pass 

# 為了加速，改用 Matrix Operation 邏輯
def fast_exhaustive_search(df: pl.DataFrame, factors: list, directions: dict):
    """矩陣化窮舉搜尋"""
    
    # 準備 Train / Test Mask
    is_train = (df["date"] >= TRAIN_START) & (df["date"] <= TRAIN_END)
    is_test = (df["date"] >= TEST_START)
    
    df_train = df.filter(is_train)
    df_test = df.filter(is_test)
    
    # 提取 Z-Score 矩陣 (N_samples x N_factors)
    # 並預先乘上方向性
    z_cols = [f"{f}_z" for f in factors]
    
    # Polars to Numpy
    train_dates = df_train["date"].to_numpy()
    train_ret = df_train["ret_net"].to_numpy() # 實際報酬
    
    # 預先乘上方向性
    train_z_matrix = df_train.select([
        pl.col(f"{f}_z") * directions[f] for f in factors
    ]).to_numpy()
    
    # Unique Dates for grouping
    unique_dates = np.unique(train_dates)
    date_map = {d: np.where(train_dates == d)[0] for d in unique_dates} # 每個日期的 index
    
    # 產生組合 (1~5 個因子)
    combos = []
    for r in range(1, 6):
        combos.extend(itertools.combinations(range(len(factors)), r))
        
    logger.info(f"總組合數: {len(combos)}")
    
    best_sharpe = -999
    best_combo = None
    best_stats = None
    
    # 遍歷組合
    for combo in tqdm(combos, desc="Exhaustive Search"):
        # 1. 組合因子得分 (Sum)
        # train_z_matrix[:, combo] shape: (Rows, r)
        # sum(axis=1) -> (Rows,)
        scores = train_z_matrix[:, combo].sum(axis=1)
        
        # 2. 每日選 Top 5
        # 這裡需要高效的分組排序
        # 使用 lexsort? 或簡單迴圈 (因為天數不多 ~500 天)
        
        daily_pnl = []
        
        for d in unique_dates:
            indices = date_map[d]
            day_scores = scores[indices]
            day_rets = train_ret[indices]
            
            if len(day_scores) < TOP_N:
                continue
                
            # Top N indices
            # argpartition is faster than argsort for top k
            top_k_idx = np.argpartition(day_scores, -TOP_N)[-TOP_N:]
            
            # 平均報酬
            avg_ret = np.mean(day_rets[top_k_idx])
            daily_pnl.append(avg_ret) # 僅紀錄報酬率 (%)
            
        # 3. 計算 Train Sharpe
        if not daily_pnl: continue
        
        daily_ret_arr = np.array(daily_pnl)
        avg_daily = np.mean(daily_ret_arr)
        std_daily = np.std(daily_ret_arr)
        
        sharpe = (avg_daily / std_daily) * (252**0.5) if std_daily > 0 else 0
        
        if sharpe > best_sharpe:
            best_sharpe = sharpe
            best_combo = combo
            best_stats = {
                "sharpe": sharpe,
                "ret": np.sum(daily_ret_arr), # Cumulative Ret
                "avg_return": avg_daily,      # Expected Return
                "std_deviation": std_daily,   # Expected Risk
                "win_rate": np.mean(daily_ret_arr > 0)
            }
            
    return best_combo, best_stats, df_test

def validate_on_test(df_test: pl.DataFrame, factors: list, directions: dict, best_combo: tuple):
    """驗證最佳組合於 Test Set"""
    selected_factors = [factors[i] for i in best_combo]
    logger.info(f"最佳組合 (Train Sharpe={best_stats['sharpe']:.2f}): {selected_factors}")
    
    # 計算 Test Score
    df_test = df_test.with_columns(
        sum([pl.col(f"{f}_z") * directions[f] for f in selected_factors]).alias("alpha_score")
    )
    
    # 回測
    dates = sorted(df_test["date"].unique())
    daily_rets = []
    
    for d in dates:
        day_df = df_test.filter(pl.col("date") == d)
        if len(day_df) < TOP_N: continue
        
        # 選 Top 5
        selected = day_df.sort("alpha_score", descending=True).head(TOP_N)
        avg_ret = selected["ret_net"].mean()
        daily_rets.append(avg_ret)
        
    daily_rets = np.array(daily_rets)
    
    avg = np.mean(daily_rets)
    std = np.std(daily_rets)
    sharpe = (avg / std) * (252**0.5) if std > 0 else 0
    total_ret = np.sum(daily_rets) # 單利加總
    win_rate = np.mean(daily_rets > 0)
    
    return {
        "sharpe": sharpe,
        "total_ret": total_ret,
        "avg_return": avg,
        "std_deviation": std,
        "win_rate": win_rate, 
        "daily_count": len(daily_rets)
    }

def generate_report(best_factors, train_stats, test_stats):
    content = f"""# Phase 6: 最佳策略窮舉搜尋報告

## 1. 搜尋設定
- **因子池**: 14 個核心因子 (Phase 2)
- **組合方式**: 遍歷 1~5 個因子的所有組合 (Equal Weight)
- **選股邏輯**: 每日選取 Score 最高的 **Top 5**
- **Risk 濾網**: 排除(Gap<-2%), 排除(Mom>6%), 排除(Bias<-5%)

## 2. 最佳因子組合
經過 Train Set (2023-2024) 窮舉優化，最佳組合為：
**{best_factors}**

## 3. 期望值校準 (Expectation vs Reality)
此策略在生成每日清單時的預期指標 (基於訓練集校準)：

| Metrics | **Expected (Train)** | **Realized (Test)** |
| :--- | :--- | :--- |
| **Daily Expected Return** | **{train_stats['avg_return']:.4%}** | **{test_stats['avg_return']:.4%}** |
| **Daily Expected Risk (Std)** | **{train_stats['std_deviation']:.4%}** | **{test_stats['std_deviation']:.4%}** |
| **Sharpe Ratio (Annualized)** | **{train_stats['sharpe']:.2f}** | **{test_stats['sharpe']:.2f}** |
| **Win Rate** | {train_stats['win_rate']:.2%} | {test_stats['win_rate']:.2%} |
| **Total Return (Simple)** | {train_stats['ret']:.2%} | {test_stats['total_ret']:.2%} |

## 4. 結論
- 透過窮舉搜尋找出的最佳組合，在樣本外 (2025) 的表現 { '符合預期' if test_stats['sharpe'] >= train_stats['sharpe'] * 0.7 else '低於預期 (過擬合風險)' }。
- 使用者可參考 **Expected Return ({train_stats['avg_return']:.2%})** 與 **Expected Risk ({train_stats['std_deviation']:.2%})** 作為每日交易的心理預期。
"""
    with open(OUTPUT_REPORT, "w", encoding="utf-8") as f:
        f.write(content)
    logger.info(f"✓ 報告已產出: {OUTPUT_REPORT}")

def main():
    # 1. 載入
    df, factors = load_and_preprocess()
    if df is None: return
    
    logger.info(f"因子池 ({len(factors)}): {factors}")
    
    # 2. 決定方向
    # 僅使用 Train Set 決定
    df_train_only = df.filter(pl.col("date") <= TRAIN_END)
    directions = determine_directions(df_train_only, factors)
    
    # 3. 窮舉搜尋 (Train Set)
    # fast_exhaustive_search 會自己切分 train
    global best_stats
    best_combo_idx, best_stats, df_test = fast_exhaustive_search(df, factors, directions)
    
    # 4. 驗證 (Test Set)
    test_results = validate_on_test(df_test, factors, directions, best_combo_idx)
    
    # 5. 產出報告
    best_factors_names = [factors[i] for i in best_combo_idx]
    generate_report(
        best_factors_names,
        best_stats,
        test_results
    )

if __name__ == "__main__":
    main()
