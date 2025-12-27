import polars as pl
import numpy as np
import itertools
from tqdm import tqdm
import logging
from pathlib import Path

logger = logging.getLogger("StrategyLab")

class StrategyLab:
    """
    策略研究實驗室：負責單因子 IC、強弱勢挖掘與多因子尋優。
    """
    def __init__(self, df: pl.DataFrame):
        # 僅使用標籤不為空的樣本進行研究
        self.df = df.filter(pl.col("ret_net").is_not_null())
        self.factors = ["gap", "ws_intraday_mom", "ws_shadow_ratio", "bias_5d", "bias_20d", 
                        "chip_foreign_impact", "chip_divergence", "volatility_std", "vol_ratio"]
        self.train_end = "2024-12-31"

    def analyze_factors(self):
        """1. 單因子 IC 分析與方向確定 (基於 Train)"""
        logger.info("分析單因子有效性 (IC)...")
        df_train = self.df.filter(pl.col("date") <= pl.lit(self.train_end).str.to_date())
        
        ic_results = []
        directions = {}
        for f in self.factors:
            ic = df_train.select(pl.corr(f"{f}_z", "target_rank")).item()
            direction = 1 if ic > 0 else -1
            directions[f] = direction
            ic_results.append({"factor": f, "ic": ic, "direction": direction})
            
        return pl.DataFrame(ic_results).sort("ic", descending=True), directions

    def mine_gold_and_bombs(self):
        """2. 強弱勢特徵挖掘 (Win/Loss Profile)"""
        logger.info("挖掘獲利標的 (Gold) 與 踩雷標的 (Bomb) 特徵...")
        df_train = self.df.filter(pl.col("date") <= pl.lit(self.train_end).str.to_date())
        
        # 獲利 Top 10% vs 慘賠 Bottom 10%
        q_high = df_train["ret_net"].quantile(0.9)
        q_low = df_train["ret_net"].quantile(0.1)
        
        gold = df_train.filter(pl.col("ret_net") >= q_high)
        bomb = df_train.filter(pl.col("ret_net") <= q_low)
        
        profile = []
        for f in self.factors:
            profile.append({
                "factor": f,
                "gold_avg": gold[f].mean(),
                "bomb_avg": bomb[f].mean(),
                "diff": gold[f].mean() - bomb[f].mean()
            })
        return pl.DataFrame(profile).sort("diff", descending=True)

    def exhaustive_search(self, directions: dict, top_k=5):
        """3. 多因子組合尋優 (Max Sharpe)"""
        logger.info("執行多因子組合窮舉尋優...")
        df_train = self.df.filter(pl.col("date") <= pl.lit(self.train_end).str.to_date())
        
        # 矩陣化加速
        z_matrix = df_train.select([pl.col(f"{f}_z") * directions[f] for f in self.factors]).to_numpy()
        returns = df_train["ret_net"].to_numpy()
        dates = df_train["date"].to_numpy()
        unique_dates = np.unique(dates)
        date_indices = {d: np.where(dates == d)[0] for d in unique_dates}
        
        best_sharpe = -1
        best_combo = None
        
        # 產生 3~5 因子組合
        combos = []
        for r in range(3, 6):
            combos.extend(itertools.combinations(range(len(self.factors)), r))
            
        for combo in tqdm(combos, desc="Optimizing Combos"):
            scores = z_matrix[:, combo].sum(axis=1)
            daily_rets = []
            
            for d in unique_dates:
                idx = date_indices[d]
                day_scores = scores[idx]
                day_rets = returns[idx]
                
                if len(day_scores) < top_k: continue
                # 選取得分最高的 Top K
                top_idx = np.argpartition(day_scores, -top_k)[-top_k:]
                daily_rets.append(np.mean(day_rets[top_idx]))
                
            if not daily_rets: continue
            mu = np.mean(daily_rets)
            sigma = np.std(daily_rets)
            sharpe = (mu / sigma) * (252**0.5) if sigma > 0 else 0
            
            if sharpe > best_sharpe:
                best_sharpe = sharpe
                best_combo = [self.factors[i] for i in combo]
                
        return best_combo, best_sharpe

if __name__ == "__main__":
    zoo_path = Path("/Users/sony/ml_stock/dilsy_short/data/processed/factor_zoo.parquet")
    if zoo_path.exists():
        df = pl.read_parquet(zoo_path)
        lab = StrategyLab(df)
        
        # 執行研究流程
        ic_tab, directions = lab.analyze_factors()
        profile_tab = lab.mine_gold_and_bombs()
        best_combo, best_sharpe = lab.exhaustive_search(directions)
        
        logger.info(f"最佳組合: {best_combo}, Sharpe: {best_sharpe:.2f}")
        # 後續可產出報告...
