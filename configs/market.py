WATCHLIST = {
    "SAP.DE": "SAP",
    "ENR.DE": "Siemens Energy",
    "SIE.DE": "Siemens",
    "RHM.DE": "Rheinmetall",
    "BAYN.DE": "Bayer",
    "BMW.DE": "BMW",
    "VOW3.DE": "Volkswagen",
    "DBK.DE": "Deutsche Bank",
}

BENCHMARK = "^GDAXI"

# Data collection
HISTORY_PERIOD = "2y"
SCAN_INTERVAL = 900

# Statistical lookback windows
VOLUME_WINDOW = 30
VOLATILITY_WINDOW = 60
Z_SCORE_WINDOW = 60

# Trend analysis windows
MA_SHORT_WINDOW = 20
MA_MEDIUM_WINDOW = 50
MA_LONG_WINDOW = 200

# Anomaly thresholds
DAILY_RETURN_THRESHOLD = 3.0
RELATIVE_RETURN_THRESHOLD = 2.5
VOLUME_RATIO_THRESHOLD = 2.0
Z_SCORE_THRESHOLD = 2.5

# Anomaly score weighting
ANOMALY_PEAK_WEIGHT = 0.6


# Market assessment
MOMENTUM_WINDOW = 3
DRAWDOWN_WINDOW = 60

# Score normalization in percentage points
MOMENTUM_SCORE_SCALE = 5.0

# Stabilization weights
RECOVERY_WEIGHT = 0.30
MOMENTUM_WEIGHT = 0.40
RELATIVE_MOMENTUM_WEIGHT = 0.30