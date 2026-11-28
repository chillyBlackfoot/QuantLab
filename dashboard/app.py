"""QuantLab — read-only market intelligence terminal. Run from the project root."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import json
import os
import subprocess
import hashlib
from urllib.parse import urlparse
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dashboard import backend as B
from dashboard import workspace as W
from dashboard.presentation import aware, number, load_snapshot, matching_forecast, price_frame, event_performance
from configs.market import WATCHLIST, BENCHMARK
from core.database import DB_PATH

RUN = ROOT / 'data/ml/v2-temporal'
PRICE_FILE = ROOT / 'data/ml/prices.csv'
NEWS_DB = ROOT / 'data/quantlab_news.db'
COLORS = dict(bg='#0B1120', card='#151F30', border='#263449', text='#F1F5F9', muted='#94A3B8', accent='#38BDF8', secondary='#818CF8', good='#34D399', bad='#F87171', warn='#FBBF24')
HORIZONS = {3:5, 10:8, 20:10, 60:20}
LABELS = {'BUY':'Investigate entry', 'HOLD':'Monitor / hold', 'SELL':'Review exit', 'UNAVAILABLE':'Unavailable', 'INVESTIGATE':'Investigate', 'MONITOR':'Monitor', 'SKIP':'Skip', 'HIGH_RISK':'Elevated risk', 'INSUFFICIENT_EVIDENCE':'Insufficient evidence'}
PAGES = ['Overview','Market Scanner','News Intelligence','Investment Reports','Event Performance','AI Model Performance','Developer']
EMPTY = pd.DataFrame(columns=['close'], index=pd.DatetimeIndex([], name='date'))

st.set_page_config(page_title='QuantLab | Market Intelligence', layout='wide', initial_sidebar_state='expanded')
st.markdown('''<style>
.stApp{background:#0B1120;color:#F1F5F9}
[data-testid="stSidebar"]{background:#0F172A;border-right:1px solid #263449}
.block-container{max-width:1470px;padding-top:2.1rem;padding-bottom:3rem}
[data-testid="stMetric"]{background:#151F30;border:1px solid #263449;border-radius:11px;padding:16px 18px;min-height:112px}
[data-testid="stMetricLabel"]{color:#94A3B8;font-size:.8rem}
[data-testid="stMetricValue"]{font-size:1.65rem;font-weight:650;letter-spacing:-.035em}
[data-testid="stVerticalBlockBorderWrapper"]{border-color:#263449;border-radius:12px}
[data-testid="stDataFrame"]{border:1px solid #263449;border-radius:8px}
[data-testid="stSidebar"] [role="radiogroup"] label{padding:.35rem 0}
.ql-brand{font-size:1.8rem;font-weight:750;letter-spacing:-.065em;margin:0}
.ql-brand span{color:#38BDF8}.ql-sub{color:#94A3B8;font-size:.81rem;letter-spacing:.05em}
.ql-eyebrow{font-size:.72rem;color:#38BDF8;font-weight:650;letter-spacing:.14em;text-transform:uppercase;margin-bottom:.3rem}
.ql-heading{font-size:2rem;line-height:1.15;letter-spacing:-.05em;font-weight:680;margin:.1rem 0 .35rem}
.ql-description{color:#94A3B8;font-size:.94rem;line-height:1.5;margin-bottom:1rem}
</style>''', unsafe_allow_html=True)


def fmt(value, suffix='', decimals=2, signed=False):
    n = number(value)
    if n is None: return '—'
    return f'{n:+,.{decimals}f}{suffix}' if signed else f'{n:,.{decimals}f}{suffix}'


def date_label(value):
    t = aware(value)
    return t.tz_convert('Europe/Berlin').strftime('%d %b %Y · %H:%M %Z') if t is not None else 'Unavailable'


def company(t): return WATCHLIST.get(t, t or 'Unknown')
def label(value): return LABELS.get(value, str(value or 'Unavailable').replace('_',' ').title())
def text_lines(value):
    for line in B.seq(value):
        if line: st.write('• ' + str(line))


def heading(eyebrow, title, description):
    # Only fixed UI strings enter HTML; backend strings use native Streamlit widgets.
    st.markdown(f'<div class="ql-eyebrow">{eyebrow}</div><div class="ql-heading">{title}</div><div class="ql-description">{description}</div>', unsafe_allow_html=True)


def dataframe(rows, **kwargs):
    df = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
    if df.empty: st.caption('No records available.'); return
    st.dataframe(df, hide_index=True, use_container_width=True, **kwargs)


@st.cache_data(ttl=20, show_spinner=False)
def report_store(mode):
    if not Path(DB_PATH).is_file(): return [], 'Report database not available.'
    try: return B.reports(mode), None
    except Exception as exc: return [], str(exc)


@st.cache_data(ttl=30, show_spinner=False)
def snapshot_store(mode):
    return load_snapshot(RUN / ('live.latest.json' if mode == 'live' else 'replay.latest.json'), mode)


@st.cache_data(ttl=30, show_spinner=False)
def current_news():
    from dashboard.research_data import news_snapshot
    try:
        at, rows = news_snapshot(path=NEWS_DB)
        return at, rows, None
    except Exception as exc: return None, [], str(exc)


@st.cache_data(ttl=300, show_spinner=False)
def archive_prices():
    if not PRICE_FILE.is_file(): return pd.DataFrame()
    try: return pd.read_csv(PRICE_FILE)
    except (OSError, ValueError): return pd.DataFrame()


@st.cache_data(ttl=60,show_spinner=False)
def forecast_dates():
    try: return W.replay_dates(RUN/'forecasts.csv'), None
    except Exception as exc: return [],str(exc)


@st.cache_data(ttl=300,show_spinner=False)
def history_articles():
    from ml_engine.dataset import read_articles
    for p in (ROOT/'data/ml/articles.enriched.jsonl',ROOT/'data/ml/articles.archive.full.2022-2026.jsonl'):
        if p.is_file():
            try: return read_articles(p)
            except Exception: continue
    return []


@st.cache_data(ttl=30,show_spinner=False)
def observed_context(cutoff):
    try: return W.observed_news_rows(NEWS_DB,cutoff),None
    except Exception as exc: return [],str(exc)


@st.cache_data(ttl=120,show_spinner=False)
def replay_at(at):
    try: return W.replay_snapshot(RUN,at,archive_prices(),history_articles(),WATCHLIST),None
    except Exception as exc: return {},str(exc)


@st.cache_data(ttl=60,show_spinner=False)
def saved_live_prices(filename):
    if not filename or Path(filename).name!=filename or not filename.startswith('live-prices-') or not filename.endswith('.csv'): return pd.DataFrame()
    try: return pd.read_csv(RUN/filename)
    except (OSError,ValueError): return pd.DataFrame()


def context_prices(mode,snapshot):
    if mode=='live':
        p=saved_live_prices(snapshot.get('price_artifact'))
        if not p.empty: return p,'Saved live inference bars'
    p=archive_prices()
    return p,('Saved historical price archive' if not p.empty else 'No local price artifact')


def context_cutoff(mode,snapshot,raw):
    cutoff=aware(snapshot.get('as_of'))
    if cutoff is not None: return cutoff.isoformat()
    if mode!='live': return None
    if raw.empty:
        from ml_engine.live_v2 import latest_cutoff
        return latest_cutoff(pd.Timestamp.now(tz='UTC')).isoformat()
    from ml_engine.dataset import session_cutoff
    dates=pd.to_datetime(raw.loc[raw.ticker==BENCHMARK,'date'],errors='coerce').dropna()
    return session_cutoff(dates.max().date()).isoformat() if len(dates) else None


@st.cache_data(ttl=90,show_spinner=False)
def daily_markets(mode,cutoff,artifact):
    if not cutoff: return {},{}
    prices,_=context_prices(mode,{'price_artifact':artifact})
    if prices.empty: return {},{}
    groups={};result={};errors={}
    for t,g in prices.groupby('ticker'):
        try:groups[t]=price_frame(g.drop(columns='ticker'))
        except (ValueError,KeyError,TypeError) as exc:errors[t]=str(exc)
    dax=groups.get(BENCHMARK,EMPTY)
    for t in WATCHLIST:
        if t not in groups:continue
        try:result[t]=W.daily_market(groups[t],dax,t,cutoff)
        except Exception as exc:errors[t]=str(exc)
    return result,errors


def daily_research(ticker,mode,cutoff,snapshot,markets,articles):
    if not cutoff: raise ValueError('No completed daily data cutoff available')
    signal=next((x for x in snapshot.get('companies',[]) if x['ticker']==ticker),None) if aware(snapshot.get('as_of'))==aware(cutoff) else None
    market=markets.get(ticker)
    if market is None and mode=='live':
        try:
            stock,_=live_history(ticker,'2y');dax,_=live_history(BENCHMARK,'2y')
            market=W.daily_market(stock,dax,ticker,cutoff)
        except (OSError,ValueError,TypeError,KeyError):pass
    # The actual saved inference remains useful even if its raw price artifact is
    # missing. Do not fabricate a technical assessment, risk or opportunity score.
    if market is None and signal and signal.get('market_status')=='evaluated':
        price=number(signal.get('price'))
        market={'ticker':ticker,'as_of':aware(cutoff).isoformat(),'data_status':'partial' if price is not None and price>0 else 'unavailable','price':price if price is not None and price>0 else None,'sources':[{'provider':'Yahoo Finance via yfinance','ticker':ticker,'url':f'https://finance.yahoo.com/quote/{ticker}/history/'}] if price is not None and price>0 else [],'context_status':'forecast_only'}
    if market is None: raise ValueError('No complete stored price window or saved model signal for this company and date')
    news=[a for a in articles if ticker in B.seq(a.get('direct_tickers'))]
    return W.research_context(ticker,mode,cutoff,market,signal,news)


def generated_events(mode,cutoff,snapshot,markets,articles):
    if not cutoff: return []
    candidates=W.signal_candidates(snapshot) if aware(snapshot.get('as_of'))==aware(cutoff) else []
    by_ticker={x['ticker']:x for x in candidates}
    anomalies=sorted([m for m in markets.values() if m.get('triggered')],key=lambda m:-(number(m.get('anomaly_score')) or 0))
    tickers=list(dict.fromkeys([x['ticker'] for x in candidates]+[m['ticker'] for m in anomalies]))
    rows=[]
    for ticker in tickers[:12]:
        try:
            r=daily_research(ticker,mode,cutoff,snapshot,markets,articles)
            r['event_kind']='market_anomaly' if r['market'].get('triggered') else 'model_signal'
            if r['event_kind']=='model_signal' and ticker not in by_ticker: continue
            rows.append(r)
        except Exception: continue
    return rows


def run_backend(*args):
    with st.spinner('Updating data using the existing backend…'):
        try:
            proc=subprocess.run([sys.executable,*args],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=1200)
            st.session_state['backend_log']=((proc.stdout or '')+'\n'+(proc.stderr or ''))[-20000:]
            if proc.returncode:
                st.error(f'Backend exited with code {proc.returncode}. See Developer → System & data.');return
            st.cache_data.clear();st.rerun()
        except (OSError,subprocess.TimeoutExpired) as exc:st.error(str(exc))


@st.cache_data(ttl=180, show_spinner=False)
def live_history(ticker, period):
    try: return B.as_of_history(B.history(ticker, period), pd.Timestamp.now(tz='Europe/Berlin')), None
    except Exception as exc: return EMPTY.copy(), str(exc)


@st.cache_data(ttl=300, show_spinner=False)
def scenario_history(ticker, scenario_id, outcome=False):
    try:
        from demo.replay import filenames, read_frame, TICKER, SCENARIO, BENCHMARK as SCENARIO_BENCHMARK
        if scenario_id != SCENARIO or ticker not in (TICKER, SCENARIO_BENCHMARK): return EMPTY.copy()
        before, after = filenames(ticker)
        if not before.is_file(): return EMPTY.copy()
        frame = read_frame(before)
        if outcome and after.is_file(): frame = pd.concat([frame, read_frame(after)])
        return price_frame(frame)
    except (OSError, ValueError, ImportError): return EMPTY.copy()


def historical_history(ticker, cutoff, *, outcome=False, scenario=None):
    try:
        if scenario:
            frame = scenario_history(ticker, scenario, outcome)
            if not frame.empty: return frame if outcome else B.as_of_history(frame, cutoff)
        raw = archive_prices()
        if raw.empty: return EMPTY.copy()
        raw = raw.loc[raw.ticker == ticker].drop(columns='ticker')
        frame = price_frame(raw)
        return frame if outcome else B.as_of_history(frame, cutoff)
    except (KeyError, ValueError, TypeError): return EMPTY.copy()


def report_history(r, ticker, outcome=False):
    if r['mode'] == 'replay': return historical_history(ticker, r['as_of'], outcome=outcome, scenario=r.get('scenario_id'))
    snap,_=snapshot_store('live');raw,_=context_prices('live',snap)
    frame=EMPTY.copy()
    try:
        if not raw.empty: frame=price_frame(raw.loc[raw.ticker==ticker].drop(columns='ticker'))
    except (KeyError,ValueError,TypeError): pass
    if not frame.empty and not outcome and B.day(r['as_of']) in frame.index:
        return B.as_of_history(frame,r['as_of'])
    fresh,_=live_history(ticker,'2y')
    if not fresh.empty:
        frame=pd.concat([frame,fresh]).sort_index()
        frame=frame.loc[~frame.index.duplicated(keep='last')]
    if frame.empty: frame=historical_history(ticker,r['as_of'],outcome=True)
    return B.as_of_history(frame,pd.Timestamp.now(tz='Europe/Berlin') if outcome else r['as_of'])


@st.cache_data(ttl=600, show_spinner=False)
def live_watch():
    # Existing collector + existing watch snapshot. One cached request per company.
    now = pd.Timestamp.now(tz='Europe/Berlin')
    return B.watch_snapshot(list(WATCHLIST) + [BENCHMARK], lambda t: B.as_of_history(B.history(t, '5d'), now))


@st.cache_data(ttl=180, show_spinner=False)
def intraday_dax():
    """Chart only: reuse the existing scan cutoff and candle validation."""
    try:
        import yfinance as yf
        from market_engine.live_data import scan_target, prepare_intraday, session_slice, calendar, STEP
        target = scan_target()
        raw = yf.Ticker(BENCHMARK).history(period='5d', interval='15m', auto_adjust=False, actions=False, prepost=False, timeout=10, raise_errors=True)
        part = session_slice(prepare_intraday(raw), target.session, int((target.end-calendar().session_open(target.session))/STEP))
        if part is None or part.empty: raise ValueError('Complete 15-minute bars unavailable')
        part = part.rename(columns={'Close':'close'})
        part.index = (part.index + STEP).tz_convert('Europe/Berlin')
        return part, None
    except Exception as exc: return EMPTY.copy(), str(exc)


def plot(fig, *, height=300, percent=False):
    fig.update_layout(height=height, margin=dict(l=8,r=10,t=12,b=8), paper_bgcolor=COLORS['bg'], plot_bgcolor=COLORS['bg'], font=dict(color=COLORS['muted'],size=12), legend=dict(orientation='h',y=1.11,x=0), hovermode='x unified', xaxis=dict(showgrid=False,zeroline=False), yaxis=dict(gridcolor=COLORS['border'],zeroline=False,side='right', ticksuffix='%' if percent else ''))
    st.plotly_chart(fig, use_container_width=True, config={'displayModeBar':False})


def series_chart(stock, benchmark=None, *, ticker='DAX', mark=None, normalized=False, height=300):
    if stock.empty: st.info('Price history unavailable for this selection.'); return
    fig = go.Figure()
    s = stock['close']
    if normalized and benchmark is not None and not benchmark.empty:
        joint = pd.concat([s.rename('stock'),benchmark.close.rename('dax')],axis=1,join='inner').dropna()
        if not joint.empty:
            for col, name, color in [('stock',ticker,COLORS['accent']),('dax','DAX',COLORS['secondary'])]:
                v = (joint[col]/joint[col].iloc[0]-1)*100
                fig.add_scatter(x=v.index,y=v,name=name,mode='lines',line=dict(color=color,width=2))
        else: st.info('No common stock and benchmark sessions.'); return
    else:
        fig.add_scatter(x=s.index,y=s,name=ticker,mode='lines',line=dict(color=COLORS['accent'],width=2))
    if mark is not None:
        d = B.day(mark)
        if d is not None and s.index.min() <= d <= s.index.max():
            fig.add_shape(type='line',x0=d,x1=d,y0=0,y1=1,yref='paper',line=dict(color=COLORS['warn'],dash='dot',width=2))
    plot(fig,height=height,percent=normalized and benchmark is not None and not benchmark.empty)


def open_report(report_id):
    st.session_state['selected_report'] = report_id
    st.session_state['report_source_'+mode]='Original event reports'
    st.session_state['nav'] = 'Investment Reports'


def open_company(ticker):
    st.session_state['research_company']=ticker
    st.session_state['report_source_'+mode]='Company research'
    st.session_state.pop('selected_report',None)
    st.session_state['nav']='Investment Reports'


def report_row(r):
    m,n=B.obj(r.get('market')),B.obj(r.get('news'))
    articles=B.report_articles(r)
    relevant=[number(a.get('relevance_score')) for a in articles]; relevant=[x for x in relevant if x is not None]
    return {'Company':company(r.get('ticker')),'Ticker':r.get('ticker'),'Price €':number(m.get('price')),'Move %':number(m.get('daily_return_pct')),'vs DAX pp':number(m.get('relative_return_pp')),'News relevance':max(relevant,default=None),'Opportunity /100':number(r.get('opportunity_score')),'Risk /100':number(n.get('risk_score')),'Assessment':label(r.get('assessment')),'Why':str(n.get('summary') or next(iter(B.seq(r.get('reasons'))), '') or '')[:240],'Detected':date_label(r.get('as_of'))}


def report_table(reports, limit=None, key='reports'):
    rows=reports[:limit] if limit else reports
    if not rows: st.info('No saved investment reports in this mode. Daily model signals are not event reports.'); return
    dataframe([report_row(r) for r in rows], column_config={'Price €':st.column_config.NumberColumn(format='€ %.2f'),'Move %':st.column_config.NumberColumn(format='%+.2f %%'),'vs DAX pp':st.column_config.NumberColumn(format='%+.2f'),'Opportunity /100':st.column_config.NumberColumn(format='%.1f'),'Risk /100':st.column_config.NumberColumn(format='%.1f')})
    selected=st.selectbox('Select event',rows,format_func=lambda r:f"{company(r['ticker'])} · {label(r.get('assessment'))} · {date_label(r.get('as_of'))}",key=key+'_select')
    if selected: st.button('View report',on_click=open_report,args=(selected['report_id'],),key=key+'_open',type='primary')


def show_article(a):
    with st.container(border=True):
        st.write(a.get('title') or a.get('headline') or 'Untitled source')
        st.caption(f"{a.get('publisher') or a.get('provider') or a.get('source') or 'Publisher unknown'} · {date_label(a.get('published_at'))}")
        # Economic relevance is not signed economic impact.
        scores=[('Relevance',a.get('relevance_score')),('Economic relevance',a.get('economic_relevance_score',a.get('economic_score'))),('Economic impact',a.get('economic_impact_score')),('Source',a.get('source_score')),('Temporal',a.get('temporal_score')),('Priority',a.get('priority_score')),('Sentiment',a.get('sentiment_score'))]
        values=['%s: %s'%(k,fmt(v,decimals=1)) for k,v in scores if number(v) is not None]
        if values: st.caption('  ·  '.join(values))
        if a.get('sentiment_status'): st.caption(f"Sentiment status: {a['sentiment_status']}")
        st.caption(f"Verification: {a.get('verification_status') or ('Independently verified' if a.get('independently_verified') is True else 'Not established in stored record')}")
        url=a.get('url') or a.get('source_url')
        if isinstance(url,str) and not any(ch.isspace() or ch in '<>' for ch in url) and urlparse(url).scheme in ('http','https') and urlparse(url).netloc: st.markdown(f'[Original source](<{url}>)')


def model_notice(snapshot, mode):
    if not snapshot: st.info('Model unavailable — no compatible saved daily V2 snapshot.');return
    if mode=='live':
        try:
            from ml_engine.live_v2 import latest_cutoff
            if aware(snapshot['as_of']) != aware(latest_cutoff(pd.Timestamp.now(tz='UTC'))): st.warning('Daily model snapshot is stale. These are saved research signals, not current recommendations.')
        except Exception: st.caption('Current-session freshness could not be checked.')
    else: st.caption('Historical model snapshot. Not a current forecast.')


def overview(mode, reports, snapshot, news_at, articles, cutoff, markets, events):
    heading('Market intelligence','Market overview','Detect unusual developments, inspect the evidence and follow what happened next.')
    if mode=='live':
        raw,_=context_prices(mode,snapshot);dax=EMPTY.copy()
        if not raw.empty and cutoff:
            try:dax=B.as_of_history(price_frame(raw.loc[raw.ticker==BENCHMARK].drop(columns='ticker')),cutoff)
            except (KeyError,ValueError,TypeError):pass
        if dax.empty or not cutoff or dax.index[-1]!=B.day(cutoff):
            dax,_=live_history(BENCHMARK,'3mo')
        if dax.empty and cutoff: dax=historical_history(BENCHMARK,cutoff)
    elif cutoff: dax=historical_history(BENCHMARK,cutoff,scenario=reports[0].get('scenario_id') if not snapshot and reports else None)
    else: dax=EMPTY.copy()
    daily=B.daily_change(dax)
    c=st.columns(3)
    c[0].metric('DAX · last close',fmt(dax.close.iloc[-1],decimals=2) if not dax.empty else '—',fmt(daily,'%',signed=True) if daily is not None else None)
    c[1].metric('Monitored companies',len(WATCHLIST))
    c[2].metric('Saved event reports',len(reports))
    c=st.columns(3)
    c[0].metric('News records · 72h',len(articles) if news_at is not None else '—')
    c[1].metric('Daily market anomalies',sum(bool(m.get('triggered')) for m in markets.values()) if markets else '—')
    c[2].metric('Daily AI signals available',sum(r.get('market_status')=='evaluated' for r in snapshot['companies']) if snapshot else '—')
    st.caption('DAX chart last session: '+(str(dax.index[-1].date()) if not dax.empty else 'Unavailable')+' | Daily research cutoff: '+date_label(cutoff))
    if mode=='replay' and reports and snapshot and aware(reports[0].get('as_of'))!=aware(snapshot.get('as_of')):
        st.caption('Saved event reports and the daily model replay have different cutoffs. Each is labelled separately.')
    st.subheader('DAX market trend')
    period=st.radio('Time range',['1 Day','1 Week','1 Month','3 Months'],index=2,horizontal=True,key='range_'+mode)
    if period=='1 Day':
        if mode=='live':
            intra,error=intraday_dax()
            if error: st.caption('Intraday chart unavailable. Daily history is shown instead.'); series_chart(dax.tail(2),height=260)
            else: series_chart(intra,height=260)
        else: st.caption('Replay contains daily bars, not intraday candles.');series_chart(dax.tail(2),height=260)
    else: series_chart(dax.tail({'1 Week':5,'1 Month':22,'3 Months':66}[period]),height=275)
    st.subheader('Market opportunities')
    ranked=sorted(reports,key=lambda r:(number(r.get('opportunity_score')) if number(r.get('opportunity_score')) is not None else -1),reverse=True)
    if ranked: report_table(ranked,limit=5,key='overview')
    elif events:
        st.caption('Daily model opportunities and market anomalies at the selected cutoff; not stored worker events or executed orders.')
        dataframe([{'Company':company(r['ticker']),'Move %':number(r['market'].get('daily_return_pct')),'vs DAX pp':number(r['market'].get('relative_return_pp')),'Anomaly /100':number(r['market'].get('anomaly_score')),'Trigger':', '.join(r['market'].get('triggers',[])) or 'Model signal','Entry':r.get('v2_action') or 'Unavailable','If held':r.get('v2_held_action') or 'Unavailable'} for r in events[:5]])
        selected=st.selectbox('Inspect detected event',events[:5],format_func=lambda r:company(r['ticker']),key='overview_daily')
        st.button('Open research report',on_click=open_company,args=(selected['ticker'],),key='overview_open_daily',type='primary')
    else:
        st.caption('Explore the available daily market evidence for any monitored company.')
        ticker=st.selectbox('Research company',list(WATCHLIST),format_func=company,key='overview_research')
        st.button('Open research report',on_click=open_company,args=(ticker,),key='overview_open_research',type='primary')
    if snapshot:
        st.subheader('Daily AI watchlist')
        model_notice(snapshot,mode)
        candidates=[r for r in snapshot['companies'] if r.get('action')=='BUY']
        if candidates: dataframe([{'Company':company(r['ticker']),'Ticker':r['ticker'],'Signal':'BUY · Investigate','Last close €':number(r.get('price')),'Primary model':r.get('decision_source'),'Reason':r.get('reason')} for r in candidates])
        else: st.caption('No BUY research signals in this snapshot.')
        st.caption('Research signals only. Open Market Scanner for all companies.')
        if candidates:
            chosen=st.selectbox('Inspect AI opportunity',candidates,format_func=lambda r:company(r['ticker']),key='overview_ai_choice')
            st.button('Explain signal',on_click=open_company,args=(chosen['ticker'],),key='overview_ai_open')


def scanner(mode,reports,snapshot,cutoff,markets):
    heading('Market scanner','Monitored companies','Compare prices and daily movements, then inspect available model signals or saved event reports.')
    watch={}
    if mode=='live':
        raw,_=context_prices(mode,snapshot)
        if not raw.empty and cutoff:
            for t,g in raw.groupby('ticker'):
                try:
                    df=B.as_of_history(price_frame(g.drop(columns='ticker')),cutoff)
                    if not df.empty and df.index[-1]==B.day(cutoff):watch[t]={'price':number(df.close.iloc[-1]),'change':B.daily_change(df),'date':str(df.index[-1].date())}
                except (KeyError,ValueError,TypeError):continue
        if not watch and not snapshot:
            with st.spinner('Loading cached market data…'):watch=live_watch()
    elif cutoff:
        for t in [*WATCHLIST,BENCHMARK]:
            df=historical_history(t,cutoff,scenario=reports[0].get('scenario_id') if not snapshot and reports else None)
            if not df.empty: watch[t]={'price':number(df.close.iloc[-1]),'change':B.daily_change(df),'date':str(df.index[-1].date())}
    signals={r['ticker']:r for r in snapshot.get('companies',[])}
    by={}
    for r in reports: by.setdefault(r['ticker'],r)
    dax=watch.get(BENCHMARK,{})
    rows=[]
    for t,name in WATCHLIST.items():
        v=watch.get(t,{}); s=signals.get(t,{}); r=by.get(t,{})
        if number(v.get('price')) is None and number(s.get('price')) is not None:
            saved_at=aware(snapshot.get('as_of'))
            v={'price':s['price'],'date':str(saved_at.tz_convert('Europe/Berlin').date()) if saved_at is not None else None}
        move=number(v.get('change')); dm=number(dax.get('change'))
        rows.append({'Company':name,'Ticker':t,'Close €':v.get('price'),'Day %':move,'vs DAX pp':move-dm if move is not None and dm is not None and v.get('date')==dax.get('date') else None,'Price date':v.get('date'),'AI signal':s.get('action','UNAVAILABLE'),'Opportunity /100':number(r.get('opportunity_score')),'Risk /100':number(B.obj(r.get('news')).get('risk_score')),'Anomaly /100':number(markets.get(t,{}).get('anomaly_score')),'Last report':date_label(r.get('as_of')) if r else None})
    st.caption('Completed daily bars from saved data where available; live provider fallback is cached. AI signals and stored event scores have separate timestamps.')
    model_notice(snapshot,mode)
    a,b,c=st.columns(3)
    query=a.text_input('Search company or ticker',key='scan_search')
    direction=b.selectbox('Price movement',['All','Positive','Negative'],key='scan_direction')
    signal=c.selectbox('AI signal',['All','BUY','HOLD','SELL','UNAVAILABLE'],key='scan_signal')
    rows=[r for r in rows if query.casefold() in (r['Company']+' '+r['Ticker']).casefold() and (signal=='All' or r['AI signal']==signal) and (direction=='All' or (r['Day %'] is not None and (r['Day %']>0 if direction=='Positive' else r['Day %']<0)))]
    dataframe(rows,column_config={'Day %':st.column_config.NumberColumn(format='%+.2f %%'),'vs DAX pp':st.column_config.NumberColumn(format='%+.2f'),'Close €':st.column_config.NumberColumn(format='€ %.2f')})
    ticker=st.selectbox('Inspect company',list(WATCHLIST),format_func=lambda t:f'{WATCHLIST[t]} · {t}',key='scanner_ticker')
    s=signals.get(ticker)
    if s: prediction(s,snapshot)
    else: st.info('Model unavailable for this company and mode.')
    st.button('Open research report',on_click=open_company,args=(ticker,),key='scanner_research',type='primary')
    if ticker in by: st.button('View original event report',on_click=open_report,args=(by[ticker]['report_id'],),key='scanner_report')


@st.cache_data(ttl=60,show_spinner=False)
def selected_metrics():
    path=RUN/'selected_models.csv'
    if not path.is_file(): return pd.DataFrame()
    try: return pd.read_csv(path)
    except (OSError,ValueError): return pd.DataFrame()


def prediction(r,snapshot):
    with st.container(border=True):
        st.subheader('Daily AI assessment')
        a,b=st.columns(2);a.metric('Entry research signal',r.get('action','UNAVAILABLE'));b.metric('Existing position review',r.get('if_held_action') or '—')
        st.write(r.get('reason') or 'No decision explanation stored.')
        st.caption('As of '+date_label(snapshot.get('as_of'))+' · Research only; no orders or portfolio. HOLD may indicate insufficient evidence.')
        signals=r.get('signals',{})
        source_rows=[{'Model':s.title(),'Signal':v.get('signal'),'Direction':v.get('direction_label'),'Status':label(v.get('status'))} for s,v in signals.items()]
        dataframe(source_rows)
        available=[s for s in ('market','news','combined') if B.obj(signals.get(s)).get('forecasts')]
        if not available: st.info('Model unavailable.');return
        a,b=st.columns(2);source=a.selectbox('Model source',available,format_func=str.title,key='pred_source_'+r['ticker']);h=b.selectbox('Horizon (trading days)',list(HORIZONS),key='pred_horizon_'+r['ticker'])
        f=signals[source]['forecasts'].get(str(h),{})
        metrics=selected_metrics(); rows=[]
        for target,column in [('upside_event','upside_probability'),('downside_event','downside_probability')]:
            v=f.get(column,{})
            if not v: continue
            value=number(v.get('value')); skill=number(v.get('validation_skill')); base=number(v.get('base_rate'))
            algo=None
            if {'model_group','horizon','target','algorithm'}.issubset(metrics.columns):
                subset=metrics.loc[(metrics.model_group==source)&(metrics.horizon==h)&(metrics.target==target)]
                if len(subset)==1 and skill is not None and 'validation_skill' in subset:
                    saved_skill=number(subset.iloc[0].validation_skill)
                    if saved_skill is not None and abs(saved_skill-skill)<1e-8: algo=subset.iloc[0].algorithm
            rows.append({'Target':f'{"Up" if target=="upside_event" else "Down"} ≥ {HORIZONS[h]}%','Model score':value*100 if value is not None else None,'Training base rate %':base*100 if base is not None else None,'Validation skill %':skill*100 if skill is not None else None,'Algorithm':algo,'Qualified':bool(v.get('eligible'))})
        dataframe(rows,column_config={'Model score':st.column_config.NumberColumn(format='%.1f'),'Training base rate %':st.column_config.NumberColumn(format='%.1f %%'),'Validation skill %':st.column_config.NumberColumn(format='%+.2f %%')})
        st.caption('Scores are uncalibrated event probabilities shown on a 0–100 scale, not confidence or expected return. Validation skill measures error improvement against a naive baseline. Unqualified models do not determine the decision.')
        if r.get('critical_events'):
            with st.expander('Critical news evidence'):
                for e in r['critical_events']:
                    st.write(f"{e.get('gate','')} · {e.get('title','')}")
                    st.caption(str(e.get('gate_reasons') or 'Quality gate passed'))
                    url=e.get('url')
                    if isinstance(url,str) and not any(ch.isspace() or ch in '<>' for ch in url) and urlparse(url).scheme in ('https','http') and urlparse(url).netloc: st.markdown(f'[Source](<{url}>)')


def news_page(mode,reports,news_at,articles):
    heading('Financial intelligence','News intelligence','Inspect source quality, relevance and economic context. An article is evidence, not an investment instruction.')
    if mode=='replay':
        st.caption('Original report sources for a saved event case, otherwise historical headlines available by the replay cutoff. Archive availability is reconstructed; original versions are not independently verified.')
    else: st.caption('Latest observed news scan: '+date_label(news_at)+' · Recent relevant articles from the existing news database (72 hours).')
    a,b=st.columns(2);t=a.selectbox('Company',['All',*WATCHLIST],format_func=lambda x:x if x=='All' else company(x),key='news_company');q=b.text_input('Search headlines',key='news_text')
    filtered=[r for r in articles if (t=='All' or t in B.seq(r.get('direct_tickers'))) and q.casefold() in str(r.get('title','')).casefold()]
    st.caption(f'{len(filtered)} matching articles')
    if not filtered: st.info('No relevant observed articles in this selection. Missing coverage is not evidence of no news.');return
    limit=st.selectbox('Articles to show',[10,25,50],index=0,key='news_limit')
    for a in filtered[:limit]: show_article(a)


def original_reports_page(mode,reports,snapshot):
    if not reports: return
    a,b,c=st.columns(3);ticker=a.selectbox('Company',['All',*WATCHLIST],format_func=lambda x:x if x=='All' else company(x),key='report_filter_company');min_score=b.slider('Minimum opportunity score',0,100,0,key='report_score');max_risk=c.slider('Maximum risk score',0,100,100,key='report_risk')
    direction=st.radio('Market development',['All','Positive','Negative'],horizontal=True,key='report_move')
    with st.expander('More filters'):
        min_relevance=st.slider('Minimum article relevance (where stored)',0,100,0,key='report_relevance')
    selected_id=st.session_state.get('selected_report')
    def passes(r):
        score=number(r.get('opportunity_score'));risk=number(B.obj(r.get('news')).get('risk_score'));move=number(B.obj(r.get('market')).get('daily_return_pct'))
        relevance=report_row(r)['News relevance']
        return (min_relevance==0 or relevance is not None and relevance>=min_relevance) and (ticker=='All' or r['ticker']==ticker) and (min_score==0 or score is not None and score>=min_score) and (max_risk==100 or risk is not None and risk<=max_risk) and (direction=='All' or move is not None and (move>0 if direction=='Positive' else move<0))
    eligible=[r for r in reports if passes(r)]
    # Navigation from overview explicitly selects an existing event, even if a filter excluded it.
    direct=next((r for r in reports if r['report_id']==selected_id),None)
    if direct and direct not in eligible: eligible.insert(0,direct)
    if not eligible: st.info('No matching reports.');return
    ids=[r['report_id'] for r in eligible]; by=dict(zip(ids,eligible));idx=ids.index(selected_id) if selected_id in ids else 0
    rid=st.selectbox('Report',ids,index=idx,format_func=lambda x:f"{company(by[x]['ticker'])} · {label(by[x].get('assessment'))} · {date_label(by[x]['as_of'])}",key='report_picker_'+str(selected_id))
    try: r=B.report(rid) or by[rid]
    except Exception: r=by[rid]
    m,n=B.obj(r.get('market')),B.obj(r.get('news'))
    st.divider();st.subheader(company(r['ticker'])+' · '+r['ticker'])
    st.caption(f"Original report · {mode.title()} · {date_label(r['as_of'])}")
    if n.get('assessment_method')=='manual_demo_rubric': st.warning('Historical replay: manually assigned illustrative news scores, not an AI-generated news assessment.')
    a,b,c=st.columns(3);a.metric('Assessment',label(r.get('assessment')));b.metric('Opportunity',fmt(r.get('opportunity_score'),'/100',1));c.metric('Risk',fmt(n.get('risk_score'),'/100',1))
    summary_tab,evidence_tab,decision_tab,research_tab=st.tabs(['Event overview','Evidence & scoring','AI & next steps','Research report'])
    with summary_tab:
        st.subheader('What happened?');st.write(n.get('summary') or 'No narrative stored.');text_lines(r.get('reasons'))
        st.subheader('Market reaction');a,b,c=st.columns(3);a.metric('Price at detection',fmt(m.get('price'),' €'));b.metric('Price change',fmt(m.get('daily_return_pct'),'%',signed=True));c.metric('Relative to DAX',fmt(m.get('relative_return_pp'),' pp',signed=True))
        stock=report_history(r,r['ticker']);dax=report_history(r,BENCHMARK);series_chart(stock.tail(66),dax.tail(66),ticker=r['ticker'],normalized=True,mark=r['as_of'],height=285)
        st.caption('Only completed daily bars available before the report cutoff. Intraday report price is displayed separately.')
        with st.expander('Technical indicators'):
            dataframe([{'Indicator':k.replace('_',' ').title(),'Value':v} for k,v in m.items() if isinstance(v,(int,float)) and not isinstance(v,bool) and k not in ('price','daily_return_pct','relative_return_pp')])
        st.subheader('Why it matters');a,b=st.columns(2)
        with a:
            st.markdown('**Opportunities**');text_lines(n.get('opportunities'))
            if not n.get('opportunities'): st.caption('No opportunities documented.')
        with b:
            st.markdown('**Risks**');text_lines(n.get('risks'))
            if not n.get('risks'): st.caption('No risks documented.')
        st.caption('Stored analytical judgments, not verified facts. See the underlying sources.')
    with evidence_tab:
        st.subheader('Explainable scoring')
        factors=r.get('score_breakdown') or {}
        if factors:
            for k,v in factors.items():
                if not isinstance(v,dict): continue
                score=number(v.get('score')); weight=number(v.get('weight')); contrib=number(v.get('contribution'))
                st.write(f"**{k.replace('_',' ').title()}** — {fmt(score,'/100',1)} · Weight {fmt(weight*100 if weight is not None else None,'%',0)} · Contribution {fmt(contrib,decimals=2)}")
                if score is not None and 0<=score<=100: st.progress(score/100)
            st.caption('Actual stored factor scores and weights; not probabilities.')
        else: st.caption('No complete scoring breakdown available.')
        st.subheader('News evidence');articles=B.report_articles(r)
        if not articles: st.caption('No source records stored.')
        for a in articles: show_article(a)
        if mode=='replay': extra=W.archived_news(history_articles(),r['as_of'],hours=90*24)
        else: extra,_=observed_context(r['as_of'])
        extra=W.company_articles(extra,r['ticker'],r['as_of'])
        if extra:
            with st.expander('Additional dated company evidence'):
                st.caption('Supplemental context, not a change to the original assessment.')
                for article in extra[:8]:show_article(article)
    with decision_tab:
        st.subheader('AI prediction')
        match=matching_forecast(snapshot,r)
        if match: prediction(match,snapshot)
        else:
            stored=B.obj(r.get('prediction') or r.get('ml_prediction'))
            if stored.get('trained') is True and stored.get('compatible') is True: st.write(stored.get('direction') or 'Stored model prediction');st.caption(f"Horizon: {stored.get('horizon_days','—')} trading days · Target: {stored.get('threshold_pct','—')}%")
            else: st.info('Model unavailable at this original report timestamp. No later forecast has been attached.')
        st.subheader('Suggested next steps');text_lines(r.get('next_steps'))


    with research_tab:
        try: display_markdown(W.render_research(dict(r,research_articles=extra)),r['ticker'],r['as_of'])
        except Exception as exc: st.warning(f'Research report rendering failed: {exc}')


def display_markdown(text,ticker,cutoff):
    ident=hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]
    st.markdown(text)
    st.download_button('Download research report',text,file_name=f'QuantLab_{ticker}_{str(cutoff)[:10]}.md',mime='text/markdown',key='download_'+ident)
    if os.getenv('GROQ_API_KEY','').strip():
        if st.button('Add AI research interpretation',key='llm_'+ident):
            try:
                from intelligence_engine.llm_research_analyst import enrich_report
                with st.spinner('Analyzing existing report evidence…'):
                    st.session_state['llm_'+ident+'_result']=enrich_report(text)
            except Exception as exc:st.warning(f'Optional AI interpretation unavailable: {exc}')
        if st.session_state.get('llm_'+ident+'_result'):
            with st.expander('AI interpretation · based on original report',expanded=True):
                st.markdown(st.session_state['llm_'+ident+'_result'])
    else: st.caption('Deterministic research report. Optional LLM interpretation requires GROQ_API_KEY on the server.')


def reports_page(mode,reports,snapshot,cutoff,markets,articles):
    heading('Explainable research','Investment research','Read a company research report, inspect the current AI evidence or open the original stored event.')
    types=['Company research']+(['Original event reports'] if reports else [])
    initial=1 if reports and (st.session_state.get('selected_report') or (mode=='replay' and not snapshot and reports[0].get('scenario_id'))) else 0
    k='report_source_'+mode
    if st.session_state.get(k) not in types:st.session_state[k]=types[initial]
    tab=st.radio('Report source',types,horizontal=True,key=k)
    if tab=='Original event reports':
        original_reports_page(mode,reports,snapshot);return
    if st.session_state.get('research_company') not in WATCHLIST:st.session_state['research_company']=next((r['ticker'] for r in snapshot.get('companies',[]) if r.get('action')=='BUY'),next(iter(WATCHLIST)))
    ticker=st.selectbox('Company',list(WATCHLIST),format_func=lambda t:f'{company(t)} · {t}',key='research_company')
    sig=None;stored_text=None
    try:
        sig,stored_text=W.signal_report(ticker,mode,aware(cutoff).tz_convert('Europe/Berlin').date().isoformat() if cutoff else None)
        if sig is not None and (not cutoff or aware(sig.get('signal_at')) is None or aware(sig['signal_at'])>aware(cutoff)): sig,stored_text=None,None
    except Exception as exc:
        st.caption(f'Saved signal service: {exc}')
    try:r=daily_research(ticker,mode,cutoff,snapshot,markets,articles)
    except Exception as exc:
        r=None;st.caption(f'Daily context: {exc}')
    # Actual saved trading signal is rendered using the existing research service.
    if r is None and not stored_text:
        st.info('No complete daily price window for this selection yet. Choose another company/date or update the live data from the sidebar.');return
    options=(['Daily research'] if r else [])+(['Saved strategy research'] if stored_text else [])
    choice=st.radio('Analysis',options,horizontal=True,key='research_variant_'+mode+'_'+ticker+'_'+str(cutoff))
    if choice=='Saved strategy research':
        st.caption('Original persisted strategy signal · '+date_label(sig.get('signal_at'))+' · Separate from daily V2 predictions.')
        display_markdown(stored_text,ticker,sig['signal_at']);return
    m=r['market'];st.caption('Daily research · '+date_label(r['as_of'])+' · Actual market assessment, not a stored worker report.')
    a,b,c=st.columns(3);a.metric('Price',fmt(m.get('price'),' €'));b.metric('vs DAX',fmt(m.get('relative_return_pp'),' pp',signed=True));c.metric('Anomaly',fmt(m.get('anomaly_score'),'/100',1))
    match=matching_forecast(snapshot,r)
    if match:
        st.subheader('AI decision');a,b=st.columns(2);a.metric('Entry signal',match.get('action','UNAVAILABLE'));b.metric('If already held',match.get('if_held_action') or 'UNAVAILABLE');st.write(match.get('reason') or 'No reason stored')
        if match.get('if_held_reason'): st.caption('Position review: '+str(match['if_held_reason']))
        st.caption('Daily V2 research signal. Not an executed investment.')
    if m.get('context_status')=='forecast_only':st.caption('Saved forecast available; full technical market assessment not available for this cutoff.')
    else:st.write('Market triggers: '+(', '.join(m.get('triggers',[])) or 'No market anomaly'))
    stock=report_history(r,ticker);dax=report_history(r,BENCHMARK)
    series_chart(stock.tail(66),dax.tail(66),ticker=ticker,normalized=True,mark=r['as_of'],height=275)
    if match:
        with st.expander('Model evidence and forecast horizons'):prediction(match,snapshot)
    relevant=W.company_articles(r.get('research_articles',[]),ticker,r['as_of'])
    recent=W.company_articles(relevant,ticker,r['as_of'],hours=72)
    st.subheader('News intelligence')
    a,b=st.columns(2);a.metric('News · 72h',len(recent));b.metric('News context · 90d',len(relevant))
    st.caption('Historical headlines reconstructed at the selected cutoff.' if mode=='replay' else 'Observed company news available by the daily model cutoff. Full legacy NewsAssessment is separate.')
    if relevant:
        for article in (recent or relevant)[:5]: show_article(article)
        if not recent: st.caption('No eligible headline in the last 72 hours; older dated headlines are shown as context.')
        if len(relevant)>5:
            with st.expander('More company headlines'):
                shown={x.get('article_id') for x in (recent or relevant)[:5]}
                for article in [x for x in relevant if x.get('article_id') not in shown][:15]:show_article(article)
    else: st.caption('No company-matched evidence available by this cutoff. The model does not receive invented news.')
    if mode=='live':
        latest_at=pd.Timestamp.now(tz='UTC').floor('min')
        latest,err=observed_context(latest_at.isoformat())
        later=[a for a in W.company_articles(latest,ticker,latest_at,hours=72) if aware(a.get('available_at') or a.get('observed_at'))>aware(r['as_of'])]
        if later:
            with st.container(border=True):
                st.subheader('News since the model cutoff')
                st.caption('Newly observed evidence. Not used in the earlier daily AI signal.')
                for article in later[:5]:show_article(article)
        if not relevant and not later:
            if st.button('Refresh observed news',key='report_refresh_news'):
                run_backend('-m','intelligence_engine.news_pipeline')
    try:
        with st.expander('Full research report & download',expanded=True):
            display_markdown(W.render_research(r),ticker,r['as_of'])
    except Exception as exc:st.warning(f'Research report rendering failed: {exc}')


def event_page(mode,reports,events,snapshot):
    heading('Verify the assessment','Event & signal performance','See the original BUY / HOLD / SELL research signals and what the market did afterward. No virtual portfolio or trading execution.')
    saved=B.unique_events(reports)
    # Show the selected day's model opportunities even if stored worker events exist.
    selected=[];seen=set()
    for r in [*events,*saved]:
        key=(r.get('ticker'),B.day(r.get('as_of')))
        if key in seen: continue
        seen.add(key);selected.append(r)
        if len(selected)==3:break
    if not selected:
        st.caption('No recorded market anomaly or actionable model signal at this cutoff. The scanner still shows all available HOLD decisions.')
        st.button('Open Market Scanner',on_click=lambda:st.session_state.update(nav='Market Scanner'),key='event_open_scanner')
        return
    reveal=mode=='live' or st.checkbox('Reveal later prices and returns',key='reveal_replay_outcomes')
    if not reveal: st.caption('The original event cards are visible now. Reveal subsequent prices when ready.')
    for r in selected:
        with st.container(border=True):
            st.subheader(company(r['ticker'])+' · '+r['ticker'])
            kind='Saved event' if r.get('origin')!='daily_research' else 'Daily market anomaly' if r.get('event_kind')=='market_anomaly' else 'Daily model signal'
            st.caption(f"{kind} · {date_label(r['as_of'])}")
            if kind=='Saved event':st.caption('Original assessment: '+label(r.get('assessment')))
            match=matching_forecast(snapshot,r)
            entry=r.get('v2_action') or (match or {}).get('action')
            held=r.get('v2_held_action') or (match or {}).get('if_held_action')
            a,b,c=st.columns(3);a.metric('Entry signal',entry or 'Unavailable');b.metric('If already held',held or 'Unavailable');c.metric('Detection price',fmt(B.obj(r.get('market')).get('price'),' €'))
            reason=r.get('v2_reason') or (match or {}).get('reason')
            if reason: st.write(reason)
            triggers=B.obj(r.get('market')).get('triggers',[])
            if triggers: st.caption('Market triggers: '+', '.join(triggers))
            if kind=='Saved event':st.write(B.obj(r.get('news')).get('summary') or label(r.get('assessment')))
            if reveal:
                stock=report_history(r,r['ticker'],True);dax=report_history(r,BENCHMARK,True)
                try: result=event_performance(r,stock,dax)
                except Exception as exc: result={'error':str(exc)}
                if result.get('error'):st.caption('Outcome not yet available: '+result['error'])
                else:
                    a,b,c=st.columns(3);a.metric('Latest completed close',fmt(result.get('latest'),' €'));b.metric('Return since event',fmt(result.get('return'),'%',signed=True));c.metric('DAX same period',fmt(result.get('benchmark'),'%',signed=True))
                    a,b=st.columns(2);a.metric('After 1 session',fmt(result['r1'],'%',signed=True) if result.get('r1') is not None else result.get('r1_status','Pending'));b.metric('After 3 sessions',fmt(result['r3'],'%',signed=True) if result.get('r3') is not None else result.get('r3_status','Pending'))
                    d=B.day(r['as_of'])
                    if d is not None:
                        chart=B.as_of_history(stock,pd.Timestamp.now(tz='Europe/Berlin'))
                        chart=chart.loc[(chart.index>=d-pd.Timedelta(days=14))&(chart.index<=d+pd.Timedelta(days=45))]
                        series_chart(chart,ticker=r['ticker'],mark=r['as_of'],height=230)
                    st.caption('Market returns from the original detection price, not investment profits. '+result.get('benchmark_note',''))
                    if result.get('direction_correct') is not None:st.caption('Original directional target: '+('Reached' if result['direction_correct'] else 'Not reached'))
            if r.get('origin')=='daily_research':st.button('Open research report',key='event_'+r['report_id'],on_click=open_company,args=(r['ticker'],))
            else:st.button('Open original report',key='event_'+r['report_id'],on_click=open_report,args=(r['report_id'],))


def model_page(mode,snapshot,cutoff):
    heading('AI models','AI predictions','Current or historical signals for the selected session. Fixed training and validation statistics are available under Developer.')
    model_notice(snapshot,mode)
    st.caption('Selected session: '+date_label(cutoff))
    if not snapshot:
        st.info('No compatible forecast for this session. Update live data or select a model replay date.');return
    rows=W.snapshot_signal_rows(snapshot)
    a,b,c,d=st.columns(4)
    for col,action in zip((a,b,c),('BUY','HOLD','SELL')):col.metric(action,sum(x['entry']==action for x in rows))
    d.metric('SELL if held',sum(x['held']=='SELL' for x in rows))
    st.caption('Entry and existing-position review are different contexts. No trades are placed.')
    dataframe([{'Company':company(x['ticker']),'Ticker':x['ticker'],'Entry':x['entry'],'If held':x['held'],'Primary model':x['source'],'Last close €':number(x['price'])} for x in rows])
    available=[r['ticker'] for r in snapshot.get('companies',[]) if r.get('market_status')=='evaluated']
    if available:
        chosen=st.selectbox('Inspect model predictions',available,format_func=company,key='model_company')
        r=next(x for x in snapshot['companies'] if x['ticker']==chosen)
        prediction(r,snapshot)


def dev_page(mode,reports,snapshot,news_at,errors):
    heading('Developer','Developer workspace','Technical diagnostics and research artifacts. No experimental strategy is activated from this interface.')
    t1,t2,t3=st.tabs(['System & data','Model diagnostics','Historical evaluation'])
    with t1:
        dataframe([{'Component':'Reports DB','State':'Available' if Path(DB_PATH).is_file() else 'Missing','Detail':str(DB_PATH.relative_to(ROOT))},{'Component':'News DB','State':'Available' if NEWS_DB.is_file() else 'Missing','Detail':date_label(news_at)},{'Component':'Daily V2 snapshot','State':'Loaded' if snapshot else 'Unavailable','Detail':date_label(snapshot.get('as_of'))},{'Component':'Model artifact','State':'Present (not loaded by UI)' if (RUN/'models.joblib').is_file() else 'Missing','Detail':'data/ml/v2-temporal/models.joblib'},{'Component':'Worker','State':'Heartbeat unavailable','Detail':'Report timestamp is not a successful scan heartbeat.'}])
        for e in errors:
            if e: st.warning(e)
        if st.session_state.get('backend_log'):
            with st.expander('Last backend execution log'):st.code(st.session_state['backend_log'])
        st.code('python -m ml_engine.live_v2 --replay\npython -m ml_engine.live_v2 --refresh-news\npython -m streamlit run dashboard/app.py',language='powershell')
        st.caption('The legacy worker requires a full NewsAssessment; news_evidence supplies partial evidence. Daily company reports use the existing report generator even without a stored worker report. No worker or training is started automatically.')
        if snapshot:
            st.write('News status:',snapshot.get('news_status'));st.write('Critical event mode:',snapshot.get('event_mode'));st.json(snapshot.get('event_diagnostics',{}))
    with t2:
        df=selected_metrics()
        if df.empty: st.info('No selected model metrics file.')
        else: dataframe(df)
        if snapshot:
            ticker=st.selectbox('Decision trace',list(WATCHLIST),format_func=company,key='dev_trace');r=next((r for r in snapshot['companies'] if r['ticker']==ticker),None)
            if r: st.json(r,expanded=False)
    with t3:
        st.caption('Stored exploratory historical backtests; not a live portfolio. Same inspected holdout; raw prices and reconstructed archive limitations.')
        # Show only the implemented reference strategy and risk protection comparison.
        rows=[]
        for path,name in [('backtest','V2 original'),('backtest-adaptive-risk','Risk protection')]:
            p=RUN/path/'summary.json'
            if not p.is_file():continue
            try:
                x=json.loads(p.read_text(encoding='utf-8'))
                for k,v in x.get('strategies',{}).items():
                    if k in ('decision_v2','market_ai','combined_ai','buy_hold','dax'): rows.append({'Run':name,'Strategy':k,'Return %':v.get('return_pct'),'Max drawdown %':v.get('max_drawdown_pct'),'Exposure %':v.get('average_exposure_pct'),'Start':x.get('start'),'End':x.get('end')})
            except (OSError,ValueError,TypeError): continue
        dataframe(rows)
        p=RUN/'backtest-critical-risk'/'summary.json'
        if p.is_file():
            with st.expander('Critical Event Guard research comparison'):
                try: st.json(json.loads(p.read_text(encoding='utf-8')),expanded=False)
                except (OSError,ValueError): st.caption('Invalid saved summary.')


def change_context():
    for key in list(st.session_state.keys()):
        if key=='selected_report' or key.startswith(('report_source_','report_picker_','reveal_replay_','research_variant_','pred_source_','pred_horizon_')):st.session_state.pop(key,None)


with st.sidebar:
    st.markdown('<div class="ql-brand">Quant<span>Lab</span></div><div class="ql-sub">AI-POWERED MARKET INTELLIGENCE</div>',unsafe_allow_html=True)
    st.divider()
    default_mode=1 if (RUN/'forecasts.csv').is_file() and not (RUN/'live.latest.json').is_file() else 0
    mode_label=st.radio('Data mode',['Live','Historical Replay'],index=default_mode,key='mode_selector',on_change=change_context)
    mode='live' if mode_label=='Live' else 'replay'
    replay_date=None;dates_error=None;scenario_report=None
    if mode=='replay':
        dates,dates_error=forecast_dates()
        replay_reports,_=report_store('replay')
        scenario_rows=[r for r in replay_reports if r.get('scenario_id')]
        replay_options=['Model replay']+(['Saved event case'] if scenario_rows else [])
        replay_kind=st.radio('Replay type',replay_options,index=1 if scenario_rows and not dates and not (RUN/'replay.latest.json').is_file() else 0,key='replay_kind',on_change=change_context)
        if replay_kind=='Saved event case':
            scenario_report=st.selectbox('Saved event case',scenario_rows,format_func=lambda r:f"{company(r['ticker'])} · {date_label(r['as_of'])}",key='replay_case',on_change=change_context)
        elif dates:
            # Default to a recent session with >=3 subsequent archived forecast sessions for the demo.
            replay_date=st.selectbox('Replay session',dates,index=min(3,len(dates)-1),format_func=lambda d:aware(d).tz_convert('Europe/Berlin').strftime('%d %b %Y'),key='replay_day',on_change=change_context)
            st.caption('Frozen daily model inputs · reveal later prices separately.')
        else: st.caption('Using the existing saved replay snapshot, if available.')
    else:
        refresh_news=st.checkbox('Refresh news as well',value=True,key='refresh_news_checkbox')
        if st.button('Update live data',type='primary',use_container_width=True):
            run_backend('-m','ml_engine.live_v2',*(['--refresh-news'] if refresh_news else []))
        st.caption('Daily ML uses the latest completed trading session. The button explicitly runs the existing backend once; a new news scan is optional.')
    page=st.radio('Navigation',PAGES,key='nav',label_visibility='collapsed')
    st.divider()
    if st.button('Refresh saved data',use_container_width=True):st.cache_data.clear();st.rerun()
    st.caption('Research only · no orders · saved files checked every 30 seconds.')

# Full app reruns on mode/date/navigation changes. A fragment only watches the files,
# not the page's navigation or cached model state.
def file_version():
    paths=[RUN/'live.latest.json',RUN/'replay.latest.json',RUN/'forecasts.csv',DB_PATH,NEWS_DB,Path(str(DB_PATH)+'-wal'),Path(str(NEWS_DB)+'-wal')]
    result=[]
    for p in paths:
        try:
            v=p.stat();result.append((v.st_mtime_ns,v.st_size))
        except OSError:result.append(None)
    return tuple(result)

st.session_state['_file_version']=file_version()
@st.fragment(run_every='30s')
def watch_files():
    if file_version()!=st.session_state.get('_file_version'):
        st.cache_data.clear();st.rerun(scope='app')
watch_files()

reports,report_error=report_store(mode)
if mode=='replay' and scenario_report:
    reports=[scenario_report];snapshot,snapshot_error={},None
elif mode=='replay' and replay_date:
    snapshot,snapshot_error=replay_at(replay_date)
    # Reports from other historical dates are not attached to this session.
    reports=[r for r in reports if aware(r.get('as_of')) is not None and B.day(r['as_of'])==B.day(replay_date) and aware(r['as_of'])<=aware(replay_date)]
else:snapshot,snapshot_error=snapshot_store(mode)
raw,price_source=context_prices(mode,snapshot)
cutoff=context_cutoff(mode,snapshot,raw)
if mode=='replay' and replay_date:cutoff=replay_date
if mode=='replay' and scenario_report:
    cutoff=scenario_report['as_of'];news_at=aware(cutoff);articles=[dict(a,direct_tickers=[scenario_report['ticker']]) for a in B.report_articles(scenario_report)];news_error=None;price_source='Original stored scenario'
elif mode=='replay' and cutoff:
    archive=history_articles();news_at=aware(cutoff) if archive else None;articles=W.archived_news(archive,cutoff);news_error=None if archive else 'Historical article archive unavailable'
else:news_at,articles,news_error=current_news() if mode=='live' else (None,[],None)
research_articles=[];context_news_error=None
if cutoff and page in ('Overview','Investment Reports','Event Performance'):
    if mode=='replay' and not scenario_report:research_articles=W.archived_news(history_articles(),cutoff,hours=90*24)
    elif mode=='live':research_articles,context_news_error=observed_context(cutoff)
markets,market_errors=daily_markets(mode,cutoff,snapshot.get('price_artifact'))
events=generated_events(mode,cutoff,snapshot,markets,research_articles) if page in ('Overview','Event Performance') and not scenario_report else []
a,b=st.columns([1,2])
a.caption('LIVE MODE · latest saved data' if mode=='live' else 'HISTORICAL REPLAY · frozen evidence')
b.caption('Selected data cutoff: '+date_label(cutoff)+' · '+price_source)
if mode=='live':st.caption('Last successful saved inference: '+date_label(snapshot.get('generated_at'))+' · Latest observed news: '+date_label(news_at))
else:st.caption('Historical model predictions and archived headlines at the selected cutoff. No later information used for assessment.')
if mode=='live' and not snapshot:st.caption('Daily V2 model snapshot not yet generated; available market and news data are still shown. Update live data to run inference.')
if page=='Overview':overview(mode,reports,snapshot,news_at,articles,cutoff,markets,events)
elif page=='Market Scanner':scanner(mode,reports,snapshot,cutoff,markets)
elif page=='News Intelligence':news_page(mode,reports,news_at,articles)
elif page=='Investment Reports':reports_page(mode,reports,snapshot,cutoff,markets,research_articles)
elif page=='Event Performance':event_page(mode,reports,events,snapshot)
elif page=='AI Model Performance':model_page(mode,snapshot,cutoff)
else:dev_page(mode,reports,snapshot,news_at,[report_error,snapshot_error,news_error,context_news_error,dates_error,*[f'{t}: {e}' for t,e in market_errors.items()]])
