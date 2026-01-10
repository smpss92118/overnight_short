"""
集成模型訓練 Pipeline

結合 CatBoost + XGBoost + LightGBM 進行集成預測
"""

import sys
from pathlib import Path
import logging
import json
from typing import List, Optional

import numpy as np
import pandas as pd

# 設置路徑
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from ml.data_preprocessing import MLDataPreprocessor, WalkForwardSplitter
from ml.feature_engineering import MLFeatureEngineer, get_all_feature_columns

# 導入模型
from ml.catboost_models import ReturnPredictor as CatBoostPredictor, ModelConfig, CATBOOST_AVAILABLE
from ml.xgboost_models import XGBReturnPredictor, XGBConfig, XGBOOST_AVAILABLE
from ml.lightgbm_models import LGBReturnPredictor, LGBConfig, LIGHTGBM_AVAILABLE

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class EnsembleTrainingPipeline:
    """集成模型訓練 Pipeline"""

    def __init__(
        self,
        data_dir: Path,
        output_dir: Path,
        use_catboost: bool = True,
        use_xgboost: bool = True,
        use_lightgbm: bool = True,
    ):
        self.data_dir = Path(data_dir)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.use_catboost = use_catboost and CATBOOST_AVAILABLE
        self.use_xgboost = use_xgboost and XGBOOST_AVAILABLE
        self.use_lightgbm = use_lightgbm and LIGHTGBM_AVAILABLE

        self.preprocessor = MLDataPreprocessor()
        self.feature_engineer = MLFeatureEngineer(use_all_features=False)
        self.splitter = WalkForwardSplitter()

        self.results: List[dict] = []

        # 記錄可用模型
        available = []
        if self.use_catboost:
            available.append("CatBoost")
        if self.use_xgboost:
            available.append("XGBoost")
        if self.use_lightgbm:
            available.append("LightGBM")
        logger.info("可用模型: %s", available)

    def load_factor_data(self) -> pd.DataFrame:
        """載入因子緩存數據並計算做空報酬"""
        factor_cache_dir = self.data_dir / "logs" / "factor_cache"

        if not factor_cache_dir.exists():
            raise FileNotFoundError(f"因子緩存目錄不存在: {factor_cache_dir}")

        parquet_files = sorted(factor_cache_dir.glob("factors_*.parquet"))
        if not parquet_files:
            raise FileNotFoundError("找不到因子緩存檔案")

        logger.info("載入 %d 個因子檔案...", len(parquet_files))
        dfs = [pd.read_parquet(f) for f in parquet_files]
        df = pd.concat(dfs, ignore_index=True)

        df["date"] = pd.to_datetime(df["date"])
        logger.info("載入 %d 筆因子數據", len(df))

        # 計算 short_return
        df = self._compute_short_return(df)
        return df

    def _compute_short_return(self, df: pd.DataFrame) -> pd.DataFrame:
        """計算做空報酬"""
        df = df.sort_values(["sid", "date"])
        df["daily_return"] = df.groupby("sid")["close"].pct_change()
        df["short_return"] = -df.groupby("sid")["daily_return"].shift(-1)
        df = df.drop(columns=["daily_return"], errors="ignore")
        df = df.dropna(subset=["short_return"])
        logger.info("計算 short_return 完成，有效數據: %d 筆", len(df))
        return df

    def prepare_data(self, df: pd.DataFrame) -> tuple:
        """準備訓練數據"""
        logger.info("準備訓練數據...")

        df = self.feature_engineer.engineer_features(df)
        all_feature_cols = get_all_feature_columns(df)
        logger.info("共 %d 個特徵", len(all_feature_cols))

        df, remaining_cols = self.preprocessor.process(
            df, all_feature_cols, return_col="short_return"
        )

        return df, remaining_cols

    def train_fold(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        feature_cols: List[str],
        fold_info: dict,
    ) -> dict:
        """訓練單個 fold 的所有模型"""
        logger.info(
            "訓練 Fold %d: %s ~ %s",
            fold_info["fold"],
            fold_info["train_start"],
            fold_info["train_end"],
        )

        predictions = {}
        metrics = {}

        # 1. CatBoost
        if self.use_catboost:
            cat_config = ModelConfig(iterations=300, learning_rate=0.05, depth=6)
            cat_model = CatBoostPredictor(cat_config)
            cat_metrics = cat_model.train(train_df, val_df, feature_cols, "short_return")
            predictions["catboost"] = cat_model.predict(val_df)
            metrics["catboost_val_ic"] = cat_metrics["val_ic"]

        # 2. XGBoost
        if self.use_xgboost:
            xgb_config = XGBConfig(n_estimators=300, learning_rate=0.05, max_depth=6)
            xgb_model = XGBReturnPredictor(xgb_config)
            xgb_metrics = xgb_model.train(train_df, val_df, feature_cols, "short_return")
            predictions["xgboost"] = xgb_model.predict(val_df)
            metrics["xgboost_val_ic"] = xgb_metrics["val_ic"]

        # 3. LightGBM
        if self.use_lightgbm:
            lgb_config = LGBConfig(n_estimators=300, learning_rate=0.05, max_depth=6)
            lgb_model = LGBReturnPredictor(lgb_config)
            lgb_metrics = lgb_model.train(train_df, val_df, feature_cols, "short_return")
            predictions["lightgbm"] = lgb_model.predict(val_df)
            metrics["lightgbm_val_ic"] = lgb_metrics["val_ic"]

        # 4. 計算集成預測
        actual = val_df["short_return"].values

        if predictions:
            # 簡單平均集成
            ensemble_pred = np.mean(list(predictions.values()), axis=0)
            ensemble_ic = np.corrcoef(ensemble_pred, actual)[0, 1]
            metrics["ensemble_val_ic"] = ensemble_ic

            # 基於 IC 的加權集成
            ics = {k: np.corrcoef(v, actual)[0, 1] for k, v in predictions.items()}
            positive_ics = {k: max(v, 0) for k, v in ics.items()}
            total_ic = sum(positive_ics.values()) + 1e-8
            weights = {k: v / total_ic for k, v in positive_ics.items()}

            weighted_pred = np.zeros_like(ensemble_pred)
            for k, v in predictions.items():
                weighted_pred += weights[k] * v

            weighted_ic = np.corrcoef(weighted_pred, actual)[0, 1]
            metrics["weighted_ensemble_val_ic"] = weighted_ic
            metrics["ensemble_weights"] = weights

            # 選擇最佳預測
            best_pred = weighted_pred if weighted_ic > ensemble_ic else ensemble_pred
            best_ic = max(weighted_ic, ensemble_ic)
        else:
            best_pred = np.zeros(len(val_df))
            best_ic = 0.0

        # 5. 計算策略表現
        threshold = np.percentile(best_pred, 90)
        selected_mask = best_pred >= threshold

        if selected_mask.sum() > 0:
            selected_returns = actual[selected_mask]
            strategy_return = selected_returns.mean()
            strategy_sharpe = (
                strategy_return / (selected_returns.std() + 1e-8) * np.sqrt(252)
            )
            win_rate = (selected_returns > 0).mean()
        else:
            strategy_return = 0.0
            strategy_sharpe = 0.0
            win_rate = 0.0

        result = {
            **fold_info,
            **metrics,
            "strategy_return": strategy_return,
            "strategy_sharpe": strategy_sharpe,
            "win_rate": win_rate,
            "selected_count": int(selected_mask.sum()),
        }

        return result

    def run(self, start_date: Optional[str] = None, end_date: Optional[str] = None):
        """執行完整訓練流程"""
        logger.info("=" * 60)
        logger.info("集成模型訓練 Pipeline 開始")
        logger.info("=" * 60)

        # 1. 載入數據
        df = self.load_factor_data()

        if start_date:
            df = df[df["date"] >= pd.Timestamp(start_date)]
        if end_date:
            df = df[df["date"] <= pd.Timestamp(end_date)]

        # 2. 準備數據
        df, feature_cols = self.prepare_data(df)
        logger.info("特徵欄位: %d", len(feature_cols))

        # 3. Walk-forward 訓練
        self.results = []
        for train_df, val_df, test_df, fold_info in self.splitter.split(df):
            result = self.train_fold(train_df, val_df, feature_cols, fold_info)
            self.results.append(result)

            # 打印每個模型的 IC
            ic_str = []
            if self.use_catboost:
                ic_str.append(f"Cat: {result.get('catboost_val_ic', 0):.4f}")
            if self.use_xgboost:
                ic_str.append(f"XGB: {result.get('xgboost_val_ic', 0):.4f}")
            if self.use_lightgbm:
                ic_str.append(f"LGB: {result.get('lightgbm_val_ic', 0):.4f}")
            ic_str.append(f"Ensemble: {result.get('weighted_ensemble_val_ic', 0):.4f}")

            logger.info(
                "Fold %d - %s, Strategy: %.4f%%",
                fold_info["fold"],
                ", ".join(ic_str),
                result["strategy_return"] * 100,
            )

        # 4. 匯總結果
        self._summarize_results()

        return self.results

    def _summarize_results(self):
        """匯總訓練結果"""
        if not self.results:
            return

        results_df = pd.DataFrame(self.results)

        summary = {
            "avg_strategy_return": results_df["strategy_return"].mean(),
            "avg_strategy_sharpe": results_df["strategy_sharpe"].mean(),
            "avg_win_rate": results_df["win_rate"].mean(),
            "total_folds": len(self.results),
        }

        # 各模型 IC
        if self.use_catboost:
            cat_ics = results_df["catboost_val_ic"]
            summary["catboost_avg_ic"] = cat_ics.mean()
            summary["catboost_std_ic"] = cat_ics.std()

        if self.use_xgboost:
            xgb_ics = results_df["xgboost_val_ic"]
            summary["xgboost_avg_ic"] = xgb_ics.mean()
            summary["xgboost_std_ic"] = xgb_ics.std()

        if self.use_lightgbm:
            lgb_ics = results_df["lightgbm_val_ic"]
            summary["lightgbm_avg_ic"] = lgb_ics.mean()
            summary["lightgbm_std_ic"] = lgb_ics.std()

        # 集成 IC
        ensemble_ics = results_df["weighted_ensemble_val_ic"]
        summary["ensemble_avg_ic"] = ensemble_ics.mean()
        summary["ensemble_std_ic"] = ensemble_ics.std()
        summary["ensemble_ic_ir"] = ensemble_ics.mean() / (ensemble_ics.std() + 1e-8)

        logger.info("=" * 60)
        logger.info("訓練結果匯總")
        logger.info("=" * 60)

        if self.use_catboost:
            logger.info("CatBoost Val IC: %.4f (±%.4f)", summary["catboost_avg_ic"], summary["catboost_std_ic"])
        if self.use_xgboost:
            logger.info("XGBoost Val IC: %.4f (±%.4f)", summary["xgboost_avg_ic"], summary["xgboost_std_ic"])
        if self.use_lightgbm:
            logger.info("LightGBM Val IC: %.4f (±%.4f)", summary["lightgbm_avg_ic"], summary["lightgbm_std_ic"])

        logger.info("-" * 40)
        logger.info("Ensemble Val IC: %.4f (±%.4f)", summary["ensemble_avg_ic"], summary["ensemble_std_ic"])
        logger.info("Ensemble IC_IR: %.4f", summary["ensemble_ic_ir"])
        logger.info("-" * 40)
        logger.info("平均策略報酬: %.4f%%", summary["avg_strategy_return"] * 100)
        logger.info("平均 Sharpe: %.4f", summary["avg_strategy_sharpe"])
        logger.info("平均勝率: %.2f%%", summary["avg_win_rate"] * 100)

        # 保存結果
        results_df.to_csv(self.output_dir / "ensemble_results.csv", index=False)

        # 轉換 numpy 類型為 Python 原生類型
        summary_serializable = {}
        for k, v in summary.items():
            if isinstance(v, (np.floating, np.integer)):
                summary_serializable[k] = float(v)
            else:
                summary_serializable[k] = v

        with open(self.output_dir / "ensemble_summary.json", "w") as f:
            json.dump(summary_serializable, f, indent=2)

        logger.info("結果已保存至: %s", self.output_dir)


def main():
    """主入口"""
    import argparse

    parser = argparse.ArgumentParser(description="Ensemble Training Pipeline")
    parser.add_argument(
        "--data-dir",
        type=str,
        default=str(project_root),
        help="數據目錄",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=str(project_root / "logs" / "ensemble_training"),
        help="輸出目錄",
    )
    parser.add_argument("--start-date", type=str, help="開始日期 (YYYY-MM-DD)")
    parser.add_argument("--end-date", type=str, help="結束日期 (YYYY-MM-DD)")
    parser.add_argument("--no-catboost", action="store_true", help="不使用 CatBoost")
    parser.add_argument("--no-xgboost", action="store_true", help="不使用 XGBoost")
    parser.add_argument("--no-lightgbm", action="store_true", help="不使用 LightGBM")

    args = parser.parse_args()

    pipeline = EnsembleTrainingPipeline(
        data_dir=Path(args.data_dir),
        output_dir=Path(args.output_dir),
        use_catboost=not args.no_catboost,
        use_xgboost=not args.no_xgboost,
        use_lightgbm=not args.no_lightgbm,
    )

    pipeline.run(start_date=args.start_date, end_date=args.end_date)


if __name__ == "__main__":
    main()
