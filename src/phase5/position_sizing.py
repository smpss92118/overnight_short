from typing import Any, Dict, List, Tuple

from phase5.config import Phase5Config

Candidate = Tuple[Any, str, float, float]


def allocate_positions(
    candidates: List[Candidate],
    config: Phase5Config,
    use_total_capital: bool,
) -> Tuple[List[Dict[str, Any]], float | None]:
    allocations: List[Dict[str, Any]] = []
    if not candidates:
        return allocations, None

    if use_total_capital:
        costs = [c[3] for c in candidates]
        prefix_max = []
        current_max = 0.0
        for cost in costs:
            current_max = max(current_max, cost)
            prefix_max.append(current_max)

        selected_count = 0
        for k in range(len(costs), 0, -1):
            budget = config.max_portfolio_value / k
            if prefix_max[k - 1] <= budget:
                selected_count = k
                break

        if selected_count == 0:
            return [], None

        selected = candidates[:selected_count]
        budget_per_signal = config.max_portfolio_value / selected_count
        min_lot_cost = min(c[3] for c in selected)
        position_cap = min(config.max_position_value, config.max_portfolio_value)

        for row, sid, price, lot_cost in selected:
            max_lots = int(position_cap / lot_cost)
            base_lots = int(budget_per_signal / lot_cost)
            if base_lots < 1:
                continue
            base_lots = min(base_lots, max_lots)
            allocations.append({
                'row': row,
                'sid': sid,
                'price': price,
                'lot_cost': lot_cost,
                'max_lots': max_lots,
                'lots': base_lots,
            })

        total_base_cost = sum(a['lots'] * a['lot_cost'] for a in allocations)
        remaining_budget = config.max_portfolio_value - total_base_cost

        if remaining_budget >= min_lot_cost:
            made_purchase = True
            while made_purchase:
                made_purchase = False
                for allocation in allocations:
                    if allocation['lots'] >= allocation['max_lots']:
                        continue
                    if remaining_budget < allocation['lot_cost']:
                        continue
                    allocation['lots'] += 1
                    remaining_budget -= allocation['lot_cost']
                    made_purchase = True

        return allocations, budget_per_signal

    position_cap = config.max_position_value
    for row, sid, price, lot_cost in candidates:
        max_lots = int(position_cap / lot_cost)
        if max_lots < 1:
            continue
        allocations.append({
            'row': row,
            'sid': sid,
            'price': price,
            'lot_cost': lot_cost,
            'max_lots': max_lots,
            'lots': max_lots,
        })

    return allocations, None
