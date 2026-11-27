
from statistics import mean, stdev
from core.models.market_bar import MarketBar


# DAILY RETURN
# Prozentuale Kursänderung zum vorherigen Handelstag.
def daily_return(bars: list[MarketBar]) -> float:
    if len(bars) < 2:
        raise ValueError("At least two market bars required")

    current_close = bars[-1].close
    previous_close = bars[-2].close

    if previous_close <= 0 or current_close <= 0:
        raise ValueError("Invalid closing price")

    return (current_close - previous_close) / previous_close * 100


# RELATIVE RETURN
# Differenz zwischen Aktienperformance und DAX-Performance.
def relative_return(bars: list[MarketBar],benchmark_bars: list[MarketBar]
) -> float:

    if len(bars) < 2 or len(benchmark_bars) < 2:
        raise ValueError("Insufficient market data")

    # Nur identische Handelszeiträume vergleichen.
    if (
        bars[-1].trading_date != benchmark_bars[-1].trading_date
        or bars[-2].trading_date != benchmark_bars[-2].trading_date
    ):
        raise ValueError("Trading dates do not match")

    return daily_return(bars) - daily_return(benchmark_bars)


# VOLUME RATIO
# Aktuelles Handelsvolumen / durchschnittliches Handelsvolumen.
def volume_ratio(bars: list[MarketBar],window: int = 20,latest_bar_complete: bool = False) -> float | None:

    # Unvollständige Tage nicht mit vollständigen Tagen vergleichen.
    if not latest_bar_complete:
        return None

    if len(bars) < window + 1:
        return None

    current_volume = bars[-1].volume

    # Die letzten 20 Tage ohne den aktuellen Handelstag.
    historical_volumes = [
        bar.volume
        for bar in bars[-window - 1:-1]
        if bar.volume is not None and bar.volume > 0
    ]

    if current_volume is None or current_volume <= 0:
        return None

    if len(historical_volumes) != window:
        return None

    return current_volume / mean(historical_volumes)


# HISTORICAL RETURNS
# Berechnet die täglichen Kursänderungen einer Zeitreihe.
def historical_returns(bars: list[MarketBar]) -> list[float]:

    returns = []

    for i in range(1, len(bars)):

        previous = bars[i - 1].close
        current = bars[i].close

        if previous <= 0 or current <= 0:
            raise ValueError("Invalid historical price")

        returns.append((current - previous) / previous * 100)

    return returns


# HISTORICAL VOLATILITY
# Standardabweichung der vergangenen täglichen Kursänderungen.
def historical_volatility(bars: list[MarketBar],window: int = 20) -> float | None:

    # Aktuellen Handelstag bewusst ausschließen.
    returns = historical_returns(bars[:-1])

    if len(returns) < window:
        return None

    return stdev(returns[-window:]) #statistics import


# Z-SCORE
# Anzahl der Standardabweichungen, um die der aktuelle
# Return vom historischen Durchschnitt abweicht.
def z_score(bars: list[MarketBar],window: int = 20) -> float | None:

    returns = historical_returns(bars[:-1])

    if len(returns) < window:
        return None

    historical = returns[-window:]

    average = mean(historical)
    volatility = stdev(historical)

    if volatility == 0:
        return None

    return (daily_return(bars) - average) / volatility


# MOVING AVERAGE
# Durchschnittlicher Kurs der letzten n Handelstage.
def moving_average(bars: list[MarketBar],window: int = 20) -> float | None:

    if len(bars) < window:
        return None

    closes = [bar.close for bar in bars[-window:]]

    return mean(closes)


# PERIOD RETURN
# Percentage change over multiple trading days.
def period_return(
        bars: list[MarketBar],
        window: int
) -> float | None:

    if window < 1 or len(bars) < window + 1:
        return None

    current = bars[-1].close
    previous = bars[-window - 1].close

    if previous <= 0:
        return None

    return (current - previous) / previous * 100


# PRICE RECOVERY
# Percentage increase from today's lowest price.
def price_recovery(bars: list[MarketBar]) -> float | None:

    bar = bars[-1]

    if bar.low <= 0:
        return None

    return (bar.close - bar.low) / bar.low * 100


# CLOSE LOCATION
# Position of current price within today's trading range.
# 0 = daily low, 100 = daily high.
def close_location(bars: list[MarketBar]) -> float | None:

    bar = bars[-1]
    price_range = bar.high - bar.low

    if price_range <= 0:
        return None

    return (bar.close - bar.low) / price_range * 100


# MOMENTUM CHANGE
# Compares two consecutive periods.
def momentum_change(
        bars: list[MarketBar],
        window: int = 3
) -> float | None:

    recent = period_return(bars, window)
    previous = period_return(bars[:-window], window)

    if recent is None or previous is None:
        return None

    return recent - previous


# RELATIVE MOMENTUM
# Multi-day stock performance minus benchmark performance.
def relative_momentum(
        bars: list[MarketBar],
        benchmark_bars: list[MarketBar],
        window: int = 3
) -> float | None:

    stock = period_return(bars, window)
    benchmark = period_return(benchmark_bars, window)

    if stock is None or benchmark is None:
        return None

    # Ensure matching trading periods.
    stock_dates = [b.trading_date for b in bars[-window-1:]]
    benchmark_dates = [
        b.trading_date for b in benchmark_bars[-window-1:]
    ]

    if stock_dates != benchmark_dates:
        return None

    return stock - benchmark


# DRAWDOWN - not actively used yet!
# Percentage distance from the highest recent price.
def drawdown(
        bars: list[MarketBar],
        window: int = 60
) -> float | None:

    if len(bars) < window:
        return None

    peak = max(bar.high for bar in bars[-window:])
    current = bars[-1].close

    if peak <= 0:
        return None

    return (current / peak - 1) * 100