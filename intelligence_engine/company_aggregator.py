from datetime import datetime, timezone, timedelta
from statistics import mean
from configs.news_profiles import SOURCE_PROVIDERS
from configs.news_scoring import HIGH_IMPACT_THRESHOLD
from configs.market import WATCHLIST
from configs.news_temporal import (
    ARTICLE_WINDOW_24H,
    ARTICLE_WINDOW_72H
)
from intelligence_engine.sentiment_aggregator import aggregate_sentiment
from intelligence_engine.text_features import aggregate_text_features

def get_article_date(article):

    raw_date = article.get("date_used")

    if not raw_date:
        return None

    try:
        parsed = datetime.fromisoformat(
            raw_date.replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            return None

        return parsed.astimezone(timezone.utc)

    except (ValueError, TypeError, AttributeError):
        return None


def average_score(articles, key):

    if not articles:
        return None

    return round(
        mean(article[key] for article in articles),
        2
    )
def count_sources(articles):

    providers = set()

    known_providers = SOURCE_PROVIDERS

    for article in articles:

        source = (article.get("source") or "").strip()

        if not source:
            continue

        provider = next(
            (
                name for name in known_providers
                if source.lower().startswith(name.lower())
            ),
            source
        )

        providers.add(provider.lower())

    return len(providers)
def aggregate_company_news(articles, as_of=None, tickers=None):

    as_of = as_of or datetime.now(timezone.utc)

    if as_of.tzinfo is None:
        raise ValueError("as_of must include a timezone")

    as_of = as_of.astimezone(timezone.utc)

    if tickers is None:
        tickers = WATCHLIST.keys()

    results = {}

    for ticker in tickers:

        if ticker not in WATCHLIST:
            continue

        company_articles = []
        articles_72h = []
        articles_24h = []

        for article in articles:

            if ticker not in article.get("direct_tickers", []):
                continue

            article_date = get_article_date(article)

            if article_date is None or article_date > as_of:
                continue

            company_articles.append(article)

            if article_date >= as_of - timedelta(hours=ARTICLE_WINDOW_72H):
                articles_72h.append(article)

            if article_date >= as_of - timedelta(hours=ARTICLE_WINDOW_24H):
                articles_24h.append(article)

        total_priority = sum(
            article["priority_score"]
            for article in company_articles
        )

        priority_72h = sum(
            article["priority_score"]
            for article in articles_72h
        )

        priority_24h = sum(
            article["priority_score"]
            for article in articles_24h
        )

        results[ticker] = {
            **aggregate_sentiment(
                ticker,
                articles_24h,
                articles_72h
            ),
            **aggregate_text_features(
                articles_24h,
                articles_72h
            ),

            "ticker": ticker,
            "company": WATCHLIST[ticker],

            "article_count_total": len(company_articles),
            "article_count_72h": len(articles_72h),
            "article_count_24h": len(articles_24h),

            "source_count_72h": count_sources(articles_72h),
            "source_count_24h": count_sources(articles_24h),

            "high_impact_count_72h": sum(
                article["economic_score"] >= HIGH_IMPACT_THRESHOLD
                for article in articles_72h
            ),

            "high_impact_count_24h": sum(
                article["economic_score"] >= HIGH_IMPACT_THRESHOLD
                for article in articles_24h
            ),

            "has_news_72h": bool(articles_72h),
            "has_news_24h": bool(articles_24h),

            "total_priority_score": round(total_priority, 2),
            "priority_score_72h": round(priority_72h, 2),
            "priority_score_24h": round(priority_24h, 2),

            "average_priority_score": average_score(
                company_articles, "priority_score"
            ),

            "max_priority_score": max(
                (
                    article["priority_score"]
                    for article in company_articles
                ),
                default=None
            ),

            "average_economic_score": average_score(
                company_articles, "economic_score"
            ),

            "average_source_score": average_score(
                company_articles, "source_score"
            ),

            "high_impact_count": sum(
                article["economic_score"] >= HIGH_IMPACT_THRESHOLD
                for article in company_articles
            ),

            "future_event_count": sum(
                bool(article.get("has_future_reference"))
                for article in company_articles
            ),

            "news_score": average_score(
                articles_72h, "priority_score"
            )
        }

    return results