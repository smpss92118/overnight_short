"""
CatBoost ML 模型

三個模型：
1. ReturnPredictor: 預測 T+1 做空報酬
2. MarketStateClassifier: 判斷是否適合做空
3. DynamicWeightLearner: 學習最佳因子權重
"""

import numpy as np
import pandas as pd
from typing import List, Dict, Optional, Tuple, Any
from dataclasses import dataclass
import logging
import pickle
from pathlib import Path

try:
    from catboost import CatBoostRegressor, CatBoostClassifier, Pool
    CATBOOST_AVAILABLE = True
except ImportError:
    CATBOOST_AVAILABLE = False
    CatBoostRegressor = None
    CatBoostClassifier = None
    Pool = None

logger = logging.getLogger(__name__)


@dataclass
class ModelConfig:
    """模型配置"""

    # CatBoost 通用參數
    iterations: int = 500
    learning_rate: float = 0.05
    depth: int = 6
    l2_leaf_reg: float = 3.0
    random_seed: int = 42
    early_stopping_rounds: int = 50
    verbose: int = 100

    # 自定義參數
    use_gpu: bool = False
    thread_count: int = -1


class ReturnPredictor:
    """
    T+1 做空報酬預測模型

    使用 CatBoost Regressor 預測連續報酬值
    """

    def __init__(self, config: Optional[ModelConfig] = None):
        if not CATBOOST_AVAILABLE:
            raise ImportError("CatBoost 未安裝，請執行: pip install catboost")

        self.config = config or ModelConfig()
        self.model: Optional[CatBoostRegressor] = None
        self.feature_names: List[str] = []
        self.feature_importance: Optional[pd.DataFrame] = None

    def _create_model(self) -> CatBoostRegressor:
        """創建 CatBoost 模型"""
        return CatBoostRegressor(
            iterations=self.config.iterations,
            learning_rate=self.config.learning_rate,
            depth=self.config.depth,
            l2_leaf_reg=self.config.l2_leaf_reg,
            random_seed=self.config.random_seed,
            early_stopping_rounds=self.config.early_stopping_rounds,
            verbose=self.config.verbose,
            task_type="GPU" if self.config.use_gpu else "CPU",
            thread_count=self.config.thread_count,
            loss_function="RMSE",
            eval_metric="RMSE",
        )

    def train(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        feature_cols: List[str],
        target_col: str = "short_return",
        cat_features: Optional[List[str]] = None,
    ) -> Dict[str, float]:
        """
        訓練模型

        Args:
            train_df: 訓練數據
            val_df: 驗證數據
            feature_cols: 特徵欄位列表
            target_col: 目標變數欄位
            cat_features: 類別特徵列表

        Returns:
            訓練指標
        """
        self.feature_names = feature_cols

        # 準備數據
        X_train = train_df[feature_cols].values
        y_train = train_df[target_col].values
        X_val = val_df[feature_cols].values
        y_val = val_df[target_col].values

        # 處理 NaN
        X_train = np.nan_to_num(X_train, nan=0.0)
        X_val = np.nan_to_num(X_val, nan=0.0)
        y_train = np.nan_to_num(y_train, nan=0.0)
        y_val = np.nan_to_num(y_val, nan=0.0)

        # 創建 Pool
        train_pool = Pool(X_train, y_train, feature_names=feature_cols)
        val_pool = Pool(X_val, y_val, feature_names=feature_cols)

        # 訓練
        self.model = self._create_model()
        self.model.fit(train_pool, eval_set=val_pool, use_best_model=True)

        # 計算指標
        train_pred = self.model.predict(X_train)
        val_pred = self.model.predict(X_val)

        train_ic = np.corrcoef(y_train, train_pred)[0, 1]
        val_ic = np.corrcoef(y_val, val_pred)[0, 1]

        # 特徵重要性
        importance = self.model.get_feature_importance()
        self.feature_importance = pd.DataFrame(
            {"feature": feature_cols, "importance": importance}
        ).sort_values("importance", ascending=False)

        metrics = {
            "train_rmse": np.sqrt(np.mean((y_train - train_pred) ** 2)),
            "val_rmse": np.sqrt(np.mean((y_val - val_pred) ** 2)),
            "train_ic": train_ic if not np.isnan(train_ic) else 0.0,
            "val_ic": val_ic if not np.isnan(val_ic) else 0.0,
            "best_iteration": self.model.get_best_iteration(),
        }

        logger.info(
            "訓練完成 - Train IC: %.4f, Val IC: %.4f",
            metrics["train_ic"],
            metrics["val_ic"],
        )
        return metrics

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        """預測"""
        if self.model is None:
            raise ValueError("模型尚未訓練")

        X = df[self.feature_names].values
        X = np.nan_to_num(X, nan=0.0)
        return self.model.predict(X)

    def save(self, path: Path):
        """保存模型"""
        if self.model is None:
            raise ValueError("模型尚未訓練")
        self.model.save_model(str(path / "return_predictor.cbm"))
        with open(path / "return_predictor_meta.pkl", "wb") as f:
            pickle.dump(
                {"feature_names": self.feature_names, "config": self.config}, f
            )

    def load(self, path: Path):
        """載入模型"""
        self.model = CatBoostRegressor()
        self.model.load_model(str(path / "return_predictor.cbm"))
        with open(path / "return_predictor_meta.pkl", "rb") as f:
            meta = pickle.load(f)
            self.feature_names = meta["feature_names"]
            self.config = meta["config"]


class MarketStateClassifier:
    """
    市場狀態分類器

    判斷當前市場是否適合做空
    """

    def __init__(self, config: Optional[ModelConfig] = None):
        if not CATBOOST_AVAILABLE:
            raise ImportError("CatBoost 未安裝")

        self.config = config or ModelConfig()
        self.model: Optional[CatBoostClassifier] = None
        self.feature_names: List[str] = []

    def _create_model(self) -> CatBoostClassifier:
        """創建分類模型"""
        return CatBoostClassifier(
            iterations=self.config.iterations,
            learning_rate=self.config.learning_rate,
            depth=self.config.depth,
            l2_leaf_reg=self.config.l2_leaf_reg,
            random_seed=self.config.random_seed,
            early_stopping_rounds=self.config.early_stopping_rounds,
            verbose=self.config.verbose,
            task_type="GPU" if self.config.use_gpu else "CPU",
            thread_count=self.config.thread_count,
            loss_function="Logloss",
            eval_metric="AUC",
        )

    def create_market_labels(self, df: pd.DataFrame) -> pd.Series:
        """
        創建市場狀態標籤

        適合做空的條件：
        1. 當日市場做空策略平均報酬 > 0
        """
        # 按日期聚合做空報酬
        daily_returns = df.groupby("date")["short_return"].mean()

        # 標籤：該日做空是否有正報酬
        labels = (daily_returns > 0).astype(int)

        return labels

    def train(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        feature_cols: List[str],
    ) -> Dict[str, float]:
        """訓練市場狀態分類器"""
        self.feature_names = feature_cols

        # 創建市場層級數據
        def aggregate_to_daily(df: pd.DataFrame) -> pd.DataFrame:
            market_df = (
                df.groupby("date")[feature_cols]
                .agg(["mean", "std", "median"])
                .reset_index()
            )
            # 扁平化欄位
            market_df.columns = [
                "_".join(col).strip("_") if isinstance(col, tuple) else col
                for col in market_df.columns
            ]
            return market_df

        train_market = aggregate_to_daily(train_df)
        val_market = aggregate_to_daily(val_df)

        # 創建標籤
        train_labels = self.create_market_labels(train_df)
        val_labels = self.create_market_labels(val_df)

        # 對齊
        train_market = train_market[train_market["date"].isin(train_labels.index)]
        val_market = val_market[val_market["date"].isin(val_labels.index)]

        market_feature_cols = [c for c in train_market.columns if c != "date"]

        X_train = train_market[market_feature_cols].values
        y_train = train_labels.loc[train_market["date"]].values
        X_val = val_market[market_feature_cols].values
        y_val = val_labels.loc[val_market["date"]].values

        # 處理 NaN
        X_train = np.nan_to_num(X_train, nan=0.0)
        X_val = np.nan_to_num(X_val, nan=0.0)

        # 訓練
        train_pool = Pool(X_train, y_train)
        val_pool = Pool(X_val, y_val)

        self.model = self._create_model()
        self.model.fit(train_pool, eval_set=val_pool, use_best_model=True)

        # 評估
        train_pred = self.model.predict_proba(X_train)[:, 1]
        val_pred = self.model.predict_proba(X_val)[:, 1]

        from sklearn.metrics import roc_auc_score, accuracy_score

        metrics = {
            "train_auc": roc_auc_score(y_train, train_pred),
            "val_auc": roc_auc_score(y_val, val_pred),
            "train_acc": accuracy_score(y_train, (train_pred > 0.5).astype(int)),
            "val_acc": accuracy_score(y_val, (val_pred > 0.5).astype(int)),
        }

        logger.info(
            "市場分類器訓練完成 - Val AUC: %.4f, Val Acc: %.4f",
            metrics["val_auc"],
            metrics["val_acc"],
        )
        return metrics

    def predict_proba(self, df: pd.DataFrame) -> float:
        """預測適合做空的概率"""
        if self.model is None:
            raise ValueError("模型尚未訓練")

        # 聚合到市場層級
        market_features = df[self.feature_names].agg(["mean", "std", "median"])
        X = market_features.values.flatten().reshape(1, -1)
        X = np.nan_to_num(X, nan=0.0)

        return self.model.predict_proba(X)[0, 1]


class DynamicWeightLearner:
    """
    動態因子權重學習器

    學習不同市場環境下的最佳因子組合
    """

    def __init__(self, config: Optional[ModelConfig] = None):
        if not CATBOOST_AVAILABLE:
            raise ImportError("CatBoost 未安裝")

        self.config = config or ModelConfig()
        self.models: Dict[str, CatBoostRegressor] = {}
        self.factor_names: List[str] = []

    def _compute_factor_ics(
        self, df: pd.DataFrame, factor_cols: List[str], target_col: str = "short_return"
    ) -> pd.DataFrame:
        """計算每日每個因子的 IC"""
        ic_records = []

        for date, group in df.groupby("date"):
            ics = {}
            for factor in factor_cols:
                if factor in group.columns and target_col in group.columns:
                    corr = group[factor].corr(group[target_col])
                    ics[factor] = corr if not pd.isna(corr) else 0.0
            ics["date"] = date
            ic_records.append(ics)

        return pd.DataFrame(ic_records)

    def train(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        factor_cols: List[str],
        market_feature_cols: List[str],
    ) -> Dict[str, float]:
        """
        訓練動態權重學習器

        對每個因子訓練一個模型，預測其未來 IC
        """
        self.factor_names = factor_cols

        # 計算每日 IC
        train_ics = self._compute_factor_ics(train_df, factor_cols)
        val_ics = self._compute_factor_ics(val_df, factor_cols)

        # 計算每日市場特徵
        def get_daily_market(df: pd.DataFrame) -> pd.DataFrame:
            return (
                df.groupby("date")[market_feature_cols]
                .agg(["mean", "std"])
                .reset_index()
            )

        train_market = get_daily_market(train_df)
        val_market = get_daily_market(val_df)

        # 扁平化欄位
        for market_df in [train_market, val_market]:
            market_df.columns = [
                "_".join(col).strip("_") if isinstance(col, tuple) else col
                for col in market_df.columns
            ]

        # 合併 IC 和市場特徵
        train_data = train_ics.merge(train_market, on="date")
        val_data = val_ics.merge(val_market, on="date")

        market_cols = [c for c in train_market.columns if c != "date"]

        # 對每個因子訓練模型
        all_metrics = {}
        for factor in factor_cols:
            if factor not in train_data.columns:
                continue

            # 準備數據（用前一天的市場特徵預測當天的 IC）
            X_train = train_data[market_cols].values[:-1]  # 前 n-1 天的市場特徵
            y_train = train_data[factor].values[1:]  # 後 n-1 天的 IC

            X_val = val_data[market_cols].values[:-1]
            y_val = val_data[factor].values[1:]

            if len(X_train) < 10 or len(X_val) < 5:
                continue

            # 處理 NaN
            X_train = np.nan_to_num(X_train, nan=0.0)
            X_val = np.nan_to_num(X_val, nan=0.0)
            y_train = np.nan_to_num(y_train, nan=0.0)
            y_val = np.nan_to_num(y_val, nan=0.0)

            # 訓練
            model = CatBoostRegressor(
                iterations=200,
                learning_rate=0.03,
                depth=4,
                verbose=0,
                random_seed=self.config.random_seed,
            )
            model.fit(X_train, y_train)

            self.models[factor] = model

            # 評估
            pred = model.predict(X_val)
            ic = np.corrcoef(y_val, pred)[0, 1]
            all_metrics[f"{factor}_ic_pred_ic"] = ic if not np.isnan(ic) else 0.0

        logger.info("動態權重學習完成，訓練了 %d 個因子模型", len(self.models))
        return all_metrics

    def predict_weights(
        self, market_features: pd.DataFrame
    ) -> Dict[str, float]:
        """預測最佳因子權重"""
        if not self.models:
            raise ValueError("模型尚未訓練")

        # 聚合市場特徵
        X = market_features.agg(["mean", "std"]).values.flatten().reshape(1, -1)
        X = np.nan_to_num(X, nan=0.0)

        # 預測每個因子的 IC
        predicted_ics = {}
        for factor, model in self.models.items():
            pred_ic = model.predict(X)[0]
            predicted_ics[factor] = pred_ic

        # 轉換為權重（使用 softmax 或正規化）
        total_abs_ic = sum(abs(ic) for ic in predicted_ics.values())
        if total_abs_ic > 0:
            weights = {f: ic / total_abs_ic for f, ic in predicted_ics.items()}
        else:
            weights = {f: 1.0 / len(predicted_ics) for f in predicted_ics}

        return weights


class MLStrategyEnsemble:
    """
    ML 策略集成

    整合三個模型的預測結果
    """

    def __init__(self, config: Optional[ModelConfig] = None):
        self.config = config or ModelConfig()
        self.return_predictor = ReturnPredictor(config)
        self.market_classifier = MarketStateClassifier(config)
        self.weight_learner = DynamicWeightLearner(config)

    def train_all(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        feature_cols: List[str],
        factor_cols: List[str],
        market_feature_cols: List[str],
    ) -> Dict[str, Any]:
        """訓練所有模型"""
        results = {}

        # 1. 訓練報酬預測器
        logger.info("訓練報酬預測器...")
        results["return_predictor"] = self.return_predictor.train(
            train_df, val_df, feature_cols
        )

        # 2. 訓練市場分類器
        logger.info("訓練市場分類器...")
        results["market_classifier"] = self.market_classifier.train(
            train_df, val_df, market_feature_cols
        )

        # 3. 訓練動態權重學習器
        logger.info("訓練動態權重學習器...")
        results["weight_learner"] = self.weight_learner.train(
            train_df, val_df, factor_cols, market_feature_cols
        )

        return results

    def predict(
        self,
        df: pd.DataFrame,
        market_df: pd.DataFrame,
    ) -> pd.DataFrame:
        """
        綜合預測

        Returns:
            包含預測結果的 DataFrame
        """
        df = df.copy()

        # 1. 預測報酬
        df["ml_predicted_return"] = self.return_predictor.predict(df)

        # 2. 市場狀態
        market_prob = self.market_classifier.predict_proba(market_df)
        df["ml_market_favorable"] = market_prob

        # 3. 動態權重
        weights = self.weight_learner.predict_weights(market_df)
        df["ml_weight_adjustment"] = sum(
            df.get(f, 0) * w for f, w in weights.items() if f in df.columns
        )

        # 4. 綜合分數
        df["ml_final_score"] = (
            df["ml_predicted_return"]
            * df["ml_market_favorable"]
            * (1 + df["ml_weight_adjustment"])
        )

        return df

    def save(self, path: Path):
        """保存所有模型"""
        path.mkdir(parents=True, exist_ok=True)
        self.return_predictor.save(path)
        # 其他模型的保存邏輯...

    def load(self, path: Path):
        """載入所有模型"""
        self.return_predictor.load(path)
        # 其他模型的載入邏輯...
