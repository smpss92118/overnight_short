"""
LightGBM 模型模組

LightGBM 特點：
1. 基於直方圖的決策樹算法，訓練速度快
2. 支援類別特徵的原生處理
3. 記憶體效率高
"""

import logging
from dataclasses import dataclass
from typing import List, Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# 檢查 LightGBM 是否可用
try:
    import lightgbm as lgb
    LIGHTGBM_AVAILABLE = True
except ImportError:
    LIGHTGBM_AVAILABLE = False
    logger.warning("LightGBM 未安裝，請執行: pip install lightgbm")


@dataclass
class LGBConfig:
    """LightGBM 配置"""
    n_estimators: int = 300
    learning_rate: float = 0.05
    max_depth: int = 6
    num_leaves: int = 31
    min_child_samples: int = 20
    subsample: float = 0.8
    colsample_bytree: float = 0.8
    reg_alpha: float = 0.1
    reg_lambda: float = 1.0
    early_stopping_rounds: int = 50
    random_state: int = 42


class LGBReturnPredictor:
    """
    LightGBM 報酬預測器

    用於預測 T+1 日做空報酬
    """

    def __init__(self, config: Optional[LGBConfig] = None):
        if not LIGHTGBM_AVAILABLE:
            raise ImportError("LightGBM 未安裝")
        self.config = config or LGBConfig()
        self.model: Optional[lgb.LGBMRegressor] = None
        self.feature_importance: Optional[pd.DataFrame] = None

    def train(
        self,
        train_df: pd.DataFrame,
        val_df: pd.DataFrame,
        feature_cols: List[str],
        target_col: str = "short_return",
    ) -> dict:
        """訓練 LightGBM 模型"""
        X_train = train_df[feature_cols].values
        y_train = train_df[target_col].values
        X_val = val_df[feature_cols].values
        y_val = val_df[target_col].values

        self.model = lgb.LGBMRegressor(
            n_estimators=self.config.n_estimators,
            learning_rate=self.config.learning_rate,
            max_depth=self.config.max_depth,
            num_leaves=self.config.num_leaves,
            min_child_samples=self.config.min_child_samples,
            subsample=self.config.subsample,
            colsample_bytree=self.config.colsample_bytree,
            reg_alpha=self.config.reg_alpha,
            reg_lambda=self.config.reg_lambda,
            random_state=self.config.random_state,
            n_jobs=-1,
            verbose=-1,
        )

        # LightGBM 的 early stopping 使用 callbacks
        self.model.fit(
            X_train, y_train,
            eval_set=[(X_val, y_val)],
            callbacks=[
                lgb.early_stopping(stopping_rounds=self.config.early_stopping_rounds, verbose=False),
                lgb.log_evaluation(period=0),
            ],
        )

        # 計算指標
        train_pred = self.model.predict(X_train)
        val_pred = self.model.predict(X_val)

        train_ic = np.corrcoef(train_pred, y_train)[0, 1]
        val_ic = np.corrcoef(val_pred, y_val)[0, 1]

        # 特徵重要性
        self.feature_importance = pd.DataFrame({
            "feature": feature_cols,
            "importance": self.model.feature_importances_,
        }).sort_values("importance", ascending=False)

        metrics = {
            "train_ic": train_ic,
            "val_ic": val_ic,
            "best_iteration": self.model.best_iteration_ if hasattr(self.model, 'best_iteration_') else self.config.n_estimators,
        }

        logger.info("LightGBM 訓練完成 - Train IC: %.4f, Val IC: %.4f", train_ic, val_ic)
        return metrics

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        """預測"""
        if self.model is None:
            raise ValueError("模型尚未訓練")
        feature_cols = self.feature_importance["feature"].tolist()
        X = df[feature_cols].values
        return self.model.predict(X)
