import logging
import polars as pl
from pathlib import Path
from src.engine.data_factory import DataFactory
from src.engine.factor_library import FactorLibrary
from src.engine.strategy_lab import StrategyLab
from src.engine.trader_alpha import TraderAlpha

# 配置全局日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger("MainControl")

def main():
    BASE_DIR = "/Users/sony/ml_stock/dilsy_short"
    LIVE_BASE_DATE = "2025-12-26"

    logger.info("=== 啟動高勝率做空研究引擎 (V4 Refactored) ===")

    # ===== 風險過濾配置 (Phase 1) =====
    FILTER_CONFIG = {
        "gap_threshold": 0.07,         # 7% 跳空視為極端
        "volume_threshold": 1000,
        "price_threshold": 10,
        "enable_disposition": True,    # 過濾處置股
        "enable_extreme_gap": True,    # 過濾極端跳空
    }

    # 1. 數據準備 (Data Factory)
    factory = DataFactory(BASE_DIR, enable_risk_filters=True)
    df_raw = factory.produce_research_data(filter_config=FILTER_CONFIG)
    
    # 2. 因子建置 (Factor Library)
    library = FactorLibrary(df_raw)
    df_zoo = library.calculate_all()
    
    # 3. 研究實驗室 (Strategy Lab)
    lab = StrategyLab(df_zoo)
    ic_report, directions = lab.analyze_factors()
    logger.info(f"單因子分析完成，前三名因子:\n{ic_report.head(3)}")
    
    profile_report = lab.mine_gold_and_bombs()
    logger.info(f"強弱勢特徵挖掘完成Top Diff:\n{profile_report.head(3)}")
    
    best_factors, best_sharpe = lab.exhaustive_search(directions)
    logger.info(f"最佳做空組合: {best_factors}, 訓練集 Sharpe: {best_sharpe:.2f}")

    # ===== Phase 4: 動態權重計算 =====
    logger.info("\n=== Phase 4: 動態權重計算與優化 ===")
    from src.engine.dynamic_weighting import DynamicWeighting

    # 4a. 計算滾動IC並生成動態權重
    dw = DynamicWeighting(lookback_days=60, decay_factor=0.94, normalize=True)
    ic_scores = dw.calculate_rolling_ic(df_zoo, best_factors)

    logger.info("各因子的IC分數:")
    for factor, ic in sorted(ic_scores.items(), key=lambda x: abs(x[1]), reverse=True):
        logger.info(f"  {factor:25s}: {ic:8.4f}")

    # 根據IC計算動態權重
    dynamic_weights = dw.calculate_weights(ic_scores, directions, method="abs_ic")

    logger.info("\n各因子的動態權重:")
    for factor, weight in sorted(dynamic_weights.items(), key=lambda x: x[1], reverse=True):
        logger.info(f"  {factor:25s}: {weight:8.4f}")

    # 4. 實戰交易 (Trader Alpha) - 等權重模式
    logger.info("\n=== 等權重模式 (Original) ===")
    trader = TraderAlpha(df_zoo, best_factors, directions, use_dynamic_weights=False)
    df_with_score = trader.calculate_alpha_score()

    # 5. 樣本分區績效比對
    # 建立校準表
    cal_table = trader.build_calibration_table()

    # 訓練集績效 (2023-2024)
    df_train = df_with_score.filter(pl.col("date") <= pl.lit("2024-12-31").str.to_date())
    train_perf = trader.run_backtest(cal_table, df_train)

    # 驗證集績效 (2025)
    df_test = df_with_score.filter(pl.col("date") >= pl.lit("2025-01-01").str.to_date())
    test_perf = trader.run_backtest(cal_table, df_test)

    logger.info(f"等權重 | Train Sharpe: {train_perf['sharpe']:.2f} | Test Sharpe: {test_perf['sharpe']:.2f}")

    # 4b. 動態權重模式比較
    logger.info("\n=== 動態權重模式 (Dynamic) ===")
    trader_dw = TraderAlpha(df_zoo, best_factors, directions,
                            use_dynamic_weights=True, factor_weights=dynamic_weights)
    df_with_score_dw = trader_dw.calculate_alpha_score()

    cal_table_dw = trader_dw.build_calibration_table()

    df_train_dw = df_with_score_dw.filter(pl.col("date") <= pl.lit("2024-12-31").str.to_date())
    train_perf_dw = trader_dw.run_backtest(cal_table_dw, df_train_dw)

    df_test_dw = df_with_score_dw.filter(pl.col("date") >= pl.lit("2025-01-01").str.to_date())
    test_perf_dw = trader_dw.run_backtest(cal_table_dw, df_test_dw)

    logger.info(f"動態權重 | Train Sharpe: {train_perf_dw['sharpe']:.2f} | Test Sharpe: {test_perf_dw['sharpe']:.2f}")

    # 績效對比
    logger.info("\n=== 績效對比 ===")
    logger.info(f"{'模式':<20} {'訓練Sharpe':<15} {'測試Sharpe':<15}")
    logger.info(f"{'等權重':<20} {train_perf['sharpe']:<15.2f} {test_perf['sharpe']:<15.2f}")
    logger.info(f"{'動態權重':<20} {train_perf_dw['sharpe']:<15.2f} {test_perf_dw['sharpe']:<15.2f}")
    logger.info(f"{'改進幅度':<20} {(train_perf_dw['sharpe'] - train_perf['sharpe']):+15.2f} {(test_perf_dw['sharpe'] - test_perf['sharpe']):+15.2f}")

    # 使用動態權重模式的結果作為後續分析的基礎
    df_with_score = df_with_score_dw
    trader = trader_dw
    
    # 6. 週一 (12/29) 預測
    live_list = trader.generate_live_list(LIVE_BASE_DATE)
    logger.info(f"週一 (12/29) 做空推薦清單:\n{live_list}")

    # ===== Phase 3: Rolling Window 驗證 =====
    logger.info("\n=== Phase 3: Rolling Window 穩健性驗證 ===")
    from src.engine.rolling_validator import WindowConfig

    window_config = WindowConfig(train_months=6, test_months=1, step_months=1)
    # 方案C: 啟用動態因子優化 (為每個窗口獨立尋優)
    rolling_results = lab.rolling_window_backtest(best_factors, directions, window_config,
                                                   use_dynamic_optimization=True)

    # 保存 rolling window 結果
    rolling_results.write_parquet(Path(BASE_DIR) / "data/reports/rolling_window_results.parquet")
    logger.info(f"✓ Rolling Window 結果已保存")

    # ===== 交易分析：找出獲利和虧損交易 =====
    logger.info("\n=== 交易分析：Top 1000 獲利/虧損交易 ===")

    # 重新執行詳細回測以收集交易信息
    cal_table = trader.build_calibration_table()
    backtest_result = trader.run_backtest_detailed(cal_table, df_with_score, top_k=5)
    trades_df = backtest_result["trades"]

    if len(trades_df) > 0:
        logger.info(f"總交易數: {len(trades_df)}")
        logger.info(f"獲利交易: {len(trades_df.filter(pl.col('ret_net') > 0))}")
        logger.info(f"虧損交易: {len(trades_df.filter(pl.col('ret_net') < 0))}")

        # 保存所有交易詳情
        trades_df.write_parquet(Path(BASE_DIR) / "data/reports/all_trades_detailed.parquet")
        logger.info(f"✓ 詳細交易信息已保存")

        # 找出 Top 1000 獲利交易
        top_wins = trades_df.filter(pl.col("ret_net") > 0).sort("ret_net", descending=True).head(1000)
        top_wins.write_parquet(Path(BASE_DIR) / "data/reports/top_1000_wins.parquet")
        logger.info(f"✓ Top 1000 獲利交易已保存 (計 {len(top_wins)} 筆)")

        # 找出 Top 1000 虧損交易
        top_losses = trades_df.filter(pl.col("ret_net") < 0).sort("ret_net", descending=False).head(1000)
        top_losses.write_parquet(Path(BASE_DIR) / "data/reports/top_1000_losses.parquet")
        logger.info(f"✓ Top 1000 虧損交易已保存 (計 {len(top_losses)} 筆)")

        # 因子分析：比較獲利 vs 虧損交易
        _analyze_win_loss_factors(trades_df, top_wins, top_losses, best_factors, BASE_DIR)

    logger.info("=== 全自動流水線執行完畢 ===")

    # 強力建議: 此處可產出 JSON 或 臨時 Report 供下一步 Doc 生成使用
    return {
        "best_factors": best_factors,
        "train_perf": train_perf,
        "test_perf": test_perf,
        "live_list": live_list.to_dicts(),
        "ic_report": ic_report.to_dicts(),
        "profile": profile_report.to_dicts(),
        "rolling_results": rolling_results.to_dicts() if len(rolling_results) > 0 else [],
        "trades_metrics": backtest_result["metrics"] if not trades_df.is_empty() else {}
    }


def _analyze_win_loss_factors(trades_df, top_wins, top_losses, factors, base_dir):
    """
    分析獲利 vs 虧損交易的因子特徵
    """
    import numpy as np

    logger.info("\n=== 獲利 vs 虧損交易因子分析 ===")

    # 定義所有可用的因子
    all_factors = [
        "alpha_score", "gap", "ws_intraday_mom", "ws_shadow_ratio", "bias_5d", "bias_20d",
        "chip_foreign_impact", "chip_divergence", "volatility_std", "vol_ratio",
        "chip_foreign_streak", "chip_trust_streak", "chip_consensus", "chip_foreign_momentum_5d"
    ]

    analysis_results = []

    for factor in all_factors:
        if factor not in trades_df.columns:
            continue

        try:
            # 計算全體交易的因子統計
            all_mean = trades_df[factor].mean()
            all_std = trades_df[factor].std()

            # 計算獲利交易的因子統計
            wins_mean = top_wins[factor].mean()
            wins_std = top_wins[factor].std()

            # 計算虧損交易的因子統計
            losses_mean = top_losses[factor].mean()
            losses_std = top_losses[factor].std()

            # 計算差異
            mean_diff = wins_mean - losses_mean if wins_mean and losses_mean else 0
            win_ratio = (wins_mean / all_mean) if all_mean and all_mean != 0 else 1

            analysis_results.append({
                "factor": factor,
                "all_mean": all_mean,
                "all_std": all_std,
                "win_mean": wins_mean,
                "win_std": wins_std,
                "loss_mean": losses_mean,
                "loss_std": losses_std,
                "mean_diff": mean_diff,
                "win_ratio": win_ratio,
            })

            # 輸出分析
            logger.info(f"\n{factor}:")
            logger.info(f"  全體平均: {all_mean:.4f} (±{all_std:.4f})")
            logger.info(f"  獲利平均: {wins_mean:.4f} (±{wins_std:.4f})")
            logger.info(f"  虧損平均: {losses_mean:.4f} (±{losses_std:.4f})")
            logger.info(f"  差異: {mean_diff:.4f}")

        except Exception as e:
            logger.warning(f"因子 {factor} 分析失敗: {e}")

    # 保存因子分析結果
    if analysis_results:
        analysis_df = pl.DataFrame(analysis_results).sort("mean_diff", descending=True)
        analysis_df.write_parquet(Path(base_dir) / "data/reports/factor_analysis_win_loss.parquet")
        logger.info(f"\n✓ 因子分析結果已保存")
        logger.info(f"\n獲利 vs 虧損交易差異排名 (Top 10):")
        logger.info(analysis_df.head(10).to_pandas().to_string())

if __name__ == "__main__":
    main()
