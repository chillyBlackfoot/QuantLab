"""Read-only event evaluation. Never feeds future prices back into research."""
from datetime import datetime, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo
import pandas as pd
import exchange_calendars as xc

ZONE = ZoneInfo('Europe/Berlin')
HORIZONS = (1, 5, 15)
BENCHMARK = '^GDAXI'


def session_dates(cutoff, now=None, horizon=15):
    """Next session AFTER report's local date; only completed sessions (+15m delay)."""
    stamp = datetime.fromisoformat(cutoff)
    if stamp.tzinfo is None:
        raise ValueError('Report cutoff must include timezone')
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('Evaluation time must include timezone')
    first = stamp.astimezone(ZONE).date() + timedelta(days=1)
    cal = xc.get_calendar('XETR')
    planned = cal.sessions_in_range(first.isoformat(), (first + timedelta(days=45)).isoformat())[:horizon]
    completed = [s.date() for s in planned if cal.session_close(s) + pd.Timedelta(minutes=15) <= pd.Timestamp(now)]
    return completed


def normalize(frame):
    frame = frame.copy()
    frame.index = pd.Index([pd.Timestamp(d).date() for d in frame.index])
    if frame.index.has_duplicates:
        raise ValueError('Duplicate daily prices')
    return frame.sort_index()


def evaluate(stock, dax, dates):
    """Next session open to close, common contiguous dates only, no synthetic fills."""
    if not dates:
        return {'status': 'pending', 'sessions': 0, 'returns': {}, 'path': []}
    stock, dax = normalize(stock), normalize(dax)
    rows = []
    for day in dates:
        if day not in stock.index or day not in dax.index:
            break
        values = [float(f.loc[day, col]) for f in (stock, dax) for col in ('Open', 'Close')]
        if not all(isfinite(v) and v > 0 for v in values):
            break
        so, sc, bo, bc = values
        if not rows:
            entry, benchmark_entry = so, bo
        rows.append({'date': day.isoformat(), 'close': sc, 'stock_pct': (sc / entry - 1)*100,
                     'dax_pct': (bc / benchmark_entry - 1)*100})
    if not rows:
        return {'status': 'unavailable', 'sessions': 0, 'returns': {}, 'path': []}
    returns = {h: {'stock': rows[h-1]['stock_pct'], 'dax': rows[h-1]['dax_pct']} for h in HORIZONS if h <= len(rows)}
    last = rows[-1]
    return {'status': 'complete' if len(rows) >= 15 else 'partial' if len(rows) < len(dates) else 'tracking',
            'sessions': len(rows), 'returns': returns, 'path': rows, 'entry_price': entry,
            'exit_price': last['close'], 'stock_return_pct': last['stock_pct'],
            'benchmark_return_pct': last['dax_pct'], 'relative_return_pp': last['stock_pct']-last['dax_pct'],
            'entry_date': rows[0]['date'], 'exit_date': last['date']}


def distinct_recent(reports, limit=3):
    seen, result = set(), []
    for r in reports:
        key = (r['ticker'], r.get('scenario_id') or r.get('event_key') or r['report_id'])
        if key not in seen:
            seen.add(key)
            result.append(r)
        if len(result) == limit:
            break
    return result


def historical_outcome(report):
    from demo.replay import (SCENARIO, EVENT_DATE, TICKER, timestamp, filenames, read_frame)
    if (report.get('mode') != 'replay' or report.get('scenario_id') != SCENARIO
            or report['ticker'] != TICKER or report['as_of'] != timestamp(EVENT_DATE)):
        raise ValueError('Unsupported historical scenario')
    dates = session_dates(report['as_of'])
    result = evaluate(read_frame(filenames(TICKER)[1]), read_frame(filenames(BENCHMARK)[1]), dates)
    result['source'] = 'Yahoo Finance via yfinance · archived daily OHLCV'
    return result
