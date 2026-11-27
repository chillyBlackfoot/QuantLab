
from typing import TypedDict, Literal


Mode = Literal["live", "replay", "mock"]


# Output of our Market Engine.
class MarketAssessment(TypedDict):

    ticker: str
    as_of: str

    price: float
    daily_return_pct: float
    benchmark_return_pct: float
    relative_return_pp: float

    volume_ratio: float | None

    anomaly_score: float
    stabilization_score: float | None

    triggered: bool
    data_status: str
    sources: list[dict]


# Output of our colleague's News Intelligence.
class NewsAssessment(TypedDict):

    ticker: str
    as_of: str
    event_type: str

    sentiment_score: float
    economic_impact_score: float
    business_outlook_score: float
    overreaction_score: float

    source_quality_score: float
    risk_score: float
    uncertainty_score: float

    summary: str
    opportunities: list[str]
    risks: list[str]

    sources: list[dict]
    data_status: str


# Final output of the Decision Engine.
class InvestmentReport(TypedDict):

    report_id: str
    ticker: str
    as_of: str

    market: MarketAssessment
    news: NewsAssessment

    opportunity_score: float | None
    assessment: str

    score_breakdown: dict
    reasons: list[str]
    next_steps: list[str]

    mode: Mode
