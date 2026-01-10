"""
ML 訓練 Pipeline

完整的 Walk-forward 訓練流程
"""

import sys
from pathlib import Path
import logging
import json
from datetime import datetime
from typing import List, Optional

import numpy as np
import pandas as pd

# 設置路徑
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from ml.data_preprocessing import MLDataPreprocessor, WalkForwardSplitter
from ml.feature_engineering import MLFeatureEngineer, get_all_feature_columns
from ml.catboost_models import (
    ReturnPredictor,
    MarketStateClassifier,
    ModelConfig,
    CATBOOST_AVAILABLE,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class MLTrainingPipeline:
    """ML 訓練 Pipeline"""

    def __init__(
        self,
        data_dir: Path,
        output_dir: Path,
        config: Optional[ModelConfig] = None,
    ):
        self.data_dir = Path(data_dir)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.config = config or ModelConfig()
        self.preprocessor = MLDataPreprocessor()
        self.feature_engineer = MLFeatureEngineer()
        self.splitter = WalkForwardSplitter()

        self.results: List[dict] = []

    def load_factor_data(self) -> pd.DataFrame:
        """載入因子緩存數據並計算做空報酬"""
        factor_cache_dir = self.data_dir / "logs" / "factor_cache"

        if not factor_cache_dir.exists():
            raise FileNotFoundError(f"因子緩存目錄不存在: {factor_cache_dir}")

        # 載入所有 parquet 檔案
        parquet_files = sorted(factor_cache_dir.glob("factors_*.parquet"))
        if not parquet_files:
            raise FileNotFoundError("找不到因子緩存檔案")

        logger.info("載入 %d 個因子檔案...", len(parquet_files))
        dfs = [pd.read_parquet(f) for f in parquet_files]
        df = pd.concat(dfs, ignore_index=True)

        df["date"] = pd.to_datetime(df["date"])
        logger.info("載入 %d 筆因子數據", len(df))

        # 計算 short_return（T+1 日內報酬的負值）
        df = self._compute_short_return(df)

        return df

    def _compute_short_return(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        計算做空報酬

        short_return = -(T+1 open 到 T+1 close 的報酬)
        這裡簡化為使用 close 變化
        """
        df = df.sort_values(["sid", "date"])

        # 計算 T+1 日報酬
        df["next_close"] = df.groupby("sid")["close"].shift(-1)
        df["next_open"] = df.groupby("sid")["close"].shift(-1)  # 簡化：用 close 代替 open

        # 做空報酬 = (entry - exit) / entry
        # 簡化：使用日報酬的負值
        df["daily_return"] = df.groupby("sid")["close"].pct_change()
        df["short_return"] = -df.groupby("sid")["daily_return"].shift(-1)

        # 移除輔助欄位
        df = df.drop(columns=["next_close", "next_open", "daily_return"], errors="ignore")

        # 移除 NaN
        df = df.dropna(subset=["short_return"])

        logger.info("計算 short_return 完成，有效數據: %d 筆", len(df))
        return df

    def prepare_data(self, df: pd.DataFrame) -> tuple:
        """準備訓練數據"""
        logger.info("準備訓練數據...")

        # 1. 特徵工程
        df = self.feature_engineer.engineer_features(df)

        # 2. 獲取所有特徵欄位
        all_feature_cols = get_all_feature_columns(df)
        logger.info("共 %d 個特徵", len(all_feature_cols))

        # 3. 數據前處理
        df, remaining_cols = self.preprocessor.process(
            df, all_feature_cols, return_col="short_return"
        )

        # 4. 分離原始因子和 ML 特徵
        ml_feature_cols = self.feature_engineer.get_ml_feature_names()
        base_factor_cols = [c for c in remaining_cols if c not in ml_feature_cols]

        # 5. 過濾市場相關特徵
        market_feature_cols = [
            c for c in remaining_cols if c.startswith("ml_market_")
        ]

        return df, remaining_cols, base_factor_cols, market_feature_cols

    def train_fold(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        feature_cols: List[str],
        fold_info: dict,
    ) -> dict:
        """訓練單個 fold"""
        logger.info(
            "訓練 Fold %d: %s ~ %s",
            fold_info["fold"],
            fold_info["train_start"],
            fold_info["train_end"],
        )

        # 訓練報酬預測器
        predictor = ReturnPredictor(self.config)
        metrics = predictor.train(
            train_df,
            val_df,
            feature_cols,
            target_col="short_return",
        )

        # 在測試集上評估
        test_pred = predictor.predict(val_df)
        test_actual = val_df["short_return"].values

        # 計算策略表現
        # 選擇預測報酬最高的前 10% 做空
        threshold = np.percentile(test_pred, 90)
        selected_mask = test_pred >= threshold

        if selected_mask.sum() > 0:
            selected_returns = test_actual[selected_mask]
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

        # 保存特徵重要性
        if predictor.feature_importance is not None:
            importance_path = (
                self.output_dir / f"feature_importance_fold_{fold_info['fold']}.csv"
            )
            predictor.feature_importance.to_csv(importance_path, index=False)

        return result

    def run(self, start_date: Optional[str] = None, end_date: Optional[str] = None):
        """執行完整訓練流程"""
        if not CATBOOST_AVAILABLE:
            raise ImportError("CatBoost 未安裝，請執行: pip install catboost")

        logger.info("=" * 60)
        logger.info("ML 訓練 Pipeline 開始")
        logger.info("=" * 60)

        # 1. 載入數據
        df = self.load_factor_data()

        # 過濾日期範圍
        if start_date:
            df = df[df["date"] >= pd.Timestamp(start_date)]
        if end_date:
            df = df[df["date"] <= pd.Timestamp(end_date)]

        # 2. 準備數據
        df, feature_cols, base_factor_cols, market_feature_cols = self.prepare_data(df)

        logger.info("特徵欄位: %d", len(feature_cols))
        logger.info("基礎因子: %d", len(base_factor_cols))
        logger.info("市場特徵: %d", len(market_feature_cols))

        # 3. Walk-forward 訓練
        self.results = []
        for train_df, val_df, test_df, fold_info in self.splitter.split(df):
            result = self.train_fold(train_df, val_df, feature_cols, fold_info)
            self.results.append(result)

            logger.info(
                "Fold %d 完成 - Val IC: %.4f, Strategy Return: %.4f%%",
                fold_info["fold"],
                result["val_ic"],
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
            "avg_val_ic": results_df["val_ic"].mean(),
            "std_val_ic": results_df["val_ic"].std(),
            "avg_strategy_return": results_df["strategy_return"].mean(),
            "avg_strategy_sharpe": results_df["strategy_sharpe"].mean(),
            "avg_win_rate": results_df["win_rate"].mean(),
            "total_folds": len(self.results),
        }

        logger.info("=" * 60)
        logger.info("訓練結果匯總")
        logger.info("=" * 60)
        logger.info("平均 Val IC: %.4f (±%.4f)", summary["avg_val_ic"], summary["std_val_ic"])
        logger.info("平均策略報酬: %.4f%%", summary["avg_strategy_return"] * 100)
        logger.info("平均 Sharpe: %.4f", summary["avg_strategy_sharpe"])
        logger.info("平均勝率: %.2f%%", summary["avg_win_rate"] * 100)

        # 保存結果
        results_df.to_csv(self.output_dir / "training_results.csv", index=False)

        with open(self.output_dir / "summary.json", "w") as f:
            json.dump(summary, f, indent=2)

        logger.info("結果已保存至: %s", self.output_dir)


def main():
    """主入口"""
    import argparse

    parser = argparse.ArgumentParser(description="ML Training Pipeline")
    parser.add_argument(
        "--data-dir",
        type=str,
        default=str(project_root),
        help="數據目錄",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=str(project_root / "logs" / "ml_training"),
        help="輸出目錄",
    )
    parser.add_argument("--start-date", type=str, help="開始日期 (YYYY-MM-DD)")
    parser.add_argument("--end-date", type=str, help="結束日期 (YYYY-MM-DD)")
    parser.add_argument("--iterations", type=int, default=500, help="CatBoost 迭代次數")
    parser.add_argument("--learning-rate", type=float, default=0.05, help="學習率")
    parser.add_argument("--depth", type=int, default=6, help="樹深度")

    args = parser.parse_args()

    config = ModelConfig(
        iterations=args.iterations,
        learning_rate=args.learning_rate,
        depth=args.depth,
    )

    pipeline = MLTrainingPipeline(
        data_dir=Path(args.data_dir),
        output_dir=Path(args.output_dir),
        config=config,
    )

    pipeline.run(start_date=args.start_date, end_date=args.end_date)


if __name__ == "__main__":
    main()
