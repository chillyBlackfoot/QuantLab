"""Compare frozen ML decisions with a research-only critical-headline overlay."""
import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path
import pandas as pd
from core.decision_ai_v2 import decide, load_forecasts, load_quality, stamp, SOURCES
from core.critical_events import build_event_index, MarketReaction, apply_events
from demo.backtest_adaptive_exit import replay, read_prices, day_of, EXIT_POLICIES, add_exit_arguments, exit_arguments
from configs import profit_protection as profit_cfg
from core.decision_policy_v3 import active_policy, VARIANTS


def compare(prices, forecasts, quality, articles, tickers, *, modes=('guard','experimental'), **kwargs):
    cutoffs = sorted({at for _,at in forecasts})
    event_index, diagnostics = build_event_index(articles, cutoffs)
    reaction = MarketReaction(prices,cutoffs,day_of)
    baseline, curves, trades, closed = replay(prices,forecasts,quality,tickers,**kwargs)
    results={'baseline': (baseline,curves,trades,closed)}
    audits=[]
    for mode in modes:
        def evaluate(ticker, at, f, q, *, in_position, enabled_sources):
            base=decide(ticker,at,f,q,in_position=in_position,enabled_sources=enabled_sources)
            # Leave all other strategies unchanged, including Market-only controls.
            if tuple(enabled_sources)!=tuple(SOURCES): return base
            events=event_index.get((ticker,at),[])
            if not events: return base
            events=[{**e,'market_reaction':reaction(ticker,e,at)} for e in events]
            out=apply_events(base,events,in_position=in_position,mode=mode,reaction=lambda e:e['market_reaction'])
            audits.append({'mode':mode,'ticker':ticker,'as_of':at.isoformat(),'in_position':in_position,
                           'base_action':base['action'],'action':out['action'],'event_action':out['critical_event_action'],
                           'source':out.get('decision_source'),'events':events,'reason':out.get('reason')})
            return out
        results[mode]=replay(prices,forecasts,quality,tickers,decision_fn=evaluate,**kwargs)
        for name,r in baseline['strategies'].items():
            if name!='decision_v2' and r!=results[mode][0]['strategies'][name]:
                raise AssertionError(f'Control changed: {name}')
    return results,audits,diagnostics,event_index


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-dir',default='data/ml/v2-temporal');p.add_argument('--prices',default='data/ml/prices.csv')
    p.add_argument('--news',default='data/ml/articles.enriched.jsonl');p.add_argument('--output')
    p.add_argument('--mode',choices=('all','guard','experimental'),default='all')
    p.add_argument('--exit-policy',choices=EXIT_POLICIES,default='risk')
    p.add_argument('--capital',type=float,default=40000.);p.add_argument('--cost-bps',type=float,default=profit_cfg.V2_COST_BPS_PER_SIDE)
    add_exit_arguments(p)
    p.add_argument('--decision-policy',choices=VARIANTS,default=active_policy())
    p.add_argument('--start',type=date.fromisoformat);p.add_argument('--end',type=date.fromisoformat)
    a=p.parse_args();root=Path(a.run_dir);out=Path(a.output or root/(f'backtest-critical-safeguards-v2-{a.exit_policy}' if a.decision_policy=='v2' else f'backtest-critical-{a.decision_policy}-{a.exit_policy}'));out.mkdir(parents=True,exist_ok=True)
    meta=json.loads((root/'metadata.json').read_text(encoding='utf-8'))
    f=load_forecasts(root/'forecasts.csv',require_base_rates=True);q=load_quality(root/'selected_models.csv')
    if min(at for _,at in f)<stamp(meta['test_start']): raise ValueError('Forecast before test boundary')
    if any(row['price_basis']!=meta['price_basis'] for sources in f.values() for horizons in sources.values() for row in horizons.values()): raise ValueError('Forecast price basis mismatch')
    price_meta=Path(a.prices).with_suffix('.metadata.json')
    if price_meta.exists() and json.loads(price_meta.read_text(encoding='utf-8')).get('price_basis')!=meta['price_basis']: raise ValueError('Price basis mismatch')
    from ml_engine.dataset import read_articles
    from configs.market import WATCHLIST
    modes=('guard','experimental') if a.mode=='all' else (a.mode,)
    results,audits,diag,index=compare(read_prices(a.prices),f,q,read_articles(a.news),list(WATCHLIST),modes=modes,capital=a.capital,cost_bps=a.cost_bps,start=a.start,end=a.end,exit_policy=a.exit_policy,decision_variant=a.decision_policy,**exit_arguments(a))
    baseline=results['baseline'][0]['strategies']['decision_v2']['return_pct']
    summary={'research_only':True,'price_basis':meta['price_basis'],'price_metadata_verified':price_meta.exists(),'test_start':meta['test_start'],'decision_policy':a.decision_policy,'exit_policy':a.exit_policy,'event_index_diagnostics':diag,'variants':{},'limitations':['Same previously inspected holdout; no independent strategy validation','Reconstructed archive availability and headline-only event matching; not verified event truth','Source score is not independent verification; surprise only a textual marker','Observed market reaction is close-to-close proxy, not causality or intraday execution','Raw prices may include corporate actions and omit dividends','Current universe; fixed equal cash sleeves; no leverage or shorting','Critical event signals are emitted once per article ID and exact normalized title, not semantic event deduplication','Event overlay is heuristic, not an ML probability or calibrated trading advantage']}
    for mode,(report,curves,trades,closed) in results.items():
        r=report['strategies']['decision_v2']; event_trades=[t for t in trades if t['strategy']=='decision_v2' and t.get('source')=='critical_event']
        row={**r,'delta_vs_baseline_pp':r['return_pct']-baseline,'critical_event_executions':dict(Counter(t['channel'] for t in event_trades)), 'event_actions':dict(Counter(x['event_action'] for x in audits if x['mode']==mode))}
        summary['variants'][mode]=row
        folder=out/mode;folder.mkdir(exist_ok=True)
        (folder/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
        for name,rows in [('equity',curves),('trades',trades),('closed_trades',closed),('stock_results',report['stock_results'])]: pd.DataFrame(rows).to_csv(folder/f'{name}.csv',index=False)
        print(f"{mode:14} | Return {r['return_pct']:+.2f}% | Delta {row['delta_vs_baseline_pp']:+.2f}pp | MDD {r['max_drawdown_pct']:.2f}% | buys {r.get('executed_buy',0)} | sells {r.get('executed_sell',0)} | events {row['critical_event_executions']}")
    print('Event index:',diag)
    for mode in modes: print(mode,'event decisions:',summary['variants'][mode]['event_actions'])
    (out/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False),encoding='utf-8')
    (out/'event_audit.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False,allow_nan=False)+'\n' for x in audits),encoding='utf-8')
    (out/'events.jsonl').write_text(''.join(json.dumps(e,ensure_ascii=False,allow_nan=False)+'\n' for rows in index.values() for e in rows),encoding='utf-8')
    print('Saved',out)

if __name__=='__main__': main()
