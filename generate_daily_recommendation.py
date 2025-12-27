#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
每日做空推薦清單生成器

執行方式:
  # 使用預設日期（前一個交易日）
  python generate_daily_recommendation.py

  # 指定特定日期
  python generate_daily_recommendation.py --date 2025-12-26

  # 設置定時任務（每日下午 3:00）
  # Linux/Mac: 在 crontab 中添加
  # 0 15 * * 1-5 cd /Users/sony/ml_stock/dilsy_short && python generate_daily_recommendation.py
"""

import argparse
import logging
import json
from pathlib import Path
from datetime import datetime, timedelta
import polars as pl
import pandas as pd
import warnings

warnings.filterwarnings('ignore')

# 配置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('logs/daily_recommendation.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def main(target_date: str = None):
    """
    生成每日推薦清單

    Args:
        target_date: 目標日期 (YYYY-MM-DD)，若為空則使用前一個交易日
    """

    BASE_DIR = "/Users/sony/ml_stock/dilsy_short"

    try:
        # 1. 日期處理
        if target_date is None:
            # 使用前一個交易日
            today = datetime.now()
            target_date = today - timedelta(days=1)
            if target_date.weekday() >= 5:  # 週末
                target_date = today - timedelta(days=today.weekday() + 3)
            target_date = target_date.strftime('%Y-%m-%d')

        logger.info(f"生成推薦清單: {target_date}")

        # 2. 導入模組
        from src.engine.data_factory import DataFactory
        from src.engine.factor_library import FactorLibrary
        from src.engine.strategy_lab import StrategyLab
        from src.engine.trader_alpha import TraderAlpha
        from src.engine.dynamic_weighting import DynamicWeighting

        # 3. 配置與數據準備
        FILTER_CONFIG = {
            "gap_threshold": 0.07,
            "volume_threshold": 1000,
            "price_threshold": 10,
            "enable_disposition": True,
            "enable_extreme_gap": True,
        }

        logger.info("正在準備數據...")
        factory = DataFactory(BASE_DIR, enable_risk_filters=True)
        df_raw = factory.produce_research_data(filter_config=FILTER_CONFIG)

        # 4. 因子計算
        logger.info("正在計算因子...")
        library = FactorLibrary(df_raw)
        df_zoo = library.calculate_all()

        # 5. 策略分析
        logger.info("正在執行策略分析...")
        lab = StrategyLab(df_zoo)
        ic_report, directions = lab.analyze_factors()
        best_factors, best_sharpe = lab.exhaustive_search(directions)

        # 6. 動態權重計算
        logger.info("正在計算動態權重...")
        dw = DynamicWeighting(lookback_days=60, decay_factor=0.94, normalize=True)
        ic_scores = dw.calculate_rolling_ic(df_zoo, best_factors)
        dynamic_weights = dw.calculate_weights(ic_scores, directions, method="abs_ic")

        logger.info("因子權重:")
        for factor, weight in sorted(dynamic_weights.items(), key=lambda x: x[1], reverse=True):
            logger.info(f"  {factor:25s}: {weight*100:6.2f}%")

        # 7. 生成推薦
        logger.info("正在生成推薦清單...")
        trader = TraderAlpha(df_zoo, best_factors, directions,
                            use_dynamic_weights=True, factor_weights=dynamic_weights)
        df_with_score = trader.calculate_alpha_score()

        live_list = trader.generate_live_list(target_date)

        # 8. 保存結果
        output_dir = Path(BASE_DIR) / "data/reports/daily_recommendations"
        output_dir.mkdir(parents=True, exist_ok=True)

        # 保存為 CSV
        csv_path = output_dir / f"recommendation_{target_date}.csv"
        if len(live_list) > 0:
            live_list.to_pandas().to_csv(csv_path, index=False, encoding='utf-8-sig')
            logger.info(f"✓ 推薦清單已保存: {csv_path}")
        else:
            logger.warning(f"該日期無符合做空條件的標的")

        # 保存為 JSON（包含元數據）
        json_path = output_dir / f"recommendation_{target_date}.json"
        metadata = {
            "date": target_date,
            "generated_at": datetime.now().isoformat(),
            "total_candidates": len(live_list),
            "dynamic_weights": {k: float(v) for k, v in dynamic_weights.items()},
            "best_sharpe": float(best_sharpe),
            "candidates": live_list.to_dicts() if len(live_list) > 0 else []
        }
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)
        logger.info(f"✓ 元數據已保存: {json_path}")

        # 9. 輸出摘要
        logger.info(f"\n" + "="*70)
        logger.info(f"推薦清單摘要 ({target_date})")
        logger.info(f"="*70)

        if len(live_list) > 0:
            print("\n推薦標的 (Top 5):")
            for idx, row in enumerate(live_list.head(5).to_dicts(), 1):
                logger.info(f"  {idx}. {row['stock_id']:6s} {row['stock_name']:10s} Alpha={row['alpha_score']:7.3f}")

            if len(live_list) > 5:
                logger.info(f"  ... 及其他 {len(live_list)-5} 支標的")
        else:
            logger.warning("該日期無推薦標的")

        logger.info(f"\n交易提示:")
        logger.info(f"  進場: {target_date} 隔日 (09:00) 開盤以市價單放空")
        logger.info(f"  出場: {target_date} 隔日 (13:30) 收盤市價單回補")
        logger.info(f"  融券: 預期成本 0.02%-0.05%/日")
        logger.info(f"\n")

        return True

    except Exception as e:
        logger.error(f"❌ 生成推薦失敗: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="高勝率做空策略每日推薦清單生成器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
範例:
  python generate_daily_recommendation.py
  python generate_daily_recommendation.py --date 2025-12-26
        """
    )

    parser.add_argument(
        '--date',
        type=str,
        default=None,
        help='目標日期 (YYYY-MM-DD)，預設為前一個交易日'
    )

    args = parser.parse_args()
    success = main(args.date)
    exit(0 if success else 1)
