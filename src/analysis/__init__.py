"""分析模組 - 因子引擎、IC 分析、驗證"""

# Phase 5 Polars 引擎（主要使用）
from .factor_engine_polars import PolarsFactorEngine

# 舊版引擎（向後相容）
from .factor_engine import FactorEngine
from .ic_analysis import ICAnalyzer
from .factor_validator import FactorValidator

__all__ = ['PolarsFactorEngine', 'FactorEngine', 'ICAnalyzer', 'FactorValidator']
