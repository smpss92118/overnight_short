"""
每日推薦清單引擎 - 支持多策略並行推薦

提供 4 個版本的每日推薦:
1. Exp_001_50萬
2. Exp_001_80萬
3. Phase5Layer3_50萬 (Strategy B: IC-Weighted)
4. Phase5Layer3_80萬 (Strategy B: IC-Weighted)
"""

import sys
import os
from pathlib import Path
import pandas as pd
import numpy as np
import yaml
import json
import logging
from typing import Dict, List, Tuple
from datetime import datetime, timedelta

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)

from utils import DataLoader, prepare_backtest_data
from analysis.factor_engine_polars import PolarsFactorEngine
from strategy.signal_generator import SignalGenerator


class DailyRecommendationEngine:
    """每日推薦清單生成引擎"""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.data_dir = Path("/Users/sony/ml_stock/stock/data")
        self.config_dir = project_root / "research" / "configs"
        self.output_dir = project_root / "logs" / "recommendations"
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # 加載配置
        self.exp_001_config = self._load_exp_001_config()
        self.phase5_config = self._load_phase5_config()

        logger.info("DailyRecommendationEngine initialized")

    def _load_exp_001_config(self) -> dict:
        """加載 Exp_001 配置"""
        config_file = self.config_dir / "exp_001_constraints.yaml"
        with open(config_file, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

    def _load_phase5_config(self) -> dict:
        """加載 Phase 5 Layer 3 配置"""
        config_file = self.config_dir / "phase5_layer3_config.yaml"
        with open(config_file, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

    def generate_daily_recommendations(self, target_date: str = None) -> Dict:
        """
        生成今日推薦清單（4 個版本）

        Args:
            target_date: 目標日期 (YYYY-MM-DD 格式)，不提供則使用今天

        Returns:
            包含 4 個推薦版本的字典
        """
        if target_date is None:
            target_date = datetime.now().strftime('%Y-%m-%d')

        logger.info("=" * 80)
        logger.info(f"生成 {target_date} 每日推薦清單")
        logger.info("=" * 80)

        # 加載最近數據（前 250 天用於因子計算）
        logger.info("\n【Step 1】加載數據...")
        data = self._load_recent_data(target_date)

        if len(data) == 0:
            logger.error(f"沒有找到 {target_date} 的數據，可能是非交易日")
            return {}

        logger.info(f"✓ 加載 {len(data):,} 筆記錄")

        # 計算因子
        logger.info("\n【Step 2】計算因子...")
        factors_df = self._calculate_factors(data)
        logger.info(f"✓ 計算 {factors_df.shape[1]} 個因子")

        # 生成 4 個推薦版本
        logger.info("\n【Step 3】生成推薦清單...")
        recommendations = {}

        # Exp_001 版本
        for capital in [500000, 800000]:  # 50萬, 80萬
            capital_name = f"{capital // 100000}萬"
            logger.info(f"\n  生成 Exp_001_{capital_name}...")

            signals_df, stats = self._generate_exp_001_signals(data, factors_df)
            rec = self._prepare_recommendations(
                signals_df,
                capital,
                f"Exp_001_{capital_name}"
            )
            recommendations[f"Exp_001_{capital_name}"] = {
                'signals': rec,
                'stats': stats,
                'capital': capital,
                'date': target_date
            }

            logger.info(f"  ✓ 生成 {len(rec)} 個推薦")

        # Phase 5 Layer 3 版本 (Strategy B: IC-Weighted)
        for capital in [500000, 800000]:
            capital_name = f"{capital // 100000}萬"
            logger.info(f"\n  生成 Phase5Layer3_{capital_name}...")

            signals_df, stats = self._generate_phase5_signals(
                data, factors_df, strategy='strategy_b'
            )
            rec = self._prepare_recommendations(
                signals_df,
                capital,
                f"Phase5Layer3_{capital_name}"
            )
            recommendations[f"Phase5Layer3_{capital_name}"] = {
                'signals': rec,
                'stats': stats,
                'capital': capital,
                'date': target_date
            }

            logger.info(f"  ✓ 生成 {len(rec)} 個推薦")

        # 保存結果
        logger.info("\n【Step 4】保存結果...")
        self._save_recommendations(recommendations, target_date)

        return recommendations

    def _load_recent_data(self, target_date: str) -> pd.DataFrame:
        """加載目標日期前 250 天的數據用於因子計算"""
        target_dt = datetime.strptime(target_date, '%Y-%m-%d')
        start_dt = target_dt - timedelta(days=250)

        try:
            data = prepare_backtest_data(
                str(self.data_dir),
                start_date=start_dt.strftime('%Y-%m-%d'),
                end_date=target_date
            )

            # 過濾到目標日期
            data['date'] = pd.to_datetime(data['date'])
            data = data[data['date'] <= target_date].copy()

            return data

        except Exception as e:
            logger.error(f"加載數據失敗: {e}")
            return pd.DataFrame()

    def _calculate_factors(self, data: pd.DataFrame) -> pd.DataFrame:
        """計算因子"""
        try:
            engine = PolarsFactorEngine(data)
            factors_df = engine.generate_all_factors()
            return factors_df
        except Exception as e:
            logger.error(f"因子計算失敗: {e}")
            return pd.DataFrame()

    def _generate_exp_001_signals(
        self,
        data: pd.DataFrame,
        factors_df: pd.DataFrame
    ) -> Tuple[pd.DataFrame, Dict]:
        """生成 Exp_001 推薦信號"""

        # 提取 Exp_001 的因子
        strategy_config = self.exp_001_config['strategy']
        factor_names = strategy_config['factors']
        factor_weights = strategy_config['factor_weights']

        # 生成信號
        signal_gen = SignalGenerator(data, factors_df)
        signals_df, stats = signal_gen.generate_percentile_ranking_signal(
            factor_names=factor_names,
            factor_weights=factor_weights,
            combined_threshold=strategy_config.get('signal_threshold', 80),
            max_positions_per_day=strategy_config.get('max_positions_per_day', 20),
            turnover_threshold=self.exp_001_config['constraints']['liquidity']['min_turnover_CNY'] / 1_000_000
        )

        return signals_df, stats

    def _generate_phase5_signals(
        self,
        data: pd.DataFrame,
        factors_df: pd.DataFrame,
        strategy: str = 'strategy_b'
    ) -> Tuple[pd.DataFrame, Dict]:
        """生成 Phase 5 Layer 3 推薦信號（指定策略）"""

        # 提取策略配置
        strategies = self.phase5_config['signal_strategies']
        strategy_config = strategies[strategy]

        # 提取因子名稱和權重
        factor_names = []
        factor_weights = {}

        for group_name, group_config in strategy_config.get('factor_groups', {}).items():
            weights = group_config.get('weights', {})
            for factor_name, weight in weights.items():
                factor_names.append(factor_name)
                factor_weights[factor_name] = weight

        # 生成信號
        signal_gen = SignalGenerator(data, factors_df)
        signals_df, stats = signal_gen.generate_percentile_ranking_signal(
            factor_names=factor_names,
            factor_weights=factor_weights,
            combined_threshold=self.phase5_config.get('signal_threshold', 50),
            max_positions_per_day=self.phase5_config.get('max_positions_per_day', 20),
            turnover_threshold=self.phase5_config.get('turnover_threshold', 20)
        )

        return signals_df, stats

    def _prepare_recommendations(
        self,
        signals_df: pd.DataFrame,
        capital: float,
        strategy_name: str
    ) -> List[Dict]:
        """準備推薦清單"""

        # 獲取最後一天的信號
        latest_date = signals_df['date'].max()
        today_signals = signals_df[
            (signals_df['date'] == latest_date) &
            (signals_df['final_signal'] == True)
        ].copy()

        logger.info(f"    Date: {latest_date}, Found {len(today_signals)} final signals")

        if len(today_signals) == 0:
            logger.warning(f"    No final signals found for {latest_date}")
            return []

        # 確保有 close 列 (可能是 close_x 或 close)
        close_col = 'close_x' if 'close_x' in today_signals.columns else 'close'
        if close_col not in today_signals.columns:
            logger.error(f"    Missing 'close' column in signals_df")
            return []

        # 按分數排序並估算每個位置的資本需求
        today_signals = today_signals.sort_values('combined_score', ascending=False)

        # 估算最大可開倉數
        min_position_shares = 1000  # 1張
        avg_price_estimate = today_signals[close_col].mean()
        max_positions = int(capital / (avg_price_estimate * min_position_shares))

        logger.info(f"    Avg price: ¥{avg_price_estimate:.2f}, Max positions: {max_positions}")

        # 選擇前 max_positions 個
        selected_signals = today_signals.head(max_positions).copy()

        # 準備推薦列表
        recommendations = []
        for idx, row in selected_signals.iterrows():
            # 計算最大可開倉數
            max_position_size = int(capital / (row[close_col] * min_position_shares)) * min_position_shares

            # 處理 name 列（可能是 name_x 或 name）
            name_col = 'name_x' if 'name_x' in row.index else 'name'
            stock_name = row.get(name_col, '') if name_col in row.index else ''

            recommendations.append({
                'stock_id': row['sid'],
                'stock_name': stock_name,
                'price': float(row[close_col]),
                'combined_score': float(row['combined_score']),
                'combined_score_percentile': float(row['combined_score']) if 'combined_score' in row else 0,
                'volume': int(row.get('volume', 0)),
                'turnover_CNY_M': float(row['turnover']) if 'turnover' in row else 0,
                'max_position_shares': max_position_size,
                'estimated_capital_required': float(row[close_col] * max_position_size),
                'strategy': strategy_name,
                'date': str(row['date']),
            })

        return recommendations

    def _save_recommendations(self, recommendations: Dict, target_date: str):
        """保存推薦清單"""

        # 按日期建立目錄
        date_dir = self.output_dir / target_date
        date_dir.mkdir(parents=True, exist_ok=True)

        # 保存每個版本的推薦
        for version_name, version_data in recommendations.items():
            # 保存為 CSV
            if len(version_data['signals']) > 0:
                rec_df = pd.DataFrame(version_data['signals'])
                csv_file = date_dir / f"{version_name}_recommendations.csv"
                rec_df.to_csv(csv_file, index=False, encoding='utf-8-sig')

                # 保存為 JSON
                json_file = date_dir / f"{version_name}_recommendations.json"
                with open(json_file, 'w', encoding='utf-8') as f:
                    json.dump({
                        'date': target_date,
                        'version': version_name,
                        'recommendations': version_data['signals'],
                        'stats': version_data['stats'],
                        'capital': version_data['capital'],
                    }, f, indent=2, ensure_ascii=False, default=str)

        # 保存匯總
        summary_file = date_dir / "recommendations_summary.json"
        summary = {
            'date': target_date,
            'generated_at': datetime.now().isoformat(),
            'versions': {}
        }

        for version_name, version_data in recommendations.items():
            summary['versions'][version_name] = {
                'recommendation_count': len(version_data['signals']),
                'capital': version_data['capital'],
                'stats': version_data['stats'],
            }

        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2, ensure_ascii=False, default=str)

        logger.info(f"✓ 已保存結果到 {date_dir}")


def main():
    """主函數"""
    engine = DailyRecommendationEngine(project_root)

    # 生成今日推薦清單
    recommendations = engine.generate_daily_recommendations()

    # 顯示摘要
    logger.info("\n" + "=" * 80)
    logger.info("【推薦清單摘要】")
    logger.info("=" * 80)

    for version_name, version_data in recommendations.items():
        logger.info(f"\n{version_name}:")
        logger.info(f"  推薦數量: {len(version_data['signals'])}")
        logger.info(f"  資本規模: ¥{version_data['capital']:,.0f}")
        logger.info(f"  信號統計: {version_data['stats']}")

        if len(version_data['signals']) > 0:
            df = pd.DataFrame(version_data['signals'])
            logger.info(f"\n  前 5 個推薦:")
            for idx, row in df.head(5).iterrows():
                logger.info(
                    f"    {row['stock_id']:6s} {row['stock_name']:8s} "
                    f"價格: ¥{row['price']:8.2f} 分數: {row['combined_score']:6.2f}"
                )

    return recommendations


if __name__ == "__main__":
    main()
