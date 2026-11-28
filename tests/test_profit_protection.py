import json
import pytest
import exchange_calendars as xc
from configs import profit_protection as cfg
from core.profit_protection import review_profit, apply_profit_policy

PREV = '2024-01-10T17:00:00+00:00'
NOW = '2024-01-11T17:00:00+00:00'


def adverse(**kwargs):
    news = dict(as_of=NOW, data_status='ok', source_quality_score=80,
                uncertainty_score=20, risk_score=80, business_outlook_score=40,
                economic_impact_score=-50,
                sources=[{'published_at':'2024-01-11T10:00:00+00:00'}])
    news.update(kwargs)
    return {'assessment':'MONITOR','news':news}


def test_initial_loss_no_activation():
    a = review_profit(100, 88)
    assert not a['active'] and not a['triggered']


def test_confirm_and_ratchet():
    a = review_profit(100, 116)
    assert a['stop'] == pytest.approx(106.72)
    b = review_profit(100, 106, peak=a['peak'], stop=a['stop'])
    assert b['streak'] == 1 and not b['triggered']
    c = review_profit(100, 105, peak=b['peak'], stop=b['stop'], streak=b['streak'])
    assert c['triggered']
    assert apply_profit_policy('HOLD','hold',c,10,5)[0] == 'SELL'
    assert apply_profit_policy('HOLD','hold',c,2,5)[0] == 'HOLD'
    assert apply_profit_policy('SELL','Emergency',c,1,5) == ('SELL','Emergency')


def test_gap_and_recovery_reset():
    a = review_profit(100, 105, peak=116, stop=106.72, streak=1, consecutive=False)
    assert a['streak'] == 1 and not a['triggered']
    assert review_profit(100, 108, peak=116, stop=106.72, streak=1)['streak'] == 0


def test_fresh_news_tightens_and_cannot_loosen():
    a = review_profit(100, 112, peak=116, report=adverse(), previous_cutoff=PREV, as_of=NOW)
    assert a['fresh_negative_news'] and a['stop'] == pytest.approx(110.2)
    b = review_profit(100, 110, peak=a['peak'], stop=a['stop'], report=adverse(economic_impact_score=50), previous_cutoff=PREV, as_of=NOW)
    assert not b['fresh_negative_news'] and b['stop'] == a['stop']
    assert b['streak'] == 1


@pytest.mark.parametrize('report', [
    None, {'assessment':'INSUFFICIENT_EVIDENCE','news':adverse()['news']},
    adverse(sources=[{'published_at':'2024-01-09T10:00:00+00:00'}]),
    adverse(sources=[{'published_at':'2024-01-12T10:00:00+00:00'}]),
    adverse(sources=[{'published_at':'2024-01-11T10:00:00+00:00','available_at':'2024-01-12T10:00:00+00:00'}]),
    adverse(uncertainty_score=90), adverse(source_quality_score=20),
    adverse(economic_impact_score=20),
])
def test_unusable_news_never_tightens(report):
    a = review_profit(100, 112, peak=116, report=report, previous_cutoff=PREV, as_of=NOW)
    assert not a['fresh_negative_news'] and a['stop'] == pytest.approx(106.72)


def test_live_state_and_duplicate(tmp_path, monkeypatch):
    from core.database import init_db, connection
    from core.trading_engine import init_trading, review_session, get_trades
    db = tmp_path / 'trade.db'
    init_db(db)
    init_trading(db)
    init_trading(db)
    monkeypatch.setattr(cfg, 'LIVE_ENABLED', True)
    cal = xc.get_calendar('XETR')
    day = cal.date_to_session('2024-01-10')
    with connection(db) as conn:
        conn.execute("INSERT INTO trades (trade_id,mode,ticker,state,buy_at,buy_session,entry_price,entry_thesis) VALUES (?,?,?,?,?,?,?,?)",
                     ('x','mock','AAA.DE','OPEN',PREV,'2024-01-02',100,json.dumps({'business_outlook_score':80})))
    def review(d, close):
        return review_session('mock','AAA.DE',d,cal.session_close(d).isoformat(),{'price':close},None,cal,db)
    assert review(day,116)[0] == 'HOLD'
    day = cal.next_session(day)
    assert review(day,106)[0] == 'HOLD'
    assert review(day,106) is None
    day = cal.next_session(day)
    assert review(day,105)[0] == 'SELL'
    t = get_trades('mock',db)[0]
    assert t['state'] == 'PENDING_SELL' and t['profit_peak'] == 116
    assert t['profit_streak'] == 2


def test_replay_protection_and_no_lookahead():
    import numpy as np
    import pandas as pd
    from demo.strategy_history import replay
    days = xc.get_calendar('XETR').sessions_in_range('2023-01-03','2024-12-30')[:480]
    d = [x.date().isoformat() for x in days]
    p = np.r_[np.linspace(80,120,253),np.linspace(121,160,47),np.linspace(159,60,len(d)-300)]
    frame = pd.DataFrame([dict(ticker=t,date=day,open=v*.999,high=v*1.01,low=v*.99,close=v,volume=1000)
                          for t,values in [('AAA.DE',p),('^GDAXI',np.linspace(1000,1200,len(d)))]
                          for day,v in zip(d,values)])
    old = replay(frame,start=d[252],end=d[-1])['top_trades'][0]
    new = replay(frame,start=d[252],end=d[-1],profit_protection=True)['top_trades'][0]
    assert new['sell_signal_date'] < old['sell_signal_date']
    assert new['exit_date'] == d[d.index(new['sell_signal_date'])+1]
    assert new['signals'][-1]['profit_protection']['triggered']
    end = new['sell_signal_date']
    a = replay(frame,start=d[252],end=end,profit_protection=True)
    frame.loc[frame.date > end,['open','high','low','close']] *= 10
    assert a == replay(frame,start=d[252],end=end,profit_protection=True)


def test_combined_replay_news_changes_stop(monkeypatch):
    import numpy as np
    import pandas as pd
    from demo import strategy_history as h
    days = xc.get_calendar('XETR').sessions_in_range('2023-01-03','2024-12-30')[:480]
    d = [x.date().isoformat() for x in days]
    p = np.r_[np.linspace(80,120,253),np.linspace(121,160,47),np.linspace(159,60,len(d)-300)]
    frame = pd.DataFrame([dict(ticker=t,date=day,open=v*.999,high=v*1.01,low=v*.99,close=v,volume=1000)
                          for t,values in [('AAA.DE',p),('^GDAXI',np.linspace(1000,1200,len(d)))]
                          for day,v in zip(d,values)])
    def news(i, negative):
        at = h.cutoff(days[i].date()).isoformat()
        n = dict(ticker='AAA.DE', as_of=at, data_status='ok', event_type='earnings', summary='Synthetic fixture',
                 opportunities=[], risks=[], sources=[dict(provider='Test',url='https://example.com/news',published_at=at,available_at=at)],
                 sentiment_score=-50 if negative else 50, economic_impact_score=-50 if negative else 50,
                 risk_score=80 if negative else 20, business_outlook_score=40 if negative else 80,
                 overreaction_score=60, source_quality_score=80, uncertainty_score=20)
        return n
    def policy(ticker, history, benchmark, day, position, n, held, streak):
        # Isolate shared profit logic from external assessment implementation.
        report = {'assessment':'MONITOR' if position else 'INVESTIGATE','news':n,'opportunity_score':80} if n else None
        return ('HOLD' if position else 'BUY'), 'Fixture', 0, report
    monkeypatch.setattr(h,'combined_policy',policy)
    baseline = h.replay(frame,start=d[252],end=d[-1],mode='combined',assessments=[news(252,False)],profit_protection=True)
    tightened = h.replay(frame,start=d[252],end=d[-1],mode='combined',assessments=[news(252,False),news(299,True)],profit_protection=True)
    old, new = baseline['top_trades'][0], tightened['top_trades'][0]
    assert new['sell_signal_date'] < old['sell_signal_date']
    s = next(s for s in new['signals'] if s['date']==d[299])
    assert s['profit_protection']['fresh_negative_news']
    assert s['profit_protection']['stop'] == pytest.approx(160*.95)
    assert s['news_context']['risk_score'] == 80
