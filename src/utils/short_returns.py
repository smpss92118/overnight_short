from typing import Optional

import numpy as np
import pandas as pd


def compute_short_returns(
    df: pd.DataFrame,
    transaction_cost_pct: float,
    limit_up_delay_enabled: bool = True,
) -> pd.DataFrame:
    """
    Compute T+1 short returns with limit-up delay and transaction costs.

    Returns a copy with columns:
      - short_return
      - short_delay_days
    """
    if 'short_return' in df.columns and 'short_delay_days' in df.columns:
        return df

    data = df.copy()
    data = data.sort_values(['sid', 'date']).reset_index(drop=True)

    short_returns = np.full(len(data), np.nan)
    delay_days = np.full(len(data), np.nan)

    cost_side = transaction_cost_pct / 2.0

    for _, idxs in data.groupby('sid', sort=False).groups.items():
        idxs = np.asarray(list(idxs))
        sub = data.loc[idxs]

        open_prices = sub['open'].to_numpy()
        close_prices = sub['close'].to_numpy()
        # 使用傳統漲停判斷是否需要延後回補
        is_limit_up = sub['is_limit_up_traditional'].fillna(False).to_numpy()

        n = len(sub)
        if n < 2:
            continue

        next_non_limit = np.empty(n, dtype=int)
        next_idx = -1
        for i in range(n - 1, -1, -1):
            if not is_limit_up[i]:
                next_idx = i
            next_non_limit[i] = next_idx

        for i in range(n - 1):
            entry_open = open_prices[i + 1]
            if not np.isfinite(entry_open) or entry_open <= 0:
                continue

            if limit_up_delay_enabled:
                cover_idx = next_non_limit[i + 1]
            else:
                cover_idx = i + 1

            if cover_idx < 0:
                continue

            cover_close = close_prices[cover_idx]
            if not np.isfinite(cover_close) or cover_close <= 0:
                continue

            entry_effective = entry_open * (1 - cost_side)
            cover_effective = cover_close * (1 + cost_side)
            ret = (entry_effective - cover_effective) / entry_open

            short_returns[idxs[i]] = ret
            delay_days[idxs[i]] = cover_idx - (i + 1)

    data['short_return'] = short_returns
    data['short_delay_days'] = delay_days
    return data
