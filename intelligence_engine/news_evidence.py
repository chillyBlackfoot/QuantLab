"""Evidence-only bridge from QuantLab's stored news to the market engine.

This is NOT a drop-in replacement for the legacy NewsAssessment contract.
No outlook, overreaction, uncertainty or risk score is invented.
All data is read as of the supplied timezone-aware information cutoff.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite
import json
from pathlib import Path
from urllib.parse import urlsplit

from intelligence_engine.news_database import DATABASE_PATH
from intelligence_engine.research_report_service import read_news_evidence

# Initial, explicit event-probe policy; not a trading rule or learned threshold.
EVENT_LOOKBACK_HOURS = 24
EVENT_MIN_ECONOMIC_SCORE = 80
EVENT_MIN_PRIORITY_SCORE = 75
MISSING_ASSESSMENT_FIELDS = (
    'business_outlook_score', 'overreaction_score', 'uncertainty_score', 'risk_score',
)


def _stamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError('Timezone-aware timestamp required')
    return value.astimezone(timezone.utc)


def _number(value, lower, upper):
    if type(value) in (int, float) and isfinite(value) and lower <= value <= upper:
        return value
    return None


def _valid_url(value):
    if not isinstance(value, str) or any(c.isspace() or c in '<>' for c in value):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme in ('https', 'http') and bool(parts.hostname)
    except ValueError:
        return False


def _eligible_articles(ticker, cutoff, db_path, *, lookback_hours=72, include_risk=False):
    _, articles = read_news_evidence(ticker, cutoff, db_path=db_path, lookback_hours=lookback_hours)
    result = []
    for article in articles:
        if not _valid_url(article.get('url')):
            continue
        provider = article.get('source') or article.get('publisher')
        if not isinstance(provider, str) or not provider.strip():
            continue
        if not isinstance(article.get('title'), str) or not article['title'].strip():
            continue
        published = _stamp(article['published_at'])
        observed = _stamp(article['observed_at'])
        if not cutoff - timedelta(hours=lookback_hours) <= published <= observed <= cutoff:
            continue
        result.append({
            'article_key': article['article_key'],
            'title': article['title'], 'provider': provider,
            'publisher': article.get('publisher'), 'url': article['url'],
            'published_at': published.isoformat(), 'available_at': observed.isoformat(),
            'direct_tickers': article['direct_tickers'],
            'economic_score': _number(article.get('economic_score'), 0, 100),
            'source_score': _number(article.get('source_score'), 0, 100),
            'priority_score': _number(article.get('priority_score'), 0, 100),
            'sentiment_score': (_number(article.get('sentiment_score'), -1, 1)
                                if article.get('sentiment_status') == 'analyzed'
                                and article.get('sentiment_ticker') == ticker
                                and article['direct_tickers'] == [ticker] else None),
        })
        if include_risk:
            result[-1]['article_risk_score'] = _article_risk(article, result[-1])
    return sorted(result, key=lambda a: (a['published_at'], a['article_key']), reverse=True)


def _window_metrics(articles):
    sentiment = [a for a in articles if a['sentiment_score'] is not None]
    scores = [a['sentiment_score'] for a in sentiment]
    impacts = [a['sentiment_score'] * a['economic_score'] for a in sentiment
               if a['economic_score'] is not None]
    weighted = [(a['sentiment_score'], a['economic_score'] * a['source_score'])
                for a in sentiment if a['economic_score'] is not None
                and a['source_score'] is not None]
    total_weight = sum(w for _, w in weighted)
    source_scores = [a['source_score'] for a in articles if a['source_score'] is not None]
    return {
        'article_count': len(articles),
        'source_count': len({a['provider'] for a in articles}),
        'high_impact_count': sum(a['economic_score'] is not None and a['economic_score'] >= 80 for a in articles),
        'sentiment_count': len(sentiment),
        'sentiment_coverage': round(len(sentiment) / len(articles), 4) if articles else None,
        'sentiment': round(sum(scores) / len(scores), 4) if scores else None,
        'weighted_sentiment': round(sum(s * w for s, w in weighted) / total_weight, 4) if total_weight else None,
        'economic_impact': round(sum(impacts) / len(impacts), 4) if impacts else None,
        'mean_source_score': round(sum(source_scores) / len(source_scores), 2) if source_scores else None,
    }


def _event(articles, cutoff):
    candidates = [a for a in articles if _stamp(a['published_at']) >= cutoff - timedelta(hours=EVENT_LOOKBACK_HOURS)
                  and a['economic_score'] is not None and a['economic_score'] >= EVENT_MIN_ECONOMIC_SCORE
                  and a['priority_score'] is not None and a['priority_score'] >= EVENT_MIN_PRIORITY_SCORE]
    # Stable article key, not a fresh UUID on every scan.
    return candidates[0]['article_key'] if candidates else None


def find_relevant_event(ticker, as_of, *, db_path=DATABASE_PATH):
    cutoff = _stamp(as_of)
    return _event(_eligible_articles(ticker, cutoff, db_path), cutoff)


def analyze_news(ticker, as_of, event_id=None, *, db_path=DATABASE_PATH):
    """Return real evidence; legacy assessment deliberately stays incomplete.

    The 24/72-hour metrics are recomputed from eligible, already observed
    articles instead of reusing stale company snapshots. No network calls.
    """
    cutoff = _stamp(as_of)
    articles = _eligible_articles(ticker, cutoff, db_path)
    metrics = {}
    for hours in (24, 72):
        selected = [a for a in articles if _stamp(a['published_at']) >= cutoff - timedelta(hours=hours)]
        metrics.update({f'{key}_{hours}h': value for key, value in _window_metrics(selected).items()})
    sentiment = metrics['weighted_sentiment_72h']
    event = event_id if any(a['article_key'] == event_id for a in articles) else _event(articles, cutoff)
    return {
        'ticker': ticker, 'as_of': cutoff.isoformat(),
        'assessment_method': 'news_evidence_v1',
        'data_status': 'partial' if articles else 'unavailable',
        'evidence_status': 'available' if articles else 'no_eligible_articles',
        'event_id': event,
        'event_type': 'unclassified',
        'sentiment_score': round(sentiment * 100, 4) if sentiment is not None else None,
        'economic_impact_score': metrics['economic_impact_72h'],
        'source_quality_score': metrics['mean_source_score_72h'],
        **dict.fromkeys(MISSING_ASSESSMENT_FIELDS),
        'missing_assessment_fields': list(MISSING_ASSESSMENT_FIELDS),
        'summary': f'{len(articles)} zugeordnete Quellenmeldungen in den letzten 72 Stunden; keine eigenständige Investmentthese bewertet.' if articles else 'Keine geeigneten Quellenmeldungen im 72-Stunden-Fenster verfügbar.',
        'opportunities': [], 'risks': [],
        'sources': articles,
        'metrics': metrics,
    }


def _article_risk(raw, eligible):
    """Reuse the existing ML article-risk heuristic, not the company risk score."""
    if eligible['sentiment_score'] is None or eligible['economic_score'] is None:
        return None
    try:
        probabilities = json.loads(raw.get('sentiment_probabilities') or '{}')
        if not isinstance(probabilities, dict) or any(_number(probabilities.get(k), 0, 1) is None for k in ('positive','negative','neutral')):
            return None
        if abs(sum(probabilities[k] for k in ('positive','negative','neutral'))-1) > .01:
            return None
        from ml_engine.enrich_news import calculate_risk
        return _number(calculate_risk(eligible['title'],eligible['economic_score'],probabilities),0,100)
    except (ValueError, TypeError, KeyError, ImportError):
        return None


def analyze_news_context(ticker, as_of, *, market_cutoff=None, db_path=DATABASE_PATH):
    """Independent news assessment for the research report, not a trading input.

    Non-overlapping age bands; publication AND observed time must be eligible.
    No change to analyze_news(), legacy risk/outlook or trading eligibility.
    """
    cutoff = _stamp(as_of)
    market = _stamp(market_cutoff) if market_cutoff is not None else cutoff
    if market > cutoff:
        raise ValueError('Market cutoff cannot be after news cutoff')
    articles = _eligible_articles(ticker,cutoff,db_path,lookback_hours=90*24,include_risk=True)
    # Latest versions already selected by read_news_evidence. Do not count an
    # identical URL twice. Distinct articles may still refer to one event.
    unique = {}
    for a in sorted(articles,key=lambda x:(x['available_at'],x['published_at'],x['article_key']),reverse=True):
        unique.setdefault(a['url'],a)
    rows = list(unique.values())
    windows = {}
    for name,lower,upper in [('72h',0,72),('3_30d',72,30*24),('30_90d',30*24,90*24)]:
        band = [a for a in rows if (lower == 0 or _stamp(a['published_at']) < cutoff-timedelta(hours=lower)) and _stamp(a['published_at']) >= cutoff-timedelta(hours=upper)]
        metrics = _window_metrics(band)
        risks = [a for a in band if a['article_risk_score'] is not None]
        peak = max(risks,key=lambda a:a['article_risk_score']) if risks else None
        metrics.update(risk_count=len(risks),max_article_risk=peak['article_risk_score'] if peak else None,
                       risk_headline=peak['title'] if peak else None,
                       newly_observed=sum(_stamp(a['available_at']) > market for a in band))
        windows[name] = metrics
    return {'ticker':ticker,'as_of':cutoff.isoformat(),'market_cutoff':market.isoformat(),
            'assessment_method':'news_context_v1','evidence_status':'available' if rows else 'no_eligible_articles' if Path(db_path).is_file() else 'database_missing',
            'windows':windows,'sources':rows}
