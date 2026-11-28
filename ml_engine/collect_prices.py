"""Export historical daily OHLCV for the current configured watchlist."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def main():
    import yfinance as yf
    from configs.market import WATCHLIST, BENCHMARK
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', required=True)
    parser.add_argument('--end', required=True, help='Exclusive end date')
    parser.add_argument('--tickers', nargs='+', default=list(WATCHLIST))
    parser.add_argument('--output', default='data/ml/prices.csv')
    parser.add_argument('--adjusted', action='store_true', help='Provider-adjusted OHLC, research use only')
    args = parser.parse_args()
    frames = []
    for ticker in dict.fromkeys([BENCHMARK, *args.tickers]):
        # Raw provider daily OHLCV; no backward-looking news reconstruction.
        try:
            frame = yf.Ticker(ticker).history(start=args.start, end=args.end, interval='1d',
                                             auto_adjust=args.adjusted, actions=False, timeout=20, raise_errors=True)
            if frame.empty:
                raise ValueError('No prices')
            frame = frame[['Open', 'High', 'Low', 'Close', 'Volume']].copy()
            frame.columns = ['open', 'high', 'low', 'close', 'volume']
            frame.insert(0, 'date', frame.index.date)
            frame.insert(0, 'ticker', ticker)
            frames.append(frame)
            print(f'{ticker}: {len(frame)} daily rows')
        except Exception as error:
            if ticker == BENCHMARK:
                raise
            print(f'{ticker}: skipped ({error})')
    if len(frames) < 2:
        raise ValueError('No stocks collected')
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(frames, ignore_index=True).to_csv(path, index=False)
    metadata = {'price_basis': 'adjusted' if args.adjusted else 'raw',
                'start': args.start, 'end_exclusive': args.end,
                'retrieved_at': datetime.now(timezone.utc).isoformat(),
                'tickers': [str(f.ticker.iloc[0]) for f in frames]}
    path.with_suffix('.metadata.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print(f'Saved {path} (price basis: {"adjusted" if args.adjusted else "raw"})')


if __name__ == '__main__':
    main()
