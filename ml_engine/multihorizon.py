"""Train one upside/downside classifier per horizon, with an untouched time holdout."""
import argparse
import json
from pathlib import Path
from datetime import timedelta
import joblib
import pandas as pd
from ml_engine.dataset import read_articles
from ml_engine.features import timestamp, news_features, NEWS_LOOKBACK_HOURS
from ml_engine.market_frame import market_frame
from ml_engine.targets import build_targets, HORIZONS
from ml_engine.train import train_models, chronological_split, VARIANTS, TARGETS


def attach_news(frame, articles, coverage):
    intervals={}
    for row in coverage.itertuples(index=False):
        a,b=timestamp(row.start),timestamp(row.end)
        if a>=b: raise ValueError('Invalid coverage interval')
        intervals.setdefault(row.ticker,[]).append((a,b))
    by_ticker={}
    for article in articles:
        by_ticker.setdefault(article['ticker'],[]).append(article)
    rows=[]
    for row in frame.to_dict('records'):
        end=timestamp(row['as_of'])
        start=end-timedelta(hours=NEWS_LOOKBACK_HOURS)
        if any(a<=start and b>=end for a,b in intervals.get(row['ticker'],[])):
            rows.append({**row,**news_features(by_ticker.get(row['ticker'],[]),row['ticker'],end)})
    if not rows: raise ValueError('No verified news coverage overlapping market features')
    result=pd.DataFrame(rows)
    if not result.article_count.any(): raise ValueError('No available news in verified windows')
    return result


def run(prices, *, mode, test_start, output, price_basis='raw', articles=None, coverage=None):
    if mode not in ('market-only','combined'): raise ValueError('Invalid mode')
    if price_basis not in ('raw','adjusted'): raise ValueError('Invalid price basis')
    if mode=='combined' and (articles is None or coverage is None):
        raise ValueError('Historical articles and independently verified coverage required')
    f=market_frame(prices)
    if mode=='combined': f=attach_news(f,articles,coverage)
    # Rebuild labels from the exact same price input; never reuse stale targets.
    targets=build_targets(prices)
    root=Path(output); root.mkdir(parents=True,exist_ok=True)
    variants=('market',) if mode=='market-only' else VARIANTS
    metrics={'mode':mode,'price_basis':price_basis,'deployment_status':'research_only',
             'test_start':timestamp(test_start).isoformat(),'feature_rows':len(f),'horizons':{}}
    forecasts=[]; bundles={}
    for h in HORIZONS:
        labels=targets.loc[targets.horizon==h,['ticker','as_of','label_end','horizon','move_pct',*TARGETS]]
        data=f.merge(labels,on=['ticker','as_of'],validate='one_to_one')
        train,test=chronological_split(data,test_start=test_start)
        if train.as_of.nunique()<60 or test.as_of.nunique()<30:
            raise ValueError(f'{h}d: insufficient chronological coverage (need 60 train and 30 test sessions)')
        if mode=='combined' and (not train.article_count.any() or not test.article_count.any()):
            raise ValueError(f'{h}d: actual news required in both splits')
        bundle, report=train_models(data,variants=variants,test_start=test_start)
        report['train_label_end']=bundle['trained_label_end']
        report['train_sessions']=int(train.as_of.nunique());report['test_sessions']=int(test.as_of.nunique())
        report['news_train_rows']=int((train.article_count>0).sum()) if mode=='combined' else 0
        report['news_test_rows']=int((test.article_count>0).sum()) if mode=='combined' else 0
        bundle.update(price_basis=price_basis,mode=mode,deployment_status='research_only')
        bundles[h]=bundle; metrics['horizons'][str(h)]=report
        shadow=f.loc[f.as_of.map(timestamp)>=timestamp(test_start)].copy()
        for variant in variants:
            out=shadow[['ticker','as_of']].copy()
            out['horizon']=h;out['variant']=variant;out['trained_label_end']=bundle['trained_label_end']
            out['price_basis']=price_basis;out['mode']=mode
            for target in TARGETS:
                out[target.replace('_event','_score')]=bundle['models'][target][variant].predict_proba(shadow)[:,1]*100
            forecasts.append(out)
        print(f'{h}d: {len(train)} train / {len(test)} test',flush=True)
    # Publish only after every requested horizon completed successfully.
    joblib.dump(bundles,root/'models.joblib')
    pd.concat(forecasts,ignore_index=True).to_csv(root/'shadow_forecasts.csv',index=False)
    (root/'metrics.json').write_text(json.dumps(metrics,indent=2,allow_nan=False),encoding='utf-8')
    return metrics


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=['market-only','combined'],default='combined')
    p.add_argument('--prices',default='data/ml/prices.csv')
    p.add_argument('--price-basis',choices=['raw','adjusted'],default='raw')
    p.add_argument('--news',default='data/ml/articles.jsonl')
    p.add_argument('--coverage',default='data/ml/coverage.csv')
    p.add_argument('--test-start',required=True,help='Timezone-aware first holdout cutoff')
    p.add_argument('--output')
    a=p.parse_args()
    articles=coverage=None
    if a.mode=='combined':
        if not Path(a.news).is_file() or not Path(a.coverage).is_file():
            p.error('Combined training requires archived articles AND verified coverage; no synthetic fallback')
        articles=read_articles(a.news);coverage=pd.read_csv(a.coverage)
    metadata=Path(a.prices).with_suffix('.metadata.json')
    if metadata.is_file() and json.loads(metadata.read_text(encoding='utf-8')).get('price_basis') != a.price_basis:
        p.error('Price basis disagrees with price export metadata')
    run(pd.read_csv(a.prices),mode=a.mode,test_start=a.test_start,output=a.output or f'data/ml/{a.mode}',
        price_basis=a.price_basis,articles=articles,coverage=coverage)

if __name__=='__main__': main()
