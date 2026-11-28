from datetime import timedelta
import pandas as pd
import pytest
from configs.news_keywords import HIGH_IMPACT_KEYWORDS, MEDIUM_IMPACT_KEYWORDS
from ml_engine.historical_news import convert, match_tickers, export_rows, AVAILABILITY_DELAY
from ml_engine.multihorizon import attach_news, run
from ml_engine.dataset import read_articles


def record(**overrides):
    return dict(record_id='20240201120000-1', published='20240201113000',
                url='https://example.com/article', provider='example.com',
                title='Siemens Energy cuts guidance', tone='-2.5') | overrides


def test_keyword_literals():
    assert {'recall','Leitzinsentscheidung'} <= set(HIGH_IMPACT_KEYWORDS)
    assert {'market share','Inflation'} <= set(MEDIUM_IMPACT_KEYWORDS)


def test_entity_disambiguation():
    assert match_tickers('Siemens Energy and Fresenius Medical Care') == ['ENR.DE','FME.DE']
    assert match_tickers('Siemens and Siemens Energy') == ['ENR.DE','SIE.DE']
    assert match_tickers('sap from a tree; continental weather; Merck & Co.') == []
    assert match_tickers('Merck KGaA: annual results') == ['MRK.DE']


def test_archive_batch_not_publication():
    a, = convert(record())
    assert a['ticker']=='ENR.DE'
    assert pd.Timestamp(a['available_at']) == pd.Timestamp(a['archive_batch_at']) + AVAILABILITY_DELAY
    assert a['sentiment_score'] == -2.5
    assert 'economic_impact_score' not in a
    with pytest.raises(ValueError): convert(record(published='20240202120000'))
    with pytest.raises(ValueError): convert(record(record_id='20240201'))
    with pytest.raises(ValueError): convert(record(url='file:///temp'))


def test_export_dedup_and_preserve(tmp_path):
    out=tmp_path/'articles.jsonl'
    assert export_rows([record(),record(),record(title='unrelated')],out)=={'ENR.DE':1}
    assert len(read_articles(out))==1
    previous=out.read_bytes()
    with pytest.raises(ValueError): export_rows([record(published='')],out)
    assert out.read_bytes()==previous
    assert not out.with_suffix('.jsonl.tmp').exists()


def test_event_only_excludes_unknown_and_future_windows():
    a,=convert(record())
    at=pd.Timestamp(a['available_at'])
    f=pd.DataFrame([dict(ticker=t,as_of=c.isoformat()) for t,c in [
        ('ENR.DE',at-timedelta(seconds=1)),('ENR.DE',at),
        ('ENR.DE',at+timedelta(days=4)),('SAP.DE',at)]])
    result=attach_news(f,[a],event_only=True)
    assert len(result)==1 and result.article_count.iloc[0]==1
    assert pd.Timestamp(result.as_of.iloc[0])==at
    with pytest.raises(ValueError): attach_news(f,[a])


def test_later_headline_revision_does_not_leak():
    a,=convert(record());b,=convert(record(record_id='20240202120000-2',title='Siemens Energy revises forecast'))
    at=pd.Timestamp(a['available_at'])
    f=pd.DataFrame([dict(ticker='ENR.DE',as_of=at.isoformat()),dict(ticker='ENR.DE',as_of=(at+timedelta(days=1)).isoformat())])
    r=attach_news(f,[b,a],event_only=True)
    assert r.article_count.tolist()==[1,1]
    assert 'revises' not in r.news_text.iloc[0] and 'revises' in r.news_text.iloc[1]


def test_event_only_missing_archive_fails(tmp_path):
    with pytest.raises(ValueError,match='requires archived articles'):
        run(pd.DataFrame(),mode='event-only',test_start='2025-11-26T17:00:00Z',output=tmp_path)


def test_event_model_cannot_be_used_in_live_inference():
    from ml_engine.train import predict_movement
    with pytest.raises(ValueError,match='research-only'):
        predict_movement({'mode':'event-only'}, {}, [], '2025-11-26T17:00:00Z', coverage_verified=True)


def test_event_shadow_does_not_change_signals_and_clears_missing():
    from ml_engine.shadow_replay import annotate
    at='2025-11-26T17:00:00Z'
    replay={'mode':'market-only','trades':[{'ticker':'ENR.DE','signals':[
        {'as_of':at,'action':'SELL'}, {'as_of':'2025-11-27T17:00:00Z','action':'HOLD','ml_shadow':{'old':1}}]}], 'top_trades':[]}
    f=pd.DataFrame([dict(ticker='ENR.DE',as_of=at,trained_label_end='2025-11-25T17:00:00Z',
                        horizon=3,variant='combined',mode='event-only',price_basis='raw',upside_score=75,downside_score=30)])
    result=annotate(replay,f,forecast_mode='event-only')
    s=result['trades'][0]['signals']
    assert s[0]['action']=='SELL' and s[0]['ml_shadow']['3']['upside_score']==75
    assert s[1]['action']=='HOLD' and 'ml_shadow' not in s[1]
    assert not result['ml_shadow']['decision_policy_changed']
