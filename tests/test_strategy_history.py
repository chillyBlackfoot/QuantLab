import exchange_calendars as xc
import numpy as np
import pandas as pd
import pytest

from demo.strategy_history import replay, index_news


def prices():
    cal = xc.get_calendar('XETR')
    days = cal.sessions_in_range('2023-01-03', '2024-12-30')[:480]
    n = len(days)
    # Gradual rally followed by sustained reversal; fixture, not real history.
    p = np.r_[np.linspace(80, 150, 300), np.linspace(149, 60, n-300)]
    out = []
    for ticker, values in [('AAA.DE', p), ('BBB.DE', p * 1.2), ('^GDAXI', np.linspace(1000, 1200, n))]:
        for day, v in zip(days, values):
            out.append({'ticker': ticker, 'date': day.date().isoformat(), 'open': v * .999,
                        'high': v * 1.01, 'low': v * .99, 'close': v, 'volume': 1000})
    return pd.DataFrame(out), [d.date().isoformat() for d in days]


def test_next_open_and_return():
    frame, days = prices()
    result = replay(frame, start=days[252], end=days[-1])
    trade = result['top_trades'][0]
    assert trade['state'] == 'CLOSED'
    assert trade['entry_date'] == days[253]
    assert trade['exit_date'] == days[days.index(trade['sell_signal_date']) + 1]
    assert trade['return_pct'] == pytest.approx((trade['exit_price'] / trade['entry_price'] - 1) * 100)
    assert trade['relative_return_pp'] == pytest.approx(trade['return_pct'] - trade['benchmark_return_pct'])
    assert trade['min_return_pct'] <= 0 <= trade['max_return_pct']
    assert len({t['ticker'] for t in result['top_trades']}) == len(result['top_trades'])


def test_future_changes_do_not_change_earlier_signals():
    frame, days = prices()
    end = days[280]
    a = replay(frame, start=days[252], end=end)
    frame.loc[frame.date > end, ['open','high','low','close']] *= 10
    b = replay(frame, start=days[252], end=end)
    assert a == b
    assert a['top_trades'][0]['state'] == 'OPEN'
    assert a['top_trades'][0]['exit_date'] is None


def test_missing_execution_day_does_not_fill_later():
    frame, days = prices()
    frame = frame[~((frame.ticker == 'AAA.DE') & (frame.date == days[253]))]
    result = replay(frame, start=days[252], end=days[-1])
    a = [t for t in result['trades'] if t['ticker'] == 'AAA.DE'][0]
    assert a['state'] == 'DATA_GAP'
    assert a['entry_date'] is None
    assert a['return_pct'] is None


def test_combined_requires_news():
    frame, days = prices()
    with pytest.raises(ValueError, match='historical news'):
        replay(frame, start=days[252], end=days[-1], mode='combined')


def test_future_source_rejected():
    n = {'ticker':'AAA.DE', 'as_of':'2024-01-10T17:00:00+00:00', 'data_status':'ok',
         'event_type':'earnings', 'summary':'Test only', 'opportunities':[], 'risks':[],
         'sources':[{'provider':'Test', 'url':'https://example.com/test', 'published_at':'2024-01-11T10:00:00+00:00'}]}
    for key in ('sentiment_score','economic_impact_score','business_outlook_score','overreaction_score','source_quality_score','risk_score','uncertainty_score'):
        n[key] = 50
    with pytest.raises(ValueError, match='unavailable'):
        index_news([n])


def test_combined_news_only_at_available_cutoff(monkeypatch):
    from demo import strategy_history as h
    frame, days = prices()
    at = h.cutoff(pd.Timestamp(days[252]).date())
    n = {'ticker':'AAA.DE','as_of':at.isoformat(),'data_status':'ok',
         'event_type':'earnings','summary':'Test only','opportunities':[],'risks':[],
         'sources':[{'provider':'Test','url':'https://example.com/test','published_at':at.isoformat(), 'available_at':at.isoformat()}]}
    for key in ('sentiment_score','economic_impact_score','business_outlook_score','overreaction_score','source_quality_score','risk_score','uncertainty_score'):
        n[key] = 50
    # Test the replay boundary independently of the unavailable full project.
    calls = []
    def policy(ticker, history, benchmark, day, position, news, held, streak):
        calls.append((day, news))
        assert history.index[-1] == day
        assert benchmark.index[-1] == day
        if news:
            assert h.stamp(news['as_of']) <= h.cutoff(day)
            return 'BUY','Test entry',0,{'news':news,'opportunity_score':80}
        return 'HOLD','Test hold',0,None
    monkeypatch.setattr(h,'combined_policy',policy)
    result = h.replay(frame, start=days[252], end=days[260], mode='combined', assessments=[n])
    assert result['trade_count'] == 1
    assert result['top_trades'][0]['entry_date'] == days[253]
    assert calls[0][1] == n
    assert all(news is None for _,news in calls[1:])
