#!/usr/bin/env python3
"""
Phase 5 Daily Signal Pipeline

Usage:
  python src/pipeline/phase5_daily_signal.py
  python src/pipeline/phase5_daily_signal.py --date 2026-01-02
"""

import argparse
import logging
from datetime import datetime
from pathlib import Path
import sys

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from phase5 import load_phase5_config, Phase5SignalEngine


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 5 daily signal pipeline")
    parser.add_argument('--date', type=str, help='Target date (YYYY-MM-DD), default: today')
    parser.add_argument('--config', type=str, help='Path to phase5 runtime config YAML')
    args = parser.parse_args()

    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d")
        except ValueError:
            logger.error("Invalid date format: %s", args.date)
            return 1
    else:
        target_date = datetime.now()

    config_path = Path(args.config) if args.config else None
    config = load_phase5_config(project_root, config_path=config_path)

    engine = Phase5SignalEngine(project_root, config)
    engine.run(target_date)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
