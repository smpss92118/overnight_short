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
    
    # 1. 數據準備 (Data Factory)
    factory = DataFactory(BASE_DIR)
    df_raw = factory.produce_research_data()
    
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
    
    # 4. 實戰交易 (Trader Alpha)
    trader = TraderAlpha(df_zoo, best_factors, directions)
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
    
    logger.info(f"回測完成 | Train Sharpe: {train_perf['sharpe']:.2f} | Test Sharpe: {test_perf['sharpe']:.2f}")
    
    # 6. 週一 (12/29) 預測
    live_list = trader.generate_live_list(LIVE_BASE_DATE)
    logger.info(f"週一 (12/29) 做空推薦清單:\n{live_list}")
    
    logger.info("=== 全自動流水線執行完畢 ===")
    
    # 強力建議: 此處可產出 JSON 或 臨時 Report 供下一步 Doc 生成使用
    return {
        "best_factors": best_factors,
        "train_perf": train_perf,
        "test_perf": test_perf,
        "live_list": live_list.to_dicts(),
        "ic_report": ic_report.to_dicts(),
        "profile": profile_report.to_dicts()
    }

if __name__ == "__main__":
    main()
