from types import SimpleNamespace
import json

import exchange_calendars as xc
import pytest

from configs import trading as cfg
from core.database import init_db
from core.trading_engine import (
    init_trading, decide_signal, review_session,
    advance_trade, get_trades, get_signals,
)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "trading_test.db"
    init_db(path)
    init_trading(path)
    return path


@pytest.fixture
def cal():
    return xc.get_calendar("XETR")


@pytest.fixture(autouse=True)
def strategy_defaults(monkeypatch):
    # Keep test expectations stable if strategy parameters change.
    monkeypatch.setattr(cfg, "MIN_HOLD_SESSIONS", 5)
    monkeypatch.setattr(cfg, "SELL_CONFIRM_SESSIONS", 3)
    monkeypatch.setattr(cfg, "HARD_STOP_PCT", None)


def report(assessment="INVESTIGATE", **changes):
    news = {
        "business_outlook_score": 80,
        "economic_impact_score": 30,
        "risk_score": 25,
    }
    news.update(changes)
    return {"assessment": assessment, "news": news}


def market(price=100, bearish=False):
    return {
        "price": price,
        "moving_average_short": 95 if bearish else 110,
        "moving_average_medium": 105 if bearish else 100,
        "return_20d_pct": -12 if bearish else 5,
        "return_60d_pct": -20 if bearish else 15,
    }


def position():
    return {
        "state": "OPEN",
        "entry_price": 100,
        "entry_thesis": json.dumps(report()["news"]),
    }


@pytest.mark.parametrize("r, expected", [
    (report(), "BUY"),
    (report(risk_score=80), "HOLD"),
    (report("MONITOR"), "HOLD"),
    (None, "HOLD"),
])
def test_entry(r, expected):
    action, _, _ = decide_signal(None, market(), r, 0, 0)
    assert action == expected


@pytest.mark.parametrize("m, r, held, streak, expected", [
    (market(88, True), report(), 2, 2, "HOLD"),
    (market(88), report(), 20, 0, "HOLD"),
    (market(88, True), report(), 10, 1, "HOLD"),
    (market(88, True), report(), 10, 2, "SELL"),
    (market(), report("MONITOR", business_outlook_score=35,
                      economic_impact_score=-50), 10, 2, "SELL"),
    (market(), report("HIGH_RISK", business_outlook_score=20,
                      economic_impact_score=-80, risk_score=95), 1, 0, "SELL"),
    (market(), report("INSUFFICIENT_EVIDENCE", business_outlook_score=20,
                      economic_impact_score=-80, risk_score=95), 10, 2, "HOLD"),
])
def test_exit(m, r, held, streak, expected):
    action, _, _ = decide_signal(position(), m, r, held, streak)
    assert action == expected


def snapshot(ticker, cal, session, opening, closing):
    # Minimal snapshot matching the fields used by advance_trade.
    return SimpleNamespace(
        ticker=ticker,
        target=SimpleNamespace(end=cal.session_close(session)),
        bars=[SimpleNamespace(
            trading_date=session.date(), open=opening, close=closing,
        )],
    )


def review(db, cal, day, m, r):
    return review_session(
        "mock", "ENR.DE", day, cal.session_close(day).isoformat(),
        m, r, cal, db,
    )


def advance(db, cal, day, opening, closing, dax_open=1000, dax_close=1000):
    advance_trade(
        "mock", snapshot("ENR.DE", cal, day, opening, closing),
        snapshot("^GDAXI", cal, day, dax_open, dax_close), db,
    )


def current(db):
    trades = get_trades(mode="mock", db_path=db)
    assert len(trades) == 1
    return trades[0]


@pytest.mark.parametrize("exit_open, expected", [(120, 20), (80, -20)])
def test_full_buy_hold_sell_cycle(db, cal, exit_open, expected):
    day = cal.date_to_session("2023-10-23")
    entry = cal.next_session(day)
    exit_signal = cal.next_session(entry)
    exit_day = cal.next_session(exit_signal)

    assert review(db, cal, day, market(), report())[0] == "BUY"
    assert current(db)["state"] == "PENDING_BUY"
    assert current(db)["return_pct"] is None

    # Signal-day prices cannot execute the next-day order.
    advance(db, cal, day, 95, 98)
    assert current(db)["state"] == "PENDING_BUY"
    assert current(db)["entry_price"] is None

    # Buy at the following open. A 10% loss is unrealized.
    advance(db, cal, entry, 100, 90, 1000, 1010)
    assert current(db)["state"] == "OPEN"
    assert current(db)["entry_price"] == 100
    assert current(db)["return_pct"] == pytest.approx(-10)
    assert review(db, cal, entry, market(90), report())[0] == "HOLD"

    # Emergency news triggers an exit, but not a retroactive fill.
    advance(db, cal, exit_signal, 91, 90, 1010, 1010)
    crisis = report("HIGH_RISK", risk_score=95,
                    business_outlook_score=20, economic_impact_score=-80)
    assert review(db, cal, exit_signal, market(90), crisis)[0] == "SELL"
    advance(db, cal, exit_signal, 91, 90)
    assert current(db)["state"] == "PENDING_SELL"
    assert current(db)["exit_price"] is None

    # Sell at the next open; later closing price is irrelevant.
    advance(db, cal, exit_day, exit_open, 125, 1050, 1100)
    trade = current(db)
    assert trade["state"] == "CLOSED"
    assert trade["exit_price"] == exit_open
    assert trade["return_pct"] == pytest.approx(expected)
    assert trade["benchmark_return_pct"] == pytest.approx(5)
    assert trade["relative_return_pp"] == pytest.approx(expected - 5)

    # Repeated scans cannot overwrite the realized return.
    advance(db, cal, exit_day, 130, 140)
    assert current(db)["return_pct"] == pytest.approx(expected)
    assert get_trades(mode="live", db_path=db) == []
    assert get_signals(mode="live", db_path=db) == []
    signals = get_signals(mode="mock", db_path=db)
    assert [s["action"] for s in signals] == ["SELL", "HOLD", "BUY"]


def test_confirmation_streak_and_duplicates(db, cal):
    day = cal.date_to_session("2023-10-23")
    entry = cal.next_session(day)
    review(db, cal, day, market(), report())
    advance(db, cal, entry, 100, 88)

    # First negative review after the minimum holding period.
    first = cal.session_offset(entry, 5)
    assert review(db, cal, first, market(88, True), report())[0] == "HOLD"
    assert current(db)["bad_streak"] == 1

    # Another scan on the same day is not another confirmation.
    assert review(db, cal, first, market(88, True), report()) is None
    assert current(db)["bad_streak"] == 1

    # A missing trading day breaks the confirmation streak.
    second = cal.session_offset(first, 2)
    assert review(db, cal, second, market(88, True), report())[0] == "HOLD"
    assert current(db)["bad_streak"] == 1
    third = cal.next_session(second)
    assert review(db, cal, third, market(88, True), report())[0] == "HOLD"
    assert current(db)["bad_streak"] == 2
    fourth = cal.next_session(third)
    assert review(db, cal, fourth, market(88, True), report())[0] == "SELL"
    assert current(db)["state"] == "PENDING_SELL"
