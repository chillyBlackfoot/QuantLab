import re
from intelligence_engine.news_fetcher import fetch_news
from intelligence_engine.relevance_filter import classify_article
from intelligence_engine.temporal_filter import classify_time
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
from configs.market import WATCHLIST
from urllib.parse import quote
from intelligence_engine.financial_analyzer import evaluate_economic_relevance
from intelligence_engine.source_evaluator import evaluate_source
from configs.news_sources import (
    COMPANY_NEWS_SOURCES,
    NEWSROOM_IDS,
    TARGETED_NEWS_SOURCES
)
from configs.news_sources import (
    COMPANY_MAX_PER_SOURCE,
    TARGETED_MAX_PER_SOURCE,
    TARGETED_LOOKBACK_DAYS
)
def build_company_sources(tickers=None):

    if tickers is None:
        tickers = WATCHLIST.keys()

    sources = {}

    for ticker in tickers:

        if ticker not in WATCHLIST:
            continue

        company = WATCHLIST[ticker]

        if company in NEWSROOM_IDS:

            newsroom_id = NEWSROOM_IDS[company]

            url = (
                "https://www.presseportal.de/rss/"
                f"pm_{newsroom_id}.rss2"
            )

        else:

            encoded_name = quote(company, safe="")

            url = (
                "https://www.presseportal.de/rss/st/"
                f"{encoded_name}.rss2?langid=1"
            )

        sources[f"Presseportal {company}"] = url

    return sources

def fetch_targeted_news(tickers=None):

    if tickers is None:
        tickers = WATCHLIST.keys()

    articles = []

    for ticker in tickers:

        sources = TARGETED_NEWS_SOURCES.get(ticker)

        if not sources:
            continue

        fetched = fetch_news(
            max_per_source=TARGETED_MAX_PER_SOURCE,
            sources=sources
        )

        as_of = datetime.now(timezone.utc)
        cutoff = as_of - timedelta(days=TARGETED_LOOKBACK_DAYS)

        for article in fetched:

            title = article.get("title") or ""

            # Only Handelsblatt articles

            if not title.endswith(" - Handelsblatt"):
                continue

            title = title.removesuffix(" - Handelsblatt")

            # Exclude stock overview pages

            if "Kurs & News" in title:
                continue

            # Check actual publication date

            try:
                published = datetime.fromisoformat(
                    article["published_at"].replace("Z", "+00:00")
                )

                if published.tzinfo is None:
                    continue

            except (ValueError, TypeError, AttributeError, KeyError):
                continue

            if not cutoff <= published <= as_of:
                continue

            # Only use headline and metadata

            article = {
                **article,
                "title": title,
                "summary": "",
                "content": "",
                "discovery_source": "Google News"
            }

            result = classify_article(article)

            if ticker not in result["direct_tickers"]:
                continue

            articles.append(article)

    return articles

def fetch_company_news(
    max_per_source=COMPANY_MAX_PER_SOURCE,
    tickers=None
):

    sources = {
        **COMPANY_NEWS_SOURCES,
        **build_company_sources(tickers)
    }

    return fetch_news(
        max_per_source=max_per_source,
        sources=sources
    )
def deduplicate_news(articles):

    unique_articles = []
    seen_urls = set()
    seen_titles = set()

    for article in articles:

        url = article.get("url") or ""
        title = article.get("title") or ""
        source = article.get("source") or ""
        published = article.get("published_at") or ""

        # Normalize URL

        parsed = urlparse(url)

        url_key = (
            parsed.netloc.lower()
            + parsed.path.rstrip("/")
        )

        # Normalize headline

        title = title.removesuffix(" - Handelsblatt")

        normalized_title = re.sub(
            r"\W+",
            " ",
            title.lower()
        ).strip()

        # Match Handelsblatt articles across RSS feeds

        title_key = None

        if (
            source.lower().startswith("handelsblatt")
            and normalized_title
            and published
        ):
            title_key = (
                "handelsblatt",
                normalized_title,
                published[:10]
            )

        # Check duplicates

        if url_key and url_key in seen_urls:
            continue

        if title_key and title_key in seen_titles:
            continue

        if url_key:
            seen_urls.add(url_key)

        if title_key:
            seen_titles.add(title_key)

        unique_articles.append(article)

    return unique_articles
def filter_company_news(articles, recent_days=7, as_of=None):

    relevant_articles = []

    as_of = as_of or datetime.now(timezone.utc)

    for article in deduplicate_news(articles):

        classified = classify_article(article)

        if not classified["direct_tickers"]:
            continue

        classified = classify_time(
            classified,
            as_of=as_of,
            recent_days=recent_days
        )

        if classified["publication_status"] == "not_yet_published":
            continue

        classified = evaluate_economic_relevance(classified)

        classified = evaluate_source(classified)

        relevant_articles.append(classified)

    relevant_articles.sort(
        key=lambda article: article["economic_score"],
        reverse=True
    )

    return relevant_articles

if __name__ == "__main__":

    news = fetch_company_news()

    unique_news = deduplicate_news(news)

    relevant_news = filter_company_news(news)

    print(f"\nTotal company news: {len(news)}")
    print(f"Unique articles: {len(unique_news)}")
    print(f"Duplicates removed: {len(news) - len(unique_news)}")
    print(f"DAX company news: {len(relevant_news)}")

    categories = ["high", "medium", "unclear", "low"]

    print("\nECONOMIC AND SOURCE OVERVIEW:")

    for category in categories:

        matching = [
            article for article in relevant_news
            if article["economic_category"] == category
        ]

        print(f"\n{category.upper()}: {len(matching)} articles")

        for article in matching[:3]:

            print("\nTitle:", article["title"])
            print("Companies:", article["affected_companies"])
            print("Tickers:", article["affected_tickers"])

            print("Economic score:", article["economic_score"])
            print("Temporal context:", article["temporal_context"])
            print("Age:", article["age_days"])

            print("Source:", article["source"])
            print("Publisher:", article["publisher"])
            print("Source score:", article["source_score"])
            print("Source type:", article["source_type"])
            print("Information:", article["information_level"])
            print("Verified:", article["independently_verified"])
            print("AI usage:", article["ai_usage_status"])

            print("URL:", article["url"])
            print("-" * 60)