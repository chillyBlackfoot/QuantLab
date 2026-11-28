from configs.news_scoring import PRIORITY_WEIGHTS
from configs.news_temporal import (
    TEMPORAL_AGE_SCORES,
    OLD_ARTICLE_SCORE,
    UNKNOWN_DATE_SCORE,
    FUTURE_OUTLOOK_MIN_SCORE
)

def calculate_temporal_score(article):

    age = article.get("age_days")

    if age is None or age < 0:
        return UNKNOWN_DATE_SCORE

    score = OLD_ARTICLE_SCORE

    for max_age, age_score in TEMPORAL_AGE_SCORES:

        if age <= max_age:
            score = age_score
            break

    if article.get("temporal_context") == "historical_future_outlook":
        score = max(score, FUTURE_OUTLOOK_MIN_SCORE)

    return score
def calculate_priority_score(article):

    relevance = article.get("relevance_score", 0)
    economic = article.get("economic_score", 0)
    source = article.get("source_score", 0)

    temporal = calculate_temporal_score(article)

    priority = (
        PRIORITY_WEIGHTS["relevance"] * relevance
        + PRIORITY_WEIGHTS["economic"] * economic
        + PRIORITY_WEIGHTS["source"] * source
        + PRIORITY_WEIGHTS["temporal"] * temporal
    )

    if article.get("publication_status") == "not_yet_published":
        priority = 0

    return {
        **article,
        "temporal_score": temporal,
        "priority_score": round(priority, 2)
    }


if __name__ == "__main__":

    tests = [
        ("Aktuelle Gewinnwarnung", 95, 0.5, "current_event"),
        ("Aktuelle Partnerschaft", 75, 0.5, "current_event"),
        ("Historischer Unternehmensplan", 95, 500,
         "historical_future_outlook"),
        ("Unklare aktuelle Nachricht", 40, 0.5, "current_event"),
        ("Alte Gewinnwarnung", 95, 1000, "historical_context"),
        ("Aktuelles Golfturnier", 20, 0.5, "current_event")
    ]

    for title, economic, age, context in tests:

        article = {
            "title": title,
            "relevance_score": 90,
            "economic_score": economic,
            "source_score": 65,
            "age_days": age,
            "temporal_context": context
        }

        result = calculate_priority_score(article)

        print("\nTitle:", result["title"])
        print("Economic:", result["economic_score"])
        print("Temporal:", result["temporal_score"])
        print("Priority:", result["priority_score"])
        print("-" * 60)