"""Market V2 proposals plus the existing critical adverse headline guard."""
from configs.preferred_strategy import SOURCES, STRATEGY_ID
from core.decision_ai_v2 import decide
from core.critical_events import apply_events


def preferred_decision(ticker, at, forecasts, quality, *, in_position, events=()):
    base = decide(ticker, at, forecasts, quality, in_position=in_position,
                  enabled_sources=SOURCES)
    out = apply_events(base, list(events), in_position=in_position, mode='guard')
    return {**out, 'strategy_id': STRATEGY_ID}
