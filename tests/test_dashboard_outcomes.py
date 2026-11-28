from datetime import date, datetime, timezone
import pandas as pd
import pytest
from dashboard.outcomes import evaluate, session_dates, distinct_recent, historical_outcome
from demo.replay import SCENARIO, TICKER, EVENT_DATE, timestamp


def frame(dates, opens, closes):
    return pd.DataFrame({'Open':opens,'Close':closes},index=pd.to_datetime(dates))


def test_no_weekend_or_incomplete_session():
    cutoff='2023-10-27T18:00:00+02:00'  # Friday
    assert session_dates(cutoff,datetime(2023,10,29,12,tzinfo=timezone.utc))==[]
    assert session_dates(cutoff,datetime(2023,10,30,14,tzinfo=timezone.utc))==[]
    assert session_dates(cutoff,datetime(2023,10,30,19,tzinfo=timezone.utc))==[date(2023,10,30)]


def test_report_session_excluded_even_when_intraday():
    dates=session_dates('2023-10-26T12:00:00+02:00',datetime(2023,10,27,20,tzinfo=timezone.utc))
    assert dates==[date(2023,10,27)]


def test_next_open_returns_and_no_future_data():
    dates=[date(2023,10,27),date(2023,10,30)]
    all_days=[date(2023,10,26),*dates,date(2023,10,31)]
    s=frame(all_days,[50,100,110,200],[50,110,90,200])
    b=frame(all_days,[50,100,105,200],[50,105,104,200])
    result=evaluate(s,b,dates)
    assert result['entry_price']==100
    assert result['stock_return_pct']==pytest.approx(-10)
    assert result['benchmark_return_pct']==pytest.approx(4)
    assert result['returns'][1]['stock']==pytest.approx(10)
    assert 5 not in result['returns']
    assert len(result['path'])==2


def test_missing_prices_never_skip_first_session_or_fill_gap():
    dates=[date(2023,10,27),date(2023,10,30),date(2023,10,31)]
    s=frame(dates,[100]*3,[105,110,115]); b=s.copy()
    assert evaluate(s,b.iloc[1:],dates)['status']=='unavailable'
    r=evaluate(s,b.iloc[[0,2]],dates)
    assert r['status']=='partial' and r['sessions']==1
    assert evaluate(s,b,[])['status']=='pending'


def test_duplicate_events_removed():
    reports=[{'ticker':'ENR.DE','scenario_id':'case','report_id':'1'}, {'ticker':'ENR.DE','scenario_id':'case','report_id':'2'}, {'ticker':'SAP.DE','event_key':'a','report_id':'3'}, {'ticker':'SAP.DE','event_key':'b','report_id':'4'}, {'ticker':'BMW.DE','report_id':'5'}]
    assert [r['report_id'] for r in distinct_recent(reports)]==['1','3','4']


def test_existing_replay_no_decision_required():
    r={'ticker':TICKER,'scenario_id':SCENARIO,'mode':'replay','as_of':timestamp(EVENT_DATE)}
    result=historical_outcome(r)
    assert result['status']=='complete' and result['sessions']==15
    assert result['stock_return_pct']==pytest.approx(50.540606,abs=1e-5)
    assert result['benchmark_return_pct']==pytest.approx(6.976298,abs=1e-5)
    assert result['entry_date']=='2023-10-27' and result['exit_date']=='2023-11-16'
    assert 'choice' not in result and 'virtual_return_pct' not in result
