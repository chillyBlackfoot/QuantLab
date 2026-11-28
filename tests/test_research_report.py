"""Offline tests with synthetic inputs (no trading decisions are computed)."""
from copy import deepcopy
import pytest
from intelligence_engine.report_generator import generate_research_report


@pytest.fixture
def sample():
    report = {
        'ticker': 'SAP.DE', 'as_of': '2026-11-27T16:30:00+00:00', 'mode': 'live',
        'assessment': 'MONITOR', 'opportunity_score': 60,
        'reasons': ['Moderate opportunity score.'], 'next_steps': ['Monitor price.'],
        'score_breakdown': {'stabilization': {'score': 60, 'weight': .15, 'contribution': 9}},
        'market': {'ticker': 'SAP.DE', 'as_of': '2026-11-27T16:25:00+00:00',
                   'data_status': 'ok', 'sources': [{'provider': 'Test Market'}],
                   'price': 100, 'daily_return_pct': -4, 'benchmark_return_pct': -1,
                   'relative_return_pp': -3, 'relative_momentum_pp': 1, 'volume_ratio': 2.4,
                   'triggered': True, 'stabilization_score': 60},
        'news': {'ticker': 'SAP.DE', 'as_of': '2026-11-27T16:20:00+00:00',
                 'data_status': 'ok', 'summary': 'Synthetic event.',
                 'sources': [{'provider': 'Test News', 'url': 'https://example.com/assessment',
                              'published_at': '2026-11-27T14:00:00+00:00'}],
                 'opportunities': ['Test opportunity'], 'risks': ['Test risk']}
    }
    features = {'ticker': 'SAP.DE', 'snapshot_at': '2026-11-27T16:00:00+00:00',
                'article_count_24h': 1, 'article_count_72h': 2,
                'weighted_sentiment_72h': .6, 'economic_impact_72h': 40,
                'sentiment_coverage_72h': .5}
    article = {'title': 'Test article', 'source': 'Test News', 'url': 'https://example.com/sap',
               'published_at': '2026-11-27T14:00:00+00:00',
               'observed_at': '2026-11-27T16:00:00+00:00', 'direct_tickers': ['SAP.DE'],
               'priority_score': 90, 'economic_score': 80, 'sentiment_status': 'analyzed',
               'sentiment_ticker': 'SAP.DE', 'sentiment_score': .6}
    return report, features, article


@pytest.mark.parametrize('action', ['BUY', 'HOLD', 'SELL'])
def test_original_action_and_reason(sample, action):
    r, f, a = sample
    original = deepcopy(r)
    text = generate_research_report(r, trading_signal=(action, 'Original trading reason'), news_features=f, articles=[a])
    assert f'Simuliertes Trading-Signal: {action}' in text
    assert 'Original trading reason' in text
    assert 'Opportunity Assessment:** MONITOR' in text
    assert 'Moderate opportunity score.' in text
    assert 'unterschiedliche Richtungen' in text
    assert 'https://example.com/sap' in text
    assert 'Test Market' in text
    assert r == original


def test_missing_signal_is_not_hold(sample):
    r, f, a = sample
    text = generate_research_report(r, news_features=f, articles=[a])
    assert 'nicht übergeben (kein HOLD ableitbar)' in text
    assert 'Simuliertes Trading-Signal: HOLD' not in text


def test_future_and_other_ticker_excluded(sample):
    r, f, a = sample
    f['snapshot_at'] = '2026-11-28T16:00:00+00:00'
    future = dict(a, title='Future headline', url='https://example.com/future', observed_at='2026-11-28T16:00:00+00:00')
    wrong = dict(a, title='Wrong company', url='https://example.com/wrong', direct_tickers=['BMW.DE'])
    r['news']['sources'][0]['available_at'] = '2026-11-28T16:00:00+00:00'
    text = generate_research_report(r, news_features=f, articles=[future, wrong, a])
    assert 'Future headline' not in text and 'Wrong company' not in text
    assert 'https://example.com/assessment' not in text
    assert 'Synthetic event.' not in text
    assert 'Keine zeitlich zulässigen ergänzenden News-Features' in text
    assert 'https://example.com/sap' in text


def test_missing_news_and_mock(sample):
    r, f, a = sample
    r['assessment'] = 'INSUFFICIENT_EVIDENCE'
    r['news']['data_status'] = 'unavailable'
    text = generate_research_report(r)
    assert 'INSUFFICIENT' in text and 'Keine zulässige NewsAssessment' in text
    r['mode'] = 'mock'
    assert 'Simulationsdaten' in generate_research_report(r)


def test_stale_snapshot_and_dedup(sample):
    r, f, a = sample
    f['snapshot_at'] = '2026-11-20T16:00:00+00:00'
    text = generate_research_report(r, news_features=f, articles=[a, a])
    assert 'Snapshot zu alt' in text
    assert text.count('https://example.com/sap') == 1


def test_reject_invalid_signal(sample):
    r, _, _ = sample
    with pytest.raises(ValueError):
        generate_research_report(r, trading_signal=('INVESTIGATE', 'not a trade'))
