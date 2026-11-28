from datetime import date
import pytest
from core.decision_ai_v2 import COLUMNS, HORIZONS, stamp
from demo.backtest_v2 import replay, BENCHMARK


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
