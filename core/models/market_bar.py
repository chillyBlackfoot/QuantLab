from dataclasses import dataclass
from datetime import date


@dataclass
class MarketBar:
    ticker: str
    trading_date: date
    currency: str

    open: float
    high: float
    low: float
    close: float

    volume: int | None