"""Research-only position management. All observations are completed daily closes."""
from dataclasses import dataclass
from math import isfinite
from configs import profit_protection as cfg
from core.profit_protection import review_profit
from demo.backtest_exit_policy import entry_plan
from core.decision_policy_v3 import VARIANTS

POLICIES = ('trailing', 'risk', 'renewal', 'adaptive')

@dataclass
class PositionReview:
    entry_price: float
    entry_index: int
    plan: dict
    peak: float | None = None
    stop: float | None = None
    streak: int = 0
    last_review: int | None = None
    renewals: int = 0
    target_hit: bool = False
    pending_exit: str | None = None
    exit_order: dict | None = None


def make_plan(decision, close, index):
    plan = entry_plan(decision, close, index)
    # Directional (non-event) entries have no explicit event horizon.
    return plan or {'horizon':20, 'expires_index':index+20,
                    'target_close':None, 'target_hit':False}


def positive_thesis(decision):
    """A BUY proposal may be returned as HOLD because the position already exists."""
    if not decision or decision.get('decision_source') in (None, 'conflict'):
        return False
    primary = decision.get('primary_sources') or []
    signals = decision.get('signals', {})
    if not primary or any(signals.get(s, {}).get('signal') != 'BUY' for s in primary):
        return False
    if any(s.get('risk_flags') or s.get('event_conflict') for s in signals.values()):
        return False
    return decision.get('action') in ('HOLD','BUY')


def review_position(state, close, index, decision, policy, *,
                    hard_stop_pct=cfg.V2_HARD_STOP_PCT, grace_sessions=cfg.V2_GRACE_SESSIONS,
                    min_hold=5, activation_pct=cfg.V2_ACTIVATION_PCT,
                    trail_distance_pct=cfg.V2_TRAIL_DISTANCE_PCT,
                    renewal_max_loss_pct=cfg.V2_RENEWAL_MAX_LOSS_PCT,
                    decision_variant="v2", cost_bps=cfg.V2_COST_BPS_PER_SIDE):
    """Return exit reason or None; state changes persist until the order executes.

    A confirmed exit is not canceled by a missing opening price.
    No old news is converted into a fresh adverse report.
    """
    if (policy not in POLICIES or not 0 < hard_stop_pct < 100
            or grace_sessions < 0 or min_hold < 0 or not 0 < activation_pct < 100
            or not cfg.NEWS_TRAIL_DISTANCE_PCT <= trail_distance_pct < 100
            or (renewal_max_loss_pct is not None and not 0 <= renewal_max_loss_pct < 100)):
        raise ValueError('Invalid policy parameters')
    if decision_variant not in VARIANTS or not 0 <= cost_bps < 10000:
        raise ValueError('Invalid decision policy or costs')
    early_exit = decision_variant in ('exit','combined')
    if state.pending_exit:
        return state.pending_exit
    if decision and decision.get('action') == 'SELL':
        return 'ml_sell'
    if close is None:
        return None
    if not isfinite(close) or close <= 0:
        raise ValueError('Invalid close')
    target = state.plan.get('target_close')
    if target is not None and close >= target:
        state.target_hit = True
    # A hard close-based loss cap overrides any positive thesis and minimum hold.
    if policy in ('risk','adaptive') and close <= state.entry_price * (1-hard_stop_pct/100) + 1e-10:
        return 'hard_loss_limit'
    # An achieved price target can justify SELL even during a rising market.
    # This is a distinct, optional research policy, not a price-decline forecast.
    fee=cost_bps/10000
    breakeven=state.entry_price*(1+fee)/(1-fee)
    if (early_exit and policy=='adaptive' and target is not None
            and close+1e-10>=target and close+1e-10>=breakeven):
        return 'v3_target_reached'
    if policy in ('trailing','adaptive'):
        # V2 activation / trailing distance / two closes. An event
        # target can arm earlier, but only when the position is actually in profit.
        # The seeded stop is intentionally not a guaranteed breakeven price.
        if state.target_hit and close > state.entry_price and state.stop is None:
            state.stop = max(close, state.peak or state.entry_price) * (1-trail_distance_pct/100)
        result = review_profit(state.entry_price, close, peak=state.peak,
                               stop=state.stop, streak=state.streak,
                               consecutive=state.last_review == index-1,
                               activation_pct=activation_pct, trail_distance_pct=trail_distance_pct,
                               minimum_stop=(breakeven if early_exit and
                                   max(state.entry_price,close,state.peak or state.entry_price)>=state.entry_price*(1+activation_pct/100)-1e-10 else None))
        state.peak, state.stop, state.streak = result['peak'], result['stop'], result['streak']
        state.last_review = index
        if result['triggered'] and index-state.entry_index+1 >= min_hold:
            return 'confirmed_trailing_stop'
    if policy in ('renewal','adaptive') and index >= state.plan['expires_index']:
        # Renewal is measured against the original executed entry, not a reset
        # reference price. A recovery forecast alone cannot extend a deep loss.
        acceptable_loss = (renewal_max_loss_pct is None or
                           close + 1e-10 >= state.entry_price * (1-renewal_max_loss_pct/100))
        if acceptable_loss and positive_thesis(decision):
            state.plan = make_plan(decision, close, index)
            state.renewals += 1
            # Existing stop is never reset or loosened on renewal.
        elif index >= state.plan['expires_index'] + grace_sessions:
            return 'thesis_expired_without_renewal'
    return None
