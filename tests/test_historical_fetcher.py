from datetime import date
from urllib.parse import parse_qs, urlparse

from intelligence_engine.historical_fetcher import (
    month_windows, google_url, catalogue_days, catalogue_articles, export_rows,
    fetch_google,
)


def test_month_windows():
    assert list(month_windows(date(2023, 12, 15), date(2024, 2, 2))) == [
        (date(2023, 12, 15), date(2024, 1, 1)),
        (date(2024, 1, 1), date(2024, 2, 1)),
        (date(2024, 2, 1), date(2024, 2, 2)),
    ]


def test_query():
    q = parse_qs(urlparse(google_url('Siemens Energy', date(2023, 1, 1), date(2023, 2, 1))).query)['q'][0]
    assert '"Siemens Energy"' in q and 'site:handelsblatt.com' in q


def test_catalogue():
    html = '<a href="?action=showDate&amp;date=17.01.2024">17.01.2024</a><a href="/katalog/999?action=showDate&amp;date=18.01.2024">wrong</a>'
    assert catalogue_days(html, 2024, 9537) == [date(2024, 1, 17)]
    rows = '<table><tr><td>09:01</td><td><a href="/pm/9537/1234">Henkel hebt Prognose</a></td></tr></table>'
    a, = catalogue_articles(rows, date(2024, 1, 17), 9537, 'Henkel')
    assert a['published_at'] == '2024-01-17T08:01:00+00:00'
    assert a['title'] == 'Henkel hebt Prognose'


def fixture_article():
    return {'title': 'Henkel erhöht Gewinnprognose', 'source': 'Handelsblatt',
            'published_at': '2023-03-07T09:00:00+00:00',
            'retrieved_at': '2026-11-28T13:00:00+00:00',
            'url': 'https://example.com/test', 'discovery_source': 'test'}


def test_actual_observation():
    row, = export_rows(fixture_article(), 'HEN3.DE')
    assert row['available_at'] == row['retrieved_at']
    assert row['availability_basis'] == 'observed_at'
    assert not row['historical_version_verified']


def test_explicit_reconstruction():
    row, = export_rows(fixture_article(), 'HEN3.DE', True)
    assert row['available_at'] == '2023-03-08T09:00:00+00:00'
    assert row['retrieved_at'] == '2026-11-28T13:00:00+00:00'
    assert row['availability_basis'] == 'assumed_publication_plus_24h'
    assert row['economic_relevance_score'] >= 0
    assert 'economic_impact_score' not in row and 'priority_score' not in row


def test_wrong_ticker_and_future():
    assert not export_rows(fixture_article(), 'SAP.DE', True)
    a = fixture_article(); a['published_at'] = '2026-12-31T00:00:00+00:00'
    assert not export_rows(a, 'HEN3.DE', True)


def test_google_filters_dates(monkeypatch):
    def fake_fetch(**kwargs):
        return [dict(fixture_article(), title='Henkel erhöht Gewinnprognose - Handelsblatt'),
                dict(fixture_article(), title='Henkel erhöht Gewinnprognose - Handelsblatt', published_at='2025-03-01T00:00:00+00:00'),
                dict(fixture_article(), title='Henkel Kurs & News - Handelsblatt')]
    monkeypatch.setattr('intelligence_engine.historical_fetcher.fetch_news', fake_fetch)
    monkeypatch.setattr('intelligence_engine.historical_fetcher.time.sleep', lambda _: None)
    result = list(fetch_google('HEN3.DE', date(2023, 3, 1), date(2023, 4, 1), 2))
    assert len(result) == 1 and result[0]['title'] == 'Henkel erhöht Gewinnprognose'


def test_resume_preserves_committed_months(tmp_path, monkeypatch):
    import json
    import sqlite3
    import pytest
    from intelligence_engine import historical_fetcher as hf
    calls = []
    def fake(ticker, a, b, delay):
        calls.append(a)
        if a.month == 2:
            raise KeyboardInterrupt()
        yield fixture_article()
    monkeypatch.setattr(hf, 'fetch_google', fake)
    output = tmp_path / 'news.jsonl'
    args = (output, ['HEN3.DE'], date(2023, 1, 1), date(2023, 4, 1), 'google', 2, True)
    with pytest.raises(KeyboardInterrupt):
        hf.backfill(*args)
    assert not output.exists()
    with sqlite3.connect(str(output) + '.checkpoint.sqlite') as db:
        assert db.execute('SELECT COUNT(*) FROM completed').fetchone()[0] == 1
        assert db.execute('SELECT COUNT(*) FROM articles').fetchone()[0] == 1
    calls.clear()
    def resumed(ticker, a, b, delay):
        calls.append(a)
        yield fixture_article()
    monkeypatch.setattr(hf, 'fetch_google', resumed)
    assert hf.backfill(*args, resume=True) == 1
    assert calls == [date(2023, 2, 1), date(2023, 3, 1)]
    assert len(output.read_text(encoding='utf-8').splitlines()) == 1
    assert json.loads(output.read_text(encoding='utf-8'))['ticker'] == 'HEN3.DE'


def test_failed_month_rolls_back_and_rejects_changed_config(tmp_path, monkeypatch):
    import sqlite3
    import pytest
    from intelligence_engine import historical_fetcher as hf
    def fake(*args):
        yield fixture_article()
        raise RuntimeError('network failed after a row')
    monkeypatch.setattr(hf, 'fetch_google', fake)
    output = tmp_path / 'news.jsonl'
    args = (output, ['HEN3.DE'], date(2023, 1, 1), date(2023, 2, 1), 'google', 2, True)
    with pytest.raises(RuntimeError):
        hf.backfill(*args)
    with sqlite3.connect(str(output) + '.checkpoint.sqlite') as db:
        assert db.execute('SELECT COUNT(*) FROM completed').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM articles').fetchone()[0] == 0
    with pytest.raises(ValueError, match='configuration differs'):
        hf.backfill(output, ['HEN3.DE'], date(2023, 1, 1), date(2023, 3, 1), 'google', 2, True, resume=True)
    with pytest.raises(ValueError, match='Checkpoint exists'):
        hf.backfill(*args)


def test_strict_rss_and_retry(monkeypatch):
    import requests
    import pytest
    from intelligence_engine import historical_fetcher as hf
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise requests.Timeout('test')
        response = requests.Response()
        response.status_code = 200
        response._content = b'<rss><channel><item><title>Henkel - Handelsblatt</title><pubDate>Tue, 07 Mar 2023 09:00:00 GMT</pubDate><link>https://example.com/one</link></item></channel></rss>'
        return response
    monkeypatch.setattr(hf.requests, 'get', get)
    monkeypatch.setattr(hf.time, 'sleep', lambda _: None)
    article, = hf.fetch_news(100, {'test':'https://example.com/rss'})
    assert len(calls) == 2
    assert article['published_at'] == '2023-03-07T09:00:00+00:00'
    def forbidden(url, **kwargs):
        response = requests.Response(); response.status_code = 403
        return response
    monkeypatch.setattr(hf.requests, 'get', forbidden)
    with pytest.raises(requests.HTTPError):
        hf.fetch_news(100, {'test':'https://example.com/rss'})


def test_all_company_jobs():
    from intelligence_engine import historical_fetcher as hf
    jobs = hf.make_jobs(list(hf.WATCHLIST), date(2022,1,1), date(2026,11,27), 'both')
    assert len(hf.WATCHLIST) == 40
    assert sum(j[1]=='google' for j in jobs) == 40*59
    assert len(set(jobs)) == len(jobs)
