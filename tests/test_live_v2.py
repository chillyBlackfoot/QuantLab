from datetime import datetime,timezone,timedelta
import json
from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest
from ml_engine.live_v2 import atomic_json, build_snapshot, collect_prices, predict_group, observed_articles, latest_cutoff
from core.decision_ai_v2 import COLUMNS

AT=datetime(2026,11,27,17,tzinfo=timezone.utc)


def test_atomic_snapshot(tmp_path):
    p=tmp_path/'nested'/'test.json';atomic_json(p,{'mode':'live_daily'});assert json.loads(p.read_text())=={'mode':'live_daily'}
    with pytest.raises(ValueError): atomic_json(p,{'bad':float('nan')})
    assert json.loads(p.read_text())=={'mode':'live_daily'}


def test_missing_market_not_hold():
    r=build_snapshot({}, {}, AT, {'ABC.DE':'Company'},mode='historical_replay')
    assert r['companies'][0]['action']=='UNAVAILABLE'
    assert r['companies'][0]['if_held_action'] is None


def test_latest_weekend():
    assert latest_cutoff(datetime(2026,11,28,20,tzinfo=timezone.utc))==AT
    assert latest_cutoff(datetime(2026,11,27,16,tzinfo=timezone.utc))==AT-timedelta(days=1)


def test_missing_benchmark():
    with pytest.raises(RuntimeError): collect_prices(AT,{'ABC.DE':'Company'},'^GDAXI',lambda t:[])


def test_collect_skips_future_and_missing_stock():
    def bar(d): return SimpleNamespace(trading_date=d,open=100,high=101,low=99,close=100,volume=1000)
    def collector(t): return [bar(AT.date()),bar(AT.date()+timedelta(days=1))] if t=='^GDAXI' else []
    p,err=collect_prices(AT,{'ABC.DE':'Company'},'^GDAXI',collector);assert len(p)==1 and 'ABC.DE' in err


class Processor:
    transformers_=[('market',None,['daily_return_pct'])]
    def transform(self,frame): return frame[['daily_return_pct']].to_numpy()
class Model:
    classes_=[0,1]
    def predict(self,x):return np.full(len(x),-2.)
    def predict_proba(self,x):return np.tile([.7,.3],(len(x),1))

def sample_bundle():
    b={'model_group':'market','horizon':3,'price_basis':'raw','trained_label_end':(AT-timedelta(days=1)).isoformat(),'preprocessor':Processor(),
       'models':{k:{'algorithm':'linear','estimator':Model()} for k in COLUMNS},'quality':{k:.05 for k in COLUMNS},'event_base_rates':{k:.1 for k in ('upside_event','downside_event','profitable_event')}}
    q={('market',3,k):(.05,1.,'linear') for k in COLUMNS}
    f=pd.DataFrame({'ticker':['ABC.DE'],'daily_return_pct':[1.]})
    return b,q,f


def test_prediction_schema():
    b,q,f=sample_bundle();row=predict_group(b,f,'market',3,AT,q)[0]
    assert row['upside_probability']==.3 and row['upside_probability_base_rate']==.1
    assert row['expected_max_loss_pct']==0 and row['expected_recovery_pct']==0 and row['expected_return_pct']==-2


def test_incompatible_model_rejected():
    b,q,f=sample_bundle();b['trained_label_end']=AT.isoformat()
    with pytest.raises(ValueError):predict_group(b,f,'market',3,AT,q)


def test_mismatched_metrics_rejected():
    b,q,f=sample_bundle();q[('market',3,'future_return_pct')]=(.15,1.,'linear')
    with pytest.raises(ValueError):predict_group(b,f,'market',3,AT,q)


def test_missing_base_rate():
    b,q,f=sample_bundle();b['event_base_rates']={}
    with pytest.raises(ValueError):predict_group(b,f,'market',3,AT,q)


def test_observed_database_cutoff(tmp_path):
    import sqlite3
    path=tmp_path/'news.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE news_articles (article_key TEXT,title TEXT,source TEXT,published_at TEXT,observed_at TEXT,direct_tickers TEXT,relevance_score REAL,economic_score REAL,source_score REAL,sentiment_score REAL,sentiment_status TEXT,sentiment_ticker TEXT,sentiment_confidence REAL,sentiment_probabilities TEXT)')
        for aid,obs in [('seen',AT-timedelta(hours=1)),('future',AT+timedelta(hours=1))]:
            db.execute('INSERT INTO news_articles VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(aid,'ABC meldet Gewinnwarnung','Handelsblatt',(AT-timedelta(days=1)).isoformat(),obs.isoformat(),'["ABC.DE"]',100,95,85,-.9,'analyzed','ABC.DE',95,'{"positive":0.01,"negative":0.91,"neutral":0.08}'))
    rows,status=observed_articles(path,AT)
    assert status=='observed_database' and len(rows)==1 and rows[0]['article_id']=='seen'
    assert rows[0]['sentiment_score']==-90 and rows[0]['sentiment_status']=='analyzed'
    assert rows[0]['economic_impact_score']==-85.5
