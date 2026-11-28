from datetime import date
import pytest
from core.decision_ai_v2 import COLUMNS, HORIZONS, stamp
from demo.backtest_exit_policy import replay, BENCHMARK


def fixture():
    days=[date(2026,1,d) for d in (5,6,7,8)]
    prices={(t,d):(100.,100.) for t in ('SAP.DE',BENCHMARK) for d in days}
    prices['SAP.DE',days[1]]=(120.,125.)
    prices['SAP.DE',days[2]]=(130.,140.)
    prices['SAP.DE',days[3]]=(150.,150.)
    forecasts={};quality={}
    for i,d in enumerate(days):
        at=stamp(f'{d}T17:00:00Z');rows={}
        for h in HORIZONS:
            row={}
            direction=1 if i==0 else -1
            for target,value in [('future_return_pct',8*direction),('future_relative_return_pp',4*direction),('profitable_event',.5+.2*direction)]:
                col=COLUMNS[target];row.update({col:value,col+'_skill':.2,col+'_algorithm':'linear'})
                quality['market',h,target]=(.2,3.,'linear')
            rows[h]=row
        forecasts['SAP.DE',at]={'market':rows}
    return days,prices,forecasts,quality


def test_next_open_and_realized_return():
    days,p,f,q=fixture();r,_,trades,closed=replay(p,f,q,['SAP.DE'],capital=1000,cost_bps=0)
    t=[x for x in trades if x['strategy']=='decision_v2']
    assert [(x['side'],x['date'],x['price']) for x in t]==[('BUY',str(days[1]),120.),('SELL',str(days[2]),130.)]
    assert r['strategies']['decision_v2']['return_pct']==pytest.approx((130/120-1)*100)
    assert r['strategies']['decision_v2']['closed_trades']==1
    assert r['strategies']['news_ai']['return_pct']==0
    assert r['strategies']['decision_v2']['open_positions']==0


def test_fees_both_sides():
    _,p,f,q=fixture();r,_,_,_=replay(p,f,q,['SAP.DE'],capital=1000,cost_bps=10)
    assert r['strategies']['decision_v2']['return_pct']==pytest.approx((130/120*.999/1.001-1)*100)


def test_missing_open_cancels_order():
    days,p,f,q=fixture();p['SAP.DE',days[1]]=(None,125.)
    r,_,trades,_=replay(p,f,q,['SAP.DE'])
    assert r['strategies']['decision_v2']['missing_open']==1
    assert not [x for x in trades if x['strategy']=='decision_v2']


def test_open_positions_marked_not_sold():
    days,p,f,q=fixture(); f={k:v for k,v in f.items() if k[1].date()==days[0]}
    r,_,trades,_=replay(p,f,q,['SAP.DE'],end=days[-1],cost_bps=0)
    assert r['strategies']['decision_v2']['open_positions']==1
    assert r['strategies']['decision_v2']['return_pct']==pytest.approx(25.)
    assert r['strategies']['decision_v2']['closed_trades']==0


def test_missing_benchmark_fails():
    days,p,f,q=fixture();del p[BENCHMARK,days[2]]
    with pytest.raises(ValueError,match='Missing benchmark'): replay(p,f,q,['SAP.DE'])

from demo.backtest_exit_policy import entry_plan, planned_exit


def test_event_plan_uses_winner_horizon_and_signal_close():
    d = {'decision_channel':'upside_event','primary_sources':['market'],
         'signals': {'market': {'strength':.6,'event_evidence':[
             {'target':'upside_event','horizon':20,'strength':.6},
             {'target':'upside_event','horizon':60,'strength':.4}]}}}
    p=entry_plan(d,100.,12)
    assert p['horizon']==20 and p['expires_index']==32
    assert p['target_close']==pytest.approx(110.)
    assert planned_exit(p,120.,20,'horizon') is None
    assert planned_exit(p,90.,32,'horizon')=='event_horizon_expired'


def test_target_hit_persists_if_next_open_missing():
    p={'target_close':110.,'expires_index':20,'target_hit':False}
    assert planned_exit(p,109.,4,'target-or-horizon') is None
    assert planned_exit(p,110.,5,'target-or-horizon')=='upside_target_reached'
    assert planned_exit(p,None,6,'target-or-horizon')=='upside_target_reached'


def test_target_exit_next_open_even_without_forecast(monkeypatch):
    from demo import backtest_exit_policy as module
    days,p,f,q=fixture()
    f={k:v for k,v in f.items() if k[1].date()==days[0]}
    def fake_decide(t, at, forecasts, quality, *, in_position, enabled_sources):
        if 'market' not in enabled_sources:
            return {'action':'HOLD','signals':{s:{'signal':'HOLD'} for s in enabled_sources}}
        signals={s:{'signal':'HOLD'} for s in enabled_sources}
        signals['market']={'signal':'BUY','strength':.6,'event_evidence':[
            {'target':'upside_event','horizon':20,'strength':.6}]}
        return {'action':'BUY','decision_source':'market','primary_sources':['market'],
                'decision_channel':'upside_event','signals':signals,'as_of':at.isoformat()}
    monkeypatch.setattr(module,'decide',fake_decide)
    report,_,trades,closed=module.replay(p,f,q,['SAP.DE'],end=days[-1],cost_bps=0,exit_policy='target-or-horizon')
    t=[x for x in trades if x['strategy']=='decision_v2']
    assert [(x['side'],x['date'],x['price']) for x in t]==[('BUY',str(days[1]),120.),('SELL',str(days[2]),130.)]
    assert t[-1]['channel']=='upside_target_reached'
    assert report['strategies']['decision_v2']['closed_trades']==1
    assert closed[0]['net_return_pct']==pytest.approx((130/120-1)*100)
