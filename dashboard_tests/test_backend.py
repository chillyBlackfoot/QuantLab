from dataclasses import dataclass
from types import SimpleNamespace
import sys
import pandas as pd
import pytest
from dashboard import backend as B


def frame(dates, prices):
    return pd.DataFrame({'close':prices},index=pd.to_datetime(dates))


def event(**kwargs):
    return {'report_id':'r1','event_key':'e1','mode':'replay','ticker':'SAP.DE',
            'as_of':'2026-11-20','market':{'price':100}, **kwargs}


def test_performance_trading_days():
    stock=frame(['2026-11-20','2026-11-23','2026-11-24','2026-11-25'],[100,106,103,104])
    dax=frame(['2026-11-20','2026-11-23','2026-11-24','2026-11-25'],[100,101,101,102])
    r=event(prediction={'trained':True,'compatible':True,'direction':'up','horizon_days':3,'threshold_pct':5})
    p=B.performance(r,stock,dax,'2026-11-25 19:00')
    assert p['r1']==pytest.approx(6)
    assert p['r3']==pytest.approx(4)
    assert p['benchmark']==pytest.approx(2)
    assert p['direction_correct'] is True


def test_pending_and_no_lookahead():
    stock=frame(['2026-11-20','2026-11-23','2026-11-24','2026-11-25'],[100,106,103,104])
    p=B.performance(event(),stock,stock,'2026-11-23 12:00')
    assert p['r1'] is None and p['r3'] is None
    assert p['return']==pytest.approx(6) # latest available observation, not a completed evaluation
    assert list(B.as_of_history(stock,'2026-11-23 12:00').close)==[100]
    assert list(B.as_of_history(stock,'2026-11-23').close)==[100,106]


def test_unique_events_keep_original():
    r1=event(); r2=event(report_id='r2',as_of='2026-11-21'); r3=event(report_id='r3',event_key='e2',as_of='2026-11-22')
    assert [r['report_id'] for r in B.unique_events([r3,r2,r1])]==['r3','r1']


def test_article_dedup():
    r=event(news={'articles':[{'title':'A','url':'https://example.org','priority_score':80}], 'sources':[{'url':'https://example.org','publisher':'X'}]})
    assert B.report_articles(r)==[{'title':'A','url':'https://example.org','priority_score':80,'publisher':'X'}]


def test_history_uses_backend(monkeypatch):
    @dataclass
    class Bar:
        trading_date:str
        close:float
    monkeypatch.setitem(sys.modules,'market_engine.collector',SimpleNamespace(get_market_bars=lambda ticker,period:[Bar('2026-11-20',100),Bar('2026-11-23',105)]))
    df=B.history('SAP.DE','5d')
    assert B.daily_change(df)==pytest.approx(5)
    assert len(df)==2


def test_reports_use_backend(monkeypatch):
    monkeypatch.setitem(sys.modules,'core.database',SimpleNamespace(get_reports=lambda mode:[event(),event(mode='live')]))
    assert len(B.reports('replay'))==1


def test_missing_reference_and_truncated_history():
    stock=frame(['2026-11-23','2026-11-24','2026-11-25'],[106,103,104])
    p=B.performance(event(),stock,stock,'2026-11-25 19:00')
    assert p['r1'] is None and p['r3'] is None
    assert 'error' in B.performance(event(market={}),stock,stock)
