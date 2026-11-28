"""Read-only adapter for the QuantLab backend. No scanner or model training here."""
from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, is_dataclass
from datetime import datetime
from importlib import import_module
from math import isfinite
from pathlib import Path
import json
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def plain(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, 'model_dump'):
        return value.model_dump()
    return value


def obj(value):
    value = plain(value)
    return value if isinstance(value, dict) else {}


def seq(value):
    return list(value) if isinstance(value, (list, tuple)) else ([] if value is None else [value])


def first(mapping, *keys):
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def num(value):
    try:
        n = float(value)
        return n if isfinite(n) else None
    except (ValueError, TypeError):
        return None


def stamp(value):
    try:
        t = pd.Timestamp(value)
        if pd.isna(t):
            return None
        # Date-only/naive backend timestamps are treated as exchange-local time.
        return t.tz_localize('Europe/Berlin') if t.tzinfo is None else t.tz_convert('Europe/Berlin')
    except (ValueError, TypeError, OverflowError):
        return None


def day(value):
    t = stamp(value)
    return t.tz_localize(None).normalize() if t is not None else None


def watchlist():
    config = import_module('configs.market')
    return dict(config.WATCHLIST), getattr(config, 'BENCHMARK', '^GDAXI')


def reports(mode):
    database = import_module('core.database')
    result = [obj(r) for r in database.get_reports(mode=mode)]
    return sorted([r for r in result if r and str(r.get('mode', mode)).lower() == mode],
                  key=lambda r: stamp(r.get('as_of')) or pd.Timestamp.min.tz_localize('UTC'), reverse=True)


def report(report_id):
    return obj(import_module('core.database').get_report(report_id))


def outcome(report_id):
    return obj(import_module('core.database').get_outcome(report_id))


def event_identity(r):
    # Prefer the stable deduplication key written by the worker.
    return (r.get('mode'), r.get('ticker'), r.get('event_key') or r.get('report_id'))


def unique_events(rows):
    # Keep original assessment, then sort by first detection time.
    by_key = {}
    for r in reversed(rows):
        by_key.setdefault(event_identity(r), r)
    return sorted(by_key.values(), key=lambda r: stamp(r.get('as_of')) or pd.Timestamp.min.tz_localize('UTC'), reverse=True)


def history(ticker, period='3mo'):
    collector = import_module('market_engine.collector')
    raw = collector.get_market_bars(ticker, period=period)
    if isinstance(raw, pd.DataFrame):
        df = raw.copy()
        df.columns = [str(c).lower() for c in df.columns]
        if 'trading_date' not in df and 'date' not in df:
            df = df.reset_index().rename(columns={df.index.name or 'index': 'trading_date'})
            df.columns = [str(c).lower() for c in df.columns]
    else:
        df = pd.DataFrame([obj(b) for b in raw])
    if df.empty:
        return pd.DataFrame(columns=['open','high','low','close','volume'], index=pd.DatetimeIndex([], name='date'))
    date_col = next((c for c in ('trading_date','date','datetime','timestamp','Date','Datetime') if c in df), None)
    if date_col is None or 'close' not in df:
        raise ValueError('Collector did not return trading_date and close.')
    df.index = pd.DatetimeIndex([day(x) for x in df[date_col]], name='date')
    df = df.loc[~df.index.isna()].sort_index()
    df = df.loc[~df.index.duplicated(keep='last')]
    for col in ('open','high','low','close','volume'):
        if col in df:
            df[col] = pd.to_numeric(df[col], errors='coerce')
    return df.dropna(subset=['close'])


def as_of_history(df, cutoff=None):
    if cutoff is None:
        return df
    d = day(cutoff)
    if d is None:
        return df.iloc[:0]
    t = stamp(cutoff)
    # A daily closing bar must not enter an intraday historical assessment.
    date_only = isinstance(cutoff, str) and len(cutoff.strip()) == 10
    return df.loc[df.index <= d] if date_only or t.hour >= 18 else df.loc[df.index < d]


def daily_change(df):
    if df is None or len(df) < 2:
        return None
    prev, last = df.close.iloc[-2:]
    return (last / prev - 1) * 100 if prev > 0 else None


def watch_snapshot(tickers, loader):
    def one(ticker):
        try:
            df = loader(ticker)
            return ticker, {'price': num(df.close.iloc[-1]) if len(df) else None,
                            'change': daily_change(df), 'date': str(df.index[-1].date()) if len(df) else None}
        except Exception as exc:
            return ticker, {'error': str(exc)}
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(pool.map(one, tickers))


def report_articles(r):
    news = obj(r.get('news'))
    candidates = seq(news.get('articles')) + seq(news.get('sources')) + seq(r.get('sources'))
    rows = []
    by_key = {}
    for source in candidates:
        a = obj(source)
        if not a and isinstance(source, str):
            a = {'url': source} if source.startswith(('http://','https://')) else {'title': source}
        if not a:
            continue
        key = a.get('url') or a.get('source_url') or a.get('article_id') or (a.get('title'), a.get('published_at'))
        if key in by_key:
            existing = by_key[key]
            for k, v in a.items():
                if existing.get(k) is None and v is not None:
                    existing[k] = v
        else:
            by_key[key] = a.copy()
            rows.append(by_key[key])
    return rows


def performance(r, stock, benchmark, now=None):
    detection = day(r.get('as_of'))
    reference = num(obj(r.get('market')).get('price'))
    if detection is None or reference is None or reference <= 0:
        return {'error': 'Detection date or original reference price missing.'}
    now = stamp(now) if now is not None else pd.Timestamp.now(tz='Europe/Berlin')
    # Only completed daily bars count towards the evaluation horizons.
    completed = as_of_history(stock, now)
    later = completed.loc[completed.index > detection]
    latest = stock.loc[(stock.index >= detection) & (stock.index <= day(now))]
    # Do not mistake a truncated history for the first post-event sessions.
    has_baseline = detection in stock.index
    def ret(price):
        return (float(price) / reference - 1) * 100
    result = {'reference': reference, 'latest': None, 'return': None, 'r1': None, 'r3': None,
              'benchmark': None, 'direction_correct': None, 'latest_date': None}
    if len(latest):
        result.update(latest=float(latest.close.iloc[-1]), latest_date=latest.index[-1], return_=ret(latest.close.iloc[-1]))
        result['return'] = result.pop('return_')
        # Match stock endpoint; benchmark uses event-date close as baseline (not intraday).
        base = benchmark.loc[benchmark.index == detection]
        end = benchmark.loc[benchmark.index == latest.index[-1]]
        if len(base) and len(end) and base.close.iloc[-1] > 0:
            result['benchmark'] = (end.close.iloc[-1] / base.close.iloc[-1] - 1) * 100
    for n in (1,3):
        if has_baseline and len(later) >= n:
            result[f'r{n}'] = ret(later.close.iloc[n-1])
    pred = obj(r.get('prediction') or r.get('ml_prediction'))
    direction = str(pred.get('direction') or '').lower()
    # Only evaluate an explicit, compatible directional prediction. A score is not a forecast.
    if pred.get('compatible') is True and pred.get('trained') is True and num(pred.get('horizon_days')) == 3 and num(pred.get('threshold_pct')) == 5 and has_baseline and len(later) >= 3:
        # The objective is a >=5% excursion at a daily close within three sessions.
        moves = [ret(x) for x in later.close.iloc[:3]]
        if direction in ('up','upside','bullish'):
            result['direction_correct'] = max(moves) >= 5
        elif direction in ('down','downside','bearish'):
            result['direction_correct'] = min(moves) <= -5
    return result


def model_metrics():
    # Only metadata; no joblib deserialization, inference or training on rerun.
    result = []
    for base in (ROOT / 'ml_engine', ROOT / 'data', ROOT / 'models', ROOT / 'artifacts', ROOT):
        if not base.exists():
            continue
        paths = list(base.glob('model*.metrics.json') if base == ROOT else base.rglob('model*.metrics.json'))
        if base == ROOT / 'data':
            paths += list((base / 'ml').glob('*/metrics.json'))
        for path in paths:
            model = path.with_name('models.joblib' if path.name == 'metrics.json' else path.name.replace('.metrics.json', '.joblib'))
            try:
                metrics = json.loads(path.read_text(encoding='utf-8'))
                result.append((str(path.relative_to(ROOT)), model.exists(), metrics))
            except (OSError, ValueError):
                continue
    return result
