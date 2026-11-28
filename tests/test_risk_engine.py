from types import SimpleNamespace
import exchange_calendars as xc
import numpy as np
import pandas as pd
import pytest
from market_engine.risk_engine import assess_quantitative_risk, correlation_matrix


def bars():
    dates = xc.get_calendar('XETR').sessions_in_range('2023-01-02', '2023-06-30')
    returns = np.resize([0.01, -0.02, 0.015], len(dates)-1)
    s = 100 * np.r_[1, np.cumprod(1 + 2 * returns)]
    b = 100 * np.r_[1, np.cumprod(1 + returns)]
    return ([SimpleNamespace(trading_date=d.date(), close=x) for d,x in zip(dates,s)],
            [SimpleNamespace(trading_date=d.date(), close=x) for d,x in zip(dates,b)])


def test_beta_and_tail():
    s,b = bars()
    r = assess_quantitative_risk(s,b,True)
    assert r['beta'] == pytest.approx(2)
    assert r['benchmark_correlation'] == pytest.approx(1)
    assert r['var_95_daily_pct'] == pytest.approx(4)
    assert r['expected_shortfall_95_daily_pct'] == pytest.approx(4)
    assert r['max_drawdown_60d_pct'] < 0
    assert r['trend_samples'] == 60


def test_partial_bar_excluded():
    s,b = bars()
    s[-1].close = 1
    assert assess_quantitative_risk(s,b,False) == assess_quantitative_risk(s[:-1],b[:-1],True)


def test_missing_recent_session():
    s,b = bars()
    assert assess_quantitative_risk(s[:-5]+s[-4:],b,True)['data_status'] == 'insufficient'


def test_correlation():
    s,b = bars()
    p = pd.DataFrame([{'ticker':t,'date':x.trading_date,'close':x.close} for t,seq in [('A.DE',s),('^GDAXI',b)] for x in seq])
    m = correlation_matrix(p,'2023-06-30')
    assert m.loc['A.DE','^GDAXI'] == pytest.approx(1)
