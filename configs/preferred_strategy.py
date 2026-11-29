"""Selected demo/research policy; tuned on the previously inspected holdout."""
STRATEGY_ID = 'market_v2_guard_adaptive_12_0'
SOURCES = ('market',)
EXIT_POLICY = 'adaptive'
HARD_STOP_PCT = 12.0
GRACE_SESSIONS = 0
COST_BPS = 10.0


def settings():
    from configs import profit_protection, trading
    return dict(strategy_id=STRATEGY_ID, sources=list(SOURCES), news_guard=True,
                exit_policy=EXIT_POLICY, hard_stop_pct=HARD_STOP_PCT,
                grace_sessions=GRACE_SESSIONS, cost_bps_per_side=COST_BPS,
                min_hold_sessions=trading.MIN_HOLD_SESSIONS,
                activation_pct=profit_protection.V2_ACTIVATION_PCT,
                trail_distance_pct=profit_protection.V2_TRAIL_DISTANCE_PCT,
                renewal_max_loss_pct=profit_protection.V2_RENEWAL_MAX_LOSS_PCT,
                confirm_sessions=profit_protection.CONFIRM_SESSIONS,
                independently_validated=False)
