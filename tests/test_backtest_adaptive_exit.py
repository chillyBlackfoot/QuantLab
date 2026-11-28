from datetime import date
import pytest
from demo.adaptive_policy import PositionReview, review_position, positive_thesis
from demo import backtest_adaptive_exit as replay_module
from core.decision_ai_v2 import stamp


def state(target=110, expiry=20):
    return PositionReview(100,1,dict(horizon=20,expires_index=expiry,target_close=target))


def positive():
    return dict(action='HOLD',decision_source='market',primary_sources=['market'],decision_channel='upside_event',signals={'market':dict(signal='BUY',strength=.7,risk_flags=[],event_evidence=[dict(target='upside_event',horizon=20,strength=.7)])})


def test_target_not_forced_exit():
    s=state(); assert review_position(s,110,2,None,'adaptive') is None
    assert s.stop==pytest.approx(101.2)
    assert review_position(s,140,3,None,'adaptive') is None
    assert s.stop==pytest.approx(128.8)


def test_trailing_confirm_and_monotonic():
    s=state();review_position(s,140,3,None,'trailing')
    assert review_position(s,128,5,None,'trailing') is None
    assert review_position(s,127,6,None,'trailing')=='confirmed_trailing_stop'
    assert s.stop==pytest.approx(128.8)


def test_missing_session_resets_confirmation():
    s=state();review_position(s,140,3,None,'trailing')
    review_position(s,120,5,None,'trailing')
    review_position(s,None,6,None,'trailing')
    assert review_position(s,120,7,None,'trailing') is None
    assert review_position(s,120,8,None,'trailing')=='confirmed_trailing_stop'


def test_hard_cap_overrides_buy():
    assert review_position(state(),75,2,positive(),'risk')=='hard_loss_limit'
    assert review_position(state(),75,2,positive(),'adaptive')=='hard_loss_limit'
    assert review_position(state(),75,2,positive(),'trailing') is None


def test_renewal_from_hold():
    s=state(expiry=20);s.stop=95
    assert positive_thesis(positive())
    assert review_position(s,110,20,positive(),'adaptive') is None
    assert s.renewals==1 and s.plan['expires_index']==40 and s.stop>=95


def test_grace_and_expiry():
    s=state(expiry=20)
    assert review_position(s,95,20,None,'renewal') is None
    assert review_position(s,95,24,None,'renewal') is None
    assert review_position(s,95,25,None,'renewal')=='thesis_expired_without_renewal'


def test_conflict_does_not_renew():
    d=positive();d['decision_source']='conflict'
    assert not positive_thesis(d)
    assert review_position(state(expiry=20),100,25,d,'renewal')=='thesis_expired_without_renewal'


def test_no_activation_when_entry_gapped_above_target():
    s=state();s.entry_price=120
    assert review_position(s,115,2,None,'trailing') is None
    assert s.stop is None


def test_ml_exit_and_pending():
    s=state(); assert review_position(s,None,2,{'action':'SELL'},'adaptive')=='ml_sell'
    s.pending_exit='hard_loss_limit'
    assert review_position(s,110,3,positive(),'adaptive')=='hard_loss_limit'


def test_next_open_retry_and_attribution(monkeypatch):
    days=[date(2026,1,d) for d in (5,6,7,8,9,12)]
    p={(t,d):(100.,100.) for t in ('SAP.DE',replay_module.BENCHMARK) for d in days}
    p['SAP.DE',days[1]]=(100.,74.)
    p['SAP.DE',days[2]]=(None,100.)
    p['SAP.DE',days[3]]=(80.,80.)
    f={('SAP.DE',stamp(f'{d}T17:00:00Z')):{} for d in days}
    def fake(t,at,forecasts,quality,*,in_position,enabled_sources):
        if at.date()==days[0] and 'market' in enabled_sources:
            d=positive();d['action']='BUY';d['as_of']=at.isoformat();d['signals'].update({s:{'signal':'HOLD'} for s in enabled_sources if s!='market'});return d
        return {'action':'HOLD','signals':{s:{'signal':'HOLD'} for s in enabled_sources}}
    monkeypatch.setattr(replay_module,'decide',fake)
    r,_,trades,closed=replay_module.replay(p,f,{'fixture':1},['SAP.DE'],cost_bps=0,exit_policy='adaptive')
    t=[x for x in trades if x['strategy']=='decision_v2']
    assert [(x['side'],x['date'],x['price']) for x in t]==[('BUY',str(days[1]),100.),('SELL',str(days[3]),80.)]
    assert t[-1]['channel']=='hard_loss_limit' and t[-1]['signal_at'].startswith(str(days[1]))
    assert r['strategies']['decision_v2']['executed_exit_hard_loss_limit']==1
    assert sum(x['count'] for x in r['decision_attribution'])==2
    assert r['strategies']['decision_v2']['return_pct']==pytest.approx(-20)
