"""
ML 數據前處理模組

處理：
1. 無限值和缺失值
2. 極端值 Winsorize
3. 橫截面標準化
4. 移除高度相關因子
"""

import numpy as np
import pandas as pd
from typing import List, Tuple, Optional
import logging

logger = logging.getLogger(__name__)


class MLDataPreprocessor:
    """ML 數據前處理器"""

    def __init__(
        self,
        winsorize_pct: float = 0.01,
        correlation_threshold: float = 0.85,
        standardize_method: str = "zscore",
    ):
        """
        Args:
            winsorize_pct: 極端值處理的百分位（雙邊）
            correlation_threshold: 相關性過濾門檻
            standardize_method: 標準化方法 (zscore, rank, minmax)
        """
        self.winsorize_pct = winsorize_pct
        self.correlation_threshold = correlation_threshold
        self.standardize_method = standardize_method
        self.removed_factors: List[str] = []

    def clean_infinite_values(self, df: pd.DataFrame, factor_cols: List[str]) -> pd.DataFrame:
        """處理無限值：替換為 NaN"""
        df = df.copy()
        for col in factor_cols:
            if col in df.columns:
                df[col] = df[col].replace([np.inf, -np.inf], np.nan)
        inf_count = df[factor_cols].isin([np.inf, -np.inf]).sum().sum()
        if inf_count > 0:
            logger.warning("處理了 %d 個無限值", inf_count)
        return df

    def winsorize_factors(
        self, df: pd.DataFrame, factor_cols: List[str]
    ) -> pd.DataFrame:
        """
        橫截面 Winsorize：每日對極端值進行截斷
        避免 look-ahead：只用當日橫截面數據
        """
        df = df.copy()

        def winsorize_group(group: pd.DataFrame) -> pd.DataFrame:
            for col in factor_cols:
                if col not in group.columns:
                    continue
                values = group[col].values.astype(float)
                if np.all(np.isnan(values)):
                    continue
                lower = np.nanpercentile(values, self.winsorize_pct * 100)
                upper = np.nanpercentile(values, (1 - self.winsorize_pct) * 100)
                group[col] = np.clip(values, lower, upper)
            return group

        df = df.groupby("date", group_keys=False).apply(winsorize_group)
        return df

    def standardize_factors(
        self, df: pd.DataFrame, factor_cols: List[str]
    ) -> pd.DataFrame:
        """
        橫截面標準化：每日獨立計算
        避免 look-ahead：只用當日橫截面數據
        """
        df = df.copy()

        def standardize_group(group: pd.DataFrame) -> pd.DataFrame:
            for col in factor_cols:
                if col not in group.columns:
                    continue
                values = group[col].values.astype(float)
                if np.all(np.isnan(values)):
                    continue

                if self.standardize_method == "zscore":
                    mean = np.nanmean(values)
                    std = np.nanstd(values)
                    if std > 1e-8:
                        group[col] = (values - mean) / std
                    else:
                        group[col] = 0.0
                elif self.standardize_method == "rank":
                    group[col] = pd.Series(values).rank(pct=True).values
                elif self.standardize_method == "minmax":
                    min_val = np.nanmin(values)
                    max_val = np.nanmax(values)
                    if max_val - min_val > 1e-8:
                        group[col] = (values - min_val) / (max_val - min_val)
                    else:
                        group[col] = 0.5
            return group

        df = df.groupby("date", group_keys=False).apply(standardize_group)
        return df

    def remove_correlated_factors(
        self,
        df: pd.DataFrame,
        factor_cols: List[str],
        keep_priority: Optional[List[str]] = None,
    ) -> Tuple[pd.DataFrame, List[str]]:
        """
        移除高度相關的因子

        Args:
            df: 數據
            factor_cols: 因子列表
            keep_priority: 優先保留的因子列表

        Returns:
            (處理後的df, 保留的因子列表)
        """
        # 計算相關矩陣
        valid_cols = [c for c in factor_cols if c in df.columns]
        corr_matrix = df[valid_cols].corr().abs()

        # 找出高度相關的配對
        to_remove = set()
        for i, col1 in enumerate(valid_cols):
            for col2 in valid_cols[i + 1 :]:
                if corr_matrix.loc[col1, col2] > self.correlation_threshold:
                    # 決定移除哪一個
                    if keep_priority:
                        if col1 in keep_priority and col2 not in keep_priority:
                            to_remove.add(col2)
                        elif col2 in keep_priority and col1 not in keep_priority:
                            to_remove.add(col1)
                        else:
                            # 都在或都不在優先列表，移除後者
                            to_remove.add(col2)
                    else:
                        to_remove.add(col2)

        self.removed_factors = list(to_remove)
        remaining_cols = [c for c in valid_cols if c not in to_remove]

        if to_remove:
            logger.info(
                "移除 %d 個高相關因子: %s",
                len(to_remove),
                list(to_remove)[:5],
            )

        return df, remaining_cols

    def create_labels(
        self, df: pd.DataFrame, return_col: str = "short_return"
    ) -> pd.DataFrame:
        """
        創建 ML 標籤

        Args:
            df: 包含 short_return 的數據
            return_col: 報酬欄位名

        Returns:
            新增標籤欄位後的 df
        """
        df = df.copy()

        if return_col not in df.columns:
            logger.warning("找不到 %s 欄位，跳過標籤創建", return_col)
            return df

        returns = df[return_col]

        # 二元分類：是否獲利
        df["label_profitable"] = (returns > 0).astype(int)

        # 二元分類：是否超過交易成本（0.2%）
        df["label_profitable_net"] = (returns > 0.002).astype(int)

        # 三分類：虧損/平盤/獲利
        label_3class = pd.cut(
            returns,
            bins=[-np.inf, -0.005, 0.005, np.inf],
            labels=[0, 1, 2],
        )
        df["label_3class"] = pd.to_numeric(label_3class, errors="coerce")

        # 五分位標籤（用於 ranking）
        df["label_quintile"] = df.groupby("date")[return_col].transform(
            lambda x: pd.qcut(x.rank(method="first"), q=5, labels=[0, 1, 2, 3, 4])
            if len(x) >= 5
            else pd.Series([2] * len(x), index=x.index)
        )

        return df

    def process(
        self,
        df: pd.DataFrame,
        factor_cols: List[str],
        return_col: str = "short_return",
    ) -> Tuple[pd.DataFrame, List[str]]:
        """
        完整的前處理流程

        Returns:
            (處理後的df, 保留的因子列表)
        """
        logger.info("開始數據前處理...")

        # 1. 處理無限值
        df = self.clean_infinite_values(df, factor_cols)

        # 2. Winsorize 極端值
        df = self.winsorize_factors(df, factor_cols)

        # 3. 移除高相關因子
        df, remaining_cols = self.remove_correlated_factors(df, factor_cols)

        # 4. 標準化
        df = self.standardize_factors(df, remaining_cols)

        # 5. 創建標籤
        if return_col in df.columns:
            df = self.create_labels(df, return_col)

        logger.info(
            "前處理完成：%d 個因子 -> %d 個因子",
            len(factor_cols),
            len(remaining_cols),
        )

        return df, remaining_cols


class WalkForwardSplitter:
    """
    Walk-forward 時序分割器

    設計原則：
    1. 足夠長的訓練窗口確保模型學到穩定模式（180 天 ≈ 9 個月）
    2. 較長的驗證窗口減少過擬合（40 天 ≈ 2 個月）
    3. Purge gap 避免訓練/驗證資訊洩漏（5 天）
    4. 月度滾動步長保持適度重疊（20 天）
    """

    def __init__(
        self,
        train_days: int = 180,
        val_days: int = 40,
        test_days: int = 20,
        step_days: int = 20,
        purge_days: int = 5,
    ):
        """
        Args:
            train_days: 訓練窗口天數（預設 180，約 9 個月）
            val_days: 驗證窗口天數（預設 40，約 2 個月，用於早停和模型選擇）
            test_days: 測試窗口天數（預設 20，約 1 個月，真實 OOS）
            step_days: 滾動步長（預設 20，月度滾動）
            purge_days: 訓練/驗證間隔（預設 5 天，避免資訊洩漏）
        """
        self.train_days = train_days
        self.val_days = val_days
        self.test_days = test_days
        self.step_days = step_days
        self.purge_days = purge_days

    def split(self, df: pd.DataFrame):
        """
        生成 walk-forward 分割

        Yields:
            (train_df, val_df, test_df, fold_info)
        """
        df = df.sort_values("date").copy()
        dates = sorted(df["date"].unique())
        n_dates = len(dates)

        min_required = self.train_days + self.val_days + self.test_days
        if n_dates < min_required:
            raise ValueError(f"數據不足：需要 {min_required} 天，只有 {n_dates} 天")

        fold = 0
        idx = self.train_days

        while idx + self.val_days + self.test_days <= n_dates:
            # 訓練集
            train_start = dates[idx - self.train_days]
            train_end = dates[idx - self.purge_days - 1]

            # 驗證集
            val_start = dates[idx]
            val_end = dates[min(idx + self.val_days - 1, n_dates - 1)]

            # 測試集
            test_start_idx = idx + self.val_days
            if test_start_idx >= n_dates:
                break
            test_start = dates[test_start_idx]
            test_end = dates[min(test_start_idx + self.test_days - 1, n_dates - 1)]

            # 分割
            train_mask = (df["date"] >= train_start) & (df["date"] <= train_end)
            val_mask = (df["date"] >= val_start) & (df["date"] <= val_end)
            test_mask = (df["date"] >= test_start) & (df["date"] <= test_end)

            train_df = df[train_mask].copy()
            val_df = df[val_mask].copy()
            test_df = df[test_mask].copy()

            fold_info = {
                "fold": fold,
                "train_start": train_start,
                "train_end": train_end,
                "val_start": val_start,
                "val_end": val_end,
                "test_start": test_start,
                "test_end": test_end,
                "train_samples": len(train_df),
                "val_samples": len(val_df),
                "test_samples": len(test_df),
            }

            yield train_df, val_df, test_df, fold_info

            fold += 1
            idx += self.step_days
