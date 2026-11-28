"""Annotate existing replay signals with time-safe model scores, without changing trades."""
import argparse
import json
from pathlib import Path
import pandas as pd
from ml_engine.features import timestamp
from ml_engine.targets import HORIZONS


def annotate(replay, forecasts):
    import copy
    replay=copy.deepcopy(replay)
    mode=replay['mode']; variant='market' if mode=='market-only' else 'combined'
    relevant=forecasts.loc[(forecasts.variant==variant)&(forecasts['mode']==mode)]
    if relevant.empty: raise ValueError('No forecasts matching replay mode')
    if set(relevant.price_basis)!= {'raw'}:
        raise ValueError('Existing replay uses raw prices; forecast price basis must match')
    if relevant.duplicated(['ticker','as_of','horizon']).any(): raise ValueError('Duplicate forecasts')
    index={}
    for row in relevant.itertuples(index=False):
        as_of=timestamp(row.as_of); trained=timestamp(row.trained_label_end)
        if trained>=as_of: raise ValueError('Forecast model uses unavailable labels')
        h=int(row.horizon)
        if h not in HORIZONS or not all(0<=x<=100 for x in (row.upside_score,row.downside_score)):
            raise ValueError('Invalid forecast')
        index.setdefault((row.ticker,as_of),{})[str(h)]={
            'upside_score':round(row.upside_score,2),'downside_score':round(row.downside_score,2),
            'move_threshold_pct':HORIZONS[h], 'trained_label_end':trained.isoformat()}
    matched=0
    for trade in replay['trades']+replay['top_trades']:
        for signal in trade['signals']:
            scores=index.get((trade['ticker'],timestamp(signal['as_of'])))
            if scores:
                signal['ml_shadow']=scores
                matched+=1
    if not matched: raise ValueError('No exact matching signal cutoffs')
    replay['ml_shadow']={'variant':variant,'score_type':'uncalibrated_model_score',
        'decision_policy_changed':False,'matched_signal_records':matched}
    return replay


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--replay',default='data/history/strategy.market-only.protected.json')
    p.add_argument('--forecasts',default='data/ml/market-only/shadow_forecasts.csv')
    p.add_argument('--output')
    a=p.parse_args();src=Path(a.replay)
    result=annotate(json.loads(src.read_text(encoding='utf-8')),pd.read_csv(a.forecasts))
    out=Path(a.output) if a.output else src.with_name(src.stem+'.ml-shadow.json')
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
    print(f'Saved {out}; {result["ml_shadow"]["matched_signal_records"]} matched signal records (top trades included)')

if __name__=='__main__': main()
