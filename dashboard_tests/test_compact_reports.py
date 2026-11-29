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
    assert 'V2-Einstiegssignal (Research): HOLD' in text
    assert 'Rendite am Ende: +2,50 %' in text
    assert '## News Analysis' in text and 'Actual headline' in text
    assert '## Decision Rationale' not in text and '## Final Assessment' not in text
    assert 'INSUFFICIENT_EVIDENCE' not in text and report==old


def test_missing_or_wrong_cutoff_drops_ai_section():
    report,signal=fixture();signal['as_of']='2026-11-28T17:00:00+00:00'
    text=W.compact_research(report,signal)
    assert '## AI Forecast' not in text and 'V2-Einstiegssignal (Research): HOLD' not in text
    assert 'Kein Handelssignal verfügbar' in text
    report['research_articles']=[]
    assert '## News Analysis' not in W.compact_research(report,None)


def test_saved_event_keeps_original_label():
    report,_=fixture();report['origin']='stored_event';report['assessment']='MONITOR'
    text=W.compact_research(report,None)
    assert 'Gespeicherte Ereignisbewertung:** MONITOR' in text
