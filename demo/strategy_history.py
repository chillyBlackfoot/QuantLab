"""Daily historical strategy replay. No live writes or future data in decisions."""
import argparse
import json
from pathlib import Path
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import exchange_calendars as xc
import numpy as np
import pandas as pd

from core.profit_protection import review_profit, apply_profit_policy

BENCHMARK = '^GDAXI'
OHLC = ['open', 'high', 'low', 'close']
HISTORY = 253  # 252 daily returns
BERLIN = ZoneInfo('Europe/Berlin')


def cutoff(day):
    return pd.Timestamp(datetime.combine(day, time(18), BERLIN)).tz_convert('UTC')


def stamp(value):
    t = pd.Timestamp(value)
    if t.tzinfo is None:
        raise ValueError('News timestamps must be timezone-aware')
    return t.tz_convert('UTC')


def read_assessments(path):
    with open(path, encoding='utf-8-sig') as f:
        return [json.loads(line) for line in f if line.strip()]


def index_news(assessments):
    from core.news_contract import validate_news
    grouped = {}
    for n in assessments:
        ticker, available = n['ticker'], stamp(n['as_of'])
        validate_news(n, ticker, available.isoformat())
        if n.get('assessment_method') in {'manual_demo_rubric', 'mock'} or n.get('is_mock'):
            raise ValueError('Combined replay requires non-mock, non-manual assessments')
        for source in n['sources']:
            if not source.get('available_at'):
                raise ValueError('Combined replay requires explicit historical source availability')
            if not stamp(source['published_at']) <= stamp(source['available_at']) <= available:
                raise ValueError('Source unavailable at assessment cutoff')
        grouped.setdefault(ticker, []).append((available, n))
    for rows in grouped.values():
        rows.sort(key=lambda row: row[0])
        if len({t for t, _ in rows}) != len(rows):
            raise ValueError('Multiple assessments for one ticker/cutoff; aggregate first')
    return grouped


def valid(frame):
    values = frame[OHLC].to_numpy(dtype=float)
    return np.isfinite(values).all() and (values > 0).all()


def technical_market(history):
    # Every value is derived from the current or an earlier daily close.
    p = history.close.to_numpy(dtype=float)
    r = p[1:] / p[:-1] - 1
    return {
        'price': float(p[-1]),
        'moving_average_short': float(p[-20:].mean()),
        'moving_average_medium': float(p[-50:].mean()),
        'moving_average_long': float(p[-200:].mean()),
        'return_20d_pct': float((p[-1] / p[-21] - 1) * 100),
        'return_60d_pct': float((p[-1] / p[-61] - 1) * 100),
        'volatility_annual_pct': float(r[-60:].std(ddof=1) * np.sqrt(252) * 100),
        'var_95_daily_pct': float(np.quantile(-r[-252:], .95) * 100),
    }


def preview_policy(position, market, held, streak):
    """Explicit technical baseline, NOT the combined strategy or an AI model."""
    from configs import trading as cfg
    if position is None:
        bullish = (market['price'] > market['moving_average_long']
                   and market['price'] > market['moving_average_medium']
                   and market['moving_average_short'] > market['moving_average_medium']
                   and market['return_20d_pct'] > 0)
        return ('BUY', 'Technical trend entry (preview)', 0) if bullish else ('HOLD', 'No technical entry', 0)
    bearish = (market['price'] < market['moving_average_medium']
               and market['moving_average_short'] < market['moving_average_medium']
               and market['return_20d_pct'] < 0)
    streak = streak + 1 if bearish else 0
    if held >= cfg.MIN_HOLD_SESSIONS and streak >= cfg.SELL_CONFIRM_SESSIONS:
        return 'SELL', 'Confirmed technical trend reversal (preview)', streak
    return 'HOLD', 'Technical preview: no confirmed exit', streak


def combined_policy(ticker, history, benchmark, day, position, news, held, streak):
    from ml_engine.dataset import assess_daily
    from core.decision_engine import build_report
    from core.trading_engine import decide_signal
    as_of = cutoff(day)
    market = assess_daily(ticker, history, benchmark, as_of)
    market.update({'as_of': as_of.isoformat(), 'data_status': 'partial',
                   'sources': [{'provider': 'Yahoo Finance', 'ticker': t,
                                'url': f'https://finance.yahoo.com/quote/{t}/history/',
                                'trading_date': day.isoformat()} for t in (ticker, BENCHMARK)]})
    report = build_report(market, news, as_of=as_of.isoformat(), mode='replay') if news else None
    return (*decide_signal(position, market, report, held, streak), report)


def pct(price, entry):
    return (price / entry - 1) * 100


def replay(prices, *, start=None, end=None, mode='market-only', assessments=(), profit_protection=False,
           decision_hook=None, collect_all=False):
    if mode not in ('market-only', 'combined'):
        raise ValueError('Invalid replay mode')
    if mode == 'combined' and not assessments:
        raise ValueError('Combined replay requires historical news assessments')
    news_index = index_news(assessments) if mode == 'combined' else {}
    prices = prices.copy()
    prices['date'] = pd.to_datetime(prices['date'], format='%Y-%m-%d').dt.date
    for col in OHLC + ['volume']:
        prices[col] = pd.to_numeric(prices[col], errors='coerce')
    if prices.duplicated(['ticker', 'date']).any():
        raise ValueError('Duplicate ticker/date')
    groups = {t: g.set_index('date').sort_index() for t, g in prices.groupby('ticker')}
    bench = groups.pop(BENCHMARK)
    today = datetime.now(BERLIN).date()
    last = min(bench.index.max(), today - timedelta(days=1))
    end = pd.Timestamp(end).date() if end else last
    start = pd.Timestamp(start).date() if start else (pd.Timestamp(end) - pd.DateOffset(years=1)).date()
    if end > last or start > end:
        raise ValueError('Invalid replay interval or uncompleted/future price date')
    cal = xc.get_calendar('XETR')
    days = [s.date() for s in cal.sessions_in_range(str(bench.index.min()), str(end))]
    bench = bench.reindex(days)
    trades = []
    company_history = {}
    counters = {'reviewed_sessions': 0, 'news_reviews': 0, 'data_gaps': 0, 'eligible_sessions': 0}
    for ticker, original in groups.items():
        stock = original.reindex(days)
        all_signals = []
        available_news = news_index.get(ticker, [])
        pos = None
        streak = 0
        for i, day in enumerate(days):
            if day < start or i < HISTORY - 1:
                continue
            # Fill only at the scheduled next open; never skip a missing execution date.
            current = stock.iloc[i]
            b = bench.iloc[i]
            valid_day = valid(stock.iloc[i:i+1]) and valid(bench.iloc[i:i+1])
            if not valid_day:
                counters['data_gaps'] += 1
                if pos:
                    pos['state'] = 'DATA_GAP'
                    trades.append(pos)
                    pos = None
                streak = 0
                continue
            if pos and pos['state'] == 'PENDING_BUY':
                pos.update(state='OPEN', entry_date=day.isoformat(), entry_price=float(current.open),
                           entry_benchmark=float(b.open), entry_index=i,
                           min_return_pct=0.0, max_return_pct=0.0)
            elif pos and pos['state'] == 'PENDING_SELL':
                pos.update(state='CLOSED', exit_date=day.isoformat(), exit_price=float(current.open),
                           exit_benchmark=float(b.open), holding_sessions=i-pos['entry_index'])
                mark(pos, float(current.open), float(b.open), day)
                trades.append(pos)
                pos = None
                streak = 0
            if pos and pos['state'] == 'OPEN':
                # Close-based excursion, plus actual entry/exit open prices.
                mark(pos, float(current.close), float(b.close), day)
                pos['holding_sessions'] = i-pos['entry_index']
            history = stock.iloc[i-HISTORY+1:i+1]
            bh = bench.iloc[i-HISTORY+1:i+1]
            if not valid(history) or not valid(bh):
                streak = 0
                continue
            counters['eligible_sessions'] += 1
            m = technical_market(history)
            # Only fresh assessments arriving since the previous daily cutoff.
            # Absence is unknown evidence, never a neutral news score.
            prev, now = cutoff(days[i-1]), cutoff(day)
            fresh = [n for t, n in available_news if prev < t <= now]
            news = fresh[-1] if fresh else None
            if mode == 'combined' and not pos and news is None:
                continue
            held = i-pos['entry_index'] if pos else 0
            counters['reviewed_sessions'] += 1
            counters['news_reviews'] += int(news is not None)
            if mode == 'combined':
                action, reason, streak, report = combined_policy(ticker, history, bh, day, pos, news, held, streak)
            else:
                action, reason, streak = preview_policy(pos, m, held, streak)
                report = None
            protection = None
            if profit_protection and pos and pos['state'] == 'OPEN':
                from configs import trading as cfg
                prior = pos.get('profit_protection', {})
                protection = review_profit(pos['entry_price'], float(current.close),
                    peak=prior.get('peak'), stop=prior.get('stop'), streak=prior.get('streak', 0),
                    consecutive=pos.get('profit_review_date') == days[i-1].isoformat(),
                    report=report, previous_cutoff=prev.isoformat(), as_of=now.isoformat())
                pos['profit_protection'] = protection
                pos['profit_review_date'] = day.isoformat()
                action, reason = apply_profit_policy(action, reason, protection, held, cfg.MIN_HOLD_SESSIONS)
            signal = {'date': day.isoformat(), 'as_of': now.isoformat(), 'action': action,
                      'price': float(current.close), 'reason': reason}
            if protection is not None:
                signal['profit_protection'] = protection
            if report and news is not None:
                # Keep the contemporaneous assessment alongside each decision.
                signal['news_context'] = {'assessment': report.get('assessment'),
                    **{k: news.get(k) for k in ('as_of', 'event_type', 'summary', 'risk_score',
                       'economic_impact_score', 'business_outlook_score', 'source_quality_score',
                       'uncertainty_score', 'sources')}}
            if decision_hook is not None:
                pnl = pct(float(current.close), pos['entry_price']) if pos else None
                review = decision_hook(ticker, signal, pnl=pnl, held=held)
                final_action = review['action']
                if final_action not in ({'BUY', 'HOLD'} if pos is None else {'HOLD', 'SELL'}):
                    raise ValueError('AI action incompatible with position state')
                signal['baseline_action'] = action
                signal['baseline_reason'] = reason
                signal['ai_decision'] = review
                action = final_action
                signal.update(action=action, reason=review['reason'] if review['changed'] else reason)
            if collect_all:
                all_signals.append(signal)
            if action == 'BUY' and pos is None:
                thesis = report['news'] if report else None
                pos = {'ticker': ticker, 'state': 'PENDING_BUY', 'buy_signal_date': day.isoformat(),
                       'entry_date': None, 'entry_price': None, 'exit_date': None, 'exit_price': None,
                       'entry_thesis': json.dumps(thesis) if thesis else None,
                       'entry_risk_score': thesis['risk_score'] if thesis else None,
                       'entry_opportunity_score': report.get('opportunity_score') if report else None,
                       'entry_event': thesis.get('event_type') if thesis else None,
                       'entry_summary': thesis.get('summary') if thesis else None,
                       'entry_sources': thesis.get('sources', []) if thesis else [],
                       'entry_var_95_daily_pct': m['var_95_daily_pct'],
                       'entry_volatility_annual_pct': m['volatility_annual_pct'],
                       'return_pct': None, 'benchmark_return_pct': None, 'relative_return_pp': None,
                       'signals': [signal]}
            elif pos:
                pos['signals'].append(signal)
                if action == 'SELL':
                    pos.update(state='PENDING_SELL', sell_signal_date=day.isoformat())
        if pos:
            trades.append(pos)
        if collect_all:
            chart = original.reindex([d for d in days if start <= d <= end])
            company_history[ticker] = {
                'chart': [{'date': d.isoformat(), 'close': float(row.close)
                           if pd.notna(row.close) and np.isfinite(row.close) else None}
                          for d, row in chart.iterrows()],
                'signals': all_signals,
            }
    # Risk ranking never uses realized or unrealized returns, nor exit dates.
    eligible = [t for t in trades if t['entry_price'] is not None]
    def rank(t):
        return ((t['entry_risk_score'],) if mode == 'combined' else ()) + (
            t['entry_var_95_daily_pct'], t['entry_volatility_annual_pct'], t['buy_signal_date'], t['ticker'])
    top = []
    seen = set()
    for t in sorted(eligible, key=rank):
        if t['ticker'] in seen:
            continue
        seen.add(t['ticker'])
        top.append(t)
        if len(top) == 3:
            break
    # Add chart data only after simulation and ranking have completed.
    for t in top:
        stock = groups[t['ticker']]
        chart_days = [d for d in days if start <= d <= end]
        chart = stock.reindex(chart_days)
        t['chart'] = [{'date': d.isoformat(), 'close': float(row.close) if pd.notna(row.close) and np.isfinite(row.close) else None}
                      for d, row in chart.iterrows()]
    return {'mode': mode, 'profit_protection_enabled': profit_protection, 'start': start.isoformat(), 'end': end.isoformat(),
            'ranking': 'entry news risk, VaR, volatility' if mode == 'combined' else 'entry VaR, volatility',
            'coverage': counters, 'trade_count': len(trades),
            **({'company_history': company_history} if collect_all else {}),
            'top_trades': top, 'trades': [{k:v for k,v in t.items() if k not in ('chart','entry_thesis','entry_index')} for t in trades]}


def mark(position, price, benchmark, day):
    ret = pct(price, position['entry_price'])
    br = pct(benchmark, position['entry_benchmark'])
    position.update(mark_date=day.isoformat(), mark_price=price,
                    return_pct=ret, benchmark_return_pct=br, relative_return_pp=ret-br,
                    min_return_pct=min(position['min_return_pct'], ret),
                    max_return_pct=max(position['max_return_pct'], ret))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prices', default='data/ml/prices.csv')
    p.add_argument('--mode', choices=['market-only','combined'], default='market-only')
    p.add_argument('--news-assessments')
    p.add_argument('--start')
    p.add_argument('--end')
    p.add_argument('--output')
    p.add_argument('--profit-protection', action='store_true')
    a = p.parse_args()
    if a.mode == 'combined' and not a.news_assessments:
        p.error('--mode combined requires --news-assessments')
    result = replay(pd.read_csv(a.prices), start=a.start, end=a.end, mode=a.mode,
                    assessments=read_assessments(a.news_assessments) if a.news_assessments else [],
                    profit_protection=a.profit_protection)
    path = Path(a.output or f'data/history/strategy.{a.mode}{".protected" if a.profit_protection else ""}.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
    print(f"{result['mode']} | {result['start']} to {result['end']} | {result['trade_count']} trades")
    for t in result['top_trades']:
        print(f"{t['ticker']} | {t['state']} | entry {t['entry_date']} | return {t['return_pct']:.2f}%")
    print(f"Saved {path}")


if __name__ == '__main__':
    main()
