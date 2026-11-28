# Minimum holding period and exit confirmation.
MIN_HOLD_SESSIONS = 5
SELL_CONFIRM_SESSIONS = 3

# Entry requirements.
BUY_MIN_OUTLOOK = 65
BUY_MAX_RISK = 60

# Fundamental deterioration.
THESIS_MIN_OUTLOOK = 40
THESIS_MAX_IMPACT = -30
THESIS_DROP_POINTS = 25
THESIS_WEAK_OUTLOOK = 45

# Emergency exit requirements.
EMERGENCY_RISK = 90
EMERGENCY_OUTLOOK = 25
EMERGENCY_IMPACT = -70

# Persistent technical deterioration.
TECHNICAL_LOSS_PCT = -8
TREND_20_LIMIT = -8

# Continue monitoring companies after an event.
FOLLOW_UP_SESSIONS = 20

# Optional hard stop, e.g. 25 for a 25% loss.
# Disabled by default.
HARD_STOP_PCT = None