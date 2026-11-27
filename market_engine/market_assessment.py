from core.models.market_bar import MarketBar

from market_engine.anomaly_detector import detect_anomaly

from market_engine.indicators import (
    price_recovery,
    close_location,
    momentum_change,
    relative_momentum,
    drawdown
)

from configs.market import (
    MOMENTUM_WINDOW,
    DRAWDOWN_WINDOW,
    MOMENTUM_SCORE_SCALE,
    RECOVERY_WEIGHT,
    MOMENTUM_WEIGHT,
    RELATIVE_MOMENTUM_WEIGHT
)


# NORMALIZATION
# Negative values approach 0.
# Neutral values equal 50.
# Positive values approach 100.
def signed_score(value: float, scale: float) -> float:

    if scale <= 0:
        raise ValueError("Scale must be positive")

    return max(0.0, min(100.0, 50 + value / scale * 50))


# MARKET ASSESSMENT
# Combines anomaly detection with technical market analysis.
def assess_market(
        bars: list[MarketBar],
        benchmark_bars: list[MarketBar],
        latest_bar_complete: bool = False,
        volume_ratio_override: float | None = None
) -> dict:

    # Reuse existing anomaly detection.
    assessment = detect_anomaly(
        bars,
        benchmark_bars,
        latest_bar_complete,
        volume_ratio_override=volume_ratio_override
    )

    # Calculate additional market indicators.
    recovery = price_recovery(bars)
    location = close_location(bars)

    momentum = momentum_change(
        bars, MOMENTUM_WINDOW
    )

    relative = relative_momentum(
        bars, benchmark_bars, MOMENTUM_WINDOW
    )

    dd = drawdown(bars, DRAWDOWN_WINDOW)

    # Individual stabilization scores.
    components = {
        "price_recovery": location,

        "momentum": (
            signed_score(momentum, MOMENTUM_SCORE_SCALE)
            if momentum is not None else None
        ),

        "relative_momentum": (
            signed_score(relative, MOMENTUM_SCORE_SCALE)
            if relative is not None else None
        )
    }

    # Calculate weighted score only if all components exist.
    stabilization_score = None

    if all(value is not None for value in components.values()):

        stabilization_score = (
            components["price_recovery"] * RECOVERY_WEIGHT
            + components["momentum"] * MOMENTUM_WEIGHT
            + components["relative_momentum"]
            * RELATIVE_MOMENTUM_WEIGHT
        )

        stabilization_score = round(stabilization_score, 2)

    # Extend the existing market assessment.
    assessment.update({
        "price_recovery_pct": recovery,
        "close_location": location,
        "momentum_change_pp": momentum,
        "relative_momentum_pp": relative,
        "drawdown_pct": dd,

        "stabilization_score": stabilization_score,
        "stabilization_breakdown": components
    })

    return assessment
