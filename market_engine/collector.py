import yfinance as yf
import pandas as pd

from core.models.market_bar import MarketBar
from configs.market import HISTORY_PERIOD

def to_market_bars(
        ticker: str,
        history: pd.DataFrame
) -> list[MarketBar]:

    # Leere Ergebnisliste erstellen.
    bars = []

    # Daten chronologisch sortieren.
    history = history.sort_index()

    # Jede Tabellenzeile einzeln durchgehen.
    for timestamp, row in history.iterrows():

        # Unvollständige Kursdaten überspringen.
        if row[["Open", "High", "Low", "Close"]].isna().any():
            continue

        volume = row.get("Volume")

        # Aus der Tabellenzeile ein MarketBar-Objekt erstellen.
        bar = MarketBar(
            ticker=ticker,
            trading_date=timestamp.date(),
            currency="EUR",
            open=float(row["Open"]),
            high=float(row["High"]),
            low=float(row["Low"]),
            close=float(row["Close"]),
            volume=None if ticker == "^GDAXI"
            or pd.isna(volume) else int(volume)
        )

        bars.append(bar)

    return bars



def get_market_bars(ticker: str,period: str = HISTORY_PERIOD) -> list[MarketBar]:

    stock = yf.Ticker(ticker)

    history = stock.history(
        period=period,
        interval="1d",
        auto_adjust=False,
        actions=False,
        timeout=10,
        raise_errors=True
    )
    # Daten umwandeln.
    bars = to_market_bars(ticker, history)

    if not bars:
        raise ValueError(f"No valid market data for {ticker}")

    return bars