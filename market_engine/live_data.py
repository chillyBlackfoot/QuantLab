from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from statistics import mean

import exchange_calendars as xc
import pandas as pd

from configs.market import (
    BENCHMARK, HISTORY_PERIOD, INTRADAY_VOLUME_WINDOW,
    MIN_INTRADAY_VOLUME_DAYS, DATA_DELAY_MINUTES,
)
from core.models.market_bar import MarketBar

STEP = pd.Timedelta(minutes=15)
OHLC = ["Open", "High", "Low", "Close"]


@lru_cache(maxsize=1)
def calendar():
    # Xetra core-session calendar, including holidays.
    return xc.get_calendar("XETR")


@dataclass(frozen=True)
class ScanTarget:
    session: pd.Timestamp
    end: pd.Timestamp
    complete: bool


@dataclass
class MarketSnapshot:
    ticker: str
    bars: list[MarketBar]
    target: ScanTarget
    retrieved_at: str
    volume_ratio: float | None
    volume_samples: int

    def source(self) -> dict:
        return {
            "provider": "Yahoo Finance",
            "ticker": self.ticker,
            "retrieved_at": self.retrieved_at,
            "price_timestamp": self.target.end.isoformat(),
            "timestamp_type": "15m_bar_end_not_trade_timestamp",
            "url": f"https://finance.yahoo.com/quote/{self.ticker}/history/",
        }


def scan_target(now=None) -> ScanTarget:
    # Use one common cutoff for every ticker in this scan.
    now = pd.Timestamp(now if now is not None else datetime.now(timezone.utc))
    if now.tzinfo is None:
        raise ValueError("Timezone required")
    now = now.tz_convert("UTC")
    cal = calendar()
    local_date = now.tz_convert("Europe/Berlin").date()
    session = cal.date_to_session(str(local_date), direction="previous")
    opening = cal.session_open(session)
    closing = cal.session_close(session)

    # Allow time for delayed provider bars to arrive.
    if DATA_DELAY_MINUTES < 0:
        raise ValueError("DATA_DELAY_MINUTES must be nonnegative")
    eligible = now - pd.Timedelta(minutes=DATA_DELAY_MINUTES)
    if eligible < opening + STEP:
        session = cal.previous_session(session)
        opening = cal.session_open(session)
        closing = cal.session_close(session)

    # Round down to a completed 15-minute interval.
    end = min(closing, opening + ((eligible - opening) // STEP) * STEP)
    return ScanTarget(session, end, end == closing)


def prepare_intraday(frame: pd.DataFrame) -> pd.DataFrame:
    # yfinance indexes intraday candles by interval start time.
    if frame.empty or not isinstance(frame.index, pd.DatetimeIndex):
        raise ValueError("No intraday data")
    if frame.index.tz is None:
        raise ValueError("Intraday index has no timezone")
    frame = frame.copy().sort_index()
    frame.index = frame.index.tz_convert("UTC")
    if frame.index.has_duplicates:
        raise ValueError("Duplicate intraday timestamps")
    return frame


def session_slice(frame, session, slots):
    # Require the same elapsed trading intervals for every comparison.
    cal = calendar()
    opening = cal.session_open(session)
    if opening + slots * STEP > cal.session_close(session):
        return None
    expected = pd.date_range(opening, periods=slots, freq=STEP)
    part = frame.reindex(expected)
    if part[OHLC].isna().any().any() or not (part[OHLC] > 0).all().all():
        return None
    return part


def total_volume(part):
    # Missing intervals/volume must never count as zero trades.
    if part is None or "Volume" not in part:
        return None
    volume = part["Volume"]
    if volume.isna().any() or (volume < 0).any():
        return None
    return float(volume.sum())


def build_snapshot(ticker, daily_bars, intraday, target, retrieved_at):
    # Pure calculation: no internet calls, so it is easy to test.
    cal = calendar()
    frame = prepare_intraday(intraday)
    slots = int((target.end - cal.session_open(target.session)) // STEP)
    if slots < 1:
        raise ValueError("No completed interval")
    current = session_slice(frame, target.session, slots)
    if current is None:
        raise ValueError(f"Missing 15m bars at requested cutoff: {ticker}")

    # Exclude daily bars from the target session and all later dates.
    day = target.session.date()
    bars = [bar for bar in daily_bars if bar.trading_date < day]
    previous = cal.previous_session(target.session).date()
    if not bars or bars[-1].trading_date != previous:
        raise ValueError(f"Previous trading day missing: {ticker}")

    # Reconstruct today's partial daily candle at the shared cutoff.
    volume = None if ticker == BENCHMARK else total_volume(current)
    bars.append(MarketBar(
        ticker=ticker, trading_date=day,
        currency="POINTS" if ticker == BENCHMARK else "EUR",
        open=float(current["Open"].iloc[0]),
        high=float(current["High"].max()),
        low=float(current["Low"].min()),
        close=float(current["Close"].iloc[-1]),
        volume=int(volume) if volume is not None else None,
    ))

    # Compare exactly the same number of 15m bars on prior sessions.
    history = []
    if ticker != BENCHMARK and volume is not None:
        session = target.session
        for _ in range(INTRADAY_VOLUME_WINDOW):
            session = cal.previous_session(session)
            past = total_volume(session_slice(frame, session, slots))
            if past is not None and past > 0:
                history.append(past)

    ratio = None
    if not 1 <= MIN_INTRADAY_VOLUME_DAYS <= INTRADAY_VOLUME_WINDOW:
        raise ValueError("Invalid intraday volume windows")
    if len(history) >= MIN_INTRADAY_VOLUME_DAYS:
        ratio = volume / mean(history)

    return MarketSnapshot(ticker, bars, target, retrieved_at, ratio, len(history))


def get_live_snapshot(ticker: str, target: ScanTarget) -> MarketSnapshot:
    # Import provider only when downloading actual market data.
    import yfinance as yf
    from market_engine.collector import get_market_bars

    daily = get_market_bars(ticker, HISTORY_PERIOD)
    # Yahoo limits 15m history to roughly 60 calendar days.
    start = (datetime.now(timezone.utc) - timedelta(days=58)).date()
    intraday = yf.Ticker(ticker).history(
        start=start.isoformat(), interval="15m", auto_adjust=False,
        actions=False, prepost=False, timeout=10, raise_errors=True,
    )
    return build_snapshot(ticker, daily, intraday, target,
                          datetime.now(timezone.utc).isoformat())


def assess_live_market(stock: MarketSnapshot, benchmark: MarketSnapshot) -> dict:
    from market_engine.market_assessment import assess_market

    if stock.target != benchmark.target:
        raise ValueError("Market and benchmark cutoffs do not match")

    # Do not use a daily volume baseline for a reconstructed intraday bar.
    market = assess_market(
        stock.bars, benchmark.bars, latest_bar_complete=False,
        volume_ratio_override=stock.volume_ratio,
    )
    market.update({
        "as_of": stock.target.end.isoformat(),
        "data_status": "partial",
        "sources": [stock.source(), benchmark.source()],
        "core_session_complete": stock.target.complete,
        "volume_ratio_method": "same_elapsed_15m_intervals",
        "volume_reference_days": stock.volume_samples,
    })
    return market
