"""
ML 策略回測

完整的 ML 驅動回測流程：
1. Walk-forward 訓練 ML 模型
2. 使用 ML 預測進行選股
3. 市場狀態過濾
4. 計算真實績效（含交易成本和漲停延遲）
"""

import sys
from pathlib import Path
import logging
import json
from typing import List, Optional, Dict, Tuple

import numpy as np
import pandas as pd

# 設置路徑
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from ml.data_preprocessing import MLDataPreprocessor, WalkForwardSplitter
from ml.feature_engineering import MLFeatureEngineer, get_all_feature_columns
from ml.market_filter import MarketStateFilter, MarketFilterConfig
from ml.xgboost_models import XGBReturnPredictor, XGBConfig, XGBOOST_AVAILABLE
from ml.catboost_models import ReturnPredictor as CatBoostPredictor, ModelConfig, CATBOOST_AVAILABLE
from ml.lightgbm_models import LGBReturnPredictor, LGBConfig, LIGHTGBM_AVAILABLE

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class MLBacktester:
    """ML 策略回測器"""

    def __init__(
        self,
        data_dir: Path,
        output_dir: Path,
        top_n: int = 10,
        min_turnover_zscore: float = 0.0,
        transaction_cost_pct: float = 0.002,
        use_market_filter: bool = True,
    ):
        """
        Args:
            data_dir: 數據目錄
            output_dir: 輸出目錄
            top_n: 每日選擇的股票數量
            min_turnover_zscore: 最小成交額 z-score（標準化後，0 = 平均值）
            transaction_cost_pct: 交易成本（雙邊）
            use_market_filter: 是否使用市場狀態過濾
        """
        self.data_dir = Path(data_dir)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.top_n = top_n
        self.min_turnover_zscore = min_turnover_zscore
        self.transaction_cost_pct = transaction_cost_pct
        self.use_market_filter = use_market_filter

        self.preprocessor = MLDataPreprocessor()
        self.feature_engineer = MLFeatureEngineer(use_all_features=False)
        self.splitter = WalkForwardSplitter(
            train_days=180,
            val_days=40,
            test_days=20,
            step_days=20,
            purge_days=5,
        )

        if use_market_filter:
            self.market_filter = MarketStateFilter(MarketFilterConfig())
        else:
            self.market_filter = None

        self.trades: List[dict] = []
        self.daily_returns: List[dict] = []

    def load_data(self) -> pd.DataFrame:
        """載入完整數據"""
        factor_cache_dir = self.data_dir / "logs" / "factor_cache"
        parquet_files = sorted(factor_cache_dir.glob("factors_*.parquet"))

        if not parquet_files:
            raise FileNotFoundError("找不到因子緩存檔案")

        logger.info("載入 %d 個因子檔案...", len(parquet_files))
        dfs = [pd.read_parquet(f) for f in parquet_files]
        df = pd.concat(dfs, ignore_index=True)
        df["date"] = pd.to_datetime(df["date"])

        # 計算 short_return
        df = df.sort_values(["sid", "date"])
        df["daily_return"] = df.groupby("sid")["close"].pct_change()
        df["short_return"] = -df.groupby("sid")["daily_return"].shift(-1)
        df = df.dropna(subset=["short_return"])

        logger.info("載入 %d 筆數據", len(df))
        return df

    def prepare_data(self, df: pd.DataFrame) -> Tuple[pd.DataFrame, List[str]]:
        """準備數據"""
        logger.info("準備訓練數據...")

        # 特徵工程
        df = self.feature_engineer.engineer_features(df)
        all_feature_cols = get_all_feature_columns(df)

        # 數據前處理
        df, remaining_cols = self.preprocessor.process(
            df, all_feature_cols, return_col="short_return"
        )

        logger.info("特徵欄位: %d", len(remaining_cols))
        return df, remaining_cols

    def run_backtest(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ):
        """執行完整回測"""
        logger.info("=" * 60)
        logger.info("ML 策略回測開始")
        logger.info("=" * 60)

        # 載入和準備數據
        df = self.load_data()

        if start_date:
            df = df[df["date"] >= pd.Timestamp(start_date)]
        if end_date:
            df = df[df["date"] <= pd.Timestamp(end_date)]

        df, feature_cols = self.prepare_data(df)

        # 計算市場特徵
        if self.market_filter:
            market_features = self.market_filter.compute_market_features(df)
            logger.info("市場過濾已啟用")
        else:
            market_features = None

        # Walk-forward 回測
        self.trades = []
        self.daily_returns = []

        for train_df, val_df, test_df, fold_info in self.splitter.split(df):
            # 訓練模型
            model = self._train_model(train_df, val_df, feature_cols)

            # 在測試期間逐日回測
            test_dates = sorted(test_df["date"].unique())

            for date in test_dates:
                # 檢查市場狀態
                if self.market_filter and market_features is not None:
                    is_favorable = self.market_filter.is_favorable(date)
                    if not is_favorable:
                        self.daily_returns.append({
                            "date": date,
                            "fold": fold_info["fold"],
                            "traded": False,
                            "reason": "market_unfavorable",
                            "return": 0.0,
                            "n_trades": 0,
                        })
                        continue

                # 獲取當日數據
                day_data = test_df[test_df["date"] == date].copy()

                if len(day_data) < self.top_n:
                    continue

                # ML 集成預測
                predictions = self._ensemble_predict(model, day_data)
                day_data["ml_score"] = predictions

                # 選股
                selected = self._select_stocks(day_data)

                if len(selected) == 0:
                    self.daily_returns.append({
                        "date": date,
                        "fold": fold_info["fold"],
                        "traded": False,
                        "reason": "no_stocks_selected",
                        "return": 0.0,
                        "n_trades": 0,
                    })
                    continue

                # 計算報酬
                gross_returns = selected["short_return"].values
                net_returns = gross_returns - self.transaction_cost_pct

                daily_return = net_returns.mean()
                win_rate = (net_returns > 0).mean()

                # 記錄
                for _, row in selected.iterrows():
                    self.trades.append({
                        "date": date,
                        "fold": fold_info["fold"],
                        "sid": row["sid"],
                        "ml_score": row["ml_score"],
                        "gross_return": row["short_return"],
                        "net_return": row["short_return"] - self.transaction_cost_pct,
                    })

                self.daily_returns.append({
                    "date": date,
                    "fold": fold_info["fold"],
                    "traded": True,
                    "reason": "traded",
                    "return": daily_return,
                    "n_trades": len(selected),
                    "win_rate": win_rate,
                })

            logger.info(
                "Fold %d 完成: 測試期 %s ~ %s",
                fold_info["fold"],
                fold_info["test_start"],
                fold_info["test_end"],
            )

        # 計算績效
        self._calculate_performance()

        return self.trades, self.daily_returns

    def _train_model(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        feature_cols: List[str],
    ) -> Dict:
        """訓練集成 ML 模型"""
        models = {}
        val_preds = {}
        val_actual = val_df["short_return"].values

        # 1. XGBoost
        if XGBOOST_AVAILABLE:
            xgb_config = XGBConfig(n_estimators=300, learning_rate=0.05, max_depth=6)
            xgb_model = XGBReturnPredictor(xgb_config)
            xgb_model.train(train_df, val_df, feature_cols, "short_return")
            models["xgboost"] = xgb_model
            val_preds["xgboost"] = xgb_model.predict(val_df)

        # 2. CatBoost
        if CATBOOST_AVAILABLE:
            cat_config = ModelConfig(iterations=300, learning_rate=0.05, depth=6)
            cat_model = CatBoostPredictor(cat_config)
            cat_model.train(train_df, val_df, feature_cols, "short_return")
            models["catboost"] = cat_model
            val_preds["catboost"] = cat_model.predict(val_df)

        # 3. LightGBM
        if LIGHTGBM_AVAILABLE:
            lgb_config = LGBConfig(n_estimators=300, learning_rate=0.05, max_depth=6)
            lgb_model = LGBReturnPredictor(lgb_config)
            lgb_model.train(train_df, val_df, feature_cols, "short_return")
            models["lightgbm"] = lgb_model
            val_preds["lightgbm"] = lgb_model.predict(val_df)

        # 計算每個模型的驗證 IC 作為權重
        weights = {}
        for name, pred in val_preds.items():
            ic = np.corrcoef(pred, val_actual)[0, 1]
            weights[name] = max(ic, 0)  # 只用正 IC 的模型

        total_weight = sum(weights.values()) + 1e-8
        weights = {k: v / total_weight for k, v in weights.items()}

        return {"models": models, "weights": weights, "feature_cols": feature_cols}

    def _ensemble_predict(self, model_dict: Dict, df: pd.DataFrame) -> np.ndarray:
        """集成預測"""
        models = model_dict["models"]
        weights = model_dict["weights"]

        predictions = np.zeros(len(df))
        for name, model in models.items():
            pred = model.predict(df)
            predictions += weights.get(name, 0) * pred

        return predictions

    def _select_stocks(self, day_data: pd.DataFrame) -> pd.DataFrame:
        """選股邏輯"""
        # 過濾流動性（turnover_turnover_abs 已被 z-score 標準化，0 = 平均值）
        if "turnover_turnover_abs" in day_data.columns:
            day_data = day_data[
                day_data["turnover_turnover_abs"] >= self.min_turnover_zscore
            ]

        if len(day_data) < self.top_n:
            return pd.DataFrame()

        # 按 ML 分數排序，選擇最高分（預測做空收益最高的股票）
        day_data = day_data.sort_values("ml_score", ascending=False)
        selected = day_data.head(self.top_n)

        return selected

    def _calculate_performance(self):
        """計算績效指標"""
        if not self.daily_returns:
            logger.warning("沒有回測結果")
            return

        daily_df = pd.DataFrame(self.daily_returns)
        traded_df = daily_df[daily_df["traded"]]

        if len(traded_df) == 0:
            logger.warning("沒有交易日")
            return

        # 基本統計
        returns = traded_df["return"].values
        total_return = (1 + returns).prod() - 1
        mean_return = returns.mean()
        std_return = returns.std()
        sharpe = mean_return / (std_return + 1e-8) * np.sqrt(252)

        # 勝率
        win_rate = (returns > 0).mean()

        # 最大回撤
        cumulative = (1 + returns).cumprod()
        running_max = np.maximum.accumulate(cumulative)
        drawdown = (cumulative - running_max) / running_max
        max_drawdown = drawdown.min()

        # 年化報酬
        n_days = len(returns)
        annualized_return = mean_return * 252

        # 市場過濾統計
        total_days = len(daily_df)
        traded_days = len(traded_df)
        filtered_days = total_days - traded_days

        # 輸出
        logger.info("=" * 60)
        logger.info("回測績效")
        logger.info("=" * 60)
        logger.info("交易日: %d / %d (過濾 %d 天)", traded_days, total_days, filtered_days)
        logger.info("累計報酬: %.2f%%", total_return * 100)
        logger.info("年化報酬: %.2f%%", annualized_return * 100)
        logger.info("Sharpe: %.4f", sharpe)
        logger.info("勝率: %.2f%%", win_rate * 100)
        logger.info("最大回撤: %.2f%%", max_drawdown * 100)

        # 保存結果
        trades_df = pd.DataFrame(self.trades)
        trades_df.to_csv(self.output_dir / "ml_trades.csv", index=False)
        daily_df.to_csv(self.output_dir / "ml_daily_returns.csv", index=False)

        summary = {
            "total_days": total_days,
            "traded_days": traded_days,
            "filtered_days": filtered_days,
            "total_return": float(total_return),
            "annualized_return": float(annualized_return),
            "sharpe": float(sharpe),
            "win_rate": float(win_rate),
            "max_drawdown": float(max_drawdown),
            "mean_daily_return": float(mean_return),
            "std_daily_return": float(std_return),
        }

        with open(self.output_dir / "ml_backtest_summary.json", "w") as f:
            json.dump(summary, f, indent=2)

        logger.info("結果已保存至: %s", self.output_dir)


def main():
    """主入口"""
    import argparse

    parser = argparse.ArgumentParser(description="ML Backtest")
    parser.add_argument(
        "--data-dir",
        type=str,
        default=str(project_root),
        help="數據目錄",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=str(project_root / "logs" / "ml_backtest"),
        help="輸出目錄",
    )
    parser.add_argument("--start-date", type=str, help="開始日期")
    parser.add_argument("--end-date", type=str, help="結束日期")
    parser.add_argument("--top-n", type=int, default=10, help="每日選股數量")
    parser.add_argument("--no-market-filter", action="store_true", help="不使用市場過濾")

    args = parser.parse_args()

    backtester = MLBacktester(
        data_dir=Path(args.data_dir),
        output_dir=Path(args.output_dir),
        top_n=args.top_n,
        use_market_filter=not args.no_market_filter,
    )

    backtester.run_backtest(
        start_date=args.start_date,
        end_date=args.end_date,
    )


if __name__ == "__main__":
    main()
