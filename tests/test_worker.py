from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
import worker
from core.database import get_reports


@pytest.fixture
def setup_worker(monkeypatch, tmp_path):
    db = tmp_path / "test.db"
    analyzed = []
    monkeypatch.setattr(worker, "WATCHLIST", {"A.DE": "A", "B.DE": "B"})
    monkeypatch.setattr(worker, "scan_target", lambda: SimpleNamespace(end="2026-11-27T10:00:00Z"))
    monkeypatch.setattr(worker, "get_live_snapshot", lambda ticker, target: SimpleNamespace(ticker=ticker))
    monkeypatch.setattr(worker, "assess_live_market", lambda stock, benchmark: {
        "ticker": stock.ticker, "trading_date": "2023-10-26",
        "triggered": stock.ticker == "A.DE"
    })

    def fake_analyzer(ticker, as_of, event_id):
        analyzed.append(ticker)
        return {"ticker": ticker, "as_of": as_of, "data_status": "mock"}

    def fake_report(market, news, *, as_of, mode):
        return {"report_id": str(uuid4()), "ticker": market["ticker"],
                "as_of": as_of, "mode": mode, "assessment": "MONITOR"}

    monkeypatch.setattr(worker, "build_report", fake_report)
    return db, analyzed, fake_analyzer


def test_market_trigger_and_deduplication(setup_worker):
    db, analyzed, analyzer = setup_worker
    assert worker.scan_once(news_analyzer=analyzer, db_path=db) == 1
    assert worker.scan_once(news_analyzer=analyzer, db_path=db) == 0
    assert analyzed == ["A.DE"]
    assert len(get_reports(mode="mock", db_path=db)) == 1


def test_news_trigger_without_market_anomaly(setup_worker):
    db, analyzed, analyzer = setup_worker
    probe = lambda ticker, cutoff: "event-123" if ticker == "B.DE" else None
    assert worker.scan_once(news_probe=probe, news_analyzer=analyzer, db_path=db) == 2
    assert worker.scan_once(news_probe=probe, news_analyzer=analyzer, db_path=db) == 0
    reports = {r["ticker"]: r for r in get_reports(db_path=db)}
    assert reports["B.DE"]["trigger_origin"] == "news"
    assert analyzed == ["A.DE", "B.DE"]


def test_ticker_failure_does_not_stop_scan(setup_worker, monkeypatch):
    db, analyzed, analyzer = setup_worker
    original = worker.get_live_snapshot

    def fetch(ticker, target):
        if ticker == "A.DE":
            raise RuntimeError("Synthetic download error")
        return original(ticker, target)

    monkeypatch.setattr(worker, "get_live_snapshot", fetch)
    assert worker.scan_once(news_probe=lambda ticker, cutoff: "event-123",
                            news_analyzer=analyzer, db_path=db) == 1
    assert analyzed == ["B.DE"]


def test_benchmark_failure(setup_worker, monkeypatch):
    db, analyzed, analyzer = setup_worker
    def fail(ticker, target):
        raise RuntimeError("Synthetic benchmark error")
    monkeypatch.setattr(worker, "get_live_snapshot", fail)
    assert worker.scan_once(news_analyzer=analyzer, db_path=db) == 0
    assert get_reports(db_path=db) == []


def test_live_requires_analyzer(setup_worker):
    db, _, _ = setup_worker
    with pytest.raises(ValueError, match="real news analyzer"):
        worker.scan_once(mode="live", db_path=db)


def test_mock_data_rejected_in_live(setup_worker):
    db, _, analyzer = setup_worker
    assert worker.scan_once(news_analyzer=analyzer, db_path=db, mode="live") == 0
    assert get_reports(mode="live", db_path=db) == []


def test_valid_live_news(setup_worker):
    db, _, _ = setup_worker
    from demo.replay import historical_news
    def analyzer(ticker, cutoff, event_id):
        news = historical_news()
        news.update(ticker=ticker, as_of=cutoff, assessment_method="synthetic_test")
        return news
    assert worker.scan_once(news_analyzer=analyzer, db_path=db, mode="live") == 1
    assert len(get_reports(mode="live", db_path=db)) == 1


def test_future_news_rejected_and_event_retried(setup_worker):
    db, _, _ = setup_worker
    from demo.replay import historical_news
    def analyzer(ticker, cutoff, event_id):
        news = historical_news()
        news.update(ticker=ticker, as_of=cutoff, assessment_method="synthetic_test")
        news["sources"][0]["published_at"] = "2099-01-01T00:00:00Z"
        return news
    assert worker.scan_once(news_analyzer=analyzer, db_path=db, mode="live") == 0
    assert get_reports(mode="live", db_path=db) == []
    def valid(ticker, cutoff, event_id):
        news = historical_news()
        news.update(ticker=ticker, as_of=cutoff, assessment_method="synthetic_test")
        return news
    assert worker.scan_once(news_analyzer=valid, db_path=db, mode="live") == 1
