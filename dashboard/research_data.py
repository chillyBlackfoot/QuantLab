"""Read-only local dashboard inputs and audit summaries."""
import json
import sqlite3
from pathlib import Path

import pandas as pd

from configs.market import WATCHLIST
from configs.news_scoring import MIN_RELEVANCE_SCORE
from ml_engine.features import timestamp, NEWS_LOOKBACK_HOURS

ROOT = Path(__file__).resolve().parents[1]
NEWS_DB = ROOT / 'data/quantlab_news.db'
ARCHIVE = ROOT / 'data/ml/articles.archive.full.2022-2026.jsonl'


def news_snapshot(path=NEWS_DB, *, now=None):
    """Latest observed version of each article, not a historical reconstruction."""
    path = Path(path).resolve()
    if not path.is_file():
        return None, []
    now = timestamp(now if now is not None else pd.Timestamp.now(tz='UTC'))
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('SELECT * FROM news_articles ORDER BY observed_at DESC, id DESC').fetchall()
        snapshots = db.execute('SELECT DISTINCT snapshot_at FROM company_snapshots').fetchall()
    times = [timestamp(r[0]) for r in snapshots if timestamp(r[0]) <= now]
    latest = max(times, default=None)
    selected = {}
    for row in rows:
        a = dict(row)
        try:
            pub, obs = timestamp(a['published_at']), timestamp(a['observed_at'])
            if not pub <= obs <= now or a['article_key'] in selected:
                continue
            a['direct_tickers'] = json.loads(a['direct_tickers'] or '[]')
            if not isinstance(a['direct_tickers'], list):
                continue
        except (ValueError, TypeError, KeyError):
            continue
        selected[a['article_key']] = a
    recent = [a for a in selected.values()
              if timestamp(a['published_at']) > now - pd.Timedelta(hours=NEWS_LOOKBACK_HOURS)
              and (a.get('relevance_score') or 0) >= MIN_RELEVANCE_SCORE]
    recent.sort(key=lambda a: (a.get('priority_score') or 0, a['published_at']), reverse=True)
    return latest, recent


def decision_diagnostics(data):
    """Count actual decision changes and isolate matched news windows."""
    strategies = data['strategies']
    rows = []
    for name, r in strategies.items():
        s = r['summary']
        signals = [v for h in r['company_history'].values() for v in h['signals']]
        changed = [v for v in signals if v.get('ai_decision', {}).get('changed')]
        rows.append({'Strategy': name, 'Closed': s['closed'], 'Open': s['open'],
                     'Win rate %': s['win_rate_pct'], 'Avg. closed %': s['mean_closed_return_pct'],
                     'vs DAX (pp)': s['mean_closed_relative_pp'], 'Avg. open %': s['mean_open_return_pct'],
                     'Worst closed %': s['worst_closed_return_pct'],
                     'News windows': s['event_sessions'], 'AI overrides': len(changed),
                     'Overrides in news windows': sum(v['ai_decision'].get('forecast_source') == 'event-window' for v in changed)})
    control, combined = strategies.get('Event-control AI'), strategies.get('Market + News AI')
    comparison = None
    if control and combined:
        def index(r):
            return {(t, s['as_of']): s for t,h in r['company_history'].items() for s in h['signals']
                    if s.get('ai_decision', {}).get('forecast_source') == 'event-window'}
        a,b = index(control),index(combined)
        shared = a.keys() & b.keys()
        comparable = [k for k in shared if a[k].get('baseline_action') == b[k].get('baseline_action')]
        comparison = {'matched': len(shared), 'same_baseline': len(comparable),
                      'different_actions': sum(a[k]['action'] != b[k]['action'] for k in shared),
                      'different_actions_same_baseline': sum(a[k]['action'] != b[k]['action'] for k in comparable)}
    return rows, comparison


def archived_evidence(ticker, cutoff, path=ARCHIVE):
    """Show only the headline versions eligible for the replay's 72h features."""
    cutoff = timestamp(cutoff)
    start = cutoff - pd.Timedelta(hours=NEWS_LOOKBACK_HOURS)
    path = Path(path)
    if not path.is_file():
        return []
    found = {}
    with path.open(encoding='utf-8') as f:
        for line in f:
            a = json.loads(line)
            if a['ticker'] != ticker:
                continue
            pub, avail = timestamp(a['published_at']), timestamp(a['available_at'])
            if start < pub <= avail <= cutoff:
                old = found.get(a['article_id'])
                if old is None or avail > timestamp(old['available_at']):
                    found[a['article_id']] = a
    return sorted(found.values(), key=lambda a: a['published_at'], reverse=True)
