from intelligence_engine.relevance_filter import find_keywords
import re
from configs.news_keywords import (
    HIGH_IMPACT_KEYWORDS,
    MEDIUM_IMPACT_KEYWORDS,
    LOW_IMPACT_KEYWORDS,
    FINANCIAL_PATTERNS,
    LOCAL_NETWORK_PATTERN,
    LOCAL_ANNOUNCEMENT_PATTERNS
)
from configs.news_scoring import ECONOMIC_SCORES
def is_local_announcement(article):

    title = article.get("title") or ""
    source = article.get("source") or ""

    if (
        "telekom" not in title.lower()
        and "presseportal deutsche telekom" not in source.lower()
    ):
        return False

    if not re.search(
        LOCAL_NETWORK_PATTERN,
        title,
        re.IGNORECASE
    ):
        return False

    return any(
        re.search(pattern, title, re.IGNORECASE)
        for pattern in LOCAL_ANNOUNCEMENT_PATTERNS
    )
def find_financial_patterns(text):

    matches = []

    for name, pattern in FINANCIAL_PATTERNS.items():

        if re.search(pattern, text, re.IGNORECASE):
            matches.append(name)

    return matches
def evaluate_economic_relevance(article):

    title = article.get("title") or ""
    summary = article.get("summary") or ""
    content = article.get("content") or ""

    text = " ".join([title, summary, content])

    high_title = (
        find_keywords(title, HIGH_IMPACT_KEYWORDS)
        + find_financial_patterns(title)
    )

    high_text = (
        find_keywords(text, HIGH_IMPACT_KEYWORDS)
        + find_financial_patterns(text)
    )

    medium_title = find_keywords(
        title, MEDIUM_IMPACT_KEYWORDS
    )

    medium_text = find_keywords(
        text, MEDIUM_IMPACT_KEYWORDS
    )

    low_title = find_keywords(
        title, LOW_IMPACT_KEYWORDS
    )

    low_text = find_keywords(
        text, LOW_IMPACT_KEYWORDS
    )

    if high_title:
        score = ECONOMIC_SCORES["high_title"]
        category = "high"

    elif is_local_announcement(article):
        score = ECONOMIC_SCORES["local_announcement"]
        category = "low"

    elif medium_title:
        score = ECONOMIC_SCORES["medium_title"]
        category = "medium"

    elif low_title:
        score = ECONOMIC_SCORES["low"]
        category = "low"

    elif high_text:
        score = ECONOMIC_SCORES["high_text"]
        category = "high"

    elif medium_text:
        score = ECONOMIC_SCORES["medium_text"]
        category = "medium"

    elif low_text:
        score = ECONOMIC_SCORES["low"]
        category = "low"

    else:
        score = ECONOMIC_SCORES["unclear"]
        category = "unclear"

    return {
        **article,
        "economic_score": score,
        "economic_category": category,
        "economic_keywords": list(dict.fromkeys(
            high_text + medium_text + low_text
        ))
    }
if __name__ == "__main__":

    tests = [
        {
            "title": "BMW meldet Gewinnwarnung"
        },
        {
            "title": "Golf live bei BMW PGA Championship"
        },
        {
            "title": "Adidas startet Spendenaktion"
        },
        {
            "title": "SAP erhält Premium-Zertifizierung"
        },
        {
            "title": "Mercedes plant Batterietausch bis 2028"
        },
        {
            "title": "Deutsche Umwelthilfe gewinnt Klimaklage gegen Adidas"
        },
        {
            "title": "Rheinmetall erhält Großauftrag"
        },
        {
            "title": "EZB beschließt weitere Zinssenkung"
        },
        {
            "title": "ECB monetary policy decisions"
        },
        {
            "title": "Inflationsrate in Deutschland steigt"
        },
        {
            "title": "Deutschland droht eine Rezession"
        },
        {
            "title": "Industrieproduktion geht deutlich zurück"
        },
        {
            "title": "US unemployment rate increases"
        },
        {
            "title": "DAX unter Druck wegen steigender Ölpreise"
        },
        {
            "title": "BMW veranstaltet internationales Golfturnier"
        },
    ]

    for article in tests:

        result = evaluate_economic_relevance(article)

        print("\nTitle:", result["title"])
        print("Economic score:", result["economic_score"])
        print("Category:", result["economic_category"])
        print("Keywords:", result["economic_keywords"])
        print("-" * 60)