import pytest
from core.database import (
    init_db, save_report, get_reports, get_report,
    save_decision, get_decision, save_outcome, get_outcome
)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.db"
    init_db(path)
    return path


def sample_report(report_id="r1", mode="mock"):
    return {
        "report_id": report_id, "ticker": "ENR.DE",
        "as_of": "2023-10-26T16:00:00Z", "mode": mode,
        "market": {"price": 100}, "news": {"data_status": "mock"},
        "opportunity_score": 76.5, "assessment": "INVESTIGATE"
    }


def test_report_roundtrip(db):
    report = sample_report()
    assert save_report(report, db_path=db) == "r1"
    assert get_report("r1", db) == report
    assert get_reports("mock", db) == [report]
    assert get_reports("live", db) == []
    assert get_report("missing", db) is None


def test_duplicate_event(db):
    assert save_report(sample_report(), "event1", db) == "r1"
    assert save_report(sample_report("r2"), "event1", db) == "r1"
    assert save_report(sample_report("r3", "replay"), "event1", db) == "r3"
    assert len(get_reports(db_path=db)) == 2


def test_decision_and_outcome(db):
    save_report(sample_report(), db_path=db)
    outcome = {"as_of": "2023-11-02T16:00:00Z", "return_pct": 10.0}
    assert get_outcome("r1", db) is None
    with pytest.raises(ValueError):
        save_outcome("r1", outcome, db)
    assert save_decision("r1", "BUY", db)
    assert not save_decision("r1", "SKIP", db)
    assert get_decision("r1", db)["choice"] == "BUY"
    with pytest.raises(ValueError):
        save_outcome("r1", {"as_of": "2023-10-25T16:00:00Z"}, db)
    assert save_outcome("r1", outcome, db)
    assert get_outcome("r1", db) == outcome
    assert not save_outcome("r1", outcome, db)

