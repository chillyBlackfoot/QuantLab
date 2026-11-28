"""Offline dashboard integration tests. Actual model replay can be tested with the CLI below."""
import sys
from types import SimpleNamespace
from datetime import timedelta
import pandas as pd
import pytest
from dashboard import workspace as W

AT='2026-11-23T17:00:00+00:00'


def test_replay_dates_select_real_market_sessions(tmp_path):
    p=tmp_path/'forecasts.csv'
    pd.DataFrame([
        {'as_of':AT,'model_group':'market','decision_eligible':True},
        {'as_of':'2026-11-24T17:00:00+00:00','model_group':'market','decision_eligible':True},
        {'as_of':'2026-11-25T17:00:00+00:00','model_group':'market_control','decision_eligible':False},
        {'as_of':AT,'model_group':'news','decision_eligible':True},
    ]).to_csv(p,index=False)
    assert W.replay_dates(p)==['2026-11-24T17:00:00+00:00',AT]


def article(**updates):
    return dict({'ticker':'SAP.DE','article_id':'a','published_at':'2026-11-23T08:00:00+00:00','available_at':'2026-11-23T09:00:00+00:00','scores_available_at':'2026-11-23T09:00:00+00:00','enrichment_scores_available_at':'2026-11-23T09:00:00+00:00','sentiment_score':75,'title':'Original'},**updates)


def test_replay_filters_future_news_versions_and_scores():
    a=article();b=article(title='Future revision',available_at='2026-11-24T09:00:00+00:00');c=article(article_id='b',title='Late score',enrichment_scores_available_at='2026-11-24T09:00:00+00:00')
    result=W.archived_news([a,b,c],AT)
    by={x['article_id']:x for x in result}
    assert by['a']['title']=='Original'
    assert by['a']['sentiment_score']==75
    assert 'sentiment_score' not in by['b']
    assert by['a']['direct_tickers']==['SAP.DE']
    assert 'Reconstructed' in by['a']['verification_status']


def test_replay_no_cross_ticker_merge():
    rows=W.archived_news([article(),article(ticker='BMW.DE',sentiment_score=-40)],AT)
    assert len(rows)==2 and {x['sentiment_score'] for x in rows}=={75,-40}


def test_daily_market_requires_exact_completed_session(monkeypatch):
    import exchange_calendars as xc
    day=pd.Timestamp(AT).date()
    dates=pd.DatetimeIndex(xc.get_calendar('XETR').sessions_in_range(str(day-timedelta(days=550)),str(day))[-253:]).tz_localize(None)
    frame=pd.DataFrame({'open':100.,'high':101.,'low':99.,'close':100.,'volume':1000},index=dates)
    future=frame.iloc[[-1]].copy();future.index=[dates[-1]+pd.Timedelta(days=1)];future['close']=9999.
    raw=pd.concat([frame,future]);seen=[]
    def assess(ticker,a,b,cutoff):
        seen.append((a,b));return {'price':float(a.iloc[-1].close),'triggered':False}
    monkeypatch.setitem(sys.modules,'ml_engine.dataset',SimpleNamespace(assess_daily=assess,session_cutoff=lambda d:pd.Timestamp(str(d)+'T18:00:00',tz='Europe/Berlin').tz_convert('UTC')))
    m=W.daily_market(raw,raw,'SAP.DE',AT)
    assert len(seen[0][0])==253 and m['price']==100
    assert m['sources'][0]['provider']=='Yahoo Finance via yfinance'
    with pytest.raises(ValueError,match='Incomplete'): W.daily_market(frame.iloc[:-1],frame,'SAP.DE',AT)
    with pytest.raises(ValueError,match='original daily cutoff'): W.daily_market(frame,frame,'SAP.DE','2026-11-23T12:00:00Z')


def test_research_context_keeps_original_gate_and_signal_cutoff(monkeypatch):
    seen=[]
    def build(m,n,*,as_of,mode):
        seen.append(n);return {'market':m,'news':n,'mode':mode,'ticker':m['ticker'],'as_of':as_of,'assessment':'INSUFFICIENT_EVIDENCE','opportunity_score':None}
    monkeypatch.setitem(sys.modules,'core.decision_engine',SimpleNamespace(build_report=build))
    market={'ticker':'SAP.DE','as_of':AT,'triggered':True,'price':100}
    signal={'ticker':'SAP.DE','as_of':AT,'action':'BUY','reason':'Stored model reason'}
    r=W.research_context('SAP.DE','replay',AT,market,signal,[article()])
    assert r['assessment']=='INSUFFICIENT_EVIDENCE' and r['opportunity_score'] is None
    assert r['v2_action']=='BUY' and r['origin']=='daily_research' and seen[0]['data_status']=='partial'
    assert not seen[0]['sources']
    r2=W.research_context('SAP.DE','replay',AT,market,dict(signal,as_of='2026-11-24T17:00:00Z'))
    assert 'v2_action' not in r2


def test_research_uses_existing_report_services(monkeypatch):
    calls=[];sig={'ticker':'SAP.DE','signal_at':AT,'action':'BUY'}
    def read(ticker,*,session,mode):
        calls.append((ticker,session,mode));return sig if ticker=='SAP.DE' else None
    def evidence(ticker,cutoff):
        calls.append((ticker,cutoff.isoformat()));return {'ticker':ticker},[{'title':'Evidence'}]
    monkeypatch.setitem(sys.modules,'intelligence_engine.research_report_service',SimpleNamespace(read_saved_signal=read,render_saved_signal=lambda x:'Original signal report',read_news_evidence=evidence))
    def generate(report,*,news_features,articles):
        assert report['as_of']==AT and news_features=={'ticker':'SAP.DE'} and articles==[{'title':'Evidence'}]
        return 'Existing report generator output'
    monkeypatch.setitem(sys.modules,'intelligence_engine.report_generator',SimpleNamespace(generate_research_report=generate))
    assert W.signal_report('SAP.DE','live','2026-11-23')==(sig,'Original signal report')
    assert W.signal_report('BMW.DE','live')==(None,None)
    r={'ticker':'SAP.DE','mode':'live','as_of':AT,'v2_action':'BUY','v2_reason':'Real reason'}
    text=W.render_research(r)
    assert 'Existing report generator output' in text and 'Signal: BUY' in text and 'Real reason' in text
    assert ('SAP.DE','2026-11-23','live') in calls


def test_live_news_failure_does_not_hide_market_research(monkeypatch):
    import sqlite3
    def analyze(*args):raise sqlite3.OperationalError('database locked')
    monkeypatch.setitem(sys.modules,'intelligence_engine.news_evidence',SimpleNamespace(analyze_news=analyze))
    monkeypatch.setitem(sys.modules,'core.decision_engine',SimpleNamespace(build_report=lambda m,n,**kwargs:{'market':m,'news':n,**kwargs,'opportunity_score':None,'assessment':'INSUFFICIENT_EVIDENCE','ticker':m['ticker']}))
    m={'ticker':'SAP.DE','as_of':AT,'price':100}
    r=W.research_context('SAP.DE','live',AT,m)
    assert r['market']['price']==100 and r['news']['data_status']=='unavailable' and r['opportunity_score'] is None
