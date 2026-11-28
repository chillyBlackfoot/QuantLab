"""Read-only V2 demo view; import render_v2 into another Streamlit app if desired."""
from pathlib import Path
import json
import sys
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from ml_engine.live_v2 import latest_cutoff, stamp

RUN=ROOT/'data/ml/v2-temporal'
NAMES={'decision_v2':'Decision AI','market_ai':'Market AI','news_ai':'News AI','combined_ai':'Combined AI','buy_hold':'Buy & Hold','dax':'DAX'}
POLICIES={'Risk protection':'backtest-adaptive-risk','Thesis renewal':'backtest-adaptive-renewal','Target or horizon':'backtest-target-or-horizon','Trailing stop':'backtest-adaptive-trailing','Adaptive exit':'backtest-adaptive-adaptive','Fixed horizon':'backtest-horizon','No forced exit':'backtest'}


def render_v2(run=RUN):
    run=Path(run)
    st.title('QuantLab | Decision Intelligence')
    st.caption('Research prototype · Configured 40-stock universe · Daily completed sessions · No real trades')
    available={label:run/name for label,name in [('Historical demo','replay.latest.json'),('Live daily','live.latest.json')] if (run/name).is_file()}
    if not available:
        st.info('Generate the offline demo: python -m ml_engine.live_v2 --replay')
        return
    mode=st.radio('Data source',list(available),horizontal=True,index=len(available)-1,key='v2_mode')
    try: data=json.loads(available[mode].read_text(encoding='utf-8'))
    except (OSError,ValueError) as exc: st.error(str(exc));return
    if data['mode']=='historical_replay': st.warning('Historical replay — saved model predictions, not current market data.')
    elif stamp(data['as_of'])!=latest_cutoff(datetime.now(timezone.utc)): st.warning('STALE: Refresh the completed daily scan before relying on these results.')
    st.caption(f"Data cutoff: {data['as_of']} | Generated: {data['generated_at']} | News: {data['news_status']}")
    c=st.columns(4)
    for col,action in zip(c,['BUY','HOLD','SELL','UNAVAILABLE']): col.metric(action,data['actions'].get(action,0))
    companies=data['companies']; table=[]
    for r in companies:
        row={'Company':r['name'],'Ticker':r['ticker'],'Signal':r['action'],'If held':r['if_held_action'],'Source':r.get('decision_source'),'Close':r.get('price'),'News 90d':r.get('news_count_90d')}
        for s in ('market','news','combined'): row[s.title()]=r['signals'][s]['direction_label']
        table.append(row)
    st.subheader('Decision overview')
    show=st.multiselect('Filter signals',['BUY','HOLD','SELL','UNAVAILABLE'],default=['BUY','HOLD','SELL','UNAVAILABLE'],key='v2_filter')
    frame=pd.DataFrame(table); st.dataframe(frame.loc[frame.Signal.isin(show)],hide_index=True,use_container_width=True)
    st.caption('HOLD may mean insufficient evidence. If held is a hypothetical ML/event review, not actual position management.')
    selected=st.selectbox('Inspect company',companies,format_func=lambda r:f"{r['name']} · {r['ticker']} · {r['action']}",key='v2_company')
    st.subheader(f"{selected['name']} | {selected['action']}")
    st.write(selected.get('reason',''))
    if selected.get('market_error'): st.error(selected['market_error'])
    st.caption(f"If already held: {selected.get('if_held_action')} — {selected.get('if_held_reason')}")
    rows=[]
    for s,signal in selected['signals'].items():
        for h,fs in signal.get('forecasts',{}).items():
            for metric,v in fs.items():
                rows.append({'Source':s,'Horizon':int(h),'Metric':metric,'Forecast':v.get('value'),'Training base rate':v.get('base_rate'),'Validation skill':v.get('validation_skill'),'Eligible':v.get('eligible')})
    if rows: st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
    st.caption('Probabilities are uncalibrated (0–1). Validation skill is relative error improvement; it is not confidence or expected profit.')
    for e in selected.get('critical_events',[]):
        st.write(f"{e['gate']} · {', '.join(e['categories'])} · {e['title']}")
        if (e.get('url') or '').startswith(('https://','http://')): st.markdown(f"[Source]({e['url']})")
        st.caption(f"{e['provider']} | {e['published_at']} | {', '.join(e['gate_reasons']) or 'Quality gate passed'}")
    st.divider(); st.subheader('Historical evaluation')
    policies={label:run/name for label,name in POLICIES.items() if (run/name/'summary.json').is_file()}
    if not policies: st.info('No historical backtest output found.');return
    policy=st.selectbox('Exit strategy',list(policies),key='v2_exit'); path=policies[policy]
    summary=json.loads((path/'summary.json').read_text(encoding='utf-8'))
    st.caption(f"{summary['start']} – {summary['end']} | {summary['cost_bps_per_side']} bps per side | Exploratory, previously inspected holdout")
    rows=[{'Strategy':NAMES.get(k,k),'Return %':round(v['return_pct'],2),'Max drawdown %':round(v['max_drawdown_pct'],2),'Buys':v.get('executed_buy',0),'Sells':v.get('executed_sell',0),'Exposure %':v.get('average_exposure_pct')} for k,v in summary['strategies'].items()]
    st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
    if (path/'equity.csv').is_file():
        equity=pd.read_csv(path/'equity.csv'); chart=equity.pivot(index='date',columns='strategy',values='equity').sort_index().rename(columns=NAMES)
        chart=(chart/float(summary['capital'])-1)*100
        st.caption('Cumulative return (%)'); st.line_chart(chart)
    if (path/'closed_trades.csv').is_file():
        trades=pd.read_csv(path/'closed_trades.csv'); st.subheader('Last three closed Decision AI trades (historical)')
        last=trades.loc[trades.strategy=='decision_v2'].sort_values('exit_date').tail(3).iloc[::-1]
        if last.empty: st.caption('No closed trades in this strategy.')
        else: st.dataframe(last[['ticker','entry_date','exit_date','net_return_pct','entry_source','exit_channel']],hide_index=True,use_container_width=True)
    st.caption('Historical simulation only: reconstructed archive availability, raw prices, current configured universe and no independent untouched test. No claimed trading advantage.')


if __name__=='__main__':
    st.set_page_config(page_title='QuantLab V2',layout='wide')
    render_v2()
