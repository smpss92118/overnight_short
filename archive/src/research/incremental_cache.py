"""
三層緩存管理系統 - 日度 Rolling 驗證專用

緩存層級設計:
1. Layer 1 (內存): 當前窗口因子 (~350 MB)
   - 讀寫速度: 極快 (~0.01s)
   - 用途: 避免重複計算

2. Layer 2 (磁盤 Parquet): 按月分片因子 (~10 GB)
   - 讀寫速度: 快 (~0.5s)
   - 用途: 跨窗口復用
   - 結構: 202307_factors.parquet, 202308_factors.parquet, ...

3. Layer 3 (檢查點): 每 50 窗口完整狀態 (~20 GB)
   - 讀寫速度: 慢 (~5s)
   - 用途: 斷點續傳
   - 結構: checkpoint_0000.pkl, checkpoint_0050.pkl, ...

緩存策略:
- 初始窗口 (全量計算) → Layer 1 + Layer 2 存儲
- 滾動窗口 (增量計算) → 從 Layer 2 讀舊因子 + 計算新因子 → Layer 1 + 定期 Layer 3
"""

import sys
import os
from pathlib import Path
from typing import Dict, Optional, List
from datetime import datetime
import logging
import pickle
import json

import pandas as pd
import polars as pl
import numpy as np

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

logger = logging.getLogger(__name__)


class IncrementalCache:
    """三層緩存管理系統"""

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        checkpoint_interval: int = 50,
    ):
        """
        初始化緩存管理系統

        Args:
            cache_dir: 緩存目錄 (default: logs/results/daily_rolling_validation/cache)
            checkpoint_interval: 檢查點間隔 (default: 50 窗口)
        """
        self.cache_dir = Path(cache_dir or project_root / 'logs/results/daily_rolling_validation/cache')
        self.checkpoint_interval = checkpoint_interval

        # 創建子目錄
        self.layer2_dir = self.cache_dir / 'factors'         # Parquet 因子緩存
        self.layer3_dir = self.cache_dir / 'checkpoints'     # 檢查點緩存
        self.layer2_dir.mkdir(parents=True, exist_ok=True)
        self.layer3_dir.mkdir(parents=True, exist_ok=True)

        # Layer 1: 內存緩存
        self.current_factors = None  # 當前窗口的因子 DataFrame
        self.cache_metadata = {}     # 緩存元數據 {date: filename}

        logger.info(f"IncrementalCache initialized")
        logger.info(f"  Layer 1 (Memory): Current window factors")
        logger.info(f"  Layer 2 (Disk): {self.layer2_dir}")
        logger.info(f"  Layer 3 (Checkpoints): {self.layer3_dir}")

    # ========================
    # Layer 1: 內存緩存操作
    # ========================

    def set_current_factors(self, factors_df: pd.DataFrame, date_str: str = None):
        """
        將當前窗口因子存儲到 Layer 1 內存緩存

        Args:
            factors_df: 因子 DataFrame
            date_str: 標記日期 (optional)
        """
        self.current_factors = factors_df.copy()
        logger.info(f"✓ Layer 1: 存儲當前因子 ({len(factors_df)} 筆記錄)")

    def get_current_factors(self) -> Optional[pd.DataFrame]:
        """
        從 Layer 1 內存緩存讀取當前因子

        Returns:
            pd.DataFrame or None: 因子 DataFrame，如果無緩存則返回 None
        """
        if self.current_factors is not None:
            logger.info(f"✓ Layer 1: 命中內存緩存")
            return self.current_factors.copy()
        return None

    # ========================
    # Layer 2: 磁盤 Parquet 緩存
    # ========================

    def cache_factors_by_month(self, factors_df: pd.DataFrame, year_month: str):
        """
        按月份將因子緩存到 Layer 2 Parquet

        Args:
            factors_df: 因子 DataFrame (必須包含 'date' 列)
            year_month: 月份標記，格式如 "202307"
        """
        cache_file = self.layer2_dir / f"{year_month}_factors.parquet"

        # 轉換為 Polars 以獲得更好的壓縮
        pl_df = pl.from_pandas(factors_df)
        pl_df.write_parquet(cache_file)

        self.cache_metadata[year_month] = str(cache_file)
        logger.info(f"✓ Layer 2: 緩存月份因子 {year_month} ({cache_file.stat().st_size / 1e6:.1f} MB)")

    def load_factors_by_month(self, year_month: str) -> Optional[pd.DataFrame]:
        """
        從 Layer 2 Parquet 加載月份因子

        Args:
            year_month: 月份標記，格式如 "202307"

        Returns:
            pd.DataFrame or None: 因子 DataFrame，如果無緩存則返回 None
        """
        cache_file = self.layer2_dir / f"{year_month}_factors.parquet"

        if cache_file.exists():
            df = pl.read_parquet(cache_file).to_pandas()
            logger.info(f"✓ Layer 2: 加載月份因子 {year_month} ({len(df)} 筆記錄)")
            return df

        logger.info(f"✗ Layer 2: 月份因子 {year_month} 不存在")
        return None

    def cache_window_slice(self, factors_df: pd.DataFrame, start_date: str, end_date: str) -> str:
        """
        緩存特定日期範圍的因子切片

        Args:
            factors_df: 因子 DataFrame
            start_date: 開始日期 (format: YYYY-MM-DD)
            end_date: 結束日期 (format: YYYY-MM-DD)

        Returns:
            str: 緩存文件路徑
        """
        # 生成文件名
        start_key = start_date.replace('-', '')
        end_key = end_date.replace('-', '')
        cache_file = self.layer2_dir / f"slice_{start_key}_{end_key}.parquet"

        # 保存到 Parquet
        pl_df = pl.from_pandas(factors_df)
        pl_df.write_parquet(cache_file)

        logger.info(f"✓ Layer 2: 緩存時間切片 {start_date}~{end_date}")
        return str(cache_file)

    def load_window_slice(self, start_date: str, end_date: str) -> Optional[pd.DataFrame]:
        """
        加載特定日期範圍的因子切片

        Args:
            start_date: 開始日期 (format: YYYY-MM-DD)
            end_date: 結束日期 (format: YYYY-MM-DD)

        Returns:
            pd.DataFrame or None: 因子 DataFrame
        """
        start_key = start_date.replace('-', '')
        end_key = end_date.replace('-', '')
        cache_file = self.layer2_dir / f"slice_{start_key}_{end_key}.parquet"

        if cache_file.exists():
            df = pl.read_parquet(cache_file).to_pandas()
            logger.info(f"✓ Layer 2: 加載時間切片 {start_date}~{end_date} ({len(df)} 筆記錄)")
            return df

        return None

    # ========================
    # Layer 3: 檢查點系統
    # ========================

    def save_checkpoint(self, state_dict: Dict, checkpoint_index: int):
        """
        保存檢查點 (每 50 窗口)

        Args:
            state_dict: 狀態字典，包含:
                - window_index: 當前窗口索引
                - factors_df: 當前因子 DataFrame
                - validation_date: 驗證日期
                - metrics: 績效指標
            checkpoint_index: 檢查點索引
        """
        checkpoint_file = self.layer3_dir / f"checkpoint_{checkpoint_index:04d}.pkl"

        with open(checkpoint_file, 'wb') as f:
            pickle.dump(state_dict, f)

        checkpoint_size = checkpoint_file.stat().st_size / 1e9
        logger.info(f"✓ Layer 3: 保存檢查點 {checkpoint_index:04d} ({checkpoint_size:.2f} GB)")

    def load_latest_checkpoint(self) -> Optional[Dict]:
        """
        加載最新檢查點 (用於斷點續傳)

        Returns:
            Dict or None: 狀態字典
        """
        # 找到最新的檢查點
        checkpoint_files = sorted(self.layer3_dir.glob('checkpoint_*.pkl'))

        if checkpoint_files:
            latest_checkpoint = checkpoint_files[-1]

            with open(latest_checkpoint, 'rb') as f:
                state = pickle.load(f)

            logger.info(f"✓ Layer 3: 加載最新檢查點 {latest_checkpoint.name}")
            return state

        logger.info("ℹ️ Layer 3: 無檢查點存在")
        return None

    def list_checkpoints(self) -> List[str]:
        """列出所有可用的檢查點"""
        checkpoints = sorted([f.name for f in self.layer3_dir.glob('checkpoint_*.pkl')])
        return checkpoints

    # ========================
    # 緩存管理工具
    # ========================

    def get_cache_stats(self) -> Dict:
        """
        獲取緩存統計信息

        Returns:
            Dict: 緩存統計信息
        """
        layer2_size = sum(f.stat().st_size for f in self.layer2_dir.glob('*.parquet')) / 1e9
        layer3_size = sum(f.stat().st_size for f in self.layer3_dir.glob('*.pkl')) / 1e9

        stats = {
            'layer1_available': self.current_factors is not None,
            'layer2_files': len(list(self.layer2_dir.glob('*.parquet'))),
            'layer2_size_gb': layer2_size,
            'layer3_files': len(list(self.layer3_dir.glob('*.pkl'))),
            'layer3_size_gb': layer3_size,
            'total_size_gb': layer2_size + layer3_size,
        }

        return stats

    def cleanup_old_cache(self, keep_recent_months: int = 12):
        """
        清理舊緩存 (保留最近 N 個月)

        Args:
            keep_recent_months: 保留最近多少個月的緩存 (default: 12)
        """
        # 獲取所有月份緩存文件
        parquet_files = sorted(self.layer2_dir.glob('*_factors.parquet'))

        # 計算要刪除的文件數量
        if len(parquet_files) > keep_recent_months:
            to_delete = parquet_files[:-keep_recent_months]

            for f in to_delete:
                f.unlink()
                logger.info(f"🗑️ 刪除舊緩存: {f.name}")

        logger.info(f"✓ 緩存清理完成: 保留最近 {keep_recent_months} 個月")

    def clear_all_cache(self, confirm: bool = False):
        """
        清除所有緩存 (謹慎使用!)

        Args:
            confirm: 必須顯式確認
        """
        if not confirm:
            logger.warning("⚠️ 未確認清除緩存 - 需要 confirm=True")
            return

        # 刪除所有 Layer 2 Parquet 文件
        for f in self.layer2_dir.glob('*.parquet'):
            f.unlink()

        # 刪除所有 Layer 3 檢查點
        for f in self.layer3_dir.glob('*.pkl'):
            f.unlink()

        logger.warning("🗑️ 已清除所有緩存")

    def print_cache_summary(self):
        """打印緩存摘要"""
        stats = self.get_cache_stats()

        logger.info("\n" + "=" * 60)
        logger.info("緩存摘要")
        logger.info("=" * 60)
        logger.info(f"Layer 1 (內存):     {'✓ 已加載' if stats['layer1_available'] else '✗ 未加載'}")
        logger.info(f"Layer 2 (Parquet):  {stats['layer2_files']} 個文件, {stats['layer2_size_gb']:.2f} GB")
        logger.info(f"Layer 3 (檢查點):   {stats['layer3_files']} 個文件, {stats['layer3_size_gb']:.2f} GB")
        logger.info(f"總大小:             {stats['total_size_gb']:.2f} GB")
        logger.info("=" * 60 + "\n")


def main():
    """測試緩存系統"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    )

    logger.info("Testing IncrementalCache system...")

    # 初始化緩存
    cache = IncrementalCache()

    # 創建測試數據
    test_df = pd.DataFrame({
        'sid': [1, 2, 3] * 100,
        'date': pd.date_range('2023-01-01', periods=300),
        'factor1': np.random.randn(300),
        'factor2': np.random.randn(300),
    })

    # 測試 Layer 1
    logger.info("\n--- Testing Layer 1 (Memory) ---")
    cache.set_current_factors(test_df)
    loaded = cache.get_current_factors()
    assert loaded is not None
    logger.info(f"✓ Layer 1 test passed")

    # 測試 Layer 2
    logger.info("\n--- Testing Layer 2 (Parquet) ---")
    cache.cache_factors_by_month(test_df, "202301")
    loaded = cache.load_factors_by_month("202301")
    assert loaded is not None
    logger.info(f"✓ Layer 2 test passed")

    # 測試 Layer 3
    logger.info("\n--- Testing Layer 3 (Checkpoints) ---")
    state = {
        'window_index': 0,
        'validation_date': '2023-01-01',
        'metrics': {'pnl': 0.0},
    }
    cache.save_checkpoint(state, 0)
    loaded_state = cache.load_latest_checkpoint()
    assert loaded_state is not None
    logger.info(f"✓ Layer 3 test passed")

    # 打印摘要
    cache.print_cache_summary()

    logger.info("\n✓ 所有緩存測試通過!")


if __name__ == '__main__':
    main()
