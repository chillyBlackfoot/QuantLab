import json
import sqlite3
import numpy as np
import pandas as pd
import pytest
import exchange_calendars as xc
from ml_engine.market_frame import market_frame, HISTORY
from ml_engine.dataset import assess_daily, session_cutoff
from ml_engine.features import MARKET_FEATURES, market_features
from ml_engine.multihorizon import attach_news, run
from ml_engine.news_export import export_articles
from ml_engine.shadow_replay import annotate
from core.news_contract import validate_news
from demo.replay import historical_news


def prices(n=400):
    days=xc.get_calendar('XETR').sessions_in_range('2023-01-02','2024-12-30')[:n]
    rng=np.random.default_rng(42)
    rows=[]
    for ticker in ('AAA.DE','^GDAXI'):
        vals=100*np.exp(np.cumsum(rng.normal(.001,.015,len(days))))
        for d,v in zip(days,vals):
            rows.append(dict(ticker=ticker,date=d.date().isoformat(),open=v*.995,high=v*1.02,low=v*.98,close=v,volume=1000+int(rng.integers(1,100))))
    return pd.DataFrame(rows)


def test_vectorized_matches_production_features():
    p=prices(); f=market_frame(p)
    for row in f.iloc[[0,20,-1]].to_dict('records'):
        cut=pd.Timestamp(row['as_of']);day=cut.tz_convert('Europe/Berlin').date()
        frames=[]
        for ticker in ('AAA.DE','^GDAXI'):
            s=p[p.ticker==ticker].copy();s['date']=pd.to_datetime(s.date).dt.date
            frames.append(s[s.date<=day].set_index('date').tail(HISTORY))
        reference=market_features(assess_daily('AAA.DE',*frames,cut),cut)
        for key in MARKET_FEATURES:
            assert row[key]==pytest.approx(reference[key],abs=1e-8,nan_ok=True),key


def test_future_features_unchanged_and_missing_sessions_excluded():
    p=prices(); f=market_frame(p); boundary=f.as_of.iloc[30];day=pd.Timestamp(boundary).date().isoformat()
    modified=p.copy();modified.loc[modified.date>day,['open','high','low','close']]*=5
    pd.testing.assert_frame_equal(f[f.as_of<=boundary].reset_index(drop=True),market_frame(modified).query('as_of <= @boundary').reset_index(drop=True))
    missing=p[~((p.ticker=='AAA.DE')&(p.date==day))]
    assert market_frame(missing).as_of.max()<boundary


def test_news_coverage_and_observation_time():
    f=market_frame(prices());last=f.iloc[-1];cut=pd.Timestamp(last.as_of)
    a=dict(ticker='AAA.DE',article_id='a',provider='test',title='warning',published_at=(cut-pd.Timedelta(hours=2)).isoformat(),available_at=cut.isoformat())
    coverage=pd.DataFrame([dict(ticker='AAA.DE',start=(cut-pd.Timedelta(hours=72)).isoformat(),end=cut.isoformat())])
    result=attach_news(f,[a],coverage)
    assert len(result)==1 and result.article_count.iloc[0]==1
    with pytest.raises(ValueError): attach_news(f,[dict(a,available_at=(cut+pd.Timedelta(hours=1)).isoformat())],coverage)
    with pytest.raises(ValueError): attach_news(f,[a],coverage.iloc[:0])


def test_export_uses_observation_not_publication(tmp_path):
    p=tmp_path/'news.db'
    with sqlite3.connect(p) as con:
        con.execute('CREATE TABLE news_articles (id INTEGER, article_key TEXT, title TEXT, source TEXT, publisher TEXT, url TEXT, published_at TEXT, observed_at TEXT, direct_tickers TEXT, relevance_score REAL, economic_score REAL, source_score REAL, priority_score REAL)')
        con.execute('INSERT INTO news_articles VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(1,'x','Warning','A','A','https://example.com','2024-01-01T12:00:00Z','2024-01-02T12:00:00Z','["AAA.DE"]',90,95,80,85))
    rows,skipped=export_articles(p)
    assert not skipped and rows[0]['available_at']=='2024-01-02T12:00:00+00:00'
    assert rows[0]['economic_relevance_score']==95 and 'economic_impact_score' not in rows[0]
    with pytest.raises(FileNotFoundError): export_articles(tmp_path/'missing.db')


def test_source_cannot_be_available_after_assessment():
    news=historical_news();news['sources'][0]['available_at']='2023-10-27T10:00:00Z'
    with pytest.raises(ValueError,match='unavailable'): validate_news(news,news['ticker'],'2023-10-28T18:00:00Z')


def test_shadow_does_not_change_decisions():
    at='2024-01-03T17:00:00Z'; old={'mode':'market-only','trades':[{'ticker':'AAA.DE','signals':[{'as_of':at,'action':'SELL'}]}],'top_trades':[]}
    f=pd.DataFrame([dict(ticker='AAA.DE',as_of=at,trained_label_end='2024-01-02T17:00:00Z',horizon=3,variant='market',mode='market-only',price_basis='raw',upside_score=80,downside_score=70)])
    result=annotate(old,f);s=result['trades'][0]['signals'][0]
    assert s['action']=='SELL' and s['ml_shadow']['3']['upside_score']==80
    assert 'ml_shadow' not in old['trades'][0]['signals'][0]
    f['trained_label_end']=at
    with pytest.raises(ValueError): annotate(old,f)


def test_combined_fails_without_news(tmp_path):
    with pytest.raises(ValueError,match='Historical articles'):run(prices(),mode='combined',test_start='2024-01-01T17:00:00Z',output=tmp_path)


def test_combined_replay_requires_explicit_source_availability():
    from demo.strategy_history import index_news
    n=historical_news();n['assessment_method']='test_fixture'
    with pytest.raises(ValueError,match='explicit historical source availability'): index_news([n])
    for s in n['sources']: s['available_at']=s['published_at']
    assert n['ticker'] in index_news([n])


def test_all_horizons_combined_pipeline(tmp_path):
    # Synthetic fixtures exercise the pipeline only, never the research metrics.
    days=xc.get_calendar('XETR').sessions_in_range('2021-01-04','2024-12-30')[:800]
    rng=np.random.default_rng(11)
    rows=[];articles=[];coverage=[]
    for ticker in ('AAA.DE','BBB.DE','CCC.DE','^GDAXI'):
        vals=100*np.exp(np.cumsum(rng.normal(0,.045,len(days))))
        for d,v in zip(days,vals):
            rows.append(dict(ticker=ticker,date=d.date().isoformat(),open=v,high=v*1.02,low=v*.98,close=v,volume=1000+int(rng.integers(1,100))))
            if ticker!='^GDAXI':
                at=session_cutoff(d.date())
                articles.append(dict(ticker=ticker,article_id=str(d),provider='fixture',title='new orders' if rng.random()>.5 else 'cost pressure',published_at=(at-pd.Timedelta(hours=1)).isoformat(),available_at=at.isoformat()))
        if ticker!='^GDAXI': coverage.append(dict(ticker=ticker,start='2021-01-01T00:00:00Z',end=session_cutoff(days[-1].date()).isoformat()))
    metrics=run(pd.DataFrame(rows),mode='combined',test_start=session_cutoff(days[630].date()),output=tmp_path,articles=articles,coverage=pd.DataFrame(coverage))
    assert set(metrics['horizons'])=={'3','10','20','60'}
    for h in metrics['horizons'].values():
        assert set(h['models']['upside_event'])=={'market','news','combined'}
        assert pd.Timestamp(h['train_label_end'])<pd.Timestamp(h['test_start'])
    forecast=pd.read_csv(tmp_path/'shadow_forecasts.csv')
    assert set(forecast.variant)=={'market','news','combined'}
    assert pd.Timestamp(forecast.as_of.max())==session_cutoff(days[-1].date())
