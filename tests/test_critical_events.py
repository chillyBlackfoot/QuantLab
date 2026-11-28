from datetime import date
import pytest
from core.critical_events import classify_article,build_event_index,apply_events,MarketReaction
from core.decision_ai_v2 import stamp
from demo import backtest_critical_events as bt

D1='2026-01-05T17:00:00Z';D2='2026-01-06T17:00:00Z';D3='2026-01-07T17:00:00Z'

def article(title='SAP meldet Gewinnwarnung',**kwargs):
    a=dict(ticker='SAP.DE',article_id='a',provider='fixture',title=title,published_at='2026-01-05T09:00:00Z',available_at='2026-01-05T10:00:00Z',scores_available_at='2026-01-05T10:00:00Z',enrichment_scores_available_at='2026-01-05T10:00:00Z',source_score=85,relevance_score=100,economic_relevance_score=95,sentiment_confidence=95,sentiment_status='analyzed',sentiment_score=-85,economic_impact_score=-80,risk_score=85)
    a.update(kwargs);return a

def positive(**kwargs):return article('SAP erhöht die Jahresprognose',sentiment_score=85,economic_impact_score=80,risk_score=5,**kwargs)
def base(action='HOLD',**kwargs):return dict(action=action,decision_source=None,signals={},**kwargs)
def reaction(e):return {'status':'observed_close_proxy','stock_return_pct':1,'relative_return_pp':1}

def test_ordinary_news():assert classify_article(article('SAP startet Werbespot')) is None

def test_negative_and_positive():
    assert classify_article(article())['gate']=='critical_candidate'
    assert classify_article(positive())['direction']==1

def test_context_only():
    for title in ('SAP CEO wird entlassen','Trump tells people to buy Dell stock','SAP dementiert Gewinnwarnung','SAP könnte Gewinnwarnung melden'):
        assert classify_article(article(title))['gate']=='watch'

def test_low_source_and_missing_sentiment():
    assert classify_article(article(source_score=65))['gate']=='watch'
    assert classify_article(article(sentiment_score=None))['gate']=='watch'

def test_future_scores_no_lookahead_and_once():
    a=article(enrichment_scores_available_at='2026-01-06T12:00:00Z')
    idx,d=build_event_index([a],[D1,D2,D3])
    assert list(idx)==[('SAP.DE',stamp(D2))]
    assert d['critical_candidate']==1

def test_missing_timestamp_never_trades():
    idx,_=build_event_index([article(scores_available_at=None)],[D1,D2])
    assert idx[('SAP.DE',stamp(D1))][0]['gate']=='watch'

def test_stale_and_duplicate():
    a=article();idx,d=build_event_index([a,dict(a,article_id='b'),dict(a,available_at='2026-01-06T10:00:00Z',scores_available_at='2026-01-06T10:00:00Z',enrichment_scores_available_at='2026-01-06T10:00:00Z')],[D1,D2,D3])
    assert sum(map(len,idx.values()))==1
    idx,d=build_event_index([a],['2026-01-12T17:00:00Z']);assert not idx and d['stale_before_first_cutoff']==1

def test_negative_veto_and_exit():
    e=[classify_article(article())]
    assert apply_events(base('BUY'),e,in_position=False,mode='guard')['action']=='HOLD'
    assert apply_events(base(),e,in_position=True,mode='guard')['action']=='SELL'
    assert apply_events(base(),e,in_position=False,mode='guard')['action']=='HOLD'

def test_positive_only_experimental():
    e=[classify_article(positive())]
    assert apply_events(base(),e,in_position=False,mode='guard',reaction=reaction)['action']=='HOLD'
    assert apply_events(base(),e,in_position=False,mode='experimental',reaction=reaction)['action']=='BUY'
    assert apply_events(base(),e,in_position=True,mode='experimental',reaction=reaction)['action']=='HOLD'
    assert apply_events(base(),e,in_position=False,mode='experimental')['action']=='HOLD'

def test_positive_risk_guard_and_chasing():
    e=[classify_article(positive())]
    assert apply_events(base(risk_sources=['market']),e,in_position=False,mode='experimental',reaction=reaction)['action']=='HOLD'
    assert apply_events(base(),e,in_position=False,mode='experimental',reaction=lambda e:{'status':'observed_close_proxy','stock_return_pct':12,'relative_return_pp':11})['action']=='HOLD'

def test_conflict():
    e=[classify_article(positive()),classify_article(article())]
    assert apply_events(base('BUY'),e,in_position=False,mode='experimental',reaction=reaction)['action']=='HOLD'
    assert apply_events(base('SELL'),e,in_position=True,mode='guard')['action']=='SELL'

def test_reaction_uses_prior_cutoff_only():
    days=[date(2026,1,d) for d in (5,6,7)];cuts=list(map(stamp,[D1,D2,D3]));p={(t,d):(100.,100.) for t in ('SAP.DE','^GDAXI') for d in days};p['SAP.DE',days[1]]=(100.,102.);p['SAP.DE',days[2]]=(100.,999.)
    event={'published_at':'2026-01-06T10:00:00Z'}
    r=MarketReaction(p,cuts,bt.day_of)('SAP.DE',event,cuts[1]);assert r['stock_return_pct']==pytest.approx(2)

def test_replay_overlay_and_controls(monkeypatch):
    days=[date(2026,1,d) for d in (5,6,7,8,9)];p={(t,d):(100.,100.) for t in ('SAP.DE','^GDAXI') for d in days};f={('SAP.DE',stamp(f'{d}T17:00:00Z')):{} for d in days}
    def fake(t,at,forecasts,quality,*,in_position,enabled_sources):
        return dict(action='BUY' if at.date()==days[0] and not in_position else 'HOLD',decision_source='market',decision_channel='directional',primary_sources=[],signals={s:{'signal':'HOLD'} for s in enabled_sources},as_of=at.isoformat())
    monkeypatch.setattr(bt,'decide',fake)
    from demo import backtest_adaptive_exit as ba
    monkeypatch.setattr(ba,'decide',fake)
    a=article(published_at='2026-01-06T09:00:00Z',available_at='2026-01-06T10:00:00Z',scores_available_at='2026-01-06T10:00:00Z',enrichment_scores_available_at='2026-01-06T10:00:00Z')
    results,audit,diag,index=bt.compare(p,f,{'fixture':1},[a],['SAP.DE'],modes=('guard',),exit_policy='risk',cost_bps=0)
    trades=[t for t in results['guard'][2] if t['strategy']=='decision_v2'];assert [(x['side'],x['date']) for x in trades]==[('BUY','2026-01-06'),('SELL','2026-01-07')];assert trades[-1]['source']=='critical_event';assert audit[0]['event_action']=='risk_exit'
    assert results['baseline'][0]['strategies']['decision_v2'].get('executed_sell',0)==0
