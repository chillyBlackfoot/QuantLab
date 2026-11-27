
from pprint import pprint
from datetime import datetime, timezone

from configs.market import WATCHLIST, BENCHMARK

from market_engine.collector import get_market_bars
from market_engine.market_assessment import assess_market

from demo.mock_news import mock_news_assessment
from core.decision_engine import build_report


def main():

    # Collect benchmark data once.
    benchmark_bars = get_market_bars(BENCHMARK)

    benchmark_retrieved_at = datetime.now(
        timezone.utc
    ).isoformat()

    for ticker, name in WATCHLIST.items():

        print(f"\n{'=' * 50}")
        print(f"Scanning {name} ({ticker})")

        try:

            # Collect real stock market data.
            bars = get_market_bars(ticker)

            observed_at = datetime.now(
                timezone.utc
            ).isoformat()

            # Analyze market data.
            market = assess_market(
                bars,
                benchmark_bars
            )

            # Add source and snapshot metadata.
            market.update({
                "as_of": observed_at,

                "data_status": "unverified",

                "sources": [
                    {
                        "provider": "Yahoo Finance",
                        "ticker": ticker,
                        "retrieved_at": observed_at,
                        "price_timestamp": None
                    },
                    {
                        "provider": "Yahoo Finance",
                        "ticker": BENCHMARK,
                        "retrieved_at": benchmark_retrieved_at,
                        "price_timestamp": None
                    }
                ]
            })

            print(
                f"Anomaly Score: {market['anomaly_score']}"
            )

            # Only create reports for triggered events.
            if not market["triggered"]:

                print("No market anomaly detected.")
                continue

            print("Anomaly detected!")
            print("Starting investment analysis...")

            # Temporary replacement for News Intelligence.
            news = mock_news_assessment(
                ticker,
                observed_at
            )

            # Combine market and mock news data.
            report = build_report(
                market,
                news,
                as_of=observed_at,
                mode="mock"
            )

            pprint(report)

        except Exception as error:

            print(f"Error scanning {ticker}: {error}")


if __name__ == "__main__":
    main()
