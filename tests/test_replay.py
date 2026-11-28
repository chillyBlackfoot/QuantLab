import json
import sys
from types import ModuleType, SimpleNamespace
from uuid import uuid4

import pandas as pd
import pytest

from demo import replay
from core.database import get_decision, save_decision, get_outcome


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    data = tmp_path / "historical"
    data.mkdir()
    db = tmp_path / "replay.db"
    (data / "metadata.json").write_text(json.dumps({
        "provider": "Synthetic test fixture", "retrieved_at": "2026-11-27T19:00:00Z"
    }))
    # All prices below are synthetic, not actual historical quotes.
    past = pd.date_range("2023-10-23", "2023-10-26", freq="D")
    future = pd.DatetimeIndex(replay.outcome_sessions())
    for ticker in (replay.TICKER, replay.BENCHMARK):
        h, f = replay.filenames(ticker, data)
        pd.DataFrame({"Open": 100, "High": 101, "Low": 99, "Close": 100, "Volume": 1000}, index=past).to_csv(h, index_label="Date")
        pd.DataFrame({"Open": 100, "High": 110, "Low": 99, "Close": 110 if ticker == replay.TICKER else 100, "Volume": 1000}, index=future).to_csv(f, index_label="Date")

    # Isolate replay orchestration from the existing market and decision math.
    collector = ModuleType("market_engine.collector")
    collector.to_market_bars = lambda ticker, frame: [SimpleNamespace(trading_date=d.date()) for d in frame.index]
    assessment = ModuleType("market_engine.market_assessment")
    def assess(bars, benchmark, latest_bar_complete=False):
        assert latest_bar_complete
        assert bars[-1].trading_date == benchmark[-1].trading_date
        return {"ticker": replay.TICKER, "trading_date": bars[-1].trading_date.isoformat(), "triggered": False}
    assessment.assess_market = assess
    engine = ModuleType("core.decision_engine")
    engine.build_report = lambda market, news, as_of, mode: {
        "report_id": str(uuid4()), "ticker": market["ticker"], "as_of": as_of,
        "market": market, "news": news, "mode": mode, "assessment": "MONITOR"
    }
    for module in (collector, assessment, engine):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return data, db


def test_baseline_cutoff(scenario):
    data, db = scenario
    result = replay.replay_step(replay.BASELINE_DATE, data, db)
    assert result["report"] is None
    assert result["market"]["trading_date"] == "2023-10-25"


def test_news_trigger_and_deduplication(scenario):
    data, db = scenario
    report = replay.replay_step(replay.EVENT_DATE, data, db)["report"]
    assert report["trigger_origin"] == "news"
    assert report["mode"] == "replay"
    assert replay.replay_step(replay.EVENT_DATE, data, db)["report"]["report_id"] == report["report_id"]


def test_future_source_rejected(scenario):
    data, db = scenario
    def future_news(ticker, cutoff):
        news = replay.historical_news()
        news["sources"][0]["published_at"] = "2023-10-27T12:00:00Z"
        return news
    with pytest.raises(ValueError, match="unavailable"):
        replay.replay_step(replay.EVENT_DATE, data, db, news_analyzer=future_news)


def test_outcome_locked_until_decision(scenario, monkeypatch):
    data, db = scenario
    report_id = replay.replay_step(replay.EVENT_DATE, data, db)["report"]["report_id"]
    assert get_outcome(report_id, db) is None
    def forbidden(*args):
        pytest.fail("Future file opened before decision")
    monkeypatch.setattr(replay, "read_frame", forbidden)
    with pytest.raises(ValueError, match="Save a decision"):
        replay.reveal_outcome(report_id, data, db)


@pytest.mark.parametrize("choice,expected", [("BUY", 10.0), ("MONITOR", 0.0), ("SKIP", 0.0)])
def test_outcome_calculation(scenario, choice, expected):
    data, db = scenario
    report_id = replay.replay_step(replay.EVENT_DATE, data, db)["report"]["report_id"]
    assert save_decision(report_id, choice, db)
    outcome = replay.reveal_outcome(report_id, data, db)
    assert outcome["entry_date"] == "2023-10-27"
    assert outcome["stock_return_pct"] == 10.0
    assert outcome["virtual_return_pct"] == expected
    assert len(outcome["price_path"]) == 15
    assert outcome == get_outcome(report_id, db)


def test_analysis_never_reads_outcome_files(scenario, monkeypatch):
    data, db = scenario
    original = replay.read_frame
    def checked(path):
        assert path.name.endswith("_history.csv")
        return original(path)
    monkeypatch.setattr(replay, "read_frame", checked)
    replay.replay_step(replay.EVENT_DATE, data, db)


def test_fresh_run_preserves_old_decision(scenario):
    data, db = scenario
    old = replay.replay_step(replay.EVENT_DATE, data, db)["report"]
    assert save_decision(old["report_id"], "BUY", db)
    fresh = replay.replay_step(replay.EVENT_DATE, data, db, run_id="fresh")["report"]
    assert fresh["report_id"] != old["report_id"]
    assert get_decision(fresh["report_id"], db) is None
    assert get_decision(old["report_id"], db)["choice"] == "BUY"


def test_external_assessment_separate_from_manual(scenario):
    data, db = scenario
    old = replay.replay_step(replay.EVENT_DATE, data, db)["report"]
    def analyzer(ticker, cutoff):
        news = replay.historical_news()
        news["assessment_method"] = "synthetic_external_test"
        news["overreaction_score"] = 60
        return news
    fresh = replay.replay_step(replay.EVENT_DATE, data, db, news_analyzer=analyzer)["report"]
    assert fresh["report_id"] != old["report_id"]
    assert fresh["news"]["overreaction_score"] == 60


def test_historical_adapter_has_no_scores(scenario):
    data, db = scenario
    def analyzer(ticker, cutoff, evidence):
        assert set(evidence) == {"ticker", "as_of", "facts", "sources"}
        assert all(replay.datetime.fromisoformat(s["published_at"]) <= replay.datetime.fromisoformat(cutoff) for s in evidence["sources"])
        news = replay.historical_news()
        news["assessment_method"] = "synthetic_test"
        return news
    result = replay.replay_step(replay.EVENT_DATE, data, db, news_analyzer=replay.historical_adapter(analyzer))
    assert result["report"]["news"]["assessment_method"] == "synthetic_test"
