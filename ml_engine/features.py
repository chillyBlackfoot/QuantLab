"""Shared daily market/news features; no future prices are read here."""
from datetime import timedelta
from math import isfinite

import numpy as np
import pandas as pd

NEWS_LOOKBACK_HOURS = 72
MARKET_FIELDS = (
    'daily_return_pct', 'benchmark_return_pct', 'relative_return_pp',
    'volume_ratio', 'historical_volatility', 'z_score', 'anomaly_score',
    'stabilization_score', 'momentum_change_pp', 'relative_momentum_pp',
    'drawdown_pct', 'close_location', 'price_recovery_pct',
)
NEWS_SCORES = ('sentiment_score', 'economic_impact_score', 'risk_score')
RISK_FIELDS = ('volatility_annual_pct', 'beta', 'benchmark_correlation',
               'max_drawdown_60d_pct', 'var_95_daily_pct', 'expected_shortfall_95_daily_pct')
RETURN_FIELDS = tuple(f'return_{n}d_pct' for n in (5, 10, 20, 60))
MARKET_FEATURES = list(MARKET_FIELDS + RETURN_FIELDS + RISK_FIELDS) + ['ma20_gap_pct', 'ma50_gap_pct', 'ma200_gap_pct']
CONTEXT_SCORES = ('relevance_score', 'economic_relevance_score', 'source_score', 'priority_score')
ALL_NEWS_SCORES = NEWS_SCORES + CONTEXT_SCORES
NEWS_FEATURES = ['article_count', 'article_count_24h', 'source_count'] + [
    f'{key}_mean' for key in ALL_NEWS_SCORES
] + [f'{key}_count' for key in ALL_NEWS_SCORES]


def timestamp(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError('Timezone-aware timestamp required')
    return stamp.tz_convert('UTC')


def number(value):
    # Preserve missing indicators instead of inventing neutral scores.
    return float(value) if isinstance(value, (int, float, np.number)) and not isinstance(value, bool) and isfinite(value) else np.nan


def market_features(market, cutoff):
    if timestamp(market['as_of']) > timestamp(cutoff):
        raise ValueError('Market information after cutoff')
    if not market.get('latest_bar_complete'):
        raise ValueError('Daily model requires a completed daily session')
    result = {key: number(market.get(key)) for key in MARKET_FIELDS + RETURN_FIELDS}
    risk = market.get('quantitative_risk') or {}
    result.update({key: number(risk.get(key)) for key in RISK_FIELDS})
    price = number(market.get('price'))
    if not isfinite(price) or price <= 0:
        raise ValueError('Invalid stock price')
    for days, key in [(20, 'moving_average_short'), (50, 'moving_average_medium'), (200, 'moving_average_long')]:
        ma = number(market.get(key))
        result[f'ma{days}_gap_pct'] = (price / ma - 1) * 100 if ma > 0 else np.nan
    return result


def news_features(articles, ticker, cutoff):
    cutoff = timestamp(cutoff)
    start = cutoff - timedelta(hours=NEWS_LOOKBACK_HOURS)
    # Use original publication AND availability of this exact archived version.
    selected = {}
    for article in articles:
        if ticker != article['ticker']:
            continue
        published = timestamp(article['published_at'])
        available = timestamp(article['available_at'])
        if available < published:
            raise ValueError('Article available before publication')
        if not start < published <= cutoff or available > cutoff:
            continue
        key = article['article_id']
        # Use the latest version that was actually available by the cutoff.
        if key not in selected or available > selected[key][0]:
            selected[key] = (available, article)
    rows = [value[1] for _, value in sorted(selected.items())]
    result = {
        'article_count': len(rows),
        'article_count_24h': sum(timestamp(a['published_at']) > cutoff - timedelta(hours=24) for a in rows),
        'source_count': len({a['provider'] for a in rows}),
        'news_text': '\n'.join(a.get('title', '') + '\n' + a.get('text', '') for a in rows) or 'no_news_articles',
    }
    for key in ALL_NEWS_SCORES:
        values = []
        for article in rows:
            # Optional historical scores must themselves have been available.
            score_time = article.get('scores_available_at')

            if key in NEWS_SCORES:
                score_time = article.get(
                    'enrichment_scores_available_at',
                    score_time
                )

            if not score_time:
                continue

            scored_at = timestamp(score_time)
            if not timestamp(article['available_at']) <= scored_at <= cutoff:
                continue
            val = number(article.get(key))
            lower = -100 if key in ('sentiment_score','economic_impact_score') else 0
            if isfinite(val) and lower <= val <= 100:
                values.append(val)
        result[f'{key}_mean'] = float(np.mean(values)) if values else np.nan
        result[f'{key}_count'] = len(values)
    return result


def feature_row(market, articles, cutoff):
    return {**market_features(market, cutoff), **news_features(articles, market['ticker'], cutoff)}
