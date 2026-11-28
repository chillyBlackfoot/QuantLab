from datetime import datetime, timezone
from collections import Counter

from intelligence_engine.news_fetcher import fetch_news
from intelligence_engine.company_news import (
    fetch_company_news,
    deduplicate_news,
    fetch_targeted_news
)
from intelligence_engine.relevance_filter import classify_article
from intelligence_engine.temporal_filter import classify_time
from intelligence_engine.financial_analyzer import evaluate_economic_relevance
from intelligence_engine.source_evaluator import evaluate_source
from intelligence_engine.priority_score import calculate_priority_score
from intelligence_engine.company_aggregator import aggregate_company_news
from intelligence_engine.news_database import (
    save_news_snapshot,
    load_news_history,
    create_article_key
)
from configs.news_scoring import MIN_RELEVANCE_SCORE
from configs.news_temporal import RECENT_DAYS
from intelligence_engine.sentiment_analyzer import analyze_article_sentiment
from tqdm import tqdm
from intelligence_engine.text_features import build_term_counts

def process_articles(articles, as_of=None, recent_days=RECENT_DAYS):

    as_of = as_of or datetime.now(timezone.utc)

    processed_articles = []

    unique_articles = deduplicate_news(articles)

    for article in unique_articles:

        classified = classify_article(article)

        classified = classify_time(
            classified,
            as_of=as_of,
            recent_days=recent_days
        )

        classified = evaluate_economic_relevance(classified)

        classified = evaluate_source(classified)

        classified = calculate_priority_score(classified)

        processed_articles.append(classified)

    return processed_articles
def select_relevant_articles(articles, min_score=MIN_RELEVANCE_SCORE):

    relevant_articles = []

    for article in articles:

        if article["publication_status"] == "not_yet_published":
            continue

        if article["relevance_score"] < min_score:
            continue

        relevant_articles.append(article)

    relevant_articles.sort(
        key=lambda article: article["priority_score"],
        reverse=True
    )

    return relevant_articles
def merge_news(fresh_articles, historical_articles):

    combined = deduplicate_news(
        fresh_articles + historical_articles
    )

    unique_articles = {}

    for article in combined:

        key = create_article_key(article)

        if key not in unique_articles:
            unique_articles[key] = article

    return list(unique_articles.values())

def run_news_pipeline(tickers=None):

    print("\nFETCHING GENERAL NEWS")

    general_news = fetch_news()

    print("\nFETCHING COMPANY NEWS")

    company_news = fetch_company_news(tickers=tickers)

    print("\nFETCHING TARGETED COMPANY NEWS")

    targeted_news = fetch_targeted_news(tickers=tickers)

    print("Targeted articles:", len(targeted_news))

    all_news = general_news + company_news + targeted_news

    as_of = datetime.now(timezone.utc)

    processed_news = process_articles(
        all_news,
        as_of=as_of
    )
    print("\n========== SENTIMENT ANALYSIS ==========")

    processed_news = [
        analyze_article_sentiment(article)
        for article in tqdm(
            processed_news,
            desc="Analyzing sentiment",
            unit="article"
        )
    ]
    sentiment_overview = Counter(
        article["sentiment_status"]
        for article in processed_news
    )

    for status, count in sentiment_overview.items():
        print(status, ":", count)

    as_of = datetime.now(timezone.utc)

    processed_news = [
        calculate_priority_score(
            classify_time(article, as_of=as_of)
        )
        for article in processed_news
    ]
    print("\n========== TEXT FEATURE EXTRACTION ==========")

    for article in processed_news:

        article["term_counts"] = build_term_counts(
            [article]
        )

    print("Articles vectorized:", len(processed_news))

    relevant_news = select_relevant_articles(processed_news)

    historical_news = load_news_history(
        as_of=as_of
    )

    combined_news = merge_news(
        processed_news,
        historical_news
    )

    print("\n========== NEWS HISTORY ==========")
    print("Fresh articles:", len(processed_news))
    print("Historical articles:", len(historical_news))
    print("Combined unique articles:", len(combined_news))

    company_scores = aggregate_company_news(
        combined_news,
        as_of=as_of,
        tickers=tickers
    )

    save_news_snapshot(
        articles=processed_news,
        company_scores=company_scores,
        snapshot_at=as_of
    )
    return {
        "general_count": len(general_news),
        "company_count": len(company_news),
        "total_count": len(all_news),
        "unique_count": len(processed_news),
        "duplicates_removed": len(all_news) - len(processed_news),
        "all_articles": processed_news,
        "relevant_articles": relevant_news,
        "company_scores": company_scores,
        "targeted_count": len(targeted_news),
        "historical_count": len(historical_news),
        "combined_count": len(combined_news),
        "combined_articles": combined_news,
    }

if __name__ == "__main__":

    result = run_news_pipeline()

    all_articles = result["all_articles"]
    relevant = result["relevant_articles"]

    print("\n========== NEWS PIPELINE ==========")

    print("General news:", result["general_count"])
    print("Company news:", result["company_count"])
    print("Targeted news:", result["targeted_count"])
    print("Total news:", result["total_count"])
    print("Unique news:", result["unique_count"])
    print("Duplicates removed:", result["duplicates_removed"])

    print("Relevant news:", len(relevant))
    print("Not selected:", len(all_articles) - len(relevant))

    print("\n========== SOURCE OVERVIEW ==========")

    sources = Counter(
        article["source"]
        for article in all_articles
    )

    for source, count in sources.items():
        print(f"{source}: {count}")

    print("\n========== RELEVANCE OVERVIEW ==========")

    relevance_counts = Counter(
        article["relevance_category"]
        for article in all_articles
    )

    for category, count in relevance_counts.items():
        print(f"{category}: {count}")

    print("\n========== TEMPORAL OVERVIEW ==========")

    temporal_counts = Counter(
        article["temporal_context"]
        for article in relevant
    )

    for context, count in temporal_counts.items():
        print(f"{context}: {count}")

    print("\n========== ECONOMIC OVERVIEW ==========")

    economic_counts = Counter(
        article["economic_category"]
        for article in relevant
    )

    for category, count in economic_counts.items():
        print(f"{category}: {count}")

    print("\n========== EXAMPLE ARTICLES ==========")

    for article in relevant[:10]:
        print("\nTitle:", article["title"])
        print("Source:", article["source"])
        print("Publisher:", article["publisher"])
        print("Companies:", article["affected_companies"])
        print("Tickers:", article["affected_tickers"])
        print("Relevance:", article["relevance_score"])
        print("Economic score:", article["economic_score"])
        print("Source score:", article["source_score"])
        print("Temporal score:", article["temporal_score"])
        print("Priority score:", article["priority_score"])
        print("Age:", article["age_days"])
        print("Temporal context:", article["temporal_context"])
        print("Verification:", article["verification_status"])
        print("URL:", article["url"])
        print("-" * 60)

    print("\n========== COMPANY NEWS RANKING ==========")

    ranking = sorted(
        result["company_scores"].values(),
        key=lambda company: company["total_priority_score"],
        reverse=True
    )

    for position, company in enumerate(ranking, start=1):
        print(f"\n{position}. {company['company']}")
        print("Ticker:", company["ticker"])

        print("Total articles:", company["article_count_total"])
        print("Article Count 72h:", company["article_count_72h"])
        print("Article Count 24h:", company["article_count_24h"])

        print("Total Priority:", company["total_priority_score"])
        print("Priority 72h:", company["priority_score_72h"])
        print("Priority 24h:", company["priority_score_24h"])

        print("Average Priority:", company["average_priority_score"])
        print("Average Economic:", company["average_economic_score"])
        print("Average Source:", company["average_source_score"])

        print("High Impact:", company["high_impact_count"])
        print("Future Events:", company["future_event_count"])
        print("News Score:", company["news_score"])

        print("-" * 60)

    print("\n========== COMPANY MATCH DIAGNOSTICS ==========")

    test_tickers = [
        "FRE.DE",
        "FME.DE",
        "DTE.DE",
        "MRK.DE",
        "DTG.DE"
    ]

    for ticker in test_tickers:

        print(f"\n========== {ticker} ==========")

        matching = [
            article for article in all_articles
            if ticker in article.get("direct_tickers", [])
        ]

        print("Matched articles:", len(matching))

        for article in matching:
            print("\nTitle:", article["title"])
            print("Source:", article["source"])
            print("Direct tickers:", article["direct_tickers"])
            print("Matched keywords:", article["matched_keywords"])
            print("Age:", article["age_days"])
            print("Priority:", article["priority_score"])
    print("\n========== COMPANY COVERAGE ==========")

    companies = result["company_scores"]

    total = len(companies)

    covered = sum(
        c["article_count_total"] > 0
        for c in companies.values()
    )

    current_72h = sum(
        c["article_count_72h"] > 0
        for c in companies.values()
    )

    current_24h = sum(
        c["article_count_24h"] > 0
        for c in companies.values()
    )

    print("Monitored companies:", total)
    print("Companies with news:", covered)
    print("Companies with news 72h:", current_72h)
    print("Companies with news 24h:", current_24h)

    print("\nCompanies without news:")

    for ticker, company in companies.items():

        if company["article_count_total"] == 0:
            print(ticker, company["company"])