from datetime import date

import pandas as pd
import pytest
from test_strategy_history import prices
from demo.strategy_evaluation import decision_hook, forecast_index, run
from demo.strategy_history import cutoff, replay
from ml_engine.targets import HORIZONS
from test_strategy_history import prices


def fake_forecasts(day, mode, variant, down=10):
    at=cutoff(pd.Timestamp(day).date()).isoformat()
    return pd.DataFrame([dict(ticker='AAA.DE',as_of=at,trained_label_end='2023-01-01T00:00:00Z',horizon=h,variant=variant,mode=mode,price_basis='raw',upside_score=10,downside_score=down) for h in HORIZONS])


def evaluator(signal, mode, *, pnl, held):
    # Synthetic policy fixture: high downside vetoes entry.
    baseline=signal['action']; action=baseline
    if baseline=='BUY' and signal['ml_shadow'].get('3',{}).get('downside_score',0)>80:
        action='HOLD'
    return {'action':action,'changed':action!=baseline,'reason':'Fixture veto'}


def test_news_changes_real_execution_and_no_trade_company_visible():
    frame,days=prices(); day=days[252]
    market=fake_forecasts(day,'market-only','market')
    events=pd.concat([fake_forecasts(day,'event-only','market'),fake_forecasts(day,'event-only','combined',95)])
    result=run(frame,market,events,start=day,end=days[255],evaluate=evaluator)['strategies']
    a=result['Event-control AI']; b=result['Market + News AI']
    assert a['company_history']['AAA.DE']['signals'][0]['action']=='BUY'
    assert b['company_history']['AAA.DE']['signals'][0]['action']=='HOLD'
    assert next(t for t in a['trades'] if t['ticker']=='AAA.DE')['entry_date']==days[253]
    assert next(t for t in b['trades'] if t['ticker']=='AAA.DE')['entry_date']==days[254]
    assert len(b['companies'])==40
    assert a['summary']['event_sessions']==b['summary']['event_sessions']==1


def test_future_model_and_incomplete_horizons():
    df=fake_forecasts('2024-02-01','market-only','market')
    assert not forecast_index(df.iloc[:3],'market-only','market')
    df.loc[0,'trained_label_end']=df.loc[0,'as_of']
    with pytest.raises(ValueError,match='future-trained'):
        forecast_index(df,'market-only','market')


def test_no_trade_history():
    frame,days=prices()
    def hold(ticker,signal,**kwargs):
        return {'action':'HOLD','changed':signal['action']!='HOLD','reason':'Fixture'}
    r=replay(frame,start=days[252],end=days[255],collect_all=True,decision_hook=hold)
    assert not r['trades']
    assert len(r['company_history']['AAA.DE']['chart'])==4
    assert len(r['company_history']['AAA.DE']['signals'])==4
