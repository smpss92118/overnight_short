"""
成本模型 - 計算交易成本（佣金、稅費、滑點）
"""
from dataclasses import dataclass
from typing import Union
import logging

logger = logging.getLogger(__name__)


@dataclass
class CostModel:
    """
    交易成本模型

    Parameters:
        commission_entry_pct: 進場佣金比例（default: 0.001 = 0.1%）
        commission_exit_pct: 出場佣金比例（default: 0.001 = 0.1%）
        tax_pct: 交易稅（default: 0，台灣做空不收交易稅）
        slippage_pct: 滑點（default: 0）
    """

    commission_entry_pct: float = 0.001  # 0.1%
    commission_exit_pct: float = 0.001  # 0.1%
    tax_pct: float = 0.0  # 台灣做空無交易稅
    slippage_pct: float = 0.0  # 預設無滑點，可根據需要調整

    def __post_init__(self):
        """驗證參數"""
        if self.commission_entry_pct < 0 or self.commission_entry_pct > 0.05:
            raise ValueError("commission_entry_pct should be between 0 and 5%")
        if self.commission_exit_pct < 0 or self.commission_exit_pct > 0.05:
            raise ValueError("commission_exit_pct should be between 0 and 5%")
        if self.tax_pct < 0 or self.tax_pct > 0.05:
            raise ValueError("tax_pct should be between 0 and 5%")
        if self.slippage_pct < 0 or self.slippage_pct > 0.05:
            raise ValueError("slippage_pct should be between 0 and 5%")

    def get_total_cost_pct(self) -> float:
        """
        獲取總成本比例（進出來回）

        Returns:
            float: 總成本比例
        """
        return self.commission_entry_pct + self.commission_exit_pct + self.tax_pct * 2 + self.slippage_pct * 2

    def apply_entry_cost(self, price: float) -> tuple[float, float]:
        """
        計算進場實際成交價

        Args:
            price: 標的價格

        Returns:
            (actual_entry_price, cost_amount)
        """
        entry_cost = price * (self.commission_entry_pct + self.slippage_pct)
        actual_price = price + entry_cost
        return actual_price, entry_cost

    def apply_exit_cost(self, price: float) -> tuple[float, float]:
        """
        計算出場實際成交價

        Args:
            price: 標的價格

        Returns:
            (actual_exit_price, cost_amount)
        """
        exit_cost = price * (self.commission_exit_pct + self.tax_pct + self.slippage_pct)
        actual_price = price - exit_cost
        return actual_price, exit_cost

    def calculate_pnl(self, entry_price: float, exit_price: float, position_size: float = 1) -> dict:
        """
        計算交易損益（考慮成本）

        Args:
            entry_price: 進場價格
            exit_price: 出場價格
            position_size: 部位大小（default: 1 張）

        Returns:
            dict with 'gross_pnl_pct', 'cost_pct', 'net_pnl_pct'
        """
        # 毛利潤（不含成本）
        gross_pnl_pct = (entry_price - exit_price) / exit_price

        # 總成本
        cost_pct = self.get_total_cost_pct()

        # 淨利潤
        net_pnl_pct = gross_pnl_pct - cost_pct

        return {
            'gross_pnl_pct': gross_pnl_pct,
            'cost_pct': cost_pct,
            'net_pnl_pct': net_pnl_pct,
        }

    def create_sensitivity_sweep(self, cost_multipliers: list = None) -> dict:
        """
        創建成本敏感度測試配置

        Args:
            cost_multipliers: 成本倍數列表 (default: [0.5, 1.0, 1.5, 2.0, 3.0])

        Returns:
            dict of CostModel instances with different costs
        """
        if cost_multipliers is None:
            cost_multipliers = [0.5, 1.0, 1.5, 2.0, 3.0]

        sweep = {}
        for multiplier in cost_multipliers:
            cost_model = CostModel(
                commission_entry_pct=self.commission_entry_pct * multiplier,
                commission_exit_pct=self.commission_exit_pct * multiplier,
                tax_pct=self.tax_pct * multiplier,
                slippage_pct=self.slippage_pct * multiplier,
            )
            sweep[f"{multiplier}x"] = cost_model

        return sweep

    def __str__(self):
        return (
            f"CostModel(commission_entry={self.commission_entry_pct*100:.2f}%, "
            f"commission_exit={self.commission_exit_pct*100:.2f}%, "
            f"tax={self.tax_pct*100:.2f}%, slippage={self.slippage_pct*100:.2f}%, "
            f"total={self.get_total_cost_pct()*100:.2f}%)"
        )


def create_default_cost_model() -> CostModel:
    """
    創建預設成本模型（0.2% 總成本）

    Returns:
        CostModel with 0.1% entry + 0.1% exit
    """
    return CostModel(commission_entry_pct=0.001, commission_exit_pct=0.001, tax_pct=0.0, slippage_pct=0.0)
