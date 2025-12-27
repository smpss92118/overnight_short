import polars as pl
import numpy as np
import itertools
from tqdm import tqdm
import logging
from pathlib import Path
from src.engine.rolling_validator import RollingValidator, WindowConfig
from src.engine.trader_alpha import TraderAlpha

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

    def rolling_window_backtest(
        self,
        best_factors: list,
        directions: dict,
        window_config: WindowConfig = None,
        use_dynamic_optimization: bool = True
    ) -> pl.DataFrame:
        """
        執行 Rolling Window 回測 (Walk-Forward Analysis)

        方案C: 多窗口動態因子尋優
        - 為每個窗口的訓練集獨立執行 exhaustive_search
        - 使用該窗口的局部最優組合對測試集回測
        - 避免全局過度擬合

        Args:
            best_factors: 因子列表（用於動態尋優時作為搜索空間）
            directions: 因子方向字典
            window_config: Rolling Window 配置
            use_dynamic_optimization: 是否使用動態優化（True=方案C, False=原始方式）

        Returns:
            每個窗口的績效 DataFrame
        """
        if window_config is None:
            window_config = WindowConfig(train_months=6, test_months=1, step_months=1)

        logger.info(f"=== 開始 Rolling Window 驗證 ===")
        logger.info(f"配置: train_months={window_config.train_months}, "
                   f"test_months={window_config.test_months}, "
                   f"step_months={window_config.step_months}")
        if use_dynamic_optimization:
            logger.info(f"優化方式: 動態多窗口尋優 (每個窗口獨立 exhaustive_search)")
        else:
            logger.info(f"優化方式: 全局靜態組合 (使用全局最優組合)")

        validator = RollingValidator(self.df, window_config)

        # 定義策略執行函數
        def strategy_func(train_df, test_df, factors, dirs):
            """在給定的訓練/測試集上執行策略"""

            if use_dynamic_optimization:
                # 方案C: 為該窗口的訓練集執行 exhaustive_search
                window_lab = StrategyLab(train_df)
                window_ic_report, window_directions = window_lab.analyze_factors()
                window_best_factors, window_best_sharpe = window_lab.exhaustive_search(window_directions)

                # 如果找不到有效組合，使用原始全局組合
                if window_best_factors is None:
                    logger.warning(f"  該窗口找不到有效組合，退回到全局組合")
                    window_best_factors = factors
                    window_directions = dirs
                else:
                    logger.info(f"  該窗口最優組合: {window_best_factors}, Sharpe: {window_best_sharpe:.2f}")

                opt_factors = window_best_factors
                opt_directions = window_directions
            else:
                # 原始方式: 使用全局最優組合
                opt_factors = factors
                opt_directions = dirs

            # 計算訓練集上的 Alpha Score
            train_df = train_df.with_columns(
                pl.sum_horizontal([pl.col(f"{f}_z") * opt_directions[f] for f in opt_factors])
                .alias("alpha_score")
            )

            # 計算測試集上的 Alpha Score（使用訓練集的參數）
            test_df = test_df.with_columns(
                pl.sum_horizontal([pl.col(f"{f}_z") * opt_directions[f] for f in opt_factors])
                .alias("alpha_score")
            )

            # 合併 train 和 test 以保持完整的 DataFrame
            combined_df = pl.concat([train_df, test_df])

            # 建立臨時 Trader
            trader = TraderAlpha(combined_df, opt_factors, opt_directions)

            # 建立校準表 (基於訓練集)
            cal_table = trader.build_calibration_table()

            # 測試集回測
            test_perf = trader.run_backtest(cal_table, test_df, top_k=5)

            return {
                "test_sharpe": test_perf.get("sharpe", 0),
                "test_win_rate": test_perf.get("win_rate", 0),
                "test_total_ret": test_perf.get("total_ret", 0),
                "test_daily_avg": test_perf.get("daily_avg", 0),
                "opt_factors": ",".join(opt_factors) if opt_factors else "None",
            }

        # 執行 Walk-Forward
        results = validator.run_walk_forward(strategy_func, best_factors, directions)

        # 統計摘要
        if len(results) > 0:
            sharpe_col = results["test_sharpe"]
            logger.info(f"✓ Rolling Window 驗證完成:")
            logger.info(f"  平均 Sharpe: {sharpe_col.mean():.2f}")
            logger.info(f"  Sharpe 標準差: {sharpe_col.std():.2f}")
            logger.info(f"  Sharpe 中位數: {sharpe_col.median():.2f}")
            logger.info(f"  Sharpe 最小值: {sharpe_col.min():.2f}")
            logger.info(f"  Sharpe 最大值: {sharpe_col.max():.2f}")

            win_rate_col = results["test_win_rate"]
            logger.info(f"  勝率平均: {win_rate_col.mean():.2%}")

        return results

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
