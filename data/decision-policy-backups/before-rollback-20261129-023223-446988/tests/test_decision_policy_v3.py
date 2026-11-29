from datetime import date
import pandas as pd
import pytest
from core.decision_policy_v3 import apply_policy,entry_evidence,exit_evidence,active_policy
from core.decision_ai_v2 import stamp
from demo.adaptive_policy import PositionReview,review_position
from demo.backtest_adaptive_exit import replay,BENCHMARK
from dashboard.exit_review import first_exit


def proposal(up=.45, base=.17, action='BUY', skill=.06):
    def cell(v,b):return dict(value=v,base_rate=b,eligible=True,validation_skill=skill)
    signal=dict(signal='BUY' if action=='BUY' else 'HOLD',status='evaluated',strength=.6,risk_flags=[],event_conflict=False,
                event_evidence=[dict(target='upside_event',horizon=20,value=up,base_rate=base,strength=.6)],
                forecasts={str(h):{'upside_probability':cell(up,base)} for h in (10,20)})
    return dict(action=action,reason='original',decision_source='market',primary_sources=['market'],decision_channel='upside_event',signals={'market':signal})


def test_entry_stricter_without_fake_risk():
    a=proposal(.30,.17)
    assert apply_policy(a,in_position=False,variant='entry')['action']=='HOLD'
    assert a['action']=='BUY' and apply_policy(a,in_position=False,variant='v2') is a
    b=proposal(.45,.17)
    assert apply_policy(b,in_position=False,variant='combined')['action']=='BUY'
    assert 'Downside model is not used' in apply_policy(b,in_position=False,variant='entry')['reason']


def test_fading_thesis_and_missing_are_different():
    a=proposal(.19,.17,'HOLD')
    assert apply_policy(a,in_position=True,variant='exit')['action']=='SELL'
    assert apply_policy(a,in_position=False,variant='exit')['action']=='HOLD'
    b=proposal(.19,.17,'HOLD',skill=.001)
    assert apply_policy(b,in_position=True,variant='exit')['action']=='HOLD'
    a['signals']['market']['forecasts'].pop('20')
    assert apply_policy(a,in_position=True,variant='exit')['action']=='HOLD'
    a=proposal(.40,.17,'HOLD')
    assert apply_policy(a,in_position=True,variant='exit')['action']=='HOLD'


def test_sell_even_if_price_increases_at_target():
    s=PositionReview(100,1,dict(target_close=110,expires_index=20))
    assert review_position(s,110,2,None,'adaptive',decision_variant='exit')=='v3_target_reached'
    s=PositionReview(100,1,dict(target_close=110,expires_index=20))
    assert review_position(s,110,2,None,'adaptive',decision_variant='v2') is None
    s=PositionReview(112,1,dict(target_close=110,expires_index=20))
    assert review_position(s,111,2,None,'adaptive',decision_variant='exit') is None


def test_cost_aware_breakeven_after_activation():
    s=PositionReview(100,1,dict(target_close=120,expires_index=20))
    assert review_position(s,105,2,None,'adaptive',decision_variant='exit') is None
    assert s.stop==pytest.approx(100*1.001/.999)
    assert review_position(s,100,5,None,'adaptive',decision_variant='exit') is None
    assert review_position(s,99,6,None,'adaptive',decision_variant='exit')=='confirmed_trailing_stop'


def test_daily_snapshot_keeps_entry_and_held_separate(monkeypatch):
    from ml_engine import live_v2
    at=stamp('2026-01-05T17:00:00Z')
    def fake(ticker,cutoff,f,q,*,in_position):
        a=proposal(.19,.17,'HOLD') if in_position else proposal(.30,.17,'BUY')
        return dict(a,ticker=ticker,as_of=cutoff.isoformat(),research_only=True)
    monkeypatch.setattr(live_v2,'decide',fake)
    f={('SAP.DE',at):{'market':{}}}
    s=live_v2.build_snapshot(f,{},at,{'SAP.DE':'SAP'},mode='historical_replay',decision_variant='combined')
    r=s['companies'][0]
    assert s['decision_policy']=='combined' and r['action']=='HOLD' and r['if_held_action']=='SELL'
    s=live_v2.build_snapshot({}, {}, at, {'SAP.DE':'SAP'},mode='historical_replay',decision_variant='combined')
    assert s['companies'][0]['action']=='UNAVAILABLE' and s['companies'][0]['if_held_action'] is None


def test_policy_default_and_env(monkeypatch):
    monkeypatch.delenv('QUANTLAB_DECISION_POLICY',raising=False)
    assert active_policy()=='v2'
    monkeypatch.setenv('QUANTLAB_DECISION_POLICY','combined')
    assert active_policy()=='combined'
    monkeypatch.setenv('QUANTLAB_DECISION_POLICY','typo')
    with pytest.raises(ValueError):active_policy()


def test_cooldown_starts_at_executed_sell():
    import exchange_calendars as xc
    ds=[x.date() for x in xc.get_calendar('XETR').sessions_in_range('2026-01-05','2026-01-23')]
    prices={(t,d):(100.,100.) for t in ('SAP.DE',BENCHMARK) for d in ds}
    prices['SAP.DE',ds[1]]=(100.,111.)
    forecasts={('SAP.DE',stamp(f'{d}T17:00:00Z')):{} for d in ds}
    def fake(t,at,f,q,*,in_position,enabled_sources):
        a=proposal(.45,.17,'HOLD' if in_position else 'BUY') if 'market' in enabled_sources else dict(action='HOLD',signals={},reason='none')
        for src in enabled_sources:a['signals'].setdefault(src,{'signal':'UNAVAILABLE'})
        a['as_of']=at.isoformat();return a
    _,_,trades,_=replay(prices,forecasts,{'fixture':1},['SAP.DE'],decision_fn=fake,decision_variant='combined',cost_bps=0)
    trade=[t for t in trades if t['strategy']=='decision_v2']
    assert [(t['side'],t['date']) for t in trade[:3]]==[('BUY',str(ds[1])),('SELL',str(ds[2])),('BUY',str(ds[8]))]


def test_exit_review_matches_target_and_execution():
    ds=pd.bdate_range('2026-01-05',periods=4)
    rows=[dict(day=i,date=str(d.date()),price=c,stock=c-100,dax=0) for i,(d,c) in enumerate(zip(ds,[100,110,109,108]))]
    stock=pd.DataFrame({'open':[100,100,109,108],'close':[100,110,109,108]},index=ds)
    result,status=first_exit(rows,stock,lambda _: {'action':'HOLD'},initial_decision=proposal(),policy='adaptive',decision_variant='exit')
    assert result['rule']=='v3_target_reached' and result['day']==1
    assert result['execution_price']==109
