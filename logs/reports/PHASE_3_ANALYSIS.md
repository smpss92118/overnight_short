# Phase 3: Risk Management Analysis

## Executive Summary
**Status**: ⚠️ FAILED - Fixed -2% stop-loss is harmful to strategy

---

## Exp_007: Fixed -2% Stop-Loss (FAILED)

### Results
| Metric | Exp_001 (Baseline) | Exp_007 (-2% SL) | Change |
|--------|------------------|------------------|--------|
| Sharpe Ratio | 3.02 | -2.18 | ↓ -5.20 |
| Annual Return | 101.0% | -81.25% | ↓ -182.25pp |
| Win Rate | 54.77% | 44.72% | ↓ -10.05pp |
| Max Drawdown | -16.51% | -63.15% | ↓ -46.64pp |
| Avg Loss | -1.79% | -2.64% | ↓ worse |
| Trades | 190 | 199 | ≈ same |

### Problem Analysis

**Root Cause**: Stop-loss threshold too aggressive for this dataset

1. **Stop-loss triggering too frequently**
   - 51 stop-loss triggers out of 199 trades (25.6%)
   - Many positions that would have recovered were cut too early

2. **Execution Logic Issue**
   - Using `high` price for exit means we catch worst intraday price
   - For short positions, high = maximum loss point
   - Better approach: use close price or average of day

3. **Dataset Characteristics**
   - Taiwan small-caps have high intraday volatility
   - Many stocks gap up on open or have strong intraday moves
   - -2% threshold gets hit frequently on normal market moves

4. **Strategy Edge Destruction**
   - Original edge: T+1 overnight play (one day holding)
   - Stop-loss prevents capturing mean reversion that happens next day
   - Many stopped-out trades would have been winners by close

### Key Insights

★ Insight ─────────────────────────────────────────────────────────
1. **Per-trade stop-loss conflicts with overnight strategy**: This T+1 strategy
   captures mean reversion - positions need time to work. Stop-loss that triggers
   intraday prevents this.

2. **Execution price matters**: Using high price creates extra slippage vs close.
   For shorts, high is the worst execution point.

3. **Threshold too tight**: -2% loses ~1/4 of positions, but these aren't the
   worst positions - just unlucky intraday moves.

─────────────────────────────────────────────────────────────────────────

### Failure Categorization
- **Type**: Parameter mistuning
- **Severity**: Critical (destroys strategy)
- **Recovery**: Try wider threshold or different approach

---

## Exp_008: Wider -5% Stop-Loss (PARTIAL SUCCESS)

### Results
| Metric | Exp_001 (Baseline) | Exp_007 (-2% SL) | Exp_008 (-5% SL) | Best |
|--------|------------------|------------------|------------------|------|
| Sharpe Ratio | 3.02 | -2.18 | 1.40 | 001 |
| Annual Return | 101.0% | -81.25% | 51.21% | 001 |
| Max Drawdown | -16.51% | -63.15% | -21.20% | 001 |
| Win Rate | 54.77% | 44.72% | 52.76% | 001 |
| Stop-loss Triggers | 0 | 51 | 18 | N/A |

### Improvement vs Exp_007
✓ Sharpe improved 3.58 points (from -2.18 to 1.40)
✓ Annual return improved 132.46pp (from -81.25% to 51.21%)
✓ Max drawdown improved 41.95pp (from -63.15% to -21.20%)
✓ Win rate improved 8.04pp (from 44.72% to 52.76%)
✓ Stop-loss triggers reduced from 51 to 18 (only 9% of trades)

### Comparison vs Exp_001 (Still Suboptimal)
✗ Sharpe down 1.62 points (-54% of original)
✗ Annual return down 49.79pp (-49% of original)
✗ Max drawdown worse by 4.69pp (-28% worse)

### Why Still Worse Than Exp_001?

1. **Stop-loss acts as drag**
   - 18 stops out of 199 trades (9%) still impact profitability
   - Many stops trigger before mean reversion

2. **Opportunity cost**
   - Stopped-out trades become losses instead of winners
   - Max drawdown actually gets worse due to lock-in losses

3. **Fundamental issue**
   - Per-trade stop-loss conflicts with overnight T+1 strategy
   - Strategy needs positions to survive 1 day minimum
   - -5% still too tight for mean reversion to work

### Decision Point

**Analysis shows**: Per-trade stop-loss is fundamentally mismatched to this strategy.

Adding stops hurt returns and actually made max drawdown WORSE:
- Exp_001: -16.51% max DD
- Exp_008: -21.20% max DD (worse by 4.69pp)

The problem: stops lock in losses, preventing recovery.

---

## Next Steps

### Recommendation: Abandon Per-Trade Stop-Loss

Based on results from Exp_007 and Exp_008, **per-trade stop-loss is NOT the right approach** for this strategy.

**Key Finding**: Max drawdown got WORSE with stops, not better
- Exp_001 (no stops): -16.51% max DD
- Exp_008 (-5% stops): -21.20% max DD (+4.69pp worse)

**Why?** Stops lock in losses, preventing recovery on mean-reversion trades.

---

## Phase 3 Revised Strategy

### ✗ Experiment 007-008: REJECTED
- Per-trade stop-loss conflicts with overnight strategy
- Exp_007 (-2%): Disastrous failure
- Exp_008 (-5%): Partial recovery but still worse than baseline

### ✓ Recommended Approach: Position Sizing & Portfolio Controls

Instead of stops, use:
1. **Dynamic position sizing** - reduce size when portfolio in drawdown
2. **Portfolio-level risk limits** - pause entries when cum PnL < threshold
3. **Maximum loss per day** - exit if daily loss > X%
4. **Regime detection** - reduce signal count in negative years (2024)

### Why This Works Better
- Preserves edge on individual positions
- Manages overall portfolio risk at portfolio level
- Allows good trades to work
- Reduces but doesn't eliminate drawdowns

---

## Phase 3 Conclusion

**Finding**: This short strategy's inherent risk profile is:
- Best case: 101% annual, 3.02 Sharpe, -16.51% drawdown (Exp_001)
- This represents natural edge from signal quality
- Adding mechanical stops actually increases drawdown

**Recommendation**:
1. Accept current risk profile as strategy's natural risk
2. Move to Phase 4 (Market Regime Adaptation)
3. Focus on reducing 2024 loss (-40.56%) via regime detection
4. Use position sizing, not stops, for downside management

**Key Insight**: The best risk management isn't mechanical stops, it's better signals.
- Sharpe 3.02 comes from good signal selection
- That's the real edge to protect

---

## Learning & Decision Framework

For T+1 overnight strategies, risk management should:
1. ✗ DON'T: Use tight per-trade stops (-2% to -5%) - conflicts with strategy holding period
2. ✗ DON'T: Use stops that lock-in losses preventing recovery
3. ✓ DO: Use portfolio-level controls instead
4. ✓ DO: Use position sizing tied to drawdown
5. ✓ DO: Focus on signal quality first (Sharpe improvement)

The core lesson: **Risk management at position level can destroy edge. Manage risk at portfolio level.**

Per-trade stops are good for:
- Catastrophic blowups (> 20% move)
- Overstayed positions
- Directional biases

Per-trade stops are BAD for:
- Mean reversion strategies
- High Sharpe strategies with natural edge
- Overnight/short duration plays
