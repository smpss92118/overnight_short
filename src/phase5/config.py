import yaml
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional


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
    ic_top_n: int
    ic_min_abs: float
    factor_cache_dir: Path
    factor_cache_lookback_days: int
    transaction_cost_pct: float
    limit_up_pct: float  # 日內漲停門檻（過濾訊號用）
    traditional_limit_up_pct: float  # 傳統漲停門檻（回測延後回補用）
    limit_up_delay_enabled: bool
    ic_target: str
    ic_update_frequency_days: int
    bottom_percentile: float
    signal_side: str
    min_turnover_millions: float
    exclude_limit_up: bool
    selected_rank_pct_min: Optional[float]
    selected_rank_pct_max: Optional[float]
    delay_risk_filters: List[Dict[str, Any]]
    score_adjustments: List[Dict[str, Any]]
    max_portfolio_value: float
    max_position_value: float
    shares_per_position: int
    capital_mode: str
    allocation_mode: str
    allocation_sort: str
    max_positions: Optional[int]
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
    execution_cfg = phase5.get("execution", {})
    signal_cfg = phase5.get("signal_direction", {})
    signals_cfg = phase5.get("signals", {})
    scoring_cfg = phase5.get("scoring", {})
    portfolio_cfg = phase5.get("portfolio", {})
    output_cfg = phase5.get("output", {})

    selected_rank_pct_min = signals_cfg.get("selected_rank_pct_min", None)
    selected_rank_pct_max = signals_cfg.get("selected_rank_pct_max", None)
    delay_risk_filters = list(signals_cfg.get("delay_risk_filters", []))
    score_adjustments = list(scoring_cfg.get("score_adjustments", []))
    max_portfolio_value = float(portfolio_cfg.get("max_portfolio_value", 500000))
    max_position_value = float(portfolio_cfg.get("max_position_value", max_portfolio_value))
    capital_mode = str(portfolio_cfg.get("capital_mode", "total_capital"))
    allocation_mode = str(portfolio_cfg.get("allocation_mode", "equal_budget_greedy"))
    allocation_sort = str(portfolio_cfg.get("allocation_sort", "desc")).lower()
    max_positions = portfolio_cfg.get("max_positions", None)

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
        ic_top_n=int(ic_cfg.get("top_n", 0)),
        ic_min_abs=float(ic_cfg.get("min_abs", 0.0)),
        factor_cache_dir=Path(cache_cfg.get("cache_dir", "logs/factor_cache")),
        factor_cache_lookback_days=int(cache_cfg.get("lookback_trading_days", 60)),
        transaction_cost_pct=float(execution_cfg.get("transaction_cost_pct", 0.0)),
        limit_up_pct=float(execution_cfg.get("limit_up_pct", 0.09)),
        traditional_limit_up_pct=float(execution_cfg.get("traditional_limit_up_pct", 0.097)),
        limit_up_delay_enabled=bool(execution_cfg.get("limit_up_delay_enabled", True)),
        ic_target=str(ic_cfg.get("target", "next_return")),
        ic_update_frequency_days=int(ic_cfg.get("update_frequency_days", 1)),
        bottom_percentile=float(signals_cfg.get("bottom_percentile", 20)),
        signal_side=str(signal_cfg.get("side", "bottom")),
        min_turnover_millions=float(signals_cfg.get("min_turnover_millions", 10)),
        exclude_limit_up=bool(signals_cfg.get("exclude_limit_up", True)),
        selected_rank_pct_min=(
            None if selected_rank_pct_min is None else float(selected_rank_pct_min)
        ),
        selected_rank_pct_max=(
            None if selected_rank_pct_max is None else float(selected_rank_pct_max)
        ),
        delay_risk_filters=delay_risk_filters,
        score_adjustments=score_adjustments,
        max_portfolio_value=max_portfolio_value,
        max_position_value=max_position_value,
        shares_per_position=int(portfolio_cfg.get("shares_per_position", 1000)),
        capital_mode=capital_mode,
        allocation_mode=allocation_mode,
        allocation_sort=allocation_sort,
        max_positions=(None if max_positions in (None, "", "null") else int(max_positions)),
        results_dir=Path(output_cfg.get("results_dir", "logs/daily_signals")),
        report_encoding=str(output_cfg.get("report_encoding", "utf-8")),
    )
