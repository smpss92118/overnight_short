import polars as pl
import numpy as np
import logging
from pathlib import Path

logger = logging.getLogger("TraderAlpha")

class TraderAlpha:
    """
    實戰交易模組：負責回測績效、查表映射與信號產出。
    """
    def __init__(self, df: pl.DataFrame, best_factors: list, directions: dict):
        self.df = df
        self.best_factors = best_factors
        self.directions = directions
        self.train_end = "2024-12-31"
        self.test_start = "2025-01-01"

    def calculate_alpha_score(self):
        """計算組合總分 Alpha Score (Z-Score Sum)"""
        # 確保 Alpha Score 在全樣本中一致
        self.df = self.df.with_columns(
            pl.sum_horizontal([pl.col(f"{f}_z") * self.directions[f] for f in self.best_factors])
            .alias("alpha_score")
        )
        return self.df

    def build_calibration_table(self, bins=100):
        """建立分位數校準表 (基於 Train Set)"""
        df_train = self.df.filter(
            (pl.col("date") <= pl.lit(self.train_end).str.to_date()) & 
            (pl.col("ret_net").is_not_null()) &
            (pl.col("alpha_score").is_not_null())
        )
        
        if df_train.is_empty():
            logger.warning("校準數據集為空，傳回空表")
            return []
            
        # 建立 Bucket (使用 rank 作為替代以避免 qcut panic)
        df_train = df_train.with_columns([
            (pl.col("alpha_score").rank(method="min") / (len(df_train) + 1) * bins).cast(pl.Int32).alias("bucket")
        ])
        
        calibration = df_train.group_by("bucket").agg([
            pl.col("alpha_score").min().alias("min_score"),
            pl.col("alpha_score").max().alias("max_score"),
            pl.col("ret_net").mean().alias("exp_ret"),
            pl.col("ret_net").std().alias("exp_risk")
        ]).sort("min_score").to_dicts()
        
        return calibration

    def run_backtest(self, calibration_table, target_df: pl.DataFrame, top_k=5):
        """回測指定數據集的績效"""
        dates = sorted(target_df["date"].unique())
        daily_results = []
        
        # 建立簡單查表函式
        scores_arr = np.array([c["min_score"] for c in calibration_table])
        rets_arr = np.array([c["exp_ret"] for c in calibration_table])
        risks_arr = np.array([c["exp_risk"] for c in calibration_table])

        for d in dates:
            day_df = target_df.filter(pl.col("date") == d)
            if day_df.is_empty(): continue
            
            # 選取 Top K
            selected = day_df.sort("alpha_score", descending=True).head(top_k)
            
            # PnL (若 Label 為空則為 0，例如最後一天)
            has_label = selected.filter(pl.col("ret_net").is_not_null())
            avg_ret = has_label["ret_net"].mean() if not has_label.is_empty() else 0
            
            daily_results.append({
                "date": d,
                "ret": avg_ret if avg_ret is not None else 0,
                "count": len(selected)
            })
            
        res_df = pl.DataFrame(daily_results).filter(pl.col("ret") != 0)
        if res_df.is_empty(): return {"sharpe": 0, "win_rate": 0, "total_ret": 0, "daily_avg": 0}
        
        mu = res_df["ret"].mean()
        sigma = res_df["ret"].std()
        sharpe = (mu / sigma) * (252**0.5) if sigma > 0 else 0
        
        return {
            "sharpe": sharpe,
            "win_rate": (res_df["ret"] > 0).mean(),
            "total_ret": res_df["ret"].sum(),
            "daily_avg": mu
        }

    def generate_live_list(self, base_date: str, top_k=8):
        """產生基準日對隔日 (T+1) 的預測清單"""
        day_df = self.df.filter(pl.col("date") == pl.lit(base_date).str.to_date())
        # 選取 Top K
        live_list = day_df.sort("alpha_score", descending=True).head(top_k)
        return live_list.select([
            pl.col("stock_id"),
            pl.col("name").alias("stock_name"),
            pl.col("alpha_score")
        ])

if __name__ == "__main__":
    pass # 整合進 main.py
