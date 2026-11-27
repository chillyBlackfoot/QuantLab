from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from ml_engine.dataset import event_labels, build_dataset, session_cutoff
from ml_engine.features import news_features, MARKET_FEATURES, NEWS_FEATURES
from ml_engine.train import chronological_split, train_models, predict_movement


def test_both_directions_possible():
    assert event_labels(100, [105, 95, 100]) == {'upside_event': 1, 'downside_event': 1}
    assert event_labels(100, [101, 102, 99]) == {'upside_event': 0, 'downside_event': 0}
    with pytest.raises(ValueError):
        event_labels(100, [99])


def test_news_availability_and_versions():
    old = dict(ticker='ENR.DE', article_id='1', provider='A', title='original warning', text='',
               published_at='2023-10-25T10:00:00Z', available_at='2023-10-25T10:00:00Z')
    new = dict(old, title='later revision', available_at='2023-10-27T10:00:00Z')
    duplicate = dict(old)
    after = dict(old, article_id='2', published_at='2023-10-27T10:00:00Z', available_at='2023-10-27T10:00:00Z')
    row = news_features([old, new, duplicate, after], 'ENR.DE', '2023-10-26T16:00:00Z')
    assert row['article_count'] == 1
    assert 'original warning' in row['news_text'] and 'later revision' not in row['news_text']


def test_future_news_scores_excluded():
    article = dict(ticker='ENR.DE', article_id='1', provider='A', title='warning',
                   published_at='2023-10-25T10:00:00Z', available_at='2023-10-25T10:00:00Z',
                   scores_available_at='2023-10-27T10:00:00Z', sentiment_score=-80)
    row = news_features([article], 'ENR.DE', '2023-10-26T16:00:00Z')
    assert row['sentiment_score_count'] == 0 and np.isnan(row['sentiment_score_mean'])


def test_dataset_coverage_and_no_future_features():
    import exchange_calendars as xcals
    dates = [d.date() for d in xcals.get_calendar('XETR').sessions_in_range('2023-01-02', '2023-12-29')]
    prices = pd.DataFrame([dict(ticker=t, date=str(d), open=100, high=101, low=99, close=100, volume=100)
                           for t in ('ENR.DE', '^GDAXI') for d in dates])
    coverage = pd.DataFrame([dict(ticker='ENR.DE', start='2023-01-01T00:00:00Z', end='2024-01-01T00:00:00Z')])
    def assessor(ticker, history, benchmark, cutoff):
        assert history.index[-1] == cutoff.tz_convert('Europe/Berlin').date()
        assert history.index[-1] == benchmark.index[-1]
        return dict(ticker=ticker, as_of=cutoff.isoformat(), price=100, latest_bar_complete=True)
    data = build_dataset(prices, [], coverage, assessor=assessor)
    assert len(data) == len(dates) - 200 - 3
    assert (data.article_count == 0).all()
    with pytest.raises(ValueError):
        build_dataset(prices, [], coverage.iloc[:0], assessor=assessor)


def samples():
    rows = []
    for i, day in enumerate(pd.date_range('2023-01-01', periods=100, tz='UTC')):
        row = {key: float(i % 3) for key in MARKET_FEATURES + NEWS_FEATURES}
        row.update(ticker='ENR.DE', as_of=day.isoformat(), label_end=(day + timedelta(days=3)).isoformat(),
                   horizon=3, move_pct=5, news_text='growth new orders' if i % 2 else 'losses warning',
                   upside_event=i % 2, downside_event=int(i % 3 == 0))
        rows.append(row)
    return pd.DataFrame(rows)


def test_split_purges_overlap():
    train, test = chronological_split(samples())
    assert train.label_end.max() < test.as_of.min()
    assert len(train) == 77 and len(test) == 20


def test_train_all_six_models_and_inference_guards():
    bundle, metrics = train_models(samples(), min_class=5)
    assert len(bundle['models']) == 2
    assert all(len(v) == 3 for v in bundle['models'].values())
    assert metrics['test_rows'] == 20
    cutoff = session_cutoff(pd.Timestamp('2023-06-01').date()).isoformat()
    market = dict(ticker='ENR.DE', as_of=cutoff, trading_date='2023-06-01', price=100, latest_bar_complete=True)
    with pytest.raises(ValueError):
        predict_movement(bundle, market, [], cutoff)
    result = predict_movement(bundle, market, [], cutoff, coverage_verified=True)
    assert 0 <= result['upside_score'] <= 100 and 0 <= result['downside_score'] <= 100
    with pytest.raises(ValueError):
        predict_movement(bundle, market, [], '2023-01-01T17:00:00Z', coverage_verified=True)
