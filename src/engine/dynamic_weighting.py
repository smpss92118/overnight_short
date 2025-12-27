import polars as pl
import numpy as np
import logging
from typing import Dict, List
from pathlib import Path

logger = logging.getLogger("DynamicWeighting")


class DynamicWeighting:
    """
    動態權重計算引擎：根據最近N天的滾動IC動態調整因子權重

    核心邏輯：
    - 而不是等權重組合所有因子
    - 根據因子最近的預測力(IC)來動態調整權重
    - 表現好的因子權重高，表現差的因子權重低
    """

    def __init__(
        self,
        lookback_days: int = 60,
        decay_factor: float = 0.94,
        min_weight: float = 0.0,
        normalize: bool = True
    ):
        """
        初始化動態權重計算器

        Args:
            lookback_days: IC回顧期（天數）
            decay_factor: 指數衰減因子（近期數據權重更高）
            min_weight: 最小權重（防止權重過小）
            normalize: 是否將權重歸一化為和=1
        """
        self.lookback_days = lookback_days
        self.decay_factor = decay_factor
        self.min_weight = min_weight
        self.normalize = normalize
        logger.info(f"初始化動態權重計算器: lookback={lookback_days}天, decay={decay_factor}")

    def calculate_rolling_ic(
        self,
        df: pl.DataFrame,
        factors: List[str]
    ) -> Dict[str, float]:
        """
        計算各因子的滾動IC（相關係數）

        基於全部數據的滾動IC，用於評估因子最近的預測力

        Args:
            df: 包含因子_z列和target_rank列的DataFrame
            factors: 因子列表

        Returns:
            各因子的IC字典，e.g., {'gap': 0.045, 'bias_5d': 0.032, ...}
        """
        ic_scores = {}

        # 如果沒有target_rank，則計算與ret_net的相關性
        if "target_rank" not in df.columns:
            logger.warning("未找到target_rank列，使用ret_net作為替代")
            target_col = "ret_net"
        else:
            target_col = "target_rank"

        for factor in factors:
            z_col = f"{factor}_z"
            if z_col not in df.columns:
                logger.warning(f"因子 {factor} 的_z列不存在，跳過")
                continue

            try:
                # 計算Pearson相關係數
                ic = df.select(pl.corr(z_col, target_col)).item()
                ic_scores[factor] = ic if ic is not None else 0.0
            except Exception as e:
                logger.warning(f"計算因子 {factor} 的IC失敗: {e}")
                ic_scores[factor] = 0.0

        return ic_scores

    def calculate_weights(
        self,
        ic_scores: Dict[str, float],
        directions: Dict[str, int],
        method: str = "abs_ic"
    ) -> Dict[str, float]:
        """
        根據IC值計算因子權重

        Args:
            ic_scores: 各因子的IC字典
            directions: 各因子的方向字典（未在此使用，但保持API一致）
            method: 權重計算方法
                - "abs_ic": 使用IC的絕對值
                - "positive_ic": 只有正IC才有權重（負IC設為0）
                - "squared_ic": 使用IC的平方

        Returns:
            歸一化後的權重字典
        """
        weights = {}

        if method == "abs_ic":
            # 使用IC的絕對值作為權重基礎
            for factor, ic in ic_scores.items():
                weights[factor] = abs(ic)

        elif method == "positive_ic":
            # 只有正IC的因子才有權重
            for factor, ic in ic_scores.items():
                weights[factor] = max(ic, 0.0)

        elif method == "squared_ic":
            # 使用IC的平方，強調差異
            for factor, ic in ic_scores.items():
                weights[factor] = ic ** 2

        else:
            raise ValueError(f"未知的權重計算方法: {method}")

        # 應用最小權重閾值（防止某些因子權重為0）
        if self.min_weight > 0:
            for factor in weights:
                weights[factor] = max(weights[factor], self.min_weight)

        # 歸一化權重（使和為1）
        if self.normalize:
            total_weight = sum(weights.values())
            if total_weight > 0:
                weights = {k: v / total_weight for k, v in weights.items()}
            else:
                # 如果所有權重都是0，回到等權重
                equal_weight = 1.0 / len(weights)
                weights = {k: equal_weight for k in weights}

        return weights

    def apply_dynamic_weights(
        self,
        df: pl.DataFrame,
        factors: List[str],
        directions: Dict[str, int],
        weights: Dict[str, float]
    ) -> pl.DataFrame:
        """
        應用動態權重計算alpha_score

        使用加權的Z-Score Sum而非等權重Sum

        Args:
            df: 輸入DataFrame
            factors: 因子列表
            directions: 因子方向
            weights: 因子權重（應由calculate_weights生成）

        Returns:
            包含alpha_score_dynamic列的DataFrame
        """
        # 構建加權的Z-Score表達式
        weighted_terms = []
        for factor in factors:
            z_col = f"{factor}_z"
            if z_col in df.columns:
                weight = weights.get(factor, 0.0)
                direction = directions.get(factor, 1)
                # Z-Score × 方向 × 權重
                weighted_terms.append(pl.col(z_col) * direction * weight)

        if not weighted_terms:
            logger.warning("沒有有效的因子，alpha_score_dynamic將為0")
            return df.with_columns(
                pl.lit(0.0).alias("alpha_score_dynamic")
            )

        # 加權求和
        df = df.with_columns(
            pl.sum_horizontal(weighted_terms).alias("alpha_score_dynamic")
        )

        return df


if __name__ == "__main__":
    # 簡單測試
    print("動態權重計算器模組已加載")
