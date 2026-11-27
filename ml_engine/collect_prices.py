"""Export historical daily OHLCV for the current configured watchlist."""
import argparse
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
    args = parser.parse_args()
    frames = []
    for ticker in dict.fromkeys([BENCHMARK, *args.tickers]):
        # Raw provider daily OHLCV; no backward-looking news reconstruction.
        try:
            frame = yf.Ticker(ticker).history(start=args.start, end=args.end, interval='1d',
                                             auto_adjust=False, actions=False, timeout=20, raise_errors=True)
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
    print(f'Saved {path}')


if __name__ == '__main__':
    main()
