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

COMPANY_NEWS_SOURCES = {
    "Presseportal Wirtschaft":
        "https://www.presseportal.de/rss/wirtschaft.rss2",

    "Presseportal Finanzen":
        "https://www.presseportal.de/rss/finanzen.rss2",

    "wallstreetONLINE Unternehmen":
        "https://www.wallstreet-online.de/rss/nachrichten-unternehmen.xml",

    "wallstreetONLINE Aktien":
        "https://www.wallstreet-online.de/rss/nachrichten-aktien-indizes.xml",

    "wallstreetONLINE Ad-hoc":
        "https://www.wallstreet-online.de/rss/nachrichten-ad-hocs.xml",
    "FinanzNachrichten DAX":
        "https://www.finanznachrichten.de/rss-germany-40-nachrichten-1",
    "FinanzNachrichten Ad-hoc":
        "https://www.finanznachrichten.de/rss-aktien-adhoc",
}
NEWSROOM_IDS = {
    "Beiersdorf": 8057,
    "Brenntag": 108645,
    "Daimler Truck": 141448,
    "Deutsche Börse": 31512,
    "DHL Group": 30097,
    "Fresenius": 9276,
    "Fresenius Medical Care": 9281,
    "GEA Group": 33230,
    "Hannover Rück": 18276,
    "Heidelberg Materials": 8044,
    "Hochtief": 17053,
    "Symrise": 179145
}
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
TARGETED_NEWS_SOURCES = {
    "MRK.DE": {
        "Handelsblatt Google News Merck":
            "https://news.google.com/rss/search?q=Merck+site:handelsblatt.com+when:30d&hl=de&gl=DE&ceid=DE:de"
    },

    "DTG.DE": {
        "Handelsblatt Google News Daimler Truck":
            "https://news.google.com/rss/search?q=%22Daimler+Truck%22+site:handelsblatt.com+when:30d&hl=de&gl=DE&ceid=DE:de"
    }
}
def fetch_targeted_news(tickers=None):

    if tickers is None:
        tickers = WATCHLIST.keys()

    articles = []

    for ticker in tickers:

        sources = TARGETED_NEWS_SOURCES.get(ticker)

        if not sources:
            continue

        fetched = fetch_news(
            max_per_source=50,
            sources=sources
        )

        as_of = datetime.now(timezone.utc)
        cutoff = as_of - timedelta(days=30)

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
    max_per_source=30,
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