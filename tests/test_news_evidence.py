from datetime import datetime, timedelta
from intelligence_engine.news_database import save_news_snapshot
from intelligence_engine.news_evidence import analyze_news, find_relevant_event

NOW = datetime.fromisoformat('2026-11-28T16:30:00+00:00')
TICKER = 'SAP.DE'


def save(path, name='Article', *, observed=NOW, published=None, tickers=None, sentiment=.8, economic=90, source=80, priority=90):
    a = {'title': name, 'source': 'Test feed', 'url': 'https://example.com/' + name,
         'published_at': (published or NOW-timedelta(hours=2)).isoformat(),
         'direct_tickers': tickers if tickers is not None else [TICKER],
         'economic_score': economic, 'source_score': source, 'priority_score': priority,
         'sentiment_score': sentiment, 'sentiment_status': 'analyzed', 'sentiment_ticker': TICKER}
    save_news_snapshot([a], {}, observed, db_path=path)


def test_metrics_and_missing_legacy_fields(tmp_path):
    path = tmp_path/'news.db'
    save(path)
    n = analyze_news(TICKER, NOW, db_path=path)
    assert n['sentiment_score'] == 80
    assert n['economic_impact_score'] == 72
    assert n['source_quality_score'] == 80
    assert n['metrics']['article_count_24h'] == 1
    assert n['data_status'] == 'partial'
    assert all(n[k] is None for k in n['missing_assessment_fields'])
    assert n['sources'][0]['available_at'] == NOW.isoformat()


def test_cutoff_and_ticker(tmp_path):
    path = tmp_path/'news.db'
    save(path, 'Known')
    save(path, 'Future', observed=NOW+timedelta(seconds=1))
    save(path, 'WrongTicker', tickers=['BMW.DE'])
    save(path, 'Old', published=NOW-timedelta(hours=73))
    n = analyze_news(TICKER, NOW, db_path=path)
    assert [a['title'] for a in n['sources']] == ['Known']


def test_multi_company_sentiment_not_attributed(tmp_path):
    path = tmp_path/'news.db'
    save(path, tickers=[TICKER, 'BMW.DE'])
    n = analyze_news(TICKER, NOW, db_path=path)
    assert n['metrics']['article_count_72h'] == 1
    assert n['sentiment_score'] is None and n['economic_impact_score'] is None


def test_empty_no_fake_neutral(tmp_path):
    path = tmp_path/'missing.db'
    n = analyze_news(TICKER, NOW, db_path=path)
    assert n['data_status'] == 'unavailable'
    assert n['sentiment_score'] is None
    assert find_relevant_event(TICKER, NOW, db_path=path) is None
    assert not path.exists()


def test_event_is_stable_and_material(tmp_path):
    path = tmp_path/'news.db'
    save(path, 'Material')
    save(path, 'Minor', economic=20)
    key = find_relevant_event(TICKER, NOW, db_path=path)
    assert key is not None
    save(path, 'Material', observed=NOW+timedelta(minutes=5))
    assert find_relevant_event(TICKER, NOW+timedelta(minutes=10), db_path=path) == key
    assert find_relevant_event(TICKER, NOW+timedelta(hours=25), db_path=path) is None


def test_24h_and_72h_windows(tmp_path):
    path = tmp_path/'news.db'
    save(path, 'Yesterday', published=NOW-timedelta(hours=30), sentiment=-.5)
    save(path, 'Today', sentiment=.5)
    n = analyze_news(TICKER, NOW, db_path=path)
    assert n['metrics']['article_count_24h'] == 1
    assert n['metrics']['article_count_72h'] == 2
    assert n['sentiment_score'] == 0
