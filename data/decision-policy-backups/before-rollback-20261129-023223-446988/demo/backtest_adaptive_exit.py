"""Exploratory exit-policy replay of frozen QuantLab V2 forecasts.

Each stock has its own initially equal cash sleeve. No leverage, no shorting,
no reinvestment between tickers. Mark open positions at the last known close.
"""
import argparse
import csv
import json
from collections import Counter
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import exchange_calendars as xc

from core.decision_ai_v2 import SOURCES, decide, load_forecasts, load_quality, stamp, number, event_candidate

STRATEGIES = {"decision_v2": SOURCES, "market_ai": ("market",),
              "news_ai": ("news",), "combined_ai": ("combined",),
              "buy_hold": None}
from demo.adaptive_policy import POLICIES, PositionReview, make_plan, review_position
from core.decision_policy_v3 import apply_policy, active_policy, VARIANTS, REENTRY_SESSIONS
from configs import trading as trading_cfg
from configs import profit_protection as profit_cfg
EXIT_POLICIES = POLICIES

BENCHMARK = '^GDAXI'
BERLIN = ZoneInfo('Europe/Berlin')


def day_of(at):
    return at.astimezone(BERLIN).date()


def read_prices(path):
    result = {}
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            key = (row['ticker'], date.fromisoformat(row['date'][:10]))
            if key in result:
                raise ValueError(f'Duplicate price: {key}')
            o, c = number(row['open']), number(row['close'])
            result[key] = (o if o is not None and o > 0 else None,
                           c if c is not None and c > 0 else None)
    return result


def replay(prices, forecasts, quality, tickers, *, capital=40000.,
           cost_bps=profit_cfg.V2_COST_BPS_PER_SIDE, start=None, end=None,
           exit_policy="adaptive", hard_stop_pct=profit_cfg.V2_HARD_STOP_PCT,
           grace_sessions=profit_cfg.V2_GRACE_SESSIONS, decision_fn=None,
           activation_pct=profit_cfg.V2_ACTIVATION_PCT,
           trail_distance_pct=profit_cfg.V2_TRAIL_DISTANCE_PCT,
           renewal_max_loss_pct=profit_cfg.V2_RENEWAL_MAX_LOSS_PCT, decision_variant="v2"):
    decision_fn = decision_fn or decide
    if decision_variant not in VARIANTS: raise ValueError("Unknown decision policy")
    cooldown=REENTRY_SESSIONS if decision_variant=="combined" else 0
    if (exit_policy not in EXIT_POLICIES or not 0 < hard_stop_pct < 100
            or grace_sessions < 0 or not 0 < activation_pct < 100
            or not profit_cfg.NEWS_TRAIL_DISTANCE_PCT <= trail_distance_pct < 100
            or (renewal_max_loss_pct is not None and not 0 <= renewal_max_loss_pct < 100)):
        raise ValueError('Invalid exit policy parameters')
    if not tickers or len(set(tickers)) != len(tickers) or BENCHMARK in tickers:
        raise ValueError('Invalid stock universe')
    if not forecasts or not quality or not 0 <= cost_bps < 10000 or capital <= 0:
        raise ValueError('Invalid inputs')
    cutoff_by_day = {}
    for (_, at) in forecasts:
        day = day_of(at)
        if day in cutoff_by_day and cutoff_by_day[day] != at:
            raise ValueError(f'Multiple forecast cutoffs for {day}')
        if at.astimezone(BERLIN).strftime('%H:%M') != '18:00':
            raise ValueError('Expected daily 18:00 Europe/Berlin cutoffs')
        cutoff_by_day[day] = at
    first_signal = min(cutoff_by_day)
    last_signal = max(cutoff_by_day)
    start = max(first_signal, start or first_signal)
    last_price = max(d for (t, d), (_, c) in prices.items() if t == BENCHMARK and c is not None)
    end = min(last_price, end or last_signal)
    if start >= end:
        raise ValueError('Need at least two sessions for next-open execution')
    calendar = xc.get_calendar('XETR')
    sessions = [d.date() for d in calendar.sessions_in_range(start.isoformat(), end.isoformat())]
    if len(sessions) < 2:
        raise ValueError('No executable sessions')
    session_set = set(sessions)
    if any(start <= d <= end and d not in session_set for d in cutoff_by_day):
        raise ValueError('Forecast on non-session date')
    for d in sessions[1:]:
        o,c = prices.get((BENCHMARK,d),(None,None))
        if o is None or c is None:
            raise ValueError(f'Missing benchmark session: {d}')
    initial = capital / len(tickers)
    fee = cost_bps / 10000
    sleeves = {s: {t: dict(cash=initial, shares=0., mark=None, entry=None, review=None, last_exit=None) for t in tickers} for s in STRATEGIES}
    pending = {s: {} for s in STRATEGIES}
    trade_rows, curves, outcomes = [], [], []
    counts = {s: Counter() for s in STRATEGIES}
    attribution = Counter()
    equity_history = {s:[capital] for s in (*STRATEGIES, 'dax')}
    dax_shares = capital / prices[(BENCHMARK,sessions[1])][0]

    for i, day in enumerate(sessions):
        # Execute yesterday's intent today at open. Missing open cancels intent.
        for s, accounts in sleeves.items():
            for t, a in accounts.items():
                o,c = prices.get((t,day),(None,None))
                order = pending[s].pop(t,None)
                if s == 'buy_hold' and i >= 1 and a['shares'] == 0 and a['entry'] is None:
                    order = {'action':'BUY','decision_source':'buy_hold','as_of':None}
                if order:
                    if o is None:
                        counts[s]['missing_open'] += 1
                    elif order['action'] == 'BUY' and a['shares'] == 0:
                        invested = a['cash']
                        a['shares'] = invested / (o * (1 + fee))
                        a['cash'] = 0.
                        a['entry'] = (day, invested, order.get('decision_source'))
                        a['review'] = (PositionReview(o, i, order['entry_plan'])
                                       if s != 'buy_hold' else None)
                        a['mark'] = o
                        trade_rows.append(dict(strategy=s,ticker=t,side='BUY',date=day.isoformat(),signal_at=order['as_of'],price=o,shares=a['shares'],fee=a['shares']*o*fee,source=order.get('decision_source'),channel=order.get('decision_channel'),supporting_sources='+'.join(order.get('supporting_sources',[])),context_supporting_sources='+'.join(order.get('context_supporting_sources',[])),context_opposing_sources='+'.join(order.get('context_opposing_sources',[]))))
                        counts[s]['executed_buy'] += 1
                        if s == 'decision_v2':
                            attribution[('BUY',order.get('decision_source') or '-',order.get('decision_channel') or '-')] += 1
                    elif order['action'] == 'SELL' and a['shares'] > 0:
                        shares = a['shares']; a['cash'] = shares * o * (1 - fee)
                        opened, invested, source = a['entry']
                        outcomes.append(dict(strategy=s,ticker=t,entry_date=opened.isoformat(),exit_date=day.isoformat(),net_return_pct=(a['cash']/invested-1)*100,entry_source=source,exit_source=order.get('decision_source'),exit_channel=order.get('decision_channel'),holding_sessions=i-a['review'].entry_index if a['review'] else None))
                        a['shares'] = 0.; a['entry'] = None; a['review'] = None; a['last_exit']=i
                        trade_rows.append(dict(strategy=s,ticker=t,side='SELL',date=day.isoformat(),signal_at=order['as_of'],price=o,shares=shares,fee=shares*o*fee,source=order.get('decision_source'),channel=order.get('decision_channel'),supporting_sources='+'.join(order.get('supporting_sources',[])),context_supporting_sources='+'.join(order.get('context_supporting_sources',[])),context_opposing_sources='+'.join(order.get('context_opposing_sources',[]))))
                        counts[s]['executed_sell'] += 1
                        counts[s]['executed_exit_'+(order.get('decision_channel') or 'unknown')] += 1
                        if s == 'decision_v2':
                            attribution[('SELL',order.get('decision_source') or '-',order.get('decision_channel') or '-')] += 1
                if c is not None:
                    a['mark'] = c
                elif a['shares']:
                    counts[s]['stale_close'] += 1
        # Equity based on observed closes only. The last day is marked, not liquidated.
        for s,accounts in sleeves.items():
            value = sum(a['cash'] + a['shares'] * (a['mark'] or 0.) for a in accounts.values())
            equity_history[s].append(value)
            curves.append(dict(date=day.isoformat(),strategy=s,equity=value,open_positions=sum(a['shares']>0 for a in accounts.values()),cash=sum(a['cash'] for a in accounts.values())))
        value = capital if i == 0 else dax_shares*prices[(BENCHMARK,day)][1]
        equity_history['dax'].append(value)
        curves.append(dict(date=day.isoformat(),strategy='dax',equity=value,open_positions=int(i>0),cash=capital if i==0 else 0.))
        at = cutoff_by_day.get(day)
        for s, sources in STRATEGIES.items():
            if sources is None:
                continue
            for t,a in sleeves[s].items():
                close = prices.get((t,day),(None,None))[1]
                held = a['shares'] > 0
                r = (decision_fn(t,at,forecasts,quality,in_position=held,enabled_sources=sources)
                     if at is not None else None)
                if r:
                    r=apply_policy(r,in_position=held,variant=decision_variant)
                    if r.get('entry_veto'): counts[s]['entry_veto'] += 1
                    counts[s]['signal_'+r['action'].lower()] += 1
                    for src in sources:
                        counts[s][f"{src}_raw_{r['signals'][src]['signal'].lower()}"] += 1
                if held:
                    state = a['review']
                    before = state.renewals
                    was_armed = state.stop is not None
                    reason = review_position(state, close, i, r, exit_policy,
                                             hard_stop_pct=hard_stop_pct, grace_sessions=grace_sessions,
                                             min_hold=trading_cfg.MIN_HOLD_SESSIONS,
                                             activation_pct=activation_pct, trail_distance_pct=trail_distance_pct,
                                             renewal_max_loss_pct=renewal_max_loss_pct,
                                             decision_variant=decision_variant,cost_bps=cost_bps)
                    counts[s]['thesis_renewals'] += state.renewals-before
                    counts[s]['trailing_activations'] += int(not was_armed and state.stop is not None)
                    if reason:
                        state.pending_exit = reason
                        if state.exit_order is not None:
                            order = state.exit_order
                        elif reason == 'ml_sell' and r and r['action'] == 'SELL':
                            order = r
                        else:
                            order = {'action':'SELL','decision_source':'exit_policy','decision_channel':reason,
                                     'as_of':datetime.combine(day,time(18),BERLIN).isoformat()}
                        if state.exit_order is None:
                            counts[s]['exit_intent_'+reason] += 1
                            state.exit_order = order
                    else:
                        continue
                elif r and r['action']=='BUY' and close is not None:
                    if a['last_exit'] is not None and i-a['last_exit']<cooldown:
                        counts[s]['cooldown_blocks'] += 1
                        continue
                    order = {**r, 'entry_plan':make_plan(r,close,i)}
                else:
                    continue
                if i+1 < len(sessions):
                    pending[s][t] = order
                else:
                    counts[s]['unexecuted_final_signal'] += 1
    summaries={}
    for s,values in equity_history.items():
        peak=values[0]; drawdown=0.
        for v in values:
            peak=max(peak,v); drawdown=max(drawdown,1-v/peak)
        closed=[o for o in outcomes if o['strategy']==s]
        summaries[s]={'return_pct':(values[-1]/capital-1)*100,'max_drawdown_pct':drawdown*100,'end_equity':values[-1], 'closed_trades':len(closed),'worst_closed_trade_pct':min((o['net_return_pct'] for o in closed),default=None),'losses_below_10_pct':sum(o['net_return_pct']<=-10 for o in closed),'win_rate_pct':100*sum(o['net_return_pct']>0 for o in closed)/len(closed) if closed else None, 'open_positions':curves[-1]['open_positions'] if s=='dax' else sum(a['shares']>0 for a in sleeves[s].values()),**dict(counts.get(s,{}))}
    for s, summary in summaries.items():
        executions = [t for t in trade_rows if t['strategy']==s]
        series = [c for c in curves if c['strategy']==s]
        summary['fees_total'] = sum(t['fee'] for t in executions)
        summary['average_exposure_pct'] = 100*sum((c['equity']-c['cash'])/c['equity'] for c in series)/len(series)
    stock_results = []
    for s, accounts in sleeves.items():
        for t, a in accounts.items():
            value = a['cash'] + a['shares'] * (a['mark'] or 0.)
            closed = [o for o in outcomes if o['strategy'] == s and o['ticker'] == t]
            stock_results.append(dict(strategy=s, ticker=t, return_pct=100*(value/initial-1), open_position=bool(a['shares']), closed_trades=len(closed)))
    dax_return=summaries['dax']['return_pct']
    for r in summaries.values():
        r['relative_dax_pp']=r['return_pct']-dax_return
    return {'research_only':True,'decision_policy':decision_variant,'reentry_cooldown_sessions':cooldown,'exit_policy':exit_policy,'policy_parameters':{'hard_stop_pct':hard_stop_pct,'grace_sessions':grace_sessions,'min_hold_sessions':trading_cfg.MIN_HOLD_SESSIONS,'activation_pct':activation_pct,'trail_distance_pct':trail_distance_pct,'renewal_max_loss_pct':renewal_max_loss_pct,'confirm_sessions':profit_cfg.CONFIRM_SESSIONS},'start':sessions[0].isoformat(),'first_execution':sessions[1].isoformat(),'end':sessions[-1].isoformat(),'capital':capital,'cost_bps_per_side':cost_bps,'universe':list(tickers),'strategies':summaries,'stock_results':stock_results,'decision_attribution':[dict(action=a,source=s,channel=c,count=n) for (a,s,c),n in sorted(attribution.items())]}, curves, trade_rows, outcomes


def add_exit_arguments(p):
    p.add_argument('--hard-stop-pct',type=float,default=profit_cfg.V2_HARD_STOP_PCT)
    p.add_argument('--grace-sessions',type=int,default=profit_cfg.V2_GRACE_SESSIONS)
    p.add_argument('--activation-pct',type=float,default=profit_cfg.V2_ACTIVATION_PCT)
    p.add_argument('--trail-distance-pct',type=float,default=profit_cfg.V2_TRAIL_DISTANCE_PCT)
    p.add_argument('--renewal-max-loss-pct',type=float,default=profit_cfg.V2_RENEWAL_MAX_LOSS_PCT)
    p.add_argument('--unrestricted-renewal',action='store_true',help='Reproduce the old unlimited-loss renewal rule')


def exit_arguments(a):
    return dict(hard_stop_pct=a.hard_stop_pct, grace_sessions=a.grace_sessions,
                activation_pct=a.activation_pct, trail_distance_pct=a.trail_distance_pct,
                renewal_max_loss_pct=None if a.unrestricted_renewal else a.renewal_max_loss_pct)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-dir',default='data/ml/v2-temporal')
    p.add_argument('--prices',default='data/ml/prices.csv')
    p.add_argument('--exit-policy',choices=EXIT_POLICIES,default='adaptive');p.add_argument('--output');p.add_argument('--capital',type=float,default=40000.)
    p.add_argument('--cost-bps',type=float,default=profit_cfg.V2_COST_BPS_PER_SIDE)
    add_exit_arguments(p)
    p.add_argument('--decision-policy',choices=VARIANTS,default=active_policy())
    p.add_argument('--compare-policies',action='store_true',help='Run V2, entry, exit and combined on identical frozen data')
    p.add_argument('--start',type=date.fromisoformat);p.add_argument('--end',type=date.fromisoformat)
    a=p.parse_args(); root=Path(a.run_dir)
    meta=json.loads((root/'metadata.json').read_text(encoding='utf-8'))
    f=load_forecasts(root/'forecasts.csv',require_base_rates=True);q=load_quality(root/'selected_models.csv')
    if min(at for _,at in f)<stamp(meta['test_start']):
        raise ValueError('Forecast before test boundary')
    price_meta=Path(a.prices).with_suffix('.metadata.json')
    if price_meta.exists() and json.loads(price_meta.read_text(encoding='utf-8')).get('price_basis')!=meta['price_basis']:
        raise ValueError('Price basis mismatch')
    if any(row['price_basis']!=meta['price_basis'] for sources in f.values() for horizons in sources.values() for row in horizons.values()):
        raise ValueError('Forecast price basis mismatch')
    from configs.market import WATCHLIST
    if a.compare_policies and a.output: p.error('--output cannot be combined with --compare-policies')
    prices=read_prices(a.prices)
    for variant in (VARIANTS if a.compare_policies else (a.decision_policy,)):
        report,curves,trades,outcomes=replay(prices,f,q,list(WATCHLIST),capital=a.capital,cost_bps=a.cost_bps,start=a.start,end=a.end,exit_policy=a.exit_policy,decision_variant=variant,**exit_arguments(a))
        report.update(price_basis=meta['price_basis'],price_metadata_verified=price_meta.exists(),test_start=meta['test_start'],limitations=['Exploratory reused holdout and reconstructed news timestamps','Fixed current universe, possible survivorship bias','Raw prices may include splits and omit dividends; not a total-return comparison','DAX benchmark is frictionless; sleeves include assumed execution costs','No forced liquidation; open positions marked at latest observed close','No portfolio reallocations between stocks','Exploratory exit policies chosen after inspecting the original holdout; not independent validation',('Event horizons counted from signal close; early-exit variants may recommend take-profit at a profitable target; others arm protection only'), 'Loss and trailing triggers use daily closes and next-open execution; gaps can exceed limits', 'Fresh adverse-news tightening is disabled: forecasts are not timestamped article-level reports', 'Thesis renewal requires a qualified positive proposal and compliance with the configured original-entry loss threshold, otherwise a fixed grace period; directional entries default to 20 sessions'])
        out=Path(a.output or root/(f'backtest-safeguards-v2-{a.exit_policy}' if variant=='v2' else f'backtest-policy-{variant}-{a.exit_policy}'));out.mkdir(parents=True,exist_ok=True)
        (out/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
        for name,rows in [('equity',curves),('trades',trades),('closed_trades',outcomes),('stock_results',report['stock_results'])]:
            columns = {'trades':['strategy','ticker','side','date','signal_at','price','shares','fee','source','channel','supporting_sources','context_supporting_sources','context_opposing_sources'], 'closed_trades':['strategy','ticker','entry_date','exit_date','net_return_pct','entry_source','exit_source','exit_channel','holding_sessions']}.get(name)
            pd.DataFrame(rows, columns=columns).to_csv(out/f'{name}.csv',index=False)
        print(f"Policy {variant} | {report['start']} to {report['end']} | {len(WATCHLIST)} stocks | {a.cost_bps:g} bps per side")
        for s,r in report['strategies'].items():
            print(f"{s:14} | Return {r['return_pct']:+7.2f}% | DAX diff {r['relative_dax_pp']:+7.2f}pp | MDD {r['max_drawdown_pct']:6.2f}% | buys {r.get('executed_buy',0):4} | sells {r.get('executed_sell',0):4} | open {r['open_positions']:2}")
        print('Decision attribution (executed):',report['decision_attribution']);print('Thesis renewals:',report['strategies']['decision_v2'].get('thesis_renewals',0));print('Exit counts:',{k:v for k,v in report['strategies']['decision_v2'].items() if k.startswith('executed_exit_')});print('Saved',out)


if __name__=='__main__':
    main()
