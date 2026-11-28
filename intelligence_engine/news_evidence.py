"""Evidence-only bridge from QuantLab's stored news to the market engine.

This is NOT a drop-in replacement for the legacy NewsAssessment contract.
No outlook, overreaction, uncertainty or risk score is invented.
All data is read as of the supplied timezone-aware information cutoff.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite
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


def _eligible_articles(ticker, cutoff, db_path):
    _, articles = read_news_evidence(ticker, cutoff, db_path=db_path)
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
        if not cutoff - timedelta(hours=72) <= published <= observed <= cutoff:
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
