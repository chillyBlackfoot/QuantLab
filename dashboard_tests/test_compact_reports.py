"""Regression: compact dashboard report uses only one real report and exact-cutoff V2."""
from copy import deepcopy
from dashboard import workspace as W
from intelligence_engine import report_generator as G

AT='2026-11-27T17:00:00+00:00'

def fixture():
    report={'ticker':'SAP.DE','as_of':AT,'mode':'replay','origin':'daily_research',
            'market':{'ticker':'SAP.DE','as_of':AT,'data_status':'ok','price':95,
                      'daily_return_pct':-5,'sources':[{'provider':'Yahoo Finance'}]},
            'news':{},'assessment':'INSUFFICIENT_EVIDENCE','opportunity_score':None,
            'research_articles':[{'ticker':'SAP.DE','article_id':'a','title':'Actual headline',
                'provider':'Example','url':'https://example.com/news',
                'published_at':'2026-11-27T10:00:00+00:00','available_at':'2026-11-27T11:00:00+00:00'}]}
    signal={'ticker':'SAP.DE','as_of':AT,'research_only':True,'market_status':'evaluated',
            'action':'HOLD','reason':'No sufficiently strong validation-qualified signal',
            'signals':{'market':{'signal':'HOLD','status':'evaluated','forecasts':{'20':{
                'expected_return_pct':{'value':2.5,'validation_skill':.12,'eligible':True}}}}}}
    return report,signal


def test_compact_real_generator():
    report,signal=fixture();old=deepcopy(report)
    text=W.compact_research(report,signal)
    assert text.count('## Executive Summary')==1
    assert 'V2 entry signal (research): HOLD' in text
    assert 'Expected terminal return: +2.50 %' in text
    assert '## News Analysis' in text and 'Actual headline' in text
    assert '## Decision Rationale' not in text and '## Final Assessment' not in text
    assert 'INSUFFICIENT_EVIDENCE' not in text and report==old


def test_missing_or_wrong_cutoff_drops_ai_section():
    report,signal=fixture();signal['as_of']='2026-11-28T17:00:00+00:00'
    text=W.compact_research(report,signal)
    assert '## AI Forecast' not in text and 'V2 entry signal (research): HOLD' not in text
    assert 'No trading signal available' in text
    report['research_articles']=[]
    text=W.compact_research(report,None)
    # The news section now explicitly communicates missing evidence.
    assert '## News Analysis' in text
    assert 'Actual headline' not in text
    assert 'Current news update' not in text


def test_saved_event_keeps_original_label():
    report,_=fixture();report['origin']='stored_event';report['assessment']='MONITOR'
    text=W.compact_research(report,None)
    assert 'Stored event assessment:** MONITOR' in text


def test_live_news_update_without_decision_time_articles(tmp_path, monkeypatch):
    from datetime import datetime, timezone, timedelta
    from intelligence_engine.news_database import save_news_snapshot
    from intelligence_engine import news_evidence as N
    from intelligence_engine.llm_research_analyst import evidence_from_report
    report,signal=fixture()
    now=datetime.now(timezone.utc)
    market=now-timedelta(days=1)
    at=market.isoformat()
    report.update(mode='live',as_of=at,research_articles=[])
    report['market']['as_of']=at
    signal['as_of']=at
    path=tmp_path/'news.db'
    save_news_snapshot([{'title':'New post-cutoff headline','source':'Test provider',
        'url':'https://example.com/current','published_at':(now-timedelta(hours=2)).isoformat(),
        'direct_tickers':['SAP.DE'],'sentiment_status':'analyzed','sentiment_ticker':'SAP.DE',
        'sentiment_score':-.5,'economic_score':80,'source_score':75,'priority_score':80}],{},now,db_path=path)
    analyze=N.analyze_news_context
    monkeypatch.setattr(N,'analyze_news_context',lambda ticker,as_of,**kw:analyze(ticker,as_of,db_path=path,**kw))
    old=deepcopy(report)
    text=W.compact_research(report,signal)
    assert '## News Analysis' in text and 'Current news update' in text
    assert 'New post-cutoff headline' in text and '-50.00/100' in text
    assert 'V2 entry signal (research): HOLD' in text and 'Expected terminal return: +2.50 %' in text
    assert 'New post-cutoff headline' not in str(evidence_from_report(text))
    assert report==old
    report['mode']='replay'
    text=W.compact_research(report,signal)
    assert 'Current news update' not in text and 'New post-cutoff headline' not in text
