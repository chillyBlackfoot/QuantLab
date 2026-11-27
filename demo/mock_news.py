
from core.schemas import NewsAssessment


# Simulates the output of the News Intelligence.
# All values are synthetic and used for testing only.
def mock_news_assessment(
        ticker: str,
        as_of: str
) -> NewsAssessment:

    return {
        "ticker": ticker,
        "as_of": as_of,

        "event_type": "MOCK_EVENT",

        "sentiment_score": -65,
        "economic_impact_score": -30,

        "business_outlook_score": 75,
        "overreaction_score": 80,

        "source_quality_score": 85,
        "risk_score": 40,
        "uncertainty_score": 35,

        "summary": "Synthetic test scenario. No real news analyzed.",

        "opportunities": [
            "Hypothetical market overreaction"
        ],

        "risks": [
            "Hypothetical operational delays"
        ],

        "sources": [],
        "data_status": "mock"
    }
