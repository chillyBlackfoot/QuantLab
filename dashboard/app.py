"""QuantLab hackathon dashboard: evidence, historical decisions, model validation."""
from pathlib import Path
import sys
from urllib.parse import urlparse
import json
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import streamlit as st
from configs.market import WATCHLIST
from dashboard import backend as B
from dashboard.research_data import news_snapshot
from ml_engine.live_forecasts import OUTPUT as FORECAST_FILE, latest_cutoff
from ml_engine.features import timestamp
from demo.evaluation_view import render_evaluation

st.set_page_config(page_title='QuantLab | Market Intelligence', layout='wide')
st.markdown('''<style>
.block-container{max-width:1500px;padding-top:2rem}
[data-testid="stMetric"]{background:#151F30;border:1px solid #263449;border-radius:12px;padding:12px}
[data-testid="stSidebar"]{background:#0F172A}
</style>''', unsafe_allow_html=True)


def show_article(a):
    with st.container(border=True):
        st.write(a.get('title') or 'Untitled article')
        st.caption(f"{a.get('publisher') or a.get('source') or a.get('provider') or 'Unknown source'} · {a.get('published_at') or 'Date unknown'}")
        st.caption(f"Economic relevance: {a.get('economic_score', a.get('economic_relevance_score', '—'))} · Source quality: {a.get('source_score', '—')}")
        url = a.get('url')
        if isinstance(url,str) and urlparse(url).scheme in ('http','https') and urlparse(url).netloc:
            st.link_button('Original source', url)


def current_page():
    st.header('Current market & news')
    st.caption('Latest saved daily forecasts and observed news. No network scans or trading on dashboard refresh.')
    now = pd.Timestamp.now(tz='UTC')
    try:
        latest, articles = news_snapshot(now=now)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as e:
        latest, articles = None, []
        st.warning(f'News store unavailable: {e}')
    data = {}
    try:
        data = json.loads(FORECAST_FILE.read_text(encoding='utf-8'))
        if timestamp(data['as_of']) != latest_cutoff(now):
            st.warning('Market forecast cutoff is not the latest completed trading session. Regenerate the forecasts.')
    except (OSError, ValueError, KeyError, TypeError) as e:
        st.info(f'No current forecast artifact: {e}')
        data = {}
    by_ticker = {r['ticker']:r for r in data.get('companies', [])}
    a,b,c = st.columns(3)
    a.metric('Companies monitored', len(WATCHLIST))
    b.metric('Saved forecasts', sum(r.get('status')=='evaluated' for r in by_ticker.values()))
    c.metric('Observed relevant news · 72h', len(articles) if latest is not None else '—')
    st.caption(f"Forecast cutoff: {data.get('as_of','Unavailable')} | News snapshot: {latest or 'Unavailable'}")
    if latest is not None and now - latest > pd.Timedelta(hours=1):
        st.warning('News snapshot is older than one hour; run the news pipeline to refresh it.')
    st.info('Current forecasts are market-only. News is shown as evidence, not as a live combined recommendation. No validated live BUY/HOLD/SELL engine is connected.')
    h = st.radio('Forecast horizon', [3,10,20,60], index=2, horizontal=True)
    rows=[]
    for t,name in WATCHLIST.items():
        r=by_ticker.get(t,{})
        s=r.get('ml_shadow',{}).get(str(h),{})
        rows.append({'Company':name,'Ticker':t,'Price':r.get('price'), 'Upside score':s.get('upside_score'),
                     'Downside score':s.get('downside_score'), 'Recent articles':sum(t in a['direct_tickers'] for a in articles) if latest is not None else None,
                     'Status':r.get('status','unavailable')})
    st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
    st.caption('Scores are not calibrated probabilities. Upside and downside are independent event targets.')
    t = st.selectbox('Company evidence',list(WATCHLIST),format_func=lambda k:f'{WATCHLIST[k]} ({k})')
    selected=[a for a in articles if t in a['direct_tickers']]
    if not selected:
        st.caption('No relevant recent articles in the observed store for this company. This is not proof of no news.')
    for a in selected[:20]:
        show_article(a)
    with st.expander('Live event reports (if available)'):
        try:
            reports = B.reports('live') if (ROOT/'data/quantlab.db').is_file() else []
        except Exception as e:
            st.warning(str(e)); reports=[]
        if not reports:
            st.caption('No real live reports in the report store. Mock and replay reports are deliberately excluded.')
        for r in [r for r in reports if r.get('ticker')==t][:10]:
            st.write(f"{r.get('as_of')} · {r.get('assessment')}")
            st.write(B.obj(r.get('news')).get('summary','No summary stored'))
    with st.expander('Refresh current data'):
        st.code('python -m intelligence_engine.news_pipeline\npython -m ml_engine.live_forecasts',language='powershell')


def model_page():
    st.header('Model validation')
    st.caption('Compare models on the same time holdout. Prediction quality is not trading profitability.')
    for label, folder in [('Market-only · all eligible sessions','market-only'),('Market vs News vs Combined · matched news windows','archive-experiment')]:
        path=ROOT/'data/ml'/folder/'metrics.json'
        if not path.is_file():
            st.info(f'{label}: not trained.');continue
        try:
            m=json.loads(path.read_text(encoding='utf-8'))
            st.subheader(label)
            st.caption(f"Holdout starts {m['test_start']} | {m['feature_rows']:,} feature rows | Research only")
            rows=[]
            for h,r in m['horizons'].items():
                for target,variants in r['models'].items():
                    for variant,s in variants.items():
                        rows.append({'Horizon':int(h),'Target':target.replace('_event',''),'Model':variant,
                                     'ROC-AUC':s['roc_auc'],'Avg precision':s['average_precision'],
                                     'Event prevalence':s['test_event_rate'],'Test rows':r['test_rows']})
            df=pd.DataFrame(rows)
            st.dataframe(df,hide_index=True,use_container_width=True,column_config={k:st.column_config.NumberColumn(format='%.3f') for k in ('ROC-AUC','Avg precision','Event prevalence')})
            if folder=='archive-experiment':
                st.caption('News archives are reconstructed from headlines. Historical versions and complete coverage are not verified. Economic relevance is not signed economic impact.')
            with st.expander('Validation details'):
                st.json(m)
        except (OSError,ValueError,KeyError,TypeError) as e:
            st.warning(f'Invalid metrics: {e}')
    st.caption('ROC-AUC 0.5 is chance-level ranking; average precision should be compared to event prevalence. Models use separate upside/downside targets, not expected returns.')


with st.sidebar:
    st.title('QuantLab')
    st.caption('RESEARCH TERMINAL')
    page=st.radio('Navigation',['Historical Strategy','Current Market & News','Model Validation'],label_visibility='collapsed')
    if st.button('Refresh saved data',use_container_width=True):
        st.cache_data.clear()
        st.rerun()
    st.divider()
    st.caption('All 40 companies · read-only · no portfolio or real orders')

if page=='Historical Strategy':
    render_evaluation()
elif page=='Current Market & News':
    current_page()
else:
    model_page()
