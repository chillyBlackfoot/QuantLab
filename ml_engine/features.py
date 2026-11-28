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

V2_NEWS_LOOKBACK_HOURS = 90 * 24

NEWS_WINDOWS = (7, 30, 90)

TEMPORAL_NEWS_FEATURES = [
    "article_count_72h",
    "effective_article_count",
    "positive_news_pressure",
    "negative_news_pressure",
    "newest_article_age_days",
]

for days in NEWS_WINDOWS:
    TEMPORAL_NEWS_FEATURES.append(
        f"article_count_{days}d"
    )

    for key in NEWS_SCORES:
        TEMPORAL_NEWS_FEATURES.extend([
            f"{key}_weighted_{days}d",
            f"{key}_decayed_{days}d",
        ])

NEWS_FEATURES_V2 = (
    NEWS_FEATURES + TEMPORAL_NEWS_FEATURES
)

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

from intelligence_engine.priority_score import (
    calculate_temporal_score
)

def article_age_weight(article, cutoff):
    age_days = (
        timestamp(cutoff)
        - timestamp(article["published_at"])
    ).total_seconds() / 86400

    return calculate_temporal_score({
        "age_days": age_days
    }) / 100



def news_features_v2(articles, ticker, cutoff):

    cutoff = timestamp(cutoff)

    start = cutoff - timedelta(
        hours=V2_NEWS_LOOKBACK_HOURS
    )

    selected = {}

    # Select only historically available article versions.
    for article in articles:

        if article["ticker"] != ticker:
            continue

        published = timestamp(article["published_at"])
        available = timestamp(article["available_at"])

        if available < published:
            raise ValueError(
                "Article available before publication"
            )

        if not start < published <= cutoff:
            continue

        if available > cutoff:
            continue

        key = article["article_id"]

        if key not in selected or available > selected[key][0]:

            selected[key] = (available, article)

    rows = [
        value[1]
        for value in selected.values()
    ]

    # Preserve existing short-term news features.
    result = news_features(rows, ticker, cutoff)

    result["article_count_72h"] = result["article_count"]

    weights = [
        article_age_weight(article, cutoff)
        for article in rows
    ]

    result["effective_article_count"] = float(
        sum(weights)
    )

    result["newest_article_age_days"] = min(
        (
            (cutoff - timestamp(a["published_at"]))
            .total_seconds() / 86400
            for a in rows
        ),
        default=np.nan
    )

    result["positive_news_pressure"] = 0.0
    result["negative_news_pressure"] = 0.0

    for days in NEWS_WINDOWS:

        window_start = cutoff - timedelta(days=days)

        window_rows = [
            (article, weight)
            for article, weight in zip(rows, weights)
            if timestamp(article["published_at"]) > window_start
        ]

        result[f"article_count_{days}d"] = len(window_rows)

        for key in NEWS_SCORES:

            values = []
            valid_weights = []

            for article, weight in window_rows:

                score_time = article.get(
                    "enrichment_scores_available_at",
                    article.get("scores_available_at")
                )

                if not score_time:
                    continue

                scored_at = timestamp(score_time)

                if not (
                    timestamp(article["available_at"])
                    <= scored_at <= cutoff
                ):
                    continue

                value = number(article.get(key))

                lower = 0 if key == "risk_score" else -100

                if not isfinite(value):
                    continue

                if not lower <= value <= 100:
                    continue

                values.append(value)
                valid_weights.append(weight)

                # Calculate cumulative directional news pressure.
                # Only once, using the complete 90-day window.
                if days == 90 and key == "sentiment_score":

                    contribution = value / 100 * weight

                    result["positive_news_pressure"] += max(
                        contribution, 0
                    )

                    result["negative_news_pressure"] += max(
                        -contribution, 0
                    )

            if values and sum(valid_weights) > 0:

                weighted_sum = sum(
                    value * weight
                    for value, weight in zip(
                        values, valid_weights
                    )
                )

                weighted_mean = (
                    weighted_sum / sum(valid_weights)
                )

                decayed_mean = (
                    weighted_sum / len(values)
                )

            else:

                weighted_mean = np.nan
                decayed_mean = np.nan

            result[f"{key}_weighted_{days}d"] = weighted_mean

            result[f"{key}_decayed_{days}d"] = decayed_mean

    return result
