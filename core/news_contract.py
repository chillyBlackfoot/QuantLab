"""Shared boundary for real news analysis. No provider-specific imports."""
from datetime import datetime
from math import isfinite


def parse_timestamp(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("News timestamp must include timezone")
    return stamp


def validate_news(news: dict, ticker: str, cutoff: str) -> None:
    # Validate information availability, not the AI generation time.
    limit = parse_timestamp(cutoff)
    if news.get("ticker") != ticker:
        raise ValueError("News ticker mismatch")
    assessed = parse_timestamp(news["as_of"])
    if assessed > limit:
        raise ValueError("News assessment unavailable at cutoff")
    if news.get("data_status") != "ok" or news.get("is_mock") or news.get("assessment_method") == "mock":
        raise ValueError("News data not ready for a real assessment")
    sources = news.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("News sources missing")
    for source in sources:
        if not source.get("url") or not source.get("provider"):
            raise ValueError("News source URL or provider missing")
        published = parse_timestamp(source["published_at"])
        available = parse_timestamp(source.get("available_at", source["published_at"]))
        if not published <= available <= assessed:
            raise ValueError("News source unavailable at the decision cutoff")
    # Required numerical fields must be finite and within their ranges.
    for key in ("sentiment_score", "economic_impact_score",
                "business_outlook_score", "overreaction_score",
                "source_quality_score", "risk_score", "uncertainty_score"):
        value = news.get(key)
        lower = -100 if key in ("sentiment_score", "economic_impact_score") else 0
        if type(value) not in (int, float) or not isfinite(value) or not lower <= value <= 100:
            raise ValueError(f"Invalid news score: {key}")
    for key in ("event_type", "summary"):
        if not isinstance(news.get(key), str) or not news[key].strip():
            raise ValueError(f"Missing news field: {key}")
    for key in ("opportunities", "risks"):
        if not isinstance(news.get(key), list) or not all(isinstance(x, str) for x in news[key]):
            raise ValueError(f"Invalid news list: {key}")
