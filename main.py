
from pprint import pprint

from configs.market import WATCHLIST, BENCHMARK
from market_engine.collector import get_market_bars
from market_engine.anomaly_detector import detect_anomaly


def main():

    # DAX nur einmal abrufen.
    benchmark_bars = get_market_bars(BENCHMARK)

    # Alle Aktien der Watchlist überprüfen.
    for ticker, name in WATCHLIST.items():

        print(f"\n{'=' * 50}")
        print(f"Scanning {name} ({ticker})")

        try:

            bars = get_market_bars(ticker)

            result = detect_anomaly(
                bars,
                benchmark_bars
            )

            pprint(result)

        # Fehler einer einzelnen Aktie stoppen nicht den Scan.
        except Exception as error:

            print(f"Error scanning {ticker}: {error}")


if __name__ == "__main__":
    main()
