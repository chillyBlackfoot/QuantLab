"""Regression tests for actual cutoff-specific evidence and signal displays."""
import sys
from types import SimpleNamespace
from dashboard import workspace as W

AT='2026-11-23T17:00:00+00:00'

def article(**changes):
    return dict({'ticker':'SAP.DE','article_id':'a','title':'Actual headline','provider':'Actual provider','url':'https://example.org/source','published_at':'2026-11-20T08:00:00+00:00','available_at':'2026-11-21T09:00:00+00:00','economic_relevance_score':80},**changes)

def test_older_context_is_not_recent_or_future():
    old=article(); newer=article(article_id='b',published_at='2026-11-23T09:00:00Z',available_at='2026-11-23T10:00:00Z')
    future=article(title='Future revised text',available_at='2026-11-24T09:00:00Z')
    wrong=article(ticker='BMW.DE',article_id='c')
    rows=W.company_articles([old,newer,future,wrong],'SAP.DE',AT)
    assert [x['article_id'] for x in rows]==['b','a']
    assert [x['article_id'] for x in W.company_articles(rows,'SAP.DE',AT,hours=72)]==['b']


def test_export_contains_archived_sources_not_future():
    text=W.evidence_markdown([article(),article(title='Future article',available_at='2026-11-24T09:00:00Z')],'SAP.DE',AT,reconstructed=True)
    assert 'Actual headline' in text and 'https://example.org/source' in text
    assert 'Reconstructed historical headlines' in text and '0 records in the last 72 hours' in text
    assert 'Future article' not in text


def test_render_partial_report_preserves_original_gate(monkeypatch):
    monkeypatch.setitem(sys.modules,'intelligence_engine.research_report_service',SimpleNamespace(read_news_evidence=lambda *args:(None,[])))
    monkeypatch.setitem(sys.modules,'intelligence_engine.report_generator',SimpleNamespace(generate_research_report=lambda *args,**kwargs:'Keine zulässige NewsAssessment-Zusammenfassung verfügbar.'))
    r={'ticker':'SAP.DE','mode':'replay','as_of':AT,'assessment':'INSUFFICIENT_EVIDENCE','opportunity_score':None,'research_articles':[article()],'v2_action':'BUY','v2_held_action':'HOLD'}
    text=W.render_research(r)
    assert 'Actual headline' in text and 'Keine vollständige NewsAssessment' in text
    assert 'Signal: BUY' in text and 'If already held: HOLD' in text
    assert r['opportunity_score'] is None


def test_observed_converter_reused(monkeypatch):
    calls=[]
    def read(path,at):
        calls.append((path,at.isoformat()));return [article()], 'observed_database'
    monkeypatch.setitem(sys.modules,'ml_engine.live_v2',SimpleNamespace(observed_articles=read))
    rows=W.observed_news_rows('news.db',AT)
    assert calls==[('news.db',AT)]
    assert rows[0]['direct_tickers']==['SAP.DE'] and 'Observed' in rows[0]['verification_status']


def test_buy_and_held_sell_are_distinct():
    rows=[{'ticker':'SAP.DE','market_status':'evaluated','action':'BUY','if_held_action':'HOLD'}, {'ticker':'BMW.DE','market_status':'evaluated','action':'HOLD','if_held_action':'SELL'}, {'ticker':'BAS.DE','market_status':'evaluated','action':'HOLD','if_held_action':'HOLD'}, {'ticker':'ADS.DE','market_status':'unavailable','action':'UNAVAILABLE'}]
    snapshot={'companies':rows}
    assert [x['ticker'] for x in W.signal_candidates(snapshot)]==['SAP.DE','BMW.DE']
    display=W.snapshot_signal_rows(snapshot)
    assert display[0]['entry']=='BUY' and display[1]['held']=='SELL'
    assert display[3]['entry']=='UNAVAILABLE'


def test_selected_date_changes_model_display():
    a={'companies':[{'ticker':'SAP.DE','action':'BUY','if_held_action':'HOLD'}]}
    b={'companies':[{'ticker':'SAP.DE','action':'HOLD','if_held_action':'SELL'}]}
    assert W.snapshot_signal_rows(a)!=W.snapshot_signal_rows(b)
