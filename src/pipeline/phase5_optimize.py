#!/usr/bin/env python3
"""
Phase 5 參數搜尋入口

Usage:
  python src/pipeline/phase5_optimize.py --config config/phase5_optimize.yaml
"""

import argparse
import logging
from pathlib import Path
import sys

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from phase5 import load_phase5_config, load_phase5_optimize_config
from phase5.optimize import Phase5Optimizer


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 5 parameter optimizer")
    parser.add_argument('--config', type=str, help='Path to optimization config YAML')
    parser.add_argument('--runtime-config', type=str, help='Path to phase5 runtime config YAML')
    args = parser.parse_args()

    config_path = Path(args.config) if args.config else None
    runtime_path = Path(args.runtime_config) if args.runtime_config else None

    base_config = load_phase5_config(project_root, config_path=runtime_path)
    opt_config = load_phase5_optimize_config(project_root, config_path=config_path)

    optimizer = Phase5Optimizer(project_root, base_config, opt_config)
    report = optimizer.run()

    logger.info("Optimization completed: %s", report.get("report_path"))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
