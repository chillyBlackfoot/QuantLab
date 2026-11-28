"""Build one observation per covered stock/session from archived data."""
import argparse
import json
from pathlib import Path
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ml_engine.features import feature_row, timestamp, NEWS_LOOKBACK_HOURS

HORIZON = 3
MOVE_PCT = 5.0
HISTORY_SESSIONS = 201
BENCHMARK = '^GDAXI'


def event_labels(current, future, horizon=HORIZON, move_pct=MOVE_PCT):
    values = np.asarray(future, dtype=float)
    if horizon < 1 or not 0 < move_pct < 100 or len(values) != horizon:
        raise ValueError('Invalid target configuration or incomplete horizon')
    if not np.isfinite(values).all() or (values <= 0).any() or not np.isfinite(current) or current <= 0:
        raise ValueError('Invalid label prices')
    returns = values / current - 1
    threshold = move_pct / 100
    return {'upside_event': int(returns.max() >= threshold - 1e-12),
            'downside_event': int(returns.min() <= -threshold + 1e-12)}


def session_cutoff(day):
    # Fixed daily decision time, after core Xetra close. Not an intraday model.
    return pd.Timestamp(datetime.combine(day, time(18), ZoneInfo('Europe/Berlin'))).tz_convert('UTC')


def assess_daily(ticker, history, benchmark, cutoff):
    # Lazy imports allow testing the dataset independently of live providers.
    from core.models.market_bar import MarketBar
    from market_engine.market_assessment import assess_market

    def bars(frame, symbol):
        return [MarketBar(ticker=symbol, trading_date=day, currency='EUR' if symbol != BENCHMARK else 'INDEX_POINTS',
                          open=float(row.open), high=float(row.high), low=float(row.low), close=float(row.close),
                          volume=None if symbol == BENCHMARK or pd.isna(row.volume) else int(row.volume))
                for day, row in frame.iterrows()]

    market = assess_market(bars(history, ticker), bars(benchmark, BENCHMARK), latest_bar_complete=True)
    market['as_of'] = cutoff.isoformat()
    return market


def read_articles(path):
    with open(path, encoding='utf-8-sig') as file:
        articles = [json.loads(line) for line in file if line.strip()]
    for article in articles:
        for key in ('ticker', 'article_id', 'provider', 'title', 'published_at', 'available_at'):
            if not isinstance(article.get(key), str) or not article[key].strip():
                raise ValueError(f'Missing article field: {key}')
        if not isinstance(article.get('text', ''), str):
            raise ValueError('Article text must be a string')
        if timestamp(article['available_at']) < timestamp(article['published_at']):
            raise ValueError('Article available before publication')
    return articles


def build_dataset(prices, articles, coverage, *, horizon=HORIZON, move_pct=MOVE_PCT, assessor=assess_daily):
    import exchange_calendars as xcals
    if horizon < 1 or not 0 < move_pct < 100:
        raise ValueError('Invalid horizon or threshold')
    prices = prices.copy()
    prices['date'] = pd.to_datetime(prices['date'], format='%Y-%m-%d').dt.date
    if prices.duplicated(['ticker', 'date']).any():
        raise ValueError('Duplicate market rows')
    groups = {ticker: group.set_index('date').sort_index() for ticker, group in prices.groupby('ticker')}
    benchmark = groups.pop(BENCHMARK)
    if benchmark.empty:
        raise ValueError('Benchmark is empty')
    cal = xcals.get_calendar('XETR')
    dates = [d.date() for d in cal.sessions_in_range(str(benchmark.index[0]), str(benchmark.index[-1]))]
    intervals = {}
    for row in coverage.itertuples(index=False):
        start, end = timestamp(row.start), timestamp(row.end)
        if start >= end:
            raise ValueError('Invalid archive coverage interval')
        intervals.setdefault(row.ticker, []).append((start, end))
    by_ticker = {}
    for article in articles:
        by_ticker.setdefault(article['ticker'], []).append(article)
    output = []
    required = ['open', 'high', 'low', 'close']
    for ticker, stock in groups.items():
        for i in range(HISTORY_SESSIONS - 1, len(dates) - horizon):
            day = dates[i]
            cutoff = session_cutoff(day)
            start = cutoff - timedelta(hours=NEWS_LOOKBACK_HOURS)
            # Never confuse missing archive coverage with zero articles.
            if not any(a <= start and b >= cutoff for a, b in intervals.get(ticker, [])):
                continue
            past = dates[i-HISTORY_SESSIONS+1:i+1]
            future = dates[i+1:i+horizon+1]
            if not all(d in stock.index and d in benchmark.index for d in past + future):
                continue
            history, bench_history = stock.loc[past], benchmark.loc[past]
            # Future prices are kept separate and used solely for target generation.
            values = np.vstack([history[required].to_numpy(dtype=float), bench_history[required].to_numpy(dtype=float)])
            if not np.isfinite(values).all() or (values <= 0).any():
                continue
            market = assessor(ticker, history, bench_history, cutoff)
            row = feature_row(market, by_ticker.get(ticker, []), cutoff)
            labels = event_labels(float(history.iloc[-1]['close']), stock.loc[future, 'close'], horizon, move_pct)
            output.append({'ticker': ticker, 'as_of': cutoff.isoformat(),
                           'label_end': session_cutoff(future[-1]).isoformat(),
                           'horizon': horizon, 'move_pct': move_pct, **row, **labels})
    if not output:
        raise ValueError('No covered, complete historical observations; check archive and price ranges')
    return pd.DataFrame(output).sort_values(['as_of', 'ticker']).reset_index(drop=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--prices', default='data/ml/prices.csv')
    parser.add_argument('--news', default='data/ml/articles.jsonl')
    parser.add_argument('--coverage', default='data/ml/coverage.csv')
    parser.add_argument('--output', default='data/ml/dataset.csv')
    parser.add_argument('--horizon', type=int, default=HORIZON)
    parser.add_argument('--move-pct', type=float, default=MOVE_PCT)
    args = parser.parse_args()
    data = build_dataset(pd.read_csv(args.prices), read_articles(args.news), pd.read_csv(args.coverage),
                         horizon=args.horizon, move_pct=args.move_pct)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(args.output, index=False)
    print(f'{len(data)} observations; upside: {data.upside_event.sum()}, downside: {data.downside_event.sum()}')


if __name__ == '__main__':
    main()
