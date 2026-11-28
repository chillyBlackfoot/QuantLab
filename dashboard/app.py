"""QuantLab — read-only market intelligence terminal. Run from the project root."""
from pathlib import Path
import sys

from dashboard.automation_status import (
    render_automation_status,
    render_intraday_market,
)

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
from dashboard import simple_view as S

try:
    from intelligence_engine.report_presentation import (
        format_research_report,
        market_metrics_markdown,
    )
except ModuleNotFoundError as exc:
    if exc.name != 'intelligence_engine.report_presentation': raise
    format_research_report = market_metrics_markdown = None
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
.block-container{max-width:1160px;padding-top:2.1rem;padding-bottom:3rem}
[data-testid="stMetric"]{background:#151F30;border:1px solid #263449;border-radius:11px;padding:12px 14px;min-height:78px}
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
        scores=[('Relevance',a.get('relevance_score')),('Economic relevance',a.get('economic_relevance_score',a.get('economic_score'))),('Economic impact',a.get('economic_impact_score')),('Article risk',a.get('risk_score')),('Source',a.get('source_score')),('Temporal',a.get('temporal_score')),('Priority',a.get('priority_score')),('Sentiment',a.get('sentiment_score'))]
        values=['%s: %s'%(k,fmt(v,decimals=1)) for k,v in scores if number(v) is not None]
        if values: st.caption('  ·  '.join(values))
        if a.get('sentiment_status'): st.caption(f"Sentiment status: {a['sentiment_status']}")
        st.caption(f"Verification: {a.get('verification_status') or ('Independently verified' if a.get('independently_verified') is True else 'Not established in stored record')}")
        url=a.get('url') or a.get('source_url')
        if isinstance(url,str) and not any(ch.isspace() or ch in '<>' for ch in url) and urlparse(url).scheme in ('http','https') and urlparse(url).netloc: st.markdown(f'[Original source](<{url}>)')


def model_notice(snapshot, mode):
    if not snapshot: st.info('No saved model signals for this date.');return
    if mode=='live':
        try:
            from ml_engine.live_v2 import latest_cutoff
            if aware(snapshot['as_of']) != aware(latest_cutoff(pd.Timestamp.now(tz='UTC'))): st.warning('Saved signals are out of date. Update live data.')
        except Exception: st.caption('Current-session freshness could not be checked.')
    else: pass


def score_meter(value, title='AI opportunity indicator', *, weak=False):
    if value is None or not 0<=value<=100:
        st.caption('No numerical score available for this signal.')
        return
    color=COLORS['muted'] if weak else S.score_color(value) if title=='AI opportunity indicator' else COLORS['good'] if value>=75 else COLORS['warn'] if value>=50 else COLORS['bad']
    middle='Neutral' if title=='AI opportunity indicator' else 'Monitor'
    st.markdown(f'<div style="margin:10px 0 4px;color:#94A3B8;font-size:13px">{title}</div><div style="font-size:26px;font-weight:700;color:{color}">{(f'{value:.4f}' if round(value,2)==50 and value!=50 else f'{value:.2f}')}<span style="font-size:14px;color:#94A3B8"> / 100</span></div><div style="position:relative;height:12px;border-radius:8px;background:linear-gradient(90deg,#F87171 0%,#FBBF24 50%,#34D399 100%);margin:10px 0"><span style="position:absolute;left:{value}%;top:-4px;transform:translateX(-50%);width:5px;height:20px;background:#F1F5F9;border:1px solid #0B1120;border-radius:3px"></span></div><div style="display:flex;justify-content:space-between;color:#94A3B8;font-size:11px"><span>0 · negative</span><span>{middle}</span><span>100 · positive</span></div>',unsafe_allow_html=True)


def score_note():
    st.caption('AI indicator: strongest available directional evidence, rescaled to 0–100. HOLD is the actual decision. Missing, directionless or conflicting evidence has no score. Small deviations from neutral are weak context, not probabilities or valuations.')


def clean_table(rows):
    df=pd.DataFrame(rows).dropna(axis=1,how='all')
    if df.empty: st.caption('Nothing to display for this selection.');return
    if 'AI score' in df:
        sty=df.style.map(lambda x:f'color: {S.score_color(number(x))}; font-weight: 700' if number(x) is not None else 'color: #94A3B8',subset=['AI score'])
        formats={'AI score':lambda x: f'{x:.4f}' if round(x,2)==50 and x!=50 else f'{x:.2f}','Price (€)':'{:.2f}','Today (%)':'{:+.2f}','Report score':'{:.1f}'}
        sty=sty.format({k:v for k,v in formats.items() if k in df},na_rep='—')
        st.dataframe(sty,hide_index=True,use_container_width=True)
    else: dataframe(df)


def signal_row(t,m,sig):
    return {'Company':company(t),'Price (€)':number(m.get('price')) if number(m.get('price')) is not None else number(sig.get('price')),'Today (%)':number(m.get('daily_return_pct')),'AI score':S.signal_score(sig),'Signal':S.signal_label(sig)}


def choose_company(tickers,key):
    if tickers:
        t=st.selectbox('Choose company',tickers,format_func=company,key=key)
        st.button('View research',key=key+'_open',on_click=open_company,args=(t,),type='primary')


def compact_signal(sig):
    if not sig or sig.get('market_status')!='evaluated':
        st.write('No model signal for this date.');return
    action=sig.get('action');held=sig.get('if_held_action')
    color=COLORS['good'] if action=='BUY' else COLORS['bad'] if action=='SELL' or held=='SELL' else COLORS['warn']
    # Only fixed vocabulary in HTML.
    if action in ('BUY','HOLD','SELL'):
        st.markdown(f'<span style="font-size:22px;font-weight:700;color:{color}">{action}</span>',unsafe_allow_html=True)
    st.write(S.plain_reason(sig))
    if held=='SELL' and action!='SELL': st.warning('Already invested? Review an exit.')
    score_meter(S.signal_score(sig),weak=action=='HOLD');score_note()


def compact_article(a):
    with st.container(border=True):
        st.write(a.get('title') or a.get('headline') or 'Source')
        st.caption(f"{a.get('publisher') or a.get('provider') or a.get('source') or 'Unknown publisher'} · {date_label(a.get('published_at'))}")
        sentiment=number(a.get('sentiment_score'))
        if sentiment is not None and a.get('sentiment_status')=='analyzed':
            st.caption('Sentiment: '+('Positive' if sentiment>0 else 'Negative' if sentiment<0 else 'Neutral'))
        url=a.get('url') or a.get('source_url')
        if isinstance(url,str) and urlparse(url).scheme in ('http','https') and urlparse(url).netloc: st.link_button('Read source',url)


def overview(mode,reports,snapshot,news_at,articles,cutoff,markets,events):
    heading('Market intelligence','Market overview','Find companies worth a closer look.')
    sigs={x['ticker']:x for x in snapshot.get('companies',[])}
    raw,_=context_prices(mode,snapshot);dax=EMPTY.copy()
    if cutoff and not raw.empty:
        try:dax=B.as_of_history(price_frame(raw.loc[raw.ticker==BENCHMARK].drop(columns='ticker')),cutoff)
        except (KeyError,ValueError,TypeError):pass
    if mode=='replay' and reports and not snapshot and reports[0].get('scenario_id'):
        dax=historical_history(BENCHMARK,cutoff,scenario=reports[0]['scenario_id'])
    if mode=='live' and dax.empty:dax,_=live_history(BENCHMARK,'3mo')
    a,b,c=st.columns(3)
    a.metric('DAX',fmt(dax.close.iloc[-1]) if not dax.empty else 'Not available',fmt(B.daily_change(dax),'%',signed=True) if B.daily_change(dax) is not None else None)
    b.metric('Companies monitored',len(WATCHLIST))
    c.metric('BUY signals',sum(x.get('action')=='BUY' for x in sigs.values()) if sigs else 'Not available')
    if not dax.empty:
        st.caption('DAX data through '+str(dax.index[-1].date()))
        period=st.radio('DAX chart',['1 day','1 week','1 month','3 months'],index=2,horizontal=True,key='simple_dax')
        if period=='1 day' and mode=='live':
            intra,_=intraday_dax()
            if not intra.empty:series_chart(intra,height=230)
            else:st.caption('Intraday unavailable; last two daily closes.');series_chart(dax.tail(2),height=230)
        else:
            if period=='1 day':st.caption('Last two completed daily closes.')
            series_chart(dax.tail({'1 day':2,'1 week':5,'1 month':22,'3 months':66}[period]),height=230)
    st.subheader('Top opportunities')
    model_notice(snapshot,mode)
    candidates=sorted([x for x in sigs.values() if x.get('action')=='BUY'],key=lambda x:S.signal_score(x) if S.signal_score(x) is not None else -1,reverse=True)
    if candidates:
        for sig in candidates[:3]:
            t=sig['ticker']
            with st.container(border=True):
                a,b=st.columns([3,2]);a.markdown('**'+company(t)+'**');a.caption(S.plain_reason(sig));b.markdown('**BUY**');
                with b: score_meter(S.signal_score(sig))
                st.button('View research',key='top_'+t,on_click=open_company,args=(t,))
        score_note()
    elif reports:
        r=reports[0];st.write(company(r['ticker'])+' · '+label(r.get('assessment')));st.button('View report',on_click=open_report,args=(r['report_id'],))
    else:st.write('No qualified BUY signal for this date. Explore companies for more context.')
    st.button('See all companies',on_click=lambda:st.session_state.update(nav='Market Scanner'),key='all_companies')


def scanner(mode,reports,snapshot,cutoff,markets):
    heading('Market scanner','Companies','Compare all companies. Select one to understand its signal.')
    sigs={r['ticker']:r for r in snapshot.get('companies',[])}
    rows=[signal_row(t,markets.get(t,{}),sigs.get(t,{})) for t in WATCHLIST]
    scored={r['ticker']:number(r.get('opportunity_score')) for r in reports if aware(r.get('as_of'))==aware(cutoff) and number(r.get('opportunity_score')) is not None}
    if scored:
        for t,row in zip(WATCHLIST,rows):row['Report score']=scored.get(t)
    a,b=st.columns([2,1]);q=a.text_input('Search company');f=b.selectbox('Show',['All','BUY','HOLD','SELL'])
    rows=[r for r in rows if q.casefold() in r['Company'].casefold() and (f=='All' or r['Signal'].startswith(f))]
    rows.sort(key=lambda r:r['AI score'] if r['AI score'] is not None else -1,reverse=True)
    clean_table(rows);score_note();model_notice(snapshot,mode)
    choose_company(list(WATCHLIST),'simple_scan')
    if mode == "live":
        render_intraday_market()


@st.cache_data(ttl=60,show_spinner=False)
def selected_metrics():
    path=RUN/'selected_models.csv'
    if not path.is_file(): return pd.DataFrame()
    try: return pd.read_csv(path)
    except (OSError,ValueError): return pd.DataFrame()


def prediction(r,snapshot):
    compact_signal(r)
    sources=r.get('signals',{})
    with st.expander('Compare the three models',expanded=True):
        for key,name in [('market','Market'),('news','News'),('combined','Combined')]:
            model=sources.get(key) or {}
            value,why=S.model_indicator(model,news_count=r.get('news_count_90d'),name=key)
            with st.container(border=True):
                st.markdown('**'+name+' model · '+label(model.get('signal'))+'**')
                if value is None:
                    st.markdown('<div style="height:10px;border-radius:8px;background:#334155;margin:10px 0"></div>',unsafe_allow_html=True)
                    st.caption('Not enough reliable evidence to assign a directional score.')
                else:
                    score_meter(value,weak=model.get('status')!='evaluated' or model.get('signal')=='HOLD')
                st.caption(why)
                estimates=S.event_estimates(model)
                if estimates:
                    st.caption('20-session target (±10%): '+ ' · '.join(f"{e['direction'].title()} {e['value']:.1%}"+(f" vs {e['base']:.1%} baseline" if e['base'] is not None else '')+(' · weak validation' if not e['quality'] else '') for e in estimates))
    with st.expander('Forecast details'):
        available=[k for k,v in sources.items() if v.get('forecasts')]
        if not available:return
        src=st.selectbox('Model',available,format_func=str.title,key='simple_model_src_'+r['ticker']+'_'+str(snapshot.get('as_of')))
        h=st.selectbox('Trading days',list(HORIZONS),index=2,key='simple_model_h_'+r['ticker'])
        f=sources[src]['forecasts'].get(str(h),{})
        rows=[]
        for col,desc in [('upside_probability','Upward move'),('downside_probability','Downward move')]:
            v=f.get(col,{});n=number(v.get('value'))
            if n is not None:rows.append({'Target':f'{desc} of {HORIZONS[h]}%','Model estimate (%)':n*100,'Validation-qualified':bool(v.get('eligible'))})
        clean_table(rows);st.caption('Uncalibrated model estimates, not guaranteed outcomes.')


def news_page(mode,reports,news_at,articles):
    heading('News intelligence','Latest news','Read the headlines and original sources.')
    st.caption('Historical reconstructed headlines' if mode=='replay' else 'Observed company news · '+date_label(news_at))
    a,b=st.columns(2);t=a.selectbox('Company',['All',*WATCHLIST],format_func=lambda x:x if x=='All' else company(x));q=b.text_input('Search headlines')
    filtered=[r for r in articles if (t=='All' or t in B.seq(r.get('direct_tickers'))) and q.casefold() in str(r.get('title','')).casefold()]
    if not filtered:st.write('No matching news in this time window.');return
    st.caption(f'{len(filtered)} matching records')
    for r in filtered[:15]:compact_article(r)
    if len(filtered)>15:
        with st.expander('More headlines'):
            for r in filtered[15:50]:compact_article(r)


def original_reports_page(mode,reports,snapshot):
    if not reports:return
    by={r['report_id']:r for r in reports};ids=list(by)
    selected=st.session_state.get('selected_report');idx=ids.index(selected) if selected in ids else 0
    rid=st.selectbox('Saved event',ids,index=idx,format_func=lambda x:company(by[x]['ticker'])+' · '+date_label(by[x]['as_of']),key='report_picker_simple_'+str(selected))
    r=by[rid];m=B.obj(r.get('market'));n=B.obj(r.get('news'))
    st.subheader(company(r['ticker']));st.caption(date_label(r['as_of']))
    extra=W.archived_news(history_articles(),r['as_of'],hours=90*24) if mode=='replay' else observed_context(r['as_of'])[0]
    extra=W.company_articles(extra,r['ticker'],r['as_of'])
    try:
        display_markdown(W.render_research(dict(r,research_articles=extra)),r['ticker'],r['as_of'],scope='original_event')
    except Exception as exc:st.warning(f'Research report unavailable: {exc}')
    if n.get('assessment_method')=='manual_demo_rubric':st.caption('Historical example · manually assigned news scores')
    st.write('**Assessment:** '+label(r.get('assessment')))
    if number(r.get('opportunity_score')) is not None:score_meter(number(r['opportunity_score']),'Stored opportunity score')
    if n.get('summary'):st.write(n['summary'])
    if number(m.get('daily_return_pct')) is not None:st.metric('Price movement',fmt(m['daily_return_pct'],'%',signed=True))
    match=matching_forecast(snapshot,r)
    if match:compact_signal(match)
    if n.get('opportunities') or n.get('risks'):
        st.markdown('**Opportunities and risks**');text_lines(n.get('opportunities'));text_lines(n.get('risks'))
    if r.get('next_steps'):st.markdown('**Next steps**');text_lines(r['next_steps'])
    sources=B.report_articles(r) or extra
    if sources:
        st.subheader('News sources')
        for a in sources[:4]:compact_article(a)

def display_markdown(raw_report,ticker,cutoff,scope="report",summary=None):
    ident=hashlib.sha256((scope+raw_report).encode('utf-8')).hexdigest()[:16]
    if os.getenv('GROQ_API_KEY','').strip():
        if st.button('Add AI research interpretation',key='llm_'+ident):
            try:
                from intelligence_engine.llm_research_analyst import enrich_report
                with st.spinner('Analyzing existing report evidence…'):
                    st.session_state['llm_'+ident+'_result']=enrich_report(raw_report)
            except Exception as exc:st.warning(f'Optional AI interpretation unavailable: {exc}')
    canonical=st.session_state.get('llm_'+ident+'_result') or raw_report
    if summary:
        st.markdown(summary)
    if format_research_report is None:
        st.warning('Report presentation module missing. Update intelligence_engine/report_presentation.py from developer-a.')
        st.markdown(canonical)
    else:
        formatted=format_research_report(canonical)
        if summary:
            # Keep canonical evidence and LLM IDs intact. Display the legacy
            # executive summary separately rather than replacing its assessment.
            import re
            legacy=re.search(r'^## Executive Summary\s*\n(.*?)(?=^## |\Z)',formatted,re.M|re.S)
            if legacy:
                with st.expander('Original Opportunity Engine assessment'):
                    st.markdown(legacy.group(1))
                formatted=formatted[:legacy.start()]+formatted[legacy.end():]
            formatted=formatted.replace('Eine statistische ML-Prognose wurde diesem Report nicht übergeben; es wird keine Wahrscheinlichkeit erfunden.', 'The legacy report did not receive a statistical forecast. The separate daily V2 estimates are shown in the Executive Summary above.')
        st.markdown(formatted)
        with st.expander('Detaillierte Marktkennzahlen'):
            st.markdown(market_metrics_markdown(raw_report))
    st.download_button('Download research report',(summary+'\n\n---\n\n'+canonical) if summary else canonical,file_name=f'QuantLab_{ticker}_{str(cutoff)[:10]}.md',mime='text/markdown',key='download_'+ident)


def reports_page(mode,reports,snapshot,cutoff,markets,articles):
    heading('Research','Company report','What is happening, what does the model say, and why?')
    types=['Company research']+(['Original event reports'] if reports else [])
    k='report_source_'+mode
    if st.session_state.get(k) not in types:st.session_state[k]=types[1] if len(types)>1 and not snapshot and mode=='replay' else types[0]
    if len(types)>1 and st.radio('Report type',types,horizontal=True,key=k)=='Original event reports':original_reports_page(mode,reports,snapshot);return
    if st.session_state.get('research_company') not in WATCHLIST:st.session_state['research_company']=next((r['ticker'] for r in snapshot.get('companies',[]) if r.get('action')=='BUY'),next(iter(WATCHLIST)))
    ticker=st.selectbox('Company',list(WATCHLIST),format_func=company,key='research_company')
    try:r=daily_research(ticker,mode,cutoff,snapshot,markets,articles)
    except Exception as exc:st.info('No company data for the selected date. Select another date or update live data.');return
    m=r['market'];match=matching_forecast(snapshot,r)
    st.caption(date_label(r['as_of']))
    if match:
        st.caption('Daily AI signal: '+str(match.get('action','UNAVAILABLE'))+' · the report’s original Opportunity Engine assessment is separate.')
    try:
        display_markdown(W.render_research(r),ticker,r['as_of'],summary=S.research_summary(r,match))
    except Exception as exc:st.warning(f'Research report unavailable: {exc}')
    st.divider()
    st.subheader('Decision at a glance')
    if match:compact_signal(match)
    else:st.write('No model signal for this date.')
    if match and match.get('action')=='BUY':st.write('**Next step:** Investigate the company before making an investment decision.')
    elif match and (match.get('action')=='SELL' or match.get('if_held_action')=='SELL'):st.write('**Next step:** Review downside risks and any existing exposure.')
    else:st.write('**Next step:** Monitor and wait for clearer evidence.')
    if number(r.get('opportunity_score')) is not None:score_meter(number(r['opportunity_score']),'Stored opportunity score')
    values=[('Share price',m.get('price'),' €'),('Daily movement',m.get('daily_return_pct'),'%'),('vs DAX',m.get('relative_return_pp'),' pp')]
    visible=[v for v in values if number(v[1]) is not None]
    if visible:
        for col,(name,v,unit) in zip(st.columns(len(visible)),visible):col.metric(name,fmt(v,unit,signed=name!='Share price'))
    if m.get('triggered'):st.write('Unusual movement detected. '+', '.join(x.replace('_',' ').title() for x in m.get('triggers',[])))
    st.subheader('Relevant news')
    relevant=W.company_articles(r.get('research_articles',[]),ticker,r['as_of'])
    recent=W.company_articles(relevant,ticker,r['as_of'],hours=72)
    if relevant:
        if not recent:st.caption('Older context · no matching headlines in the last 72 hours.')
        for a in (recent or relevant)[:3]:compact_article(a)
        with st.expander('More news and source scores'):
            for a in relevant[:15]:show_article(a)
    else:st.caption('No matching news available at this cutoff.')
    if mode=='live':
        now=pd.Timestamp.now(tz='UTC').floor('min');latest,_=observed_context(now.isoformat());later=[a for a in W.company_articles(latest,ticker,now,hours=72) if aware(a.get('available_at') or a.get('observed_at'))>aware(r['as_of'])]
        if later:
            st.markdown('**New since the signal**');st.caption('Not used in the earlier decision.')
            for a in later[:3]:compact_article(a)
    with st.expander('Price chart and model details'):
        series_chart(report_history(r,ticker).tail(22),ticker=ticker,height=230)
        if match:prediction(match,snapshot)
    # Only offer the separate legacy strategy report if a matching stored signal exists.
    try:
        sig,text=W.signal_report(ticker,mode,aware(cutoff).tz_convert('Europe/Berlin').date().isoformat() if cutoff else None)
        if sig and text and aware(sig.get('signal_at')) is not None and aware(sig['signal_at'])<=aware(cutoff):
            with st.expander('Original saved strategy research'):
                st.caption('Original persisted legacy strategy assessment, separate from daily V2.')
                display_markdown(text,ticker,sig['signal_at'],scope='saved_signal')
    except Exception:
        pass

@st.cache_data(ttl=180,show_spinner=False)
def replay_exit_review(ticker,rows,stock,policy):
    from dashboard.exit_review import replay_exit
    return replay_exit(RUN,ticker,rows,stock,history_articles(),policy=policy)


def event_page(mode,reports,events,snapshot):
    heading('Results','Did the signal work?','See what happened after a previous signal. These are stock returns, not trading profits.')
    selected=[];seen=set()
    for r in [*events,*B.unique_events(reports)]:
        key=(r.get('ticker'),B.day(r.get('as_of')))
        if key not in seen:seen.add(key);selected.append(r)
        if len(selected)==3:break
    if not selected:st.write('No actionable signal or stored event on this date. Select another replay day.');return
    r=st.selectbox('Event to review',selected,format_func=lambda r:company(r['ticker'])+' · '+str(r.get('v2_action') or r.get('assessment') or 'Event'),key='simple_event')
    match=matching_forecast(snapshot,r) or {};action=r.get('v2_action') or match.get('action');held=r.get('v2_held_action') or match.get('if_held_action');reference=number(B.obj(r.get('market')).get('price'))
    st.subheader(company(r['ticker']));st.caption('Signal on '+date_label(r['as_of']))
    if action:st.write('**Original signal: '+action+'**'+(' · Review exit if already invested' if held=='SELL' and action!='SELL' else ''))
    else:st.write('**Original assessment: '+label(r.get('assessment'))+'**')
    if reference is not None:st.caption('Price at detection: '+fmt(reference,' €'))
    if mode=='replay' and not st.checkbox('Reveal what happened next',key='reveal_replay_outcomes'):return
    horizon=st.radio('Time after signal',[3,20,60],format_func=lambda h:f'{h} trading days',horizontal=True,key='simple_event_horizon')
    policy='risk'
    if mode=='replay' and action=='BUY' and r.get('origin')=='daily_research':
        policy=st.radio('Exit review',['renewal','risk','trailing','adaptive'],format_func=lambda x:{'renewal':'Thesis review','risk':'Risk limit','trailing':'Profit protection','adaptive':'Combined safeguards'}[x],horizontal=True,key='simple_event_exit_policy')
        st.caption({'renewal':'Reassess at the original forecast horizon; exit if positive evidence does not renew within five sessions. No fixed loss cap in this policy.','risk':'Existing SELL signals or the 25% close-based loss limit.','trailing':'Protect gains using the existing confirmed trailing stop.','adaptive':'Combines risk limit, trailing stop and thesis renewal.'}[policy])
    stock=report_history(r,r['ticker'],True);dax=report_history(r,BENCHMARK,True)
    try:rows,status=S.outcome_path(r,stock,dax,horizon=horizon)
    except Exception as exc:rows,status=[],str(exc)
    if len(rows)<2:st.caption('No completed follow-up session with available prices. '+status)
    else:
        last=rows[-1];cols=st.columns(2 if last['dax'] is not None else 1)
        cols[0].metric(f'Stock after {last["day"]} trading day(s)',fmt(last['stock'],'%',signed=True))
        if last['dax'] is not None:cols[1].metric('DAX · same period',fmt(last['dax'],'%',signed=True))
        st.caption(f"{rows[0]['date']} → {last['date']} · Share price: {fmt(reference,' €')} → {fmt(last['price'],' €')} · {status}")
        fig=go.Figure();x=[q['day'] for q in rows];dates=[q['date'] for q in rows]
        fig.add_scatter(x=x,y=[q['stock'] for q in rows],customdata=dates,name=company(r['ticker']),mode='lines+markers',line=dict(color=COLORS['accent'],width=3),hovertemplate='%{customdata}<br>Stock: %{y:+.2f}%<extra></extra>')
        if all(q['dax'] is not None for q in rows):fig.add_scatter(x=x,y=[q['dax'] for q in rows],customdata=dates,name='DAX',mode='lines',line=dict(color=COLORS['muted'],dash='dot'),hovertemplate='%{customdata}<br>DAX: %{y:+.2f}%<extra></extra>')
        fig.add_hline(y=0,line_dash='dash',line_color=COLORS['muted']);fig.update_xaxes(title='Trading days after signal',tickvals=x if len(x)<=5 else None,ticktext=['Signal' if d==0 else str(d) for d in x] if len(x)<=5 else None);fig.update_yaxes(title='Change since signal')
        exit_signal=None;exit_status=None
        if action=='BUY' and r.get('origin')=='daily_research':
            if mode=='replay':
                try:exit_signal,exit_status=replay_exit_review(r['ticker'],rows,stock,policy)
                except Exception as exc:exit_status=f'Exit review unavailable: {exc}'
            else:exit_status='Live daily forecast history is not saved; historical exit review is unavailable.'
        if exit_signal:
            fig.add_scatter(x=[exit_signal['day']],y=[exit_signal['stock']],customdata=[exit_signal['date']],name='SELL signal',mode='markers+text',marker=dict(color=COLORS['bad'],size=13,symbol='triangle-down'),text=['SELL'],textposition='top center',textfont=dict(color=COLORS['bad']),hovertemplate='%{customdata}<br>SELL signal · %{y:+.2f}%<extra></extra>')
        plot(fig,height=290,percent=True)
        if exit_signal:
            st.markdown('**SELL signal on '+exit_signal['date']+' · '+fmt(exit_signal['price'],' €')+'**')
            st.write(str(exit_signal['reason']))
            if exit_signal.get('rule')=='confirmed_trailing_stop' and exit_signal.get('stop') is not None:
                st.caption(f"Peak {fmt(exit_signal.get('peak'),' €')} · Trailing stop {fmt(exit_signal['stop'],' €')} · {exit_signal.get('streak')} consecutive closes at/below stop.")
            if exit_signal.get('rule')=='thesis_expired_without_renewal':
                st.caption(f"Thesis renewed {exit_signal.get('renewals',0)} time(s); last forecast horizon ended on session {exit_signal.get('expires_index')}.")
            if exit_signal.get('entry_price') and exit_signal.get('price'):
                st.caption('Price change from hypothetical next-open entry to SELL signal close: '+fmt((exit_signal['price']/exit_signal['entry_price']-1)*100,'%',signed=True)+'. Not an executed return.')
            st.caption('Signal at the close, not an executed sale. The chart continues to show market performance after the exit.')
            if exit_status and 'archive unavailable' in exit_status:st.caption(exit_status)
        elif exit_status:st.caption(exit_status)
        if mode=='replay' and action=='BUY' and r.get('origin')=='daily_research':
            st.caption('Existing V2 + Critical Event Guard · '+({'risk':'risk-limit policy','trailing':'profit-protection policy','renewal':'thesis-renewal policy','adaptive':'combined adaptive policy'}[policy])+' · hypothetical next-session opening entry. Historical review only.')
        st.caption('0% = price when signal appeared. Above zero: price rose. Below zero: price fell. Direction alone does not prove the forecast target was reached.')
        if action=='BUY':st.write('**Market direction:** '+('Rose after the BUY signal.' if last['stock']>0 else 'Fell after the BUY signal.' if last['stock']<0 else 'Unchanged.'))
        elif action=='SELL' or held=='SELL':st.write('**Market direction:** '+('Fell after the exit signal.' if last['stock']<0 else 'Rose after the exit signal.' if last['stock']>0 else 'Unchanged.'))
    if r.get('origin')=='daily_research':st.button('View research',on_click=open_company,args=(r['ticker'],),key='simple_event_report')
    else:st.button('View original report',on_click=open_report,args=(r['report_id'],),key='simple_event_report')


def model_page(mode,snapshot,cutoff):
    heading('AI predictions','What the AI sees','Explore the three models for the selected date.')
    model_notice(snapshot,mode)
    available=[r for r in snapshot.get('companies',[]) if r.get('market_status')=='evaluated']
    if not available:st.write('No saved forecasts for this date.');return
    t=st.selectbox('Company',[r['ticker'] for r in available],format_func=company,key='model_company')
    r=next(x for x in available if x['ticker']==t)
    prediction(r,snapshot)
    st.caption('Technical model validation is available in Developer.')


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
        if key=='selected_report' or key.startswith(('report_source_','report_picker_','reveal_replay_','research_variant_','pred_source_','pred_horizon_','simple_event','report_picker_simple','simple_model_src_','simple_model_h_')):st.session_state.pop(key,None)


with st.sidebar:
    st.markdown('<div class="ql-brand">Quant<span>Lab</span></div><div class="ql-sub">AI-POWERED MARKET INTELLIGENCE</div>', unsafe_allow_html=True)
    st.divider()

    default_mode = 1 if (RUN/'forecasts.csv').is_file() and not (RUN/'live.latest.json').is_file() else 0

    mode_label = st.radio(
        'Data mode',
        ['Live', 'Historical Replay'],
        index=default_mode,
        key='mode_selector',
        on_change=change_context
    )

    mode = 'live' if mode_label == 'Live' else 'replay'

    # NEW: Automation status
    if mode == "live":
        render_automation_status()

    replay_date = None
    dates_error = None
    scenario_report = None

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
        st.caption('Updates the latest completed market session.')
    page=st.radio('Navigation',PAGES,key='nav',label_visibility='collapsed',format_func=lambda x:{'Market Scanner':'Companies','News Intelligence':'News','Investment Reports':'Reports','Event Performance':'Results','AI Model Performance':'AI predictions'}.get(x,x))
    st.divider()
    if st.button('Refresh saved data',use_container_width=True):st.cache_data.clear();st.rerun()
    st.caption('Research only · no trades executed.')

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
if cutoff and page in ('Investment Reports','Event Performance'):
    if mode=='replay' and not scenario_report:research_articles=W.archived_news(history_articles(),cutoff,hours=90*24)
    elif mode=='live':research_articles,context_news_error=observed_context(cutoff)
markets,market_errors=daily_markets(mode,cutoff,snapshot.get('price_artifact')) if page in ('Overview','Market Scanner','Investment Reports','Event Performance','Developer') else ({},{})
events=generated_events(mode,cutoff,snapshot,markets,research_articles) if page=='Event Performance' and not scenario_report else []
st.caption(('LIVE' if mode=='live' else 'REPLAY')+' · '+date_label(cutoff))
if mode=='live' and not snapshot:st.caption('Daily V2 model snapshot not yet generated; available market and news data are still shown. Update live data to run inference.')
if page=='Overview':overview(mode,reports,snapshot,news_at,articles,cutoff,markets,events)
elif page=='Market Scanner':scanner(mode,reports,snapshot,cutoff,markets)
elif page=='News Intelligence':news_page(mode,reports,news_at,articles)
elif page=='Investment Reports':reports_page(mode,reports,snapshot,cutoff,markets,research_articles)
elif page=='Event Performance':event_page(mode,reports,events,snapshot)
elif page=='AI Model Performance':model_page(mode,snapshot,cutoff)
else:dev_page(mode,reports,snapshot,news_at,[report_error,snapshot_error,news_error,context_news_error,dates_error,*[f'{t}: {e}' for t,e in market_errors.items()]])
