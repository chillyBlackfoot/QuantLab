"""Display adapters only. No scoring, trading, model training or worker execution."""
from __future__ import annotations
from math import isfinite
from pathlib import Path
import json
import pandas as pd


def aware(value):
    try:
        t = pd.Timestamp(value)
        return t.tz_convert('UTC') if not pd.isna(t) and t.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def number(value):
    try:
        n = float(value)
        return n if isfinite(n) else None
    except (ValueError, TypeError):
        return None


def load_snapshot(path, mode):
    path = Path(path)
    if not path.is_file():
        return {}, 'No saved V2 forecast snapshot.'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        expected = {'live': 'live_daily', 'replay': 'historical_replay'}[mode]
        if (data.get('schema_version') != 1 or data.get('mode') != expected
                or aware(data.get('as_of')) is None or aware(data.get('generated_at')) is None
                or not isinstance(data.get('companies'), list)
                or data.get('research_only') is not True):
            raise ValueError('Incompatible snapshot schema or mode')
        if aware(data['as_of']) > pd.Timestamp.now(tz='UTC') or aware(data['generated_at']) < aware(data['as_of']):
            raise ValueError('Invalid snapshot timestamps')
        tickers = [r['ticker'] for r in data['companies']]
        if len(set(tickers)) != len(tickers):
            raise ValueError('Duplicate tickers')
        return data, None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return {}, str(e)


def matching_forecast(snapshot, report):
    """Do not attach a newer (or older) daily prediction to an event report."""
    a, b = aware(snapshot.get('as_of')), aware(report.get('as_of'))
    expected = {'live': 'live_daily', 'replay': 'historical_replay'}.get(report.get('mode'))
    if a is None or a != b or not expected or snapshot.get('mode') != expected:
        return None
    return next((r for r in snapshot.get('companies', [])
                 if r.get('ticker') == report.get('ticker') and r.get('market_status') == 'evaluated'), None)


def price_frame(frame):
    """Normalize existing daily price exports, without resampling or filling gaps."""
    frame = frame.copy()
    frame.columns = [str(c).lower() for c in frame.columns]
    if 'date' in frame:
        frame.index = pd.to_datetime(frame.pop('date'), errors='coerce')
    else:
        frame.index = pd.to_datetime(frame.index, errors='coerce')
    if frame.index.tz is not None:
        frame.index = frame.index.tz_localize(None)
    frame.index = frame.index.normalize()
    if frame.index.has_duplicates or frame.index.isna().any():
        raise ValueError('Invalid or duplicate daily session labels')
    if 'close' not in frame:
        raise ValueError('Missing close prices')
    for c in ('open', 'high', 'low', 'close', 'volume'):
        if c in frame:
            frame[c] = pd.to_numeric(frame[c], errors='coerce')
    frame = frame.loc[frame.close.map(lambda x: number(x) is not None and x > 0)]
    return frame.sort_index()


def event_performance(report, stock, dax, now=None):
    """Reuse the existing performance adapter; require actual Xetra sessions.

    The benchmark reference is the event-day close, not an intraday execution.
    Never silently bridge missing post-event sessions or reveal future bars.
    """
    from dashboard import backend as B
    from dashboard.outcomes import session_dates
    now = now if now is not None else pd.Timestamp.now(tz='UTC')
    now = pd.Timestamp(now)
    if now.tzinfo is None:
        raise ValueError('Evaluation timestamp must be timezone aware')
    stock, dax = B.as_of_history(stock, now), B.as_of_history(dax, now)
    result = B.performance(report, stock, dax, now)
    if 'error' in result:
        return result
    detection = B.day(report.get('as_of'))
    # The existing daily-history adapter excludes the same day's bar before 18:00.
    # Align the horizon clock with that availability contract.
    local = now.tz_convert('Europe/Berlin')
    effective_now = local if local.hour >= 18 else local.normalize() - pd.Timedelta(seconds=1)
    dates = [pd.Timestamp(d) for d in session_dates(report['as_of'], now=effective_now.to_pydatetime(), horizon=3)]
    for n in (1, 3):
        if len(dates) < n:
            result[f'r{n}'] = None
            result[f'r{n}_status'] = 'Pending'
        elif detection not in stock.index or not all(d in stock.index for d in dates[:n]):
            result[f'r{n}'] = None
            result[f'r{n}_status'] = 'Data unavailable'
        else:
            result[f'r{n}'] = (float(stock.loc[dates[n-1], 'close']) / result['reference'] - 1) * 100
            result[f'r{n}_status'] = 'Complete'
    if result['r3_status'] != 'Complete':
        result['direction_correct'] = None
    # B.performance checks an explicit compatible direction, not an assessment label.
    # Recheck against the exact next three sessions only if all exist.
    elif result['direction_correct'] is not None:
        prefix = stock.loc[stock.index.isin([detection, *dates[:3]])]
        result['direction_correct'] = B.performance(report, prefix, dax, now)['direction_correct']
    # For a same-day intraday detection, later daily close may be valid only after close.
    if B.stamp(report.get('as_of')).hour < 18:
        result['benchmark_note'] = 'DAX reference: event-day close (not synchronized intraday).'
    else:
        result['benchmark_note'] = 'DAX reference: event-day close.'
    return result
