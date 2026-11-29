"""Point-in-time and report integration tests with an actual temporary SQLite DB."""
from copy import deepcopy
from datetime import datetime, timedelta
import pytest
from intelligence_engine.news_database import save_news_snapshot
from intelligence_engine.news_evidence import analyze_news, analyze_news_context
from intelligence_engine.report_generator import generate_research_report
from intelligence_engine.llm_research_analyst import evidence_from_report
from intelligence_engine.research_report_service import read_news_evidence

NOW=datetime.fromisoformat('2026-11-29T00:06:33+00:00')
MARKET=datetime.fromisoformat('2026-11-27T17:00:00+00:00')
T='SAP.DE'


def save(path,title,*,age=12,seen=NOW,company=T,probs=None,sentiment=-.7):
    a={'title':title,'source':'Test source','url':'https://example.com/'+title,
       'published_at':(NOW-timedelta(hours=age)).isoformat(), 'direct_tickers':[company],
       'sentiment_status':'analyzed','sentiment_score':sentiment,'sentiment_ticker':company,
       'economic_score':80,'source_score':75,'priority_score':80,'sentiment_probabilities':probs}
    save_news_snapshot([a],{},seen,db_path=path)


def report(context):
    return {'ticker':T,'as_of':MARKET.isoformat(),'mode':'live','origin':'daily_research',
            'report_layout':'unified_v1','assessment':'INSUFFICIENT_EVIDENCE','news':{},'market':{},
            'v2_forecast':{'ticker':T,'as_of':MARKET.isoformat(),'research_only':True,'market_status':'evaluated','action':'HOLD','reason':'Original reason','signals':{}},
            'current_news_context':context}


def test_two_cutoffs_and_legacy_contract(tmp_path):
    path=tmp_path/'news.db';save(path,'Later')
    old=analyze_news(T,MARKET,db_path=path);new=analyze_news(T,NOW,db_path=path)
    assert old['data_status']=='unavailable' and new['data_status']=='partial'
    assert new['risk_score'] is None and new['sentiment_score']==-70
    c=analyze_news_context(T,NOW,market_cutoff=MARKET,db_path=path)
    assert c['windows']['72h']['newly_observed']==1
    assert c['windows']['72h']['weighted_sentiment']==-.7


def test_disjoint_72h_30d_90d_and_future(tmp_path):
    path=tmp_path/'news.db'
    for title,age in [('Today',12),('Boundary72',72),('Older',73),('Boundary30',720),('Strategic',721),('Boundary90',2160),('TooOld',2161)]:save(path,title,age=age)
    save(path,'FutureObserved',seen=NOW+timedelta(seconds=1))
    save(path,'Other',company='BMW.DE')
    save(path,'FuturePublished',age=-1)
    c=analyze_news_context(T,NOW,market_cutoff=MARKET,db_path=path)
    assert [c['windows'][w]['article_count'] for w in ('72h','3_30d','30_90d')]==[2,2,2]
    assert len(c['sources'])==6
    assert len(read_news_evidence(T,NOW,db_path=path)[1])==2


def test_article_risk_from_existing_rule(tmp_path):
    path=tmp_path/'news.db';save(path,'Klage',probs={'negative':.8,'neutral':.1,'positive':.1})
    save(path,'NoProbabilities')
    c=analyze_news_context(T,NOW,market_cutoff=MARKET,db_path=path)
    w=c['windows']['72h'];assert w['risk_count']==1 and w['max_article_risk']==64
    assert w['risk_headline']=='Klage'


def test_report_separates_current_update_and_llm(tmp_path):
    path=tmp_path/'news.db';save(path,'NewNegative')
    c=analyze_news_context(T,NOW,market_cutoff=MARKET,db_path=path);r=report(c);original=deepcopy(r)
    text=generate_research_report(r)
    assert 'V2-Einstiegssignal (Research): HOLD' in text and 'Original reason' in text
    assert 'Aktuelle Nachrichtenlage' in text and 'NewNegative' in text and '-70,00/100' in text
    assert 'Nachrichtenstand: '+NOW.isoformat() in text and r==original
    assert 'NewNegative' not in str(evidence_from_report(text))
    assert 'gegenläufig' not in text.split('## News Analysis')[0]
    assert len([x for x in text.splitlines() if x.startswith('## ')])==7


def test_replay_wrong_ticker_or_future_source_rejected(tmp_path):
    path=tmp_path/'news.db';save(path,'Later');c=analyze_news_context(T,NOW,market_cutoff=MARKET,db_path=path)
    for change in ({'mode':'replay'},{'origin':'original_event'},{'current_news_context':dict(c,ticker='BMW.DE')},{'current_news_context':dict(c,market_cutoff=NOW.isoformat())},{'current_news_context':dict(c,sources=[dict(c['sources'][0],available_at=(NOW+timedelta(seconds=1)).isoformat())])}):
        r=report(c);r.update(change);assert 'Aktuelle Nachrichtenlage' not in generate_research_report(r)


def test_missing_db_and_invalid_cutoff(tmp_path):
    path=tmp_path/'missing.db';c=analyze_news_context(T,NOW,market_cutoff=MARKET,db_path=path)
    assert c['evidence_status']=='database_missing' and not path.exists()
    assert 'Datenbank fehlt' in generate_research_report(report(c))
    with pytest.raises(ValueError):analyze_news_context(T,MARKET,market_cutoff=NOW,db_path=path)


def test_current_update_does_not_reset_decision_cache(tmp_path):
    from intelligence_engine.report_generator import without_current_news, refresh_current_news
    path=tmp_path/'news.db';save(path,'One')
    first=generate_research_report(report(analyze_news_context(T,NOW,market_cutoff=MARKET,db_path=path)))
    later=NOW+timedelta(minutes=1)
    save(path,'Two',seen=later)
    second=generate_research_report(report(analyze_news_context(T,later,market_cutoff=MARKET,db_path=path)))
    assert without_current_news(first)==without_current_news(second)
    enriched=first.replace('## Final Assessment','## Final Assessment\n\nPrevious decision interpretation')
    refreshed=refresh_current_news(enriched,second)
    assert 'Two' in refreshed and 'Previous decision interpretation' in refreshed
    assert 'Two' not in str(evidence_from_report(refreshed))
