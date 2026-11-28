"""Offline integration tests against actual QuantLab SQLite schemas."""
from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

from core.database import init_db
from core.trading_engine import init_trading, review_session
from configs import profit_protection as profit_cfg
from intelligence_engine.news_database import initialize_database, save_news_snapshot
from intelligence_engine.research_report_service import (
    read_saved_signal, read_news_evidence, render_saved_signal, get_signal_research_report,
)

TICKER = 'SAP.DE'
DAY = '2026-11-27'
CUTOFF = datetime.fromisoformat('2026-11-27T16:30:00+00:00')
SIGNAL = CUTOFF + timedelta(seconds=2)


class Calendar:
    def next_session(self, session):
        return session + timedelta(days=3)


@pytest.fixture
def databases(tmp_path, monkeypatch):
    trading = tmp_path / 'quantlab.db'
    news = tmp_path / 'quantlab_news.db'
    init_db(trading)
    init_trading(trading)
    initialize_database(news)
    monkeypatch.setattr(profit_cfg, 'LIVE_ENABLED', False)
    return trading, news


def market():
    return {'ticker': TICKER, 'as_of': CUTOFF.isoformat(), 'price': 100,
            'data_status': 'ok', 'sources': [{'provider': 'Test market'}],
            'daily_return_pct': -3, 'relative_return_pp': -2,
            'moving_average_short': 105, 'moving_average_medium': 110}


def assessment(m, mode='live'):
    return {'ticker': TICKER, 'mode': mode, 'as_of': CUTOFF.isoformat(),
            'market': m, 'assessment': 'INVESTIGATE', 'opportunity_score': 80,
            'news': {'ticker': TICKER, 'as_of': CUTOFF.isoformat(), 'data_status': 'ok',
                     'business_outlook_score': 80, 'risk_score': 30,
                     'economic_impact_score': 20, 'summary': 'Test investment thesis',
                     'sources': [{'provider': 'Test source', 'url': 'https://example.com/original',
                                  'published_at': (CUTOFF-timedelta(hours=2)).isoformat()}]},
            'reasons': ['Opportunity threshold reached.']}


def save_article(path, title, stamp, *, ticker=TICKER):
    article = {'title': title, 'source': 'Test', 'url': 'https://example.com/' + title.replace(' ', '-'),
               'published_at': (CUTOFF - timedelta(hours=2)).isoformat(),
               'direct_tickers': [ticker], 'priority_score': 90, 'economic_score': 80}
    features = dict.fromkeys(('article_count_total', 'article_count_24h', 'article_count_72h',
                              'source_count_72h', 'source_count_24h', 'high_impact_count_72h',
                              'high_impact_count_24h', 'priority_score_72h', 'priority_score_24h', 'news_score'), 1)
    features['weighted_sentiment_72h'] = .6
    save_news_snapshot([article], {ticker: features}, stamp, db_path=path)


def test_actual_saved_buy(databases):
    trading, news = databases
    m = market()
    report = assessment(m)
    assert review_session('live', TICKER, CUTOFF, SIGNAL.isoformat(), m, report, Calendar(), trading)[0] == 'BUY'
    save_article(news, 'Known article', CUTOFF - timedelta(minutes=1))
    # Available by signal generation, but NOT by original assessment cutoff.
    save_article(news, 'Late article', CUTOFF + timedelta(seconds=1))
    text = get_signal_research_report(TICKER, session=DAY, db_path=trading, news_db_path=news)
    assert 'Simuliertes Trading-Signal: BUY' in text
    assert 'Positive investment thesis' in text
    assert 'Test investment thesis' in text
    assert 'Known article' in text and 'Late article' not in text
    assert 'Trading Decision Details' in text
    assert '105,00' in text
    assert 'nachträgliche Entscheidungsgründe' in text


def test_actual_hold_without_assessment(databases):
    trading, news = databases
    assert review_session('live', TICKER, CUTOFF, SIGNAL.isoformat(), market(), None, Calendar(), trading)[0] == 'HOLD'
    save_article(news, 'Context article', CUTOFF)
    text = get_signal_research_report(TICKER, db_path=trading, news_db_path=news)
    assert 'Simuliertes Trading-Signal: HOLD' in text
    assert 'No eligible entry' in text
    assert 'Kein Investment Assessment' in text
    assert 'Context article' in text
    assert 'kein neuer' in text or 'keinen neuen Kauf' in text


def test_saved_sell_profit_details(databases):
    trading, news = databases
    details = {'market': market(), 'report': None, 'held_sessions': 8, 'bad_streak': 0,
               'profit_protection': {'active': True, 'peak': 120, 'stop': 108, 'streak': 2,
                                     'fresh_negative_news': False, 'triggered': True}}
    with sqlite3.connect(trading) as conn:
        conn.execute('INSERT INTO trading_signals VALUES (?,?,?,?,?,?,?,?)',
                     ('live', TICKER, DAY, SIGNAL.isoformat(), 'SELL',
                      'Profit protection: confirmed trailing stop breach', None, json.dumps(details)))
    text = get_signal_research_report(TICKER, db_path=trading, news_db_path=news)
    assert 'Simuliertes Trading-Signal: SELL' in text
    assert 'Gewinnabsicherung' in text and '108,00' in text
    assert 'Schutzsignal ausgelöst: ja' in text


def test_no_signal_and_no_database_creation(tmp_path, databases):
    trading, news = databases
    assert get_signal_research_report('BMW.DE', db_path=trading, news_db_path=news) is None
    missing = tmp_path / 'missing.db'
    assert read_saved_signal(TICKER, db_path=missing) is None
    assert read_news_evidence(TICKER, CUTOFF, db_path=missing) == (None, [])
    assert not missing.exists()


def test_latest_snapshot_and_cutoff(databases):
    _, news = databases
    save_article(news, 'Old', CUTOFF-timedelta(minutes=2))
    save_article(news, 'Exact', CUTOFF)
    save_article(news, 'Microsecond future', CUTOFF+timedelta(microseconds=1))
    save_article(news, 'Wrong ticker', CUTOFF, ticker='BMW.DE')
    features, articles = read_news_evidence(TICKER, CUTOFF, db_path=news)
    assert datetime.fromisoformat(features['snapshot_at']) == CUTOFF
    assert {a['title'] for a in articles} == {'Old', 'Exact'}


def test_mock_isolation(databases):
    trading, news = databases
    m = market()
    review_session('mock', TICKER, CUTOFF, SIGNAL.isoformat(), m, assessment(m, 'mock'), Calendar(), trading)
    save_article(news, 'Real article', CUTOFF)
    text = get_signal_research_report(TICKER, mode='mock', db_path=trading, news_db_path=news)
    assert 'Simulationsdaten' in text
    assert 'Real article' not in text


def test_mismatched_report_rejected(databases):
    trading, news = databases
    m = market()
    review_session('live', TICKER, CUTOFF, SIGNAL.isoformat(), m, assessment(m), Calendar(), trading)
    signal = read_saved_signal(TICKER, db_path=trading)
    signal['details']['report']['ticker'] = 'BMW.DE'
    with pytest.raises(ValueError, match='does not match'):
        render_saved_signal(signal, news_db_path=news)
