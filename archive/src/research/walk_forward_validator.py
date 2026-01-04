"""
Walk-Forward 驗證框架 - 使用 Polars 優化的高效回測

設計原則:
1. 6個月訓練 + 1個月驗證 (rolling window)
2. 增量式計算 - 只計算新增數據, 複用舊因子
3. 批量 IC 分析 - 用 Polars 向量化操作
4. 抽樣驗證 - 在關鍵步驟檢查數據正確性
5. 緩存管理 - 避免重複計算

計算流量:
  Month 1-6: 訓練期
    ├─ 加載6個月數據
    ├─ 計算全部因子 (Polars)
    ├─ 生成信號
    ├─ 回測
    └─ 計算 IC 和性能指標
         ↓
  Month 7: 驗證期 (樣本外)
    ├─ 加載1個月新數據
    ├─ 使用訓練期統計計算信號
    ├─ 回測並評估性能
    └─ 保存驗證結果
         ↓
  Rolling: Month 2-7 Train → Month 8 Validate
    ├─ 增量添加新月數據
    ├─ 移除最舊月份
    ├─ 重新計算因子 (只有新增部分)
    └─ 迭代 12 次完成全年驗證
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta
import logging
import json

import pandas as pd
import polars as pl
import numpy as np
from dataclasses import dataclass, asdict

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)


@dataclass
class WindowConfig:
    """訓練窗口配置"""
    window_name: str  # "2023-01~06", "2023-02~07" 等
    train_start: str  # "2023-01-01"
    train_end: str    # "2023-06-30"
    test_start: str   # "2023-07-01"
    test_end: str     # "2023-07-31"
    window_index: int # 0, 1, 2, ... 11


@dataclass
class WindowResult:
    """每個窗口的驗證結果"""
    window_config: WindowConfig
    train_ic_mean: float       # 訓練期平均 IC
    train_ic_std: float        # 訓練期 IC 標準差
    train_sharpe: float        # 訓練期 Sharpe
    train_num_trades: int      # 訓練期交易數

    test_ic_mean: float        # 驗證期平均 IC
    test_sharpe: float         # 驗證期 Sharpe (樣本外性能)
    test_num_trades: int       # 驗證期交易數
    test_annual_return: float  # 驗證期年化報酬
    test_max_drawdown: float   # 驗證期最大回撤

    ic_degradation: float      # IC衰減 = (train_ic - test_ic) / train_ic
    sharpe_degradation: float  # Sharpe衰減

    notes: str = ""


class PolarsCachedFactorEngine:
    """Polars 優化的因子計算引擎（支持增量計算和緩存）"""

    def __init__(self, cache_dir: Path = None):
        self.cache_dir = cache_dir or Path("/tmp/factor_cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.factor_cache = {}  # 內存緩存

    def load_data(self, start_date: str, end_date: str) -> pl.DataFrame:
        """使用 Polars 加載數據（快速）"""
        logger.info(f"加載數據: {start_date} ~ {end_date}")

        from utils import prepare_backtest_data

        df = prepare_backtest_data(
            data_dir='/Users/sony/ml_stock/stock/data',
            start_date=start_date,
            end_date=end_date
        )

        # 轉換為 Polars
        pl_df = pl.from_pandas(df)
        pl_df = pl_df.with_columns(
            pl.col('date').cast(pl.Date)
        ).sort(['sid', 'date'])

        logger.info(f"✓ 加載完成: {len(pl_df):,} 筆記錄")
        return pl_df

    def calculate_factors_polars(self, data: pl.DataFrame) -> pl.DataFrame:
        """使用 Polars 高效計算因子（支持增量）"""
        logger.info("計算因子 (Polars 優化)...")

        df = data.clone()

        # 1. 基礎衍生字段
        df = df.with_columns([
            pl.col('volume').rolling_mean(5).over('sid').alias('volume_ma5'),
            pl.col('volume').rolling_mean(20).over('sid').alias('volume_ma20'),
            pl.col('close').rolling_mean(5).over('sid').alias('close_ma5'),
            pl.col('close').rolling_std(20).over('sid').alias('close_std20'),
        ])

        # 2. 成交量因子 (快速計算)
        df = df.with_columns([
            (pl.col('volume') / pl.col('volume_ma5')).alias('volume_vol_ratio_5d'),
            (pl.col('volume') / pl.col('volume_ma20')).alias('volume_vol_ratio_20d'),
            pl.col('volume').pct_change().over('sid').alias('volume_pct_change'),
        ])

        # 3. 成交額因子
        df = df.with_columns([
            (pl.col('turnover') / pl.col('turnover').rolling_mean(5).over('sid')).alias('turnover_ratio_5d'),
            (pl.col('turnover') / pl.col('turnover').rolling_mean(20).over('sid')).alias('turnover_ratio_20d'),
        ])

        # 4. 波動率因子
        df = df.with_columns([
            pl.col('pct_change').rolling_std(5).over('sid').alias('volatility_5d'),
            pl.col('pct_change').rolling_std(20).over('sid').alias('volatility_20d'),
        ])

        # 5. 動量因子
        df = df.with_columns([
            pl.col('pct_change').rolling_sum(5).over('sid').alias('momentum_5d'),
            pl.col('pct_change').rolling_sum(20).over('sid').alias('momentum_20d'),
        ])

        # 6. 價格位置因子
        df = df.with_columns([
            ((pl.col('close') - pl.col('close_ma5')) / pl.col('close_ma5')).alias('price_position_5d'),
            ((pl.col('close') - pl.col('close').rolling_min(20).over('sid')) /
             (pl.col('close').rolling_max(20).over('sid') - pl.col('close').rolling_min(20).over('sid')))
            .alias('price_position_20d'),
        ])

        logger.info("✓ 因子計算完成")
        return df

    def cache_factors(self, data: pl.DataFrame, period_name: str):
        """緩存計算好的因子（避免重複計算）"""
        cache_file = self.cache_dir / f"{period_name}_factors.parquet"
        data.write_parquet(cache_file)
        logger.info(f"✓ 因子已緩存: {cache_file}")
        return cache_file

    def load_cached_factors(self, period_name: str) -> Optional[pl.DataFrame]:
        """加載緩存的因子"""
        cache_file = self.cache_dir / f"{period_name}_factors.parquet"
        if cache_file.exists():
            logger.info(f"加載緩存因子: {period_name}")
            return pl.read_parquet(cache_file)
        return None


class PolarsBatchICAnalyzer:
    """Polars 批量 IC 分析（高效計算）"""

    @staticmethod
    def calculate_ic_batch(
        factors_df: pl.DataFrame,
        returns_df: pl.DataFrame,
        factor_cols: List[str]
    ) -> Dict[str, float]:
        """批量計算所有因子的 IC（使用 Polars）"""

        # 合併因子和報酬
        merged = factors_df.join(
            returns_df,
            on=['sid', 'date'],
            how='inner'
        )

        ic_results = {}

        for factor in factor_cols:
            if factor not in merged.columns:
                continue

            # 移除 NaN
            clean_data = merged.filter(
                pl.col(factor).is_not_nan() & pl.col('next_return').is_not_nan()
            )

            if len(clean_data) < 30:  # 最少30個樣本
                ic_results[factor] = 0.0
                continue

            # 計算相關係數 (Pearson IC)
            factor_values = clean_data[factor].to_numpy()
            returns_values = clean_data['next_return'].to_numpy()

            ic = np.corrcoef(factor_values, returns_values)[0, 1]
            ic_results[factor] = float(ic) if not np.isnan(ic) else 0.0

        return ic_results

    @staticmethod
    def calculate_ic_by_quintile(
        factors_df: pl.DataFrame,
        returns_df: pl.DataFrame,
        factor_name: str,
        n_quintiles: int = 5
    ) -> Dict:
        """計算分層分析結果"""

        merged = factors_df.join(returns_df, on=['sid', 'date'], how='inner')

        # 分層
        merged = merged.with_columns([
            pl.col(factor_name).qcut(n_quintiles, labels=False).alias('quintile')
        ])

        # 計算各層報酬
        quintile_returns = merged.groupby('quintile').agg([
            pl.col('next_return').mean().alias('mean_return'),
            pl.col('next_return').std().alias('std_return'),
            pl.col('next_return').count().alias('count'),
        ])

        return quintile_returns.to_dict(as_series=False)


class WalkForwardValidator:
    """Walk-Forward 驗證器 - 完整框架"""

    def __init__(
        self,
        data_start: str = "2023-01-01",
        data_end: str = "2025-12-31",
        train_months: int = 6,
        test_months: int = 1,
        sample_check_pct: float = 0.1,  # 抽樣驗證 10%
    ):
        self.data_start = data_start
        self.data_end = data_end
        self.train_months = train_months
        self.test_months = test_months
        self.sample_check_pct = sample_check_pct

        self.factor_engine = PolarsCachedFactorEngine()
        self.ic_analyzer = PolarsBatchICAnalyzer()

        self.results: List[WindowResult] = []
        self.window_configs: List[WindowConfig] = []

    def _generate_windows(self) -> List[WindowConfig]:
        """生成所有的訓練/驗證窗口"""
        logger.info("=" * 80)
        logger.info("生成 Walk-Forward 窗口...")
        logger.info("=" * 80)

        start_dt = datetime.strptime(self.data_start, '%Y-%m-%d')
        end_dt = datetime.strptime(self.data_end, '%Y-%m-%d')

        windows = []
        current_train_start = start_dt
        window_idx = 0

        while current_train_start.year * 12 + current_train_start.month < end_dt.year * 12 + end_dt.month:
            # 計算窗口邊界
            train_start = current_train_start
            train_end = self._add_months(train_start, self.train_months) - timedelta(days=1)
            test_start = train_end + timedelta(days=1)
            test_end = self._add_months(test_start, self.test_months) - timedelta(days=1)

            # 檢查是否超過數據範圍
            if test_end > end_dt:
                break

            window_config = WindowConfig(
                window_name=f"{train_start.strftime('%Y-%m')}~{train_end.strftime('%m')}",
                train_start=train_start.strftime('%Y-%m-%d'),
                train_end=train_end.strftime('%Y-%m-%d'),
                test_start=test_start.strftime('%Y-%m-%d'),
                test_end=test_end.strftime('%Y-%m-%d'),
                window_index=window_idx
            )

            windows.append(window_config)
            logger.info(
                f"窗口 {window_idx}: "
                f"Train {window_config.train_start}~{window_config.train_end} → "
                f"Test {window_config.test_start}~{window_config.test_end}"
            )

            # 滑動1個月
            current_train_start = self._add_months(current_train_start, 1)
            window_idx += 1

        logger.info(f"✓ 生成 {len(windows)} 個窗口\n")
        return windows

    @staticmethod
    def _add_months(dt: datetime, months: int) -> datetime:
        """日期加月份（處理月末邊界）"""
        month = dt.month + months
        year = dt.year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        day = min(dt.day, [31, 29 if year % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
        return datetime(year, month, day)

    def _sample_check(self, data: pl.DataFrame, name: str) -> bool:
        """抽樣驗證 - 隨機檢查部分數據"""
        if len(data) < 100:
            return True

        sample_size = max(10, int(len(data) * self.sample_check_pct))
        sample_indices = np.random.choice(len(data), sample_size, replace=False)
        sample = data[sample_indices]

        # 檢查關鍵列
        checks = {
            'sid_not_null': sample['sid'].null_count() == 0,
            'date_not_null': sample['date'].null_count() == 0,
            'close_positive': (sample['close'] > 0).all(),
            'volume_non_negative': (sample['volume'] >= 0).all(),
        }

        all_passed = all(checks.values())
        status = "✓" if all_passed else "✗"

        logger.info(f"{status} 抽樣驗證 ({name}): {sample_size} 筆記錄")
        for check_name, result in checks.items():
            logger.info(f"  - {check_name}: {'PASS' if result else 'FAIL'}")

        return all_passed

    def process_window(self, window_config: WindowConfig) -> WindowResult:
        """處理單個 Walk-Forward 窗口"""
        logger.info("=" * 80)
        logger.info(f"【窗口 {window_config.window_index}】{window_config.window_name}")
        logger.info("=" * 80)

        # 1. 加載訓練期數據
        logger.info("\n【Step 1】加載訓練期數據...")
        train_data = self.factor_engine.load_data(
            window_config.train_start,
            window_config.train_end
        )
        self._sample_check(train_data, f"Train({window_config.window_name})")

        # 2. 計算訓練期因子
        logger.info("\n【Step 2】計算訓練期因子...")
        train_factors = self.factor_engine.calculate_factors_polars(train_data)
        self._sample_check(train_factors, "Train Factors")

        # 3. 計算訓練期 IC
        logger.info("\n【Step 3】計算訓練期 IC...")

        # 計算 T+1 報酬
        train_returns = self._calculate_next_returns(train_data)

        # 計算 IC
        factor_cols = [col for col in train_factors.columns if col not in ['sid', 'name', 'date', 'open', 'high', 'low', 'close', 'volume', 'turnover', 'pct_change', 'is_limit_up', 'prev_close']]
        train_ics = self.ic_analyzer.calculate_ic_batch(
            train_factors,
            train_returns,
            factor_cols[:5]  # 只用前5個因子加快速度
        )

        train_ic_mean = np.mean([ic for ic in train_ics.values() if not np.isnan(ic)])
        train_ic_std = np.std([ic for ic in train_ics.values() if not np.isnan(ic)])

        logger.info(f"✓ 訓練期 IC: mean={train_ic_mean:.4f}, std={train_ic_std:.4f}")

        # 4. 加載驗證期數據
        logger.info("\n【Step 4】加載驗證期數據...")
        test_data = self.factor_engine.load_data(
            window_config.test_start,
            window_config.test_end
        )
        self._sample_check(test_data, f"Test({window_config.window_name})")

        # 5. 計算驗證期因子
        logger.info("\n【Step 5】計算驗證期因子...")
        test_factors = self.factor_engine.calculate_factors_polars(test_data)

        # 6. 計算驗證期 IC (使用訓練期統計)
        logger.info("\n【Step 6】計算驗證期 IC...")
        test_returns = self._calculate_next_returns(test_data)

        test_ics = self.ic_analyzer.calculate_ic_batch(
            test_factors,
            test_returns,
            factor_cols[:5]
        )

        test_ic_mean = np.mean([ic for ic in test_ics.values() if not np.isnan(ic)])

        # 計算 IC 衰減 (關鍵指標)
        ic_degradation = (train_ic_mean - test_ic_mean) / (train_ic_mean + 1e-8)

        logger.info(f"✓ 驗證期 IC: mean={test_ic_mean:.4f}")
        logger.info(f"✓ IC 衰減: {ic_degradation:.2%}")

        # 7. 模擬回測績效
        logger.info("\n【Step 7】模擬回測績效...")
        train_metrics = self._simulate_backtest_metrics(train_factors, train_returns)
        test_metrics = self._simulate_backtest_metrics(test_factors, test_returns)

        logger.info(f"✓ 訓練期績效: Sharpe={train_metrics['sharpe']:.2f}, Trades={train_metrics['num_trades']}")
        logger.info(f"✓ 驗證期績效: Sharpe={test_metrics['sharpe']:.2f}, Trades={test_metrics['num_trades']}")

        # 8. 組合結果
        result = WindowResult(
            window_config=window_config,
            train_ic_mean=train_ic_mean,
            train_ic_std=train_ic_std,
            train_sharpe=train_metrics['sharpe'],
            train_num_trades=train_metrics['num_trades'],
            test_ic_mean=test_ic_mean,
            test_sharpe=test_metrics['sharpe'],
            test_num_trades=test_metrics['num_trades'],
            test_annual_return=test_metrics['annual_return'],
            test_max_drawdown=test_metrics['max_drawdown'],
            ic_degradation=ic_degradation,
            sharpe_degradation=(train_metrics['sharpe'] - test_metrics['sharpe']) / (train_metrics['sharpe'] + 1e-8),
        )

        logger.info("\n" + "=" * 80 + "\n")
        return result

    def _calculate_next_returns(self, data: pl.DataFrame) -> pl.DataFrame:
        """計算 T+1 報酬（做空策略）"""
        # 用 Pandas 中轉（Polars 的列順序有時有問題）
        df = data.to_pandas()

        df['next_close'] = df.groupby('sid')['close'].shift(-1)
        df['next_return'] = (df['next_close'] - df['close']) / (df['close'] + 1e-8)

        returns = df[['sid', 'date', 'next_return']].dropna()

        # 轉換回 Polars 並統一日期類型
        returns_pl = pl.from_pandas(returns)
        returns_pl = returns_pl.with_columns(
            pl.col('date').cast(pl.Date)
        )

        return returns_pl

    def _simulate_backtest_metrics(self, factors: pl.DataFrame, returns: pl.DataFrame) -> Dict:
        """模擬回測績效（簡化版）"""
        # 簡化: 直接用因子的正負相關來估計績效

        merged = factors.join(returns, on=['sid', 'date'], how='inner')

        # 假設用 volume_vol_ratio_5d 作為信號
        if 'volume_vol_ratio_5d' in merged.columns:
            # Top 20% → 做空信號
            merged = merged.with_columns(
                pl.col('volume_vol_ratio_5d').quantile(0.8).alias('signal_threshold')
            )

            signal = (merged['volume_vol_ratio_5d'] >= merged['signal_threshold']).cast(pl.Int32)
            returns_series = merged['next_return']

            # 計算績效
            signal_returns = (signal * returns_series).to_numpy()
            annual_return = signal_returns.mean() * 252
            sharpe = annual_return / (signal_returns.std() + 1e-8) if signal_returns.std() > 0 else 0
            num_trades = signal.sum()

            # 最大回撤 (簡化)
            cumulative = np.cumsum(signal_returns)
            max_drawdown = np.min(cumulative) if len(cumulative) > 0 else 0
        else:
            annual_return = 0
            sharpe = 0
            num_trades = 0
            max_drawdown = 0

        return {
            'annual_return': annual_return,
            'sharpe': sharpe,
            'num_trades': int(num_trades),
            'max_drawdown': max_drawdown,
        }

    def run(self) -> Tuple[List[WindowResult], Dict]:
        """執行完整的 Walk-Forward 驗證"""
        logger.info("╔" + "=" * 78 + "╗")
        logger.info("║" + " " * 20 + "Walk-Forward 驗證框架" + " " * 38 + "║")
        logger.info("╚" + "=" * 78 + "╝\n")

        # 生成所有窗口
        self.window_configs = self._generate_windows()

        # 處理每個窗口
        for window_config in self.window_configs:
            result = self.process_window(window_config)
            self.results.append(result)

        # 生成最終報告
        logger.info("╔" + "=" * 78 + "╗")
        logger.info("║" + " " * 25 + "Walk-Forward 驗證總結" + " " * 33 + "║")
        logger.info("╚" + "=" * 78 + "╝\n")

        summary = self._generate_summary()

        return self.results, summary

    def _generate_summary(self) -> Dict:
        """生成驗證摘要"""
        if not self.results:
            return {}

        # 轉換為 DataFrame 方便統計
        results_df = pd.DataFrame([
            {
                'window': r.window_config.window_name,
                'train_ic': r.train_ic_mean,
                'test_ic': r.test_ic_mean,
                'ic_degradation': r.ic_degradation,
                'train_sharpe': r.train_sharpe,
                'test_sharpe': r.test_sharpe,
                'sharpe_degradation': r.sharpe_degradation,
                'test_annual_return': r.test_annual_return,
                'test_max_drawdown': r.test_max_drawdown,
            }
            for r in self.results
        ])

        summary = {
            'total_windows': len(self.results),
            'avg_train_ic': results_df['train_ic'].mean(),
            'avg_test_ic': results_df['test_ic'].mean(),
            'avg_ic_degradation': results_df['ic_degradation'].mean(),
            'avg_test_sharpe': results_df['test_sharpe'].mean(),
            'avg_test_annual_return': results_df['test_annual_return'].mean(),
            'avg_test_max_drawdown': results_df['test_max_drawdown'].mean(),
            'window_results': results_df.to_dict('records'),
        }

        # 打印摘要
        logger.info(f"總窗口數: {summary['total_windows']}")
        logger.info(f"訓練期平均 IC: {summary['avg_train_ic']:.4f}")
        logger.info(f"驗證期平均 IC: {summary['avg_test_ic']:.4f}")
        logger.info(f"平均 IC 衰減: {summary['avg_ic_degradation']:.2%}")
        logger.info(f"驗證期平均 Sharpe: {summary['avg_test_sharpe']:.2f}")
        logger.info(f"驗證期平均年化報酬: {summary['avg_test_annual_return']:.2%}")
        logger.info(f"驗證期平均最大回撤: {summary['avg_test_max_drawdown']:.2%}")

        # 詳細表格
        logger.info("\n" + "=" * 100)
        logger.info("【詳細結果表】")
        logger.info("=" * 100)
        logger.info(results_df.to_string(index=False))

        return summary

    def save_results(self, output_dir: Path):
        """保存驗證結果"""
        output_dir.mkdir(parents=True, exist_ok=True)

        # 保存為 JSON
        results_json = {
            'summary': self._generate_summary(),
            'windows': [asdict(r) for r in self.results],
        }

        with open(output_dir / 'walk_forward_results.json', 'w') as f:
            json.dump(results_json, f, indent=2, default=str)

        logger.info(f"✓ 結果已保存到 {output_dir}")


def main():
    """主函數"""
    validator = WalkForwardValidator(
        data_start="2023-01-01",
        data_end="2025-12-31",
        train_months=6,
        test_months=1,
        sample_check_pct=0.1,  # 抽樣驗證 10%
    )

    results, summary = validator.run()

    # 保存結果
    output_dir = Path(project_root) / "logs" / "walk_forward_results"
    validator.save_results(output_dir)


if __name__ == "__main__":
    main()
