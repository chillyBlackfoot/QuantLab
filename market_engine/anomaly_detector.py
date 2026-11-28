from statistics import mean
from configs.market import ANOMALY_PEAK_WEIGHT
from core.models.market_bar import MarketBar

from market_engine.indicators import (
    daily_return,
    relative_return,
    volume_ratio,
    historical_volatility,
    z_score,
    moving_average
)

from configs.market import (
    DAILY_RETURN_THRESHOLD,
    RELATIVE_RETURN_THRESHOLD,
    VOLUME_RATIO_THRESHOLD,
    Z_SCORE_THRESHOLD,

    VOLUME_WINDOW,
    VOLATILITY_WINDOW,
    Z_SCORE_WINDOW,

    MA_SHORT_WINDOW,
    MA_MEDIUM_WINDOW,
    MA_LONG_WINDOW
)


# NORMALIZATION
# Converts different indicators to a scale from 0 to 100.
# Threshold = 50 points, double threshold = 100 points.
def normalize_score(value: float, threshold: float) -> float:

    if threshold <= 0:
        raise ValueError("Threshold must be positive")

    return min(100.0, abs(value) / threshold * 50)

# Combines individual anomaly scores.
def aggregate_scores(scores: dict[str, float]) -> dict[str, float]:

    # Prevent calculations without available indicators.
    if not scores:
        raise ValueError("No anomaly scores available")

    # Ensure valid weighting.
    if not 0 <= ANOMALY_PEAK_WEIGHT <= 1:
        raise ValueError("Peak weight must be between 0 and 1")

    # Highest individual anomaly score.
    max_score = max(scores.values())

    # Average of all available scores.
    mean_score = mean(scores.values())

    # Weighted combination of maximum and average.
    hybrid_score = (
        ANOMALY_PEAK_WEIGHT * max_score
        + (1 - ANOMALY_PEAK_WEIGHT) * mean_score
    )

    return {
        "max": round(max_score, 2),
        "mean": round(mean_score, 2),
        "hybrid": round(hybrid_score, 2)
    }

# ANOMALY DETECTION
# Calculates market indicators and checks for unusual movements.
def detect_anomaly(
        bars: list[MarketBar],
        benchmark_bars: list[MarketBar],
        latest_bar_complete: bool = False,
        volume_ratio_override: float | None = None) -> dict:

    # Minimum data required for daily returns.
    if len(bars) < 2 or len(benchmark_bars) < 2:
        raise ValueError("Insufficient market data")

    # Volume ratio threshold must be above normal volume.
    if VOLUME_RATIO_THRESHOLD <= 1:
        raise ValueError("Volume threshold must exceed 1")

    # -----------------------------------------
    # 1. MARKET PERFORMANCE
    # -----------------------------------------

    # Daily percentage change of stock and benchmark.
    daily = daily_return(bars)
    benchmark = daily_return(benchmark_bars)

    # Stock performance relative to the DAX.
    relative = relative_return(bars, benchmark_bars)

    # -----------------------------------------
    # 2. TRADING VOLUME
    # -----------------------------------------

    # Current volume compared to historical average.
    # Prefer comparable intraday volume when available.
    if volume_ratio_override is not None:

        volume = volume_ratio_override

    else:

        # Otherwise use the existing daily volume calculation.
        volume = volume_ratio(
            bars,
            VOLUME_WINDOW,
            latest_bar_complete
        )

    # -----------------------------------------
    # 3. STATISTICAL ANALYSIS
    # -----------------------------------------

    # Historical daily price volatility.
    volatility = historical_volatility(
        bars,
        VOLATILITY_WINDOW
    )

    # Statistical deviation from historical returns.
    z = z_score(
        bars,
        Z_SCORE_WINDOW
    )

    # -----------------------------------------
    # 4. TREND ANALYSIS
    # -----------------------------------------

    # Short-term, medium-term and long-term averages.
    ma_short = moving_average(bars, MA_SHORT_WINDOW)
    ma_medium = moving_average(bars, MA_MEDIUM_WINDOW)
    ma_long = moving_average(bars, MA_LONG_WINDOW)

    # Determine trend alignment from moving averages.
    trend = "UNKNOWN"

    if all(ma is not None for ma in (
            ma_short, ma_medium, ma_long)):

        if ma_short > ma_medium > ma_long:
            trend = "UPTREND"

        elif ma_short < ma_medium < ma_long:
            trend = "DOWNTREND"

        else:
            trend = "MIXED"

    # -----------------------------------------
    # 5. PREPARE RESULTS
    # -----------------------------------------

    triggers = []

    # Dictionary instead of list:
    # Each individual score remains identifiable.
    scores = {}

    unavailable = []

    # -----------------------------------------
    # 6. DAILY RETURN TRIGGER
    # -----------------------------------------

    if abs(daily) > DAILY_RETURN_THRESHOLD:
        triggers.append("LARGE_PRICE_MOVEMENT")

    scores["daily_return"] = normalize_score(
        daily,
        DAILY_RETURN_THRESHOLD
    )

    # -----------------------------------------
    # 7. RELATIVE RETURN TRIGGER
    # -----------------------------------------

    if abs(relative) > RELATIVE_RETURN_THRESHOLD:
        triggers.append("MARKET_DIVERGENCE")

    scores["relative_return"] = normalize_score(
        relative,
        RELATIVE_RETURN_THRESHOLD
    )

    # -----------------------------------------
    # 8. VOLUME TRIGGER
    # -----------------------------------------

    if volume is not None:

        if volume > VOLUME_RATIO_THRESHOLD:
            triggers.append("HIGH_TRADING_VOLUME")

        # Ratio 1.0 represents normal trading volume.
        scores["volume_ratio"] = normalize_score(
            max(0, volume - 1),
            VOLUME_RATIO_THRESHOLD - 1
        )

    else:
        unavailable.append("volume_ratio")

    # -----------------------------------------
    # 9. Z-SCORE TRIGGER
    # -----------------------------------------

    if z is not None:

        if abs(z) > Z_SCORE_THRESHOLD:
            triggers.append("STATISTICAL_ANOMALY")

        scores["z_score"] = normalize_score(
            z,
            Z_SCORE_THRESHOLD
        )

    else:
        unavailable.append("z_score")

    # Track other unavailable indicators.
    for name, value in {
        "historical_volatility": volatility,
        "moving_average_short": ma_short,
        "moving_average_medium": ma_medium,
        "moving_average_long": ma_long
    }.items():

        if value is None:
            unavailable.append(name)

    # -----------------------------------------
    # 10. FINAL ANOMALY SCORES
    # -----------------------------------------

    # Calculate maximum, mean and hybrid scores.
    anomaly_scores = aggregate_scores(scores)

    # Hybrid score is our primary anomaly score.
    anomaly_score = anomaly_scores["hybrid"]

    # Identify the strongest individual indicator.
    strongest_indicator = max(scores, key=scores.get)

    # Direction of the current price movement.
    if daily > 0:
        direction = "POSITIVE"

    elif daily < 0:
        direction = "NEGATIVE"

    else:
        direction = "NEUTRAL"

    # -----------------------------------------
    # 11. STANDARDIZED OUTPUT
    # -----------------------------------------

    return {
        "ticker": bars[-1].ticker,
        "price": bars[-1].close,
        "trading_date": bars[-1].trading_date.isoformat(),

        # Market performance
        "daily_return_pct": daily,
        "benchmark_return_pct": benchmark,
        "relative_return_pp": relative,
        "direction": direction,

        # Statistical indicators
        "volume_ratio": volume,
        "historical_volatility": volatility,
        "z_score": z,

        # Trend indicators
        "moving_average": ma_short,
        "moving_average_short": ma_short,
        "moving_average_medium": ma_medium,
        "moving_average_long": ma_long,
        "trend": trend,

        # Primary anomaly score (hybrid)
        "anomaly_score": anomaly_score,

        # All three aggregation methods
        "anomaly_scores": anomaly_scores,

        # Most unusual individual indicator
        "strongest_indicator": strongest_indicator,

        # Individual indicator scores
        "anomaly_breakdown": {
            name: round(score, 2)
            for name, score in scores.items()
        },

        # Number of available anomaly indicators
        "indicator_coverage": len(scores) / 4,

        # Trigger detection
        "triggered": bool(triggers),
        "triggers": triggers,

        # Data availability
        "latest_bar_complete": latest_bar_complete,
        "unavailable_indicators": unavailable
    }
