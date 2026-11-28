
from datetime import datetime
from math import isfinite, isclose
from uuid import uuid4

from configs import decision as cfg

from core.schemas import (
    MarketAssessment,
    NewsAssessment,
    InvestmentReport,
    Mode
)


# Check whether a score is a valid number between 0 and 100.
def valid_score(value) -> bool:

    return (
        type(value) in (int, float)
        and isfinite(value)
        and 0 <= value <= 100
    )


# Convert ISO timestamps to datetime objects.
def parse_time(value: str) -> datetime:

    timestamp = datetime.fromisoformat(value)

    if timestamp.utcoffset() is None:
        raise ValueError("Timestamp must include timezone")

    return timestamp


def build_report(
        market: MarketAssessment,
        news: NewsAssessment,
        #*,
        as_of: str,
        mode: Mode = "live"
) -> InvestmentReport:

    # -----------------------------------------
    # 1. VALIDATE INPUT
    # -----------------------------------------

    if mode not in ("live", "replay", "mock"):
        raise ValueError("Invalid report mode")

    # Never combine data from different companies.
    if market["ticker"] != news["ticker"]:
        raise ValueError("Market and news ticker do not match")

    cutoff = parse_time(as_of)

    # -----------------------------------------
    # 2. INITIALIZE REPORT
    # -----------------------------------------

    # Default to insufficient evidence until validated.
    report: InvestmentReport = {
        "report_id": str(uuid4()),
        "ticker": market["ticker"],
        "as_of": as_of,

        "market": market,
        "news": news,

        "opportunity_score": None,
        "assessment": "INSUFFICIENT_EVIDENCE",

        "score_breakdown": {},
        "reasons": [],
        "next_steps": [
            "Collect missing or verified data."
        ],

        "mode": mode
    }

    # -----------------------------------------
    # 3. TIMESTAMP VALIDATION
    # -----------------------------------------

    # Prevent future information from influencing decisions.
    # Prevent look-ahead bias.
    # Only information available at the decision cutoff is allowed.
    # Forecasts about future events are valid if already published.

    try:
        for data in (market, news):
            data_as_of = parse_time(data["as_of"])
            if data_as_of > cutoff:
                report["reasons"].append(
                    "Information was not available at decision time."
                )
                return report

    except (ValueError, TypeError, KeyError):
        report["reasons"].append(
            "Missing or invalid information timestamp."
        )
        return report

    # -----------------------------------------
    # 4. DATA QUALITY GATE
    # -----------------------------------------

    # Synthetic data is only allowed in mock mode.
    if mode == "mock":

        market_ok = market.get("data_status") in (
            "ok", "partial", "unverified", "mock"
        )

        news_ok = news.get("data_status") in (
            "ok", "mock"
        )

    else:

        market_ok = (
            market.get("data_status") in ("ok", "partial")
            and bool(market.get("sources"))
        )

        news_ok = (
            news.get("data_status") == "ok"
            and bool(news.get("sources"))
        )

    if not market_ok or not news_ok:

        report["reasons"].append(
            "Market or news evidence unavailable or unverified."
        )

        return report

    # Central validation: direct callers must not bypass source timestamps.
    if mode != "mock":
        from core.news_contract import validate_news
        try:
            validate_news(news, market["ticker"], as_of)
            if mode == "live" and news.get("assessment_method") == "manual_demo_rubric":
                raise ValueError("Manual replay scores are not live evidence")
        except (ValueError, KeyError, TypeError, AttributeError):
            report["reasons"].append("Invalid or unavailable news evidence.")
            return report

    # -----------------------------------------
    # 5. RISK AND EVIDENCE SCORES
    # -----------------------------------------

    risk = news.get("risk_score")
    uncertainty = news.get("uncertainty_score")
    quality = news.get("source_quality_score")

    if not all(
        valid_score(v)
        for v in (risk, uncertainty, quality)
    ):
        report["reasons"].append(
            "Invalid risk or evidence scores."
        )
        return report

    # Block assessment if evidence is insufficient.
    if (
        quality < cfg.MIN_SOURCE_QUALITY
        or uncertainty > cfg.MAX_UNCERTAINTY
    ):
        report["reasons"].append(
            "Low source quality or high uncertainty."
        )
        return report

    # -----------------------------------------
    # 6. OPPORTUNITY FACTORS
    # -----------------------------------------

    # Each factor contains its score and weight.
    factors = {
        "overreaction": (
            news.get("overreaction_score"),
            cfg.OVERREACTION_WEIGHT
        ),

        "business_outlook": (
            news.get("business_outlook_score"),
            cfg.BUSINESS_OUTLOOK_WEIGHT
        ),

        "evidence_quality": (
            quality,
            cfg.EVIDENCE_WEIGHT
        ),

        "stabilization": (
            market.get("stabilization_score"),
            cfg.STABILIZATION_WEIGHT
        )
    }

    # Ensure all weights sum up to 100%.
    weights = [
        weight for _, weight in factors.values()
    ]

    if (
        any(w < 0 for w in weights)
        or not isclose(sum(weights), 1.0)
    ):
        raise ValueError(
            "Weights must be nonnegative and sum to 1"
        )

    # -----------------------------------------
    # 7. WEIGHTED OPPORTUNITY SCORE
    # -----------------------------------------

    if all(
        valid_score(value)
        for value, _ in factors.values()
    ):

        # Document each factor's contribution.
        report["score_breakdown"] = {
            name: {
                "score": value,
                "weight": weight,
                "contribution": round(value * weight, 2)
            }
            for name, (value, weight) in factors.items()
        }

        # Calculate the weighted sum.
        score = sum(
            value * weight
            for value, weight in factors.values()
        )

        report["opportunity_score"] = round(score, 2)

    else:
        score = None

    # -----------------------------------------
    # 8. FINAL DECISION
    # -----------------------------------------

    # High risk overrides a positive opportunity score.
    if risk >= cfg.HIGH_RISK_THRESHOLD:

        report["assessment"] = "HIGH_RISK"

        report["reasons"].append(
            "Risk threshold exceeded."
        )

        report["next_steps"] = [
            "Review the identified risks before proceeding."
        ]

    elif score is None:

        report["reasons"].append(
            "Missing or invalid opportunity factors."
        )

    elif score >= cfg.INVESTIGATE_THRESHOLD:

        report["assessment"] = "INVESTIGATE"

        report["reasons"].append(
            "Opportunity threshold reached."
        )

        report["next_steps"] = [
            "Verify company fundamentals and alternative explanations."
        ]

    elif score >= cfg.MONITOR_THRESHOLD:

        report["assessment"] = "MONITOR"

        report["reasons"].append(
            "Moderate opportunity score."
        )

        report["next_steps"] = [
            "Monitor price and new company information."
        ]

    else:

        report["assessment"] = "SKIP"

        report["reasons"].append(
            "Opportunity score below monitoring threshold."
        )

        report["next_steps"] = [
            "Reassess only if new evidence appears."
        ]

    return report
