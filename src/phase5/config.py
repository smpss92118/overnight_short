import yaml
from dataclasses import dataclass
from pathlib import Path
from typing import List


@dataclass(frozen=True)
class Phase5Config:
    data_dir: Path
    disposition_dir: Path
    lookback_calendar_days: int
    sid_regex: str
    disposition_filter_enabled: bool
    factor_names: List[str]
    train_window_days: int
    min_ic_samples: int
    use_absolute_ic: bool
    factor_cache_dir: Path
    factor_cache_lookback_days: int
    bottom_percentile: float
    min_turnover_millions: float
    exclude_limit_up: bool
    max_portfolio_value: float
    shares_per_position: int
    results_dir: Path
    report_encoding: str


def load_phase5_config(project_root: Path, config_path: Path = None) -> Phase5Config:
    resolved_path = config_path or (project_root / "config" / "phase5_runtime.yaml")
    with open(resolved_path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    phase5 = raw.get("phase5", {})
    data_cfg = phase5.get("data", {})
    universe_cfg = phase5.get("universe", {})
    disposition_cfg = phase5.get("disposition_filter", {})
    factors_cfg = phase5.get("factors", {})
    ic_cfg = phase5.get("ic_weighting", {})
    cache_cfg = phase5.get("factor_cache", {})
    signals_cfg = phase5.get("signals", {})
    portfolio_cfg = phase5.get("portfolio", {})
    output_cfg = phase5.get("output", {})

    return Phase5Config(
        data_dir=Path(data_cfg.get("data_dir", ".")),
        disposition_dir=Path(data_cfg.get("disposition_dir", ".")),
        lookback_calendar_days=int(data_cfg.get("lookback_calendar_days", 270)),
        sid_regex=str(universe_cfg.get("sid_regex", "^[1-9][0-9]{3}$")),
        disposition_filter_enabled=bool(disposition_cfg.get("enabled", True)),
        factor_names=list(factors_cfg.get("names", [])),
        train_window_days=int(ic_cfg.get("train_window_days", 180)),
        min_ic_samples=int(ic_cfg.get("min_ic_samples", 30)),
        use_absolute_ic=bool(ic_cfg.get("use_absolute_ic", True)),
        factor_cache_dir=Path(cache_cfg.get("cache_dir", "logs/factor_cache")),
        factor_cache_lookback_days=int(cache_cfg.get("lookback_trading_days", 60)),
        bottom_percentile=float(signals_cfg.get("bottom_percentile", 20)),
        min_turnover_millions=float(signals_cfg.get("min_turnover_millions", 10)),
        exclude_limit_up=bool(signals_cfg.get("exclude_limit_up", True)),
        max_portfolio_value=float(portfolio_cfg.get("max_portfolio_value", 500000)),
        shares_per_position=int(portfolio_cfg.get("shares_per_position", 1000)),
        results_dir=Path(output_cfg.get("results_dir", "logs/daily_signals")),
        report_encoding=str(output_cfg.get("report_encoding", "utf-8")),
    )
