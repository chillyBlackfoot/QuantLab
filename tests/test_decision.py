
import pytest

from core.decision_engine import build_report
from demo.mock_news import mock_news_assessment


AS_OF = "2026-11-27T16:00:00Z"


# Reusable synthetic test data.
@pytest.fixture
def inputs():

    market = {
        "ticker": "ENR.DE",
        "as_of": AS_OF,
        "stabilization_score": 60,
        "data_status": "mock"
    }

    news = mock_news_assessment("ENR.DE", AS_OF)

    return market, news


# Test different investment and risk scenarios.
@pytest.mark.parametrize("changes, expected", [

    ({}, "INVESTIGATE"),

    (
        {"risk_score": 90},
        "HIGH_RISK"
    ),

    (
        {"source_quality_score": 20},
        "INSUFFICIENT_EVIDENCE"
    ),

    (
        {"uncertainty_score": 90},
        "INSUFFICIENT_EVIDENCE"
    ),

    (
        {"overreaction_score": 30},
        "MONITOR"
    ),

    (
        {
            "overreaction_score": 0,
            "business_outlook_score": 0
        },
        "SKIP"
    )

])
def test_decision(inputs, changes, expected):

    market, news = inputs
    news.update(changes)

    report = build_report(
        market,
        news,
        as_of=AS_OF,
        mode="mock"
    )

    assert report["assessment"] == expected


# Verify the mathematical calculation.
def test_score(inputs):

    report = build_report(
        *inputs,
        as_of=AS_OF,
        mode="mock"
    )

    assert report["opportunity_score"] == pytest.approx(76.5)


# Mock data must not be accepted in live mode.
def test_mock_blocked_in_live(inputs):

    report = build_report(*inputs, as_of=AS_OF)

    assert report["assessment"] == "INSUFFICIENT_EVIDENCE"


# Prevent future information from affecting decisions.
def test_future_data(inputs):

    market, news = inputs

    news["as_of"] = "2026-11-28T16:00:00Z"

    report = build_report(
        market,
        news,
        as_of=AS_OF,
        mode="mock"
    )

    assert report["assessment"] == "INSUFFICIENT_EVIDENCE"


# Missing indicators must not generate false scores.
def test_missing_score(inputs):

    market, news = inputs

    market["stabilization_score"] = None

    report = build_report(
        market,
        news,
        as_of=AS_OF,
        mode="mock"
    )

    assert report["opportunity_score"] is None
