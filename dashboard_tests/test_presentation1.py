"""Read-only dashboard adapter tests. Uses the existing repository backend."""
import json
import pandas as pd
import pytest
from dashboard.presentation import load_snapshot, matching_forecast, price_frame, event_performance


def snapshot():
    return {'schema_version':1,'mode':'historical_replay','research_only':True,
            'as_of':'2023-10-26T16:00:00+00:00','generated_at':'2023-10-27T18:00:00+00:00',
            'companies':[{'ticker':'ENR.DE','market_status':'evaluated','action':'HOLD'}]}


def report(**kwargs):
    return {'report_id':'r1','mode':'replay','ticker':'ENR.DE','as_of':'2023-10-26T18:00:00+02:00',
            'market':{'price':100}, **kwargs}


def frames():
    dates=pd.to_datetime(['2023-10-26','2023-10-27','2023-10-30','2023-10-31','2023-11-01'])
    stock=pd.DataFrame({'close':[100,106,102,104,150]},index=dates)
    dax=pd.DataFrame({'close':[100,101,102,103,140]},index=dates)
    return stock,dax


def test_snapshot_modes(tmp_path):
    path=tmp_path/'snapshot.json';path.write_text(json.dumps(snapshot()))
    data,error=load_snapshot(path,'replay');assert error is None and data==snapshot()
    assert load_snapshot(path,'live')[0]=={}


def test_missing_snapshot(tmp_path):
    data,error=load_snapshot(tmp_path/'missing.json','live');assert data=={} and error


def test_invalid_snapshot(tmp_path):
    path=tmp_path/'invalid.json';path.write_text('broken')
    assert load_snapshot(path,'replay')[0]=={}
    d=snapshot();d['companies']*=2;path.write_text(json.dumps(d))
    assert load_snapshot(path,'replay')[0]=={}


def test_snapshot_timestamp_matching():
    assert matching_forecast(snapshot(),report())['ticker']=='ENR.DE'
    assert matching_forecast(snapshot(),report(as_of='2023-10-26T16:01:00+00:00')) is None
    assert matching_forecast(snapshot(),report(mode='live')) is None


def test_missing_market_signal_not_used():
    s=snapshot();s['companies'][0]['market_status']='unavailable'
    assert matching_forecast(s,report()) is None


def test_price_frame():
    x=price_frame(pd.DataFrame({'date':['2023-10-27','2023-10-26'],'Close':[101,100]}))
    assert list(x.close)==[100,101]
    with pytest.raises(ValueError): price_frame(pd.DataFrame({'date':['2023-10-26']*2,'close':[100,100]}))


def test_complete_outcome_and_no_future_price():
    stock,dax=frames();r=report(prediction={'trained':True,'compatible':True,'direction':'up','horizon_days':3,'threshold_pct':5})
    p=event_performance(r,stock,dax,'2023-10-31T19:00:00+01:00')
    assert p['r1']==pytest.approx(6) and p['r3']==pytest.approx(4)
    assert p['latest']==104 and p['benchmark']==pytest.approx(3)
    assert p['direction_correct'] is True


def test_pending_horizon():
    stock,dax=frames();p=event_performance(report(),stock,dax,'2023-10-27T12:00:00+02:00')
    assert p['r1_status']=='Pending' and p['r3_status']=='Pending'
    assert p['latest']==100


def test_missing_first_session_is_not_later_session():
    stock,dax=frames();stock=stock.drop(pd.Timestamp('2023-10-27'))
    p=event_performance(report(),stock,dax,'2023-11-01T19:00:00+01:00')
    assert p['r1'] is None and p['r3'] is None
    assert p['r1_status']==p['r3_status']=='Data unavailable'
    assert p['direction_correct'] is None


def test_assessment_is_not_directional_prediction():
    stock,dax=frames();p=event_performance(report(assessment='INVESTIGATE'),stock,dax,'2023-11-01T19:00:00+01:00')
    assert p['direction_correct'] is None


def test_close_buffer_does_not_mark_pending_data_missing():
    stock,dax=frames();p=event_performance(report(),stock,dax,'2023-10-27T17:50:00+02:00')
    assert p['r1_status']=='Pending' and p['latest']==100
