import exchange_calendars as xc
import pandas as pd
import pytest
from ml_engine.targets import build_targets


def prices():
    days = xc.get_calendar('XETR').sessions_in_range('2023-10-23', '2023-11-10')
    return pd.DataFrame([
        {'ticker': ticker, 'date': day.date().isoformat(), 'close': values[i]}
        for ticker, values in [('A.DE', [100, 106, 94] + [102] * (len(days)-3)),
                               ('^GDAXI', [100] * len(days))]
        for i, day in enumerate(days)])


def test_bidirectional_targets():
    result = build_targets(prices())
    row = result[(result.horizon == 3)].iloc[0]
    assert row.upside_event == row.downside_event == 1
    assert row.final_return_pct == pytest.approx(2)
    assert row.max_future_return_pct == pytest.approx(6)
    assert row.min_future_return_pct == pytest.approx(-6)
    assert row.relative_future_return_pp == pytest.approx(2)
    assert row.label_end.startswith('2023-10-26')
    assert set(result.horizon) == {3, 10}

def test_extended_targets():

    result = build_targets(prices())

    row = result[
        result.horizon == 3
    ].iloc[0]

    assert row.future_return_pct == pytest.approx(2)

    assert row.future_max_loss_pct == pytest.approx(6)

    assert row.future_relative_return_pp == pytest.approx(2)

    assert row.future_recovery_pct == pytest.approx(
        (102 / 94 - 1) * 100
    )

    assert row.profitable_event == 1


def test_no_loss_targets():

    p = prices()

    p["close"] = 100.0

    result = build_targets(p)

    assert (result.future_return_pct == 0).all()

    assert (result.future_max_loss_pct == 0).all()

    assert (result.future_recovery_pct == 0).all()

    assert (result.profitable_event == 0).all()


def test_target_ranges():

    result = build_targets(prices())

    assert (result.future_max_loss_pct >= 0).all()

    assert (result.future_max_loss_pct <= 100).all()

    assert (result.future_recovery_pct >= 0).all()

    assert set(result.profitable_event.unique()) <= {0, 1}
def test_missing_session_not_skipped():
    p = prices()
    p = p[~((p.ticker == 'A.DE') & (p.date == '2023-10-24'))]
    result = build_targets(p)
    assert not result.as_of.str.startswith('2023-10-23').any()
