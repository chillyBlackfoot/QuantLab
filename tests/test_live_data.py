from datetime import date
import pandas as pd
import pytest

from core.models.market_bar import MarketBar
from market_engine import live_data as ld


def test_cutoff_weekday():
    # 12:14 local, 15m delay -> latest usable bar ends 11:45 local.
    t = ld.scan_target("2026-11-27T11:14:00Z")
    assert t.end == pd.Timestamp("2026-11-27T10:45:00Z")
    assert not t.complete


def test_weekend():
    t = ld.scan_target("2026-11-29T09:00:00Z")
    assert t.session.date() == date(2026, 11, 27)
    assert t.end == pd.Timestamp("2026-11-27T16:30:00Z")
    assert t.complete


def test_before_first_bar():
    t = ld.scan_target("2026-11-27T08:10:00Z")
    assert t.session.date() == date(2026, 11, 26)
    assert t.complete


def fixture_data(monkeypatch):
    monkeypatch.setattr(ld, "INTRADAY_VOLUME_WINDOW", 2)
    monkeypatch.setattr(ld, "MIN_INTRADAY_VOLUME_DAYS", 2)
    target = ld.scan_target("2026-11-27T09:15:00Z")
    cal = ld.calendar()
    sessions = [target.session]
    for _ in range(2):
        sessions.append(cal.previous_session(sessions[-1]))
    frames = []
    daily = []
    for i, session in enumerate(sessions):
        index = pd.date_range(cal.session_open(session), periods=5, freq="15min")
        # First 4 intervals are allowed. Fifth is future relative to cutoff.
        vol = 300 if i == 0 else 100
        frames.append(pd.DataFrame({
            "Open": [100]*5, "High": [102]*4+[999], "Low": [99]*5,
            "Close": [101]*4+[999], "Volume": [vol]*4+[99999],
        }, index=index))
        daily.append(MarketBar("ENR.DE", session.date(), "EUR", 100, 999, 90, 999 if i == 0 else 100, 1000))
    return target, list(reversed(daily)), pd.concat(frames)


def test_snapshot_volume_and_no_lookahead(monkeypatch):
    target, daily, frame = fixture_data(monkeypatch)
    snapshot = ld.build_snapshot("ENR.DE", daily, frame, target, "2026-11-27T09:15:00Z")
    assert snapshot.volume_ratio == pytest.approx(3)
    assert snapshot.volume_samples == 2
    assert snapshot.bars[-1].close == 101
    assert snapshot.bars[-1].high == 102
    assert snapshot.bars[-1].volume == 1200


def test_missing_current_interval_rejected(monkeypatch):
    target, daily, frame = fixture_data(monkeypatch)
    frame = frame.drop(ld.calendar().session_open(target.session))
    with pytest.raises(ValueError, match="Missing 15m bars"):
        ld.build_snapshot("ENR.DE", daily, frame, target, "2026-11-27T09:15:00Z")


def test_missing_historical_volume_not_zero(monkeypatch):
    target, daily, frame = fixture_data(monkeypatch)
    previous = ld.calendar().previous_session(target.session)
    frame.loc[ld.calendar().session_open(previous), "Volume"] = float("nan")
    snapshot = ld.build_snapshot("ENR.DE", daily, frame, target, "2026-11-27T09:15:00Z")
    assert snapshot.volume_ratio is None
    assert snapshot.volume_samples == 1
