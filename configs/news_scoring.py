PRIORITY_WEIGHTS = {
    "relevance": 0.20,
    "economic": 0.40,
    "source": 0.10,
    "temporal": 0.30
}


ECONOMIC_SCORES = {
    "high_title": 95,
    "high_text": 80,
    "medium_title": 75,
    "medium_text": 60,
    "low": 20,
    "local_announcement": 20,
    "unclear": 40
}


HIGH_IMPACT_THRESHOLD = 80

MIN_RELEVANCE_SCORE = 70

RELEVANCE_SCORES = {
    "direct": 100,
    "company": 90,
    "sector": 80,
    "irrelevant": 0
}

MACRO_SCORES = {
    "high_title": 85,
    "high_summary": 75,
    "normal_title": 70,
    "normal_summary": 55,
    "normal_content": 50,
    "irrelevant": 0
}

REGULATORY_DISCLOSURE_SCORE = 90
UNKNOWN_SOURCE_SCORE = 40
HIGH_MACRO_PRIORITY_THRESHOLD = 80