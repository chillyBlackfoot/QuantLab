"""Independent, chronological strategy replays. No live orders or portfolio."""
import argparse
import json
import os
from pathlib import Path
from statistics import mean

import pandas as pd

from configs.market import WATCHLIST
from demo.strategy_history import replay, cutoff
from ml_engine.features import timestamp
from ml_engine.targets import HORIZONS

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'data/history/strategy.evaluation.json'
MARKET = ROOT / 'data/ml/market-only/shadow_forecasts.csv'
EVENT = ROOT / 'data/ml/archive-experiment/shadow_forecasts.csv'


def forecast_index(frame, mode, variant):
    """Accept only exact, complete, out-of-sample daily forecasts."""
    rows = frame.loc[(frame['mode'] == mode) & (frame['variant'] == variant)]
    if rows.empty or set(rows['price_basis']) != {'raw'}:
        raise ValueError(f'Missing or incompatible {mode}/{variant} forecasts')
    index = {}
    for r in rows.itertuples(index=False):
        at, trained = timestamp(r.as_of), timestamp(r.trained_label_end)
        h = int(r.horizon)
        if (h not in HORIZONS or trained >= at or
                not all(0 <= x <= 100 for x in (r.upside_score, r.downside_score))):
            raise ValueError('Invalid or future-trained forecast')
        key = (r.ticker, at)
        scores = index.setdefault(key, {})
        if str(h) in scores:
            raise ValueError('Duplicate ticker/cutoff/horizon')
        scores[str(h)] = {'upside_score': round(float(r.upside_score), 2),
                          'downside_score': round(float(r.downside_score), 2),
                          'trained_label_end': trained.isoformat(),
                          'move_threshold_pct': HORIZONS[h]}
    return {k: v for k, v in index.items() if set(v) == {str(h) for h in HORIZONS}}


def decision_hook(market, event=None, *, evaluate=None):
    if evaluate is None:
        from core.ml_decision_engine import evaluate

    def decide(ticker, signal, *, pnl, held):
        key = (ticker, timestamp(signal['as_of']))
        # Same fallback for both event variants; never fabricate news.
        use_event = event is not None and key in event
        scores = event[key] if use_event else market.get(key, {})
        review = evaluate({**signal, 'ml_shadow': scores},
                          'event-only' if use_event else 'market-only', pnl=pnl, held=held)
        return {**review, 'forecast_source': 'event-window' if use_event else
                'market-only' if scores else 'unavailable', 'scores': scores}
    return decide


def summary(result, ticker=None):
    trades = [t for t in result['trades'] if ticker is None or t['ticker'] == ticker]
    closed = [t for t in trades if t['state'] == 'CLOSED']
    opened = [t for t in trades if t['state'] in ('OPEN', 'PENDING_SELL') and t['entry_price'] is not None]
    histories = result.get('company_history', {})
    signals = [s for k, h in histories.items() if ticker is None or k == ticker for s in h['signals']]
    def avg(rows, key):
        return mean(t[key] for t in rows) if rows else None
    return {'closed': len(closed), 'open': len(opened),
            'pending_buy': sum(t['state'] == 'PENDING_BUY' for t in trades),
            'data_gap': sum(t['state'] == 'DATA_GAP' for t in trades),
            'win_rate_pct': 100 * sum(t['return_pct'] > 0 for t in closed) / len(closed) if closed else None,
            'mean_closed_return_pct': avg(closed, 'return_pct'),
            'mean_closed_relative_pp': avg(closed, 'relative_return_pp'),
            'mean_open_return_pct': avg(opened, 'return_pct'),
            'worst_closed_return_pct': min((t['return_pct'] for t in closed), default=None),
            'evaluated_sessions': len(signals),
            'event_sessions': sum(s.get('ai_decision', {}).get('forecast_source') == 'event-window' for s in signals),
            'overrides': sum(bool(s.get('ai_decision', {}).get('changed')) for s in signals)}


def run(prices, market_forecasts, event_forecasts=None, *, start=None, end=None, evaluate=None):
    market = forecast_index(market_forecasts, 'market-only', 'market')
    if not market:
        raise ValueError('No complete market forecasts')
    earliest = min(k[1] for k in market)
    if start is None:
        start = earliest.tz_convert('Europe/Berlin').date().isoformat()
    if cutoff(pd.Timestamp(start).date()) < earliest:
        raise ValueError('Start precedes first market holdout forecast')
    args = dict(start=start, end=end, collect_all=True)
    strategies = {}
    def simulate(name, protection, hook=None):
        print(f'Replaying {name}', flush=True)
        result = replay(prices, **args, profit_protection=protection, decision_hook=hook)
        result['summary'] = summary(result)
        result['companies'] = {t: summary(result, t) for t in WATCHLIST}
        strategies[name] = result
    simulate('Technical baseline', False)
    simulate('Protected baseline', True)
    simulate('Market AI', True, decision_hook(market, evaluate=evaluate))
    if event_forecasts is not None:
        e_market = forecast_index(event_forecasts, 'event-only', 'market')
        e_news = forecast_index(event_forecasts, 'event-only', 'combined')
        # Matched event dates isolate news from changes in training sample.
        shared = e_market.keys() & e_news.keys()
        if not shared:
            raise ValueError('No common event-only forecasts')
        simulate('Event-control AI', True, decision_hook(market, {k:e_market[k] for k in shared}, evaluate=evaluate))
        simulate('Market + News AI', True, decision_hook(market, {k:e_news[k] for k in shared}, evaluate=evaluate))
        if not strategies['Market + News AI']['summary']['event_sessions']:
            raise ValueError('No event forecasts overlap replay; cannot evaluate news')
    return {'research_only': True, 'news_included': event_forecasts is not None,
            'start': strategies['Market AI']['start'], 'end': strategies['Market AI']['end'],
            'strategies': strategies}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prices', default=str(ROOT / 'data/ml/prices.csv'))
    p.add_argument('--market', default=str(MARKET))
    p.add_argument('--event', type=Path, default=None)
    p.add_argument('--start'); p.add_argument('--end')
    p.add_argument('--output', type=Path, default=OUTPUT)
    a = p.parse_args()
    result = run(pd.read_csv(a.prices), pd.read_csv(a.market),
                 pd.read_csv(a.event) if a.event else None, start=a.start, end=a.end)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.output.with_suffix('.tmp')
    tmp.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    os.replace(tmp, a.output)
    for name, r in result['strategies'].items():
        print(name, r['summary'])
    print(f'Saved {a.output}')


if __name__ == '__main__':
    main()
