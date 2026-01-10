#!/usr/bin/env python3
"""
Phase 5 回測入口

Usage:
  python src/pipeline/phase5_backtest.py --start-date 2025-01-02 --end-date 2025-12-31
"""

import argparse
import logging
from datetime import datetime
from pathlib import Path
import sys

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from phase5 import load_phase5_config
from phase5.backtest import Phase5Backtester


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 5 backtest runner")
    parser.add_argument('--start-date', required=True, help='Start date (YYYY-MM-DD)')
    parser.add_argument('--end-date', required=True, help='End date (YYYY-MM-DD)')
    parser.add_argument('--config', type=str, help='Path to phase5 runtime config YAML')
    args = parser.parse_args()

    try:
        start_date = datetime.strptime(args.start_date, '%Y-%m-%d')
        end_date = datetime.strptime(args.end_date, '%Y-%m-%d')
    except ValueError:
        logger.error("Invalid date format; use YYYY-MM-DD")
        return 1

    if end_date <= start_date:
        logger.error("End date must be after start date")
        return 1

    config_path = Path(args.config) if args.config else None
    config = load_phase5_config(project_root, config_path=config_path)

    backtester = Phase5Backtester(project_root, config)
    backtester.run(start_date, end_date)

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
