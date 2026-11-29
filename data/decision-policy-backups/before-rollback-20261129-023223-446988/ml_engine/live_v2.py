"""Daily V2 inference and explicit historical demo replay. No order execution."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from math import isfinite

import numpy as np
import pandas as pd
from core.decision_ai_v2 import COLUMNS, HORIZONS, SOURCES, decide, load_quality, load_forecasts, stamp
from core.critical_events import build_event_index, apply_events
from core.decision_policy_v3 import apply_policy, active_policy, VARIANTS

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUN = ROOT / 'data/ml/v2-temporal'
CLASSIFICATION = {'upside_event', 'downside_event', 'profitable_event'}


def atomic_json(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def latest_cutoff(now):
    import exchange_calendars as xc
    from ml_engine.dataset import session_cutoff
    now = pd.Timestamp(stamp(now)); cal = xc.get_calendar('XETR')
    day = now.tz_convert('Europe/Berlin').date()
    session = cal.date_to_session(str(day), direction='previous')
    at = session_cutoff(session.date())
    if at > now:
        at = session_cutoff(cal.previous_session(session).date())
    return stamp(at)


def collect_prices(at, watchlist, benchmark, collector=None):
    if collector is None:
        from market_engine.collector import get_market_bars
        collector = get_market_bars
    day = pd.Timestamp(at).tz_convert('Europe/Berlin').date()
    rows = []; errors = {}
    for ticker in [benchmark, *watchlist]:
        try:
            bars = [b for b in collector(ticker) if b.trading_date <= day]
            if not bars or max(b.trading_date for b in bars) != day:
                raise ValueError(f'No completed bar for {day}')
            rows.extend(dict(ticker=ticker,date=b.trading_date.isoformat(),open=b.open,high=b.high,low=b.low,close=b.close,volume=b.volume) for b in bars)
            print(f'{ticker}: {len(bars)} completed daily bars', flush=True)
        except Exception as exc:
            if ticker == benchmark:
                raise RuntimeError(f'Benchmark unavailable: {exc}') from exc
            errors[ticker] = str(exc)
            print(f'{ticker}: unavailable ({exc})', flush=True)
    return pd.DataFrame(rows), errors


def bounded(value, lo, hi):
    return float(value) if isinstance(value,(float,int)) and not isinstance(value,bool) and isfinite(value) and lo <= value <= hi else None


def observed_articles(db_path, at):
    """Reuse persisted article-level FinBERT results; never backdate today's news.

    Historical training used headline-only text, source (not publisher), and
    no priority score. Reconstruct the same signed impact/risk definition.
    """
    from ml_engine.enrich_news import calculate_risk
    path = Path(db_path).resolve()
    if not path.is_file():
        return [], 'database_missing'
    rows = []
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        records=db.execute('SELECT * FROM news_articles').fetchall()
    for record in records:
        r=dict(record)
        try:
            pub, obs=stamp(r['published_at']), stamp(r['observed_at'])
            if not pub <= obs <= at or pub <= at-timedelta(days=90): continue
            tickers=json.loads(r['direct_tickers'] or '[]')
            if not isinstance(tickers,list) or not r.get('title') or not r.get('source') or not r.get('article_key'): continue
        except (ValueError,TypeError,KeyError): continue
        for t in dict.fromkeys(t for t in tickers if isinstance(t,str) and t):
            a=dict(ticker=t,article_id=r['article_key'],title=r['title'],text='',provider=r['source'],url=r.get('url'),
                   published_at=pub.isoformat(),available_at=obs.isoformat(),scores_available_at=obs.isoformat(),
                   enrichment_scores_available_at=obs.isoformat(),availability_basis='observed_at',historical_version_verified=False,
                   relevance_score=bounded(r.get('relevance_score'),0,100),economic_relevance_score=bounded(r.get('economic_score'),0,100),
                   source_score=bounded(r.get('source_score'),0,100),priority_score=None,
                   sentiment_status='ambiguous',sentiment_score=None,sentiment_confidence=None,economic_impact_score=None,risk_score=None)
            raw=bounded(r.get('sentiment_score'),-1,1)
            if r.get('sentiment_status')=='analyzed' and r.get('sentiment_ticker')==t and raw is not None:
                a['sentiment_status']='analyzed'; a['sentiment_score']=round(raw*100,2); a['sentiment_confidence']=bounded(r.get('sentiment_confidence'),0,100)
                econ=a['economic_relevance_score']
                if econ is not None:
                    a['economic_impact_score']=round(raw*econ,2)
                    try: p=json.loads(r.get('sentiment_probabilities') or '{}')
                    except (ValueError,TypeError): p={}
                    if isinstance(p,dict) and all(bounded(p.get(k),0,1) is not None for k in ('positive','negative','neutral')):
                        a['risk_score']=calculate_risk(a['title'],econ,p)
            rows.append(a)
    return rows, 'observed_database' if rows else 'no_eligible_observed_articles'


def predict_group(bundle, frame, source, horizon, at, quality):
    if bundle.get('model_group')!=source or bundle.get('horizon')!=horizon or bundle.get('price_basis')!='raw' or stamp(bundle['trained_label_end'])>=at:
        raise ValueError('Incompatible, adjusted or future-trained model bundle')
    processor=bundle['preprocessor']
    # Require the same feature set that the local temporal training used.
    transforms={name:cols for name, _, cols in processor.transformers_ if name!='remainder'}
    if source!='market' and 'article_count_90d' not in transforms.get('news_numeric',[]):
        raise ValueError('Model is not the 90-day temporal model')
    for cols in transforms.values():
        for col in ([cols] if isinstance(cols,str) else cols):
            if col not in frame.columns: raise ValueError(f'Missing training feature: {col}')
    x=processor.transform(frame).astype(np.float32)
    out=[dict(ticker=t,as_of=at.isoformat(),model_group=source,horizon=horizon,price_basis='raw',trained_label_end=bundle['trained_label_end'],decision_eligible=True) for t in frame.ticker]
    for target,col in COLUMNS.items():
        item=bundle['models'][target]; model=item['estimator']; algorithm=item['algorithm']; skill=bundle['quality'][target]
        selected=quality[(source,horizon,target)]
        if selected[2]!=algorithm or (skill is None)!=(selected[0] is None) or (skill is not None and abs(skill-selected[0])>1e-8):
            raise ValueError('Model bundle does not match selected_models.csv')
        if target in CLASSIFICATION:
            rate=bounded(bundle.get('event_base_rates',{}).get(target),0,1)
            if rate is None or not 0<rate<1: raise ValueError('Training base rate missing')
            values=model.predict_proba(x)[:,list(model.classes_).index(1)]
        else:
            values=model.predict(x)
            if target=='future_max_loss_pct': values=np.clip(values,0,100)
            elif target=='future_recovery_pct': values=np.maximum(values,0)
            elif target=='future_return_pct': values=np.maximum(values,-100)
        for row,value in zip(out,values,strict=True):
            if not np.isfinite(value) or (target in CLASSIFICATION and not 0<=value<=1): raise ValueError('Invalid model prediction')
            row[col]=float(value); row[col+'_skill']=skill; row[col+'_algorithm']=algorithm
            if target in CLASSIFICATION: row[col+'_base_rate']=rate
    return out


def inference(prices, articles, at, bundles, quality, watchlist):
    from ml_engine.market_frame import market_frame
    from ml_engine.features import news_features_v2
    day=pd.Timestamp(at).tz_convert('Europe/Berlin').date().isoformat()
    prices=prices.loc[prices.date.astype(str)<=day].copy()
    market=market_frame(prices)
    market=market.loc[market.as_of.map(stamp)==at].copy()
    market=market.loc[market.ticker.isin(watchlist)]
    if market.empty: raise ValueError('No complete current market feature windows')
    event_rows=[]; counts={}
    for row in market.to_dict('records'):
        n=news_features_v2(articles,row['ticker'],at)
        counts[row['ticker']]=int(n['article_count_90d'])
        if n['article_count_90d']>0: event_rows.append({**row,**n})
    events=pd.DataFrame(event_rows)
    forecasts={}
    for s in SOURCES:
        frame=market if s=='market' else events
        if frame.empty: continue
        for h in HORIZONS:
            for row in predict_group(bundles[s][h],frame,s,h,at,quality):
                forecasts.setdefault((row['ticker'],at),{}).setdefault(s,{})[h]=row
    return forecasts,counts,market


def current_events(articles, at):
    import exchange_calendars as xc
    from ml_engine.dataset import session_cutoff
    cal=xc.get_calendar('XETR'); day=pd.Timestamp(at).tz_convert('Europe/Berlin').date()
    cutoffs=[stamp(session_cutoff(d.date())) for d in cal.sessions_in_range(str(day-timedelta(days=100)),str(day))]
    index,diagnostics=build_event_index(articles,cutoffs)
    return index,diagnostics


def build_snapshot(forecasts,quality,at,watchlist,*,mode,articles=(),counts=None,prices=None,errors=None,news_status='not_loaded',event_index=None,event_diagnostics=None,decision_variant=None):
    decision_variant=active_policy() if decision_variant is None else decision_variant
    if decision_variant not in VARIANTS: raise ValueError('Unknown decision policy')
    counts=counts or {}; prices=prices or {};errors=errors or {};event_index=event_index or {}
    companies=[]
    for ticker,name in watchlist.items():
        events=event_index.get((ticker,at),[])
        entry=apply_events(decide(ticker,at,forecasts,quality,in_position=False),events,in_position=False,mode='guard')
        held=apply_events(decide(ticker,at,forecasts,quality,in_position=True),events,in_position=True,mode='guard')
        entry=apply_policy(entry,in_position=False,variant=decision_variant)
        held=apply_policy(held,in_position=True,variant=decision_variant)
        available='market' in forecasts.get((ticker,at),{})
        # A missing daily bar is not an affirmative recommendation.
        companies.append({**entry,'name':name,'market_status':'evaluated' if available else 'unavailable',
            'market_error':(errors.get(ticker) or 'No complete feature window at cutoff') if not available else None,'price':prices.get(ticker),'news_count_90d':counts.get(ticker),
            'if_held_action':held['action'] if available else None,'if_held_reason':held['reason'] if available else None,
            'decision_policy':decision_variant,'if_held_policy_exit':bool(held.get('policy_exit')) if available else None,
            'action':entry['action'] if available else 'UNAVAILABLE',
            'reason':entry['reason'] if available else 'No complete market features for this decision cutoff'})
    return {'schema_version':1,'mode':mode,'as_of':at.isoformat(),'generated_at':datetime.now(timezone.utc).isoformat(),
        'research_only':True,'decision_policy':decision_variant,'decision_frequency':'daily_completed_session','price_basis':'raw','news_status':news_status,
        'event_mode':'guard','event_diagnostics':event_diagnostics or {},'companies':companies,
        'actions':dict(Counter(c['action'] for c in companies))}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-dir',type=Path,default=DEFAULT_RUN); p.add_argument('--output',type=Path)
    p.add_argument('--replay',action='store_true',help='Use saved historical predictions, without model inference or network')
    p.add_argument('--refresh-news',action='store_true',help='Run existing news pipeline first (new observations after cutoff are not retroactive)')
    p.add_argument('--replay-prices',type=Path,default=ROOT/'data/ml/prices.csv',help='Optional historical price display, replay only')
    p.add_argument('--news-db',type=Path,default=ROOT/'data/quantlab_news.db')
    p.add_argument('--archive',type=Path,default=ROOT/'data/ml/articles.enriched.jsonl',help='Historical reconstructed context, replay only')
    a=p.parse_args()
    from configs.market import WATCHLIST,BENCHMARK
    quality=load_quality(a.run_dir/'selected_models.csv')
    output=a.output or a.run_dir/'live.latest.json'
    if a.replay:
        if a.refresh_news: p.error('--replay cannot refresh news')
        f=load_forecasts(a.run_dir/'forecasts.csv',require_base_rates=True)
        at=max(key[1] for key in f)
        from ml_engine.dataset import read_articles
        articles=read_articles(a.archive) if a.archive.is_file() else []
        events,diag=current_events(articles,at)
        # Replays deliberately never overwrite a live snapshot unless explicitly requested.
        output=a.output or a.run_dir/'replay.latest.json'
        counts={}; close={}
        if articles:
            from ml_engine.features import news_features_v2
            counts={t:int(news_features_v2(articles,t,at)['article_count_90d']) for t in WATCHLIST}
        if a.replay_prices.is_file():
            prices=pd.read_csv(a.replay_prices,usecols=['ticker','date','close'])
            day=pd.Timestamp(at).tz_convert('Europe/Berlin').date().isoformat()
            close={r.ticker:float(r.close) for r in prices.loc[prices.date.astype(str)==day].itertuples() if r.ticker in WATCHLIST and bounded(r.close,0,float('inf')) is not None}
        result=build_snapshot(f,quality,at,WATCHLIST,mode='historical_replay',counts=counts,prices=close,news_status='reconstructed_archive' if articles else 'archive_missing',event_index=events,event_diagnostics=diag)
    else:
        import joblib
        refresh_error=None
        if a.refresh_news:
            try:
                from intelligence_engine.news_pipeline import run_news_pipeline
                run_news_pipeline()
            except Exception as exc:
                refresh_error=str(exc)
                print(f'News refresh failed: {exc}; attempting observed database',flush=True)
        at=latest_cutoff(datetime.now(timezone.utc))
        prices,errors=collect_prices(at,WATCHLIST,BENCHMARK)
        try:
            articles,status=observed_articles(a.news_db,at)
        except sqlite3.Error as exc:
            articles,status=[],f'database_error: {exc}'
        if refresh_error: status+=f'; refresh_failed: {refresh_error}'
        bundles=joblib.load(a.run_dir/'models.joblib')  # only locally trained trusted artifacts
        f,counts,market=inference(prices,articles,at,bundles,quality,WATCHLIST)
        day=pd.Timestamp(at).tz_convert('Europe/Berlin').date().isoformat()
        close={r.ticker:float(r.close) for r in prices.loc[prices.date==day].itertuples() if r.ticker in WATCHLIST and bounded(r.close,0,float('inf')) is not None}
        events,diag=current_events(articles,at)
        result=build_snapshot(f,quality,at,WATCHLIST,mode='live_daily',counts=counts,prices=close,errors=errors,news_status=status,event_index=events,event_diagnostics=diag)
    if not a.replay:
        # Preserve the same raw bars actually used for the snapshot, not a later download.
        # Publish the price artifact before the atomic JSON references it.
        output=Path(output); output.parent.mkdir(parents=True,exist_ok=True)
        price_name=f'live-prices-{day}-{datetime.now(timezone.utc):%H%M%S%f}.csv'
        price_path=output.parent/price_name
        fd,tmp=tempfile.mkstemp(dir=output.parent,suffix='.tmp'); os.close(fd)
        try:
            prices.to_csv(tmp,index=False)
            os.replace(tmp,price_path)
        finally:
            Path(tmp).unlink(missing_ok=True)
        result['price_artifact']=price_name
    atomic_json(output,result)
    print(f'{result["mode"]} | {result["as_of"]} | {result["actions"]} | news: {result["news_status"]}')
    for c in result['companies']: print(f'{c["ticker"]:9} {c["action"]:11} {c.get("decision_source") or "-"}')
    print(f'Saved {output}')


if __name__=='__main__': main()
