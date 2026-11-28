WATCHLIST = {
    "ADS.DE": "Adidas",
    "AIR.DE": "Airbus",
    "ALV.DE": "Allianz",
    "BAS.DE": "BASF",
    "BAYN.DE": "Bayer",
    "BEI.DE": "Beiersdorf",
    "BMW.DE": "BMW",
    "BNR.DE": "Brenntag",
    "CBK.DE": "Commerzbank",
    "CON.DE": "Continental",
    "DTG.DE": "Daimler Truck",
    "DBK.DE": "Deutsche Bank",
    "DB1.DE": "Deutsche Börse",
    "DTE.DE": "Deutsche Telekom",
    "DHL.DE": "DHL Group",
    "EOAN.DE": "E.ON",
    "FRE.DE": "Fresenius",
    "FME.DE": "Fresenius Medical Care",
    "G1A.DE": "GEA Group",
    "HNR1.DE": "Hannover Rück",
    "HEI.DE": "Heidelberg Materials",
    "HEN3.DE": "Henkel",
    "HOT.DE": "Hochtief",
    "IFX.DE": "Infineon",
    "MBG.DE": "Mercedes-Benz",
    "MRK.DE": "Merck",
    "MTX.DE": "MTU Aero Engines",
    "MUV2.DE": "Munich Re",
    "QIA.DE": "Qiagen",
    "RHM.DE": "Rheinmetall",
    "RWE.DE": "RWE",
    "SAP.DE": "SAP",
    "G24.DE": "Scout24",
    "SIE.DE": "Siemens",
    "ENR.DE": "Siemens Energy",
    "SHL.DE": "Siemens Healthineers",
    "SY1.DE": "Symrise",
    "VOW3.DE": "Volkswagen",
    "VNA.DE": "Vonovia",
    "ZAL.DE": "Zalando",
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

# Intraday market data
INTRADAY_VOLUME_WINDOW = 30
# Minimum number of valid historical comparison days.
MIN_INTRADAY_VOLUME_DAYS = 20
# Safety buffer for potentially delayed market data.
DATA_DELAY_MINUTES = 15