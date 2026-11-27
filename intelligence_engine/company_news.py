
from intelligence_engine.news_fetcher import fetch_news
from intelligence_engine.relevance_filter import classify_article
from intelligence_engine.temporal_filter import classify_time
from datetime import datetime, timezone

COMPANY_NEWS_SOURCES = {
    "Presseportal Wirtschaft":
        "https://www.presseportal.de/rss/wirtschaft.rss2",

    "Presseportal Finanzen":
        "https://www.presseportal.de/rss/finanzen.rss2",

    "Presseportal SAP":
        "https://www.presseportal.de/rss/st/SAP.rss2?langid=1",

    "Presseportal Mercedes-Benz":
        "https://www.presseportal.de/rss/st/Mercedes-Benz.rss2?langid=1",

    "Presseportal BMW":
        "https://www.presseportal.de/rss/st/BMW.rss2?langid=1"
        "wallstreetONLINE Unternehmen",
    "wallstreetONLINE Unternehmen":
        "https://www.wallstreet-online.de/rss/nachrichten-unternehmen.xml",

    "wallstreetONLINE Aktien":
        "https://www.wallstreet-online.de/rss/nachrichten-aktien-indizes.xml",

    "wallstreetONLINE Ad-hoc":
        "https://www.wallstreet-online.de/rss/nachrichten-ad-hocs.xml",
}


def fetch_company_news(max_per_source=30):

    return fetch_news(
        max_per_source=max_per_source,
        sources=COMPANY_NEWS_SOURCES
    )
def filter_company_news(articles, recent_days=7, as_of=None):

    relevant_articles = []

    as_of = as_of or datetime.now(timezone.utc)

    for article in articles:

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

        relevant_articles.append(classified)

    return relevant_articles


if __name__ == "__main__":

    news = fetch_company_news()

    relevant_news = filter_company_news(news)

    print(f"\nTotal company news: {len(news)}")
    print(f"DAX company news: {len(relevant_news)}")

    contexts = [
        "current_event",
        "historical_context",
        "future_outlook",
        "historical_future_outlook",
        "unknown"
    ]

    print("\nTEMPORAL OVERVIEW:")

    for context in contexts:

        matching = [
            article for article in relevant_news
            if article["temporal_context"] == context
        ]

        print(f"\n{context}: {len(matching)} articles")

        for article in matching[:2]:

            print("\nTitle:", article["title"])
            print("Date:", article["date_used"])
            print("Date source:", article["date_source"])
            print("Companies:", article["affected_companies"])
            print("Age:", article["age_days"])
            print("Past years:", article["past_years"])
            print("Future years:", article["future_years"])
            print("Verification:", article["verification_status"])
            print("URL:", article["url"])
            print("-" * 60)
