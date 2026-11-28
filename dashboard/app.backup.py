"""QuantLab — read-only market intelligence terminal. Run from the project root."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import json
from urllib.parse import urlparse
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dashboard import backend as B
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
    frame, _ = live_history(ticker, '2y')
    return frame if outcome else B.as_of_history(frame, r['as_of'])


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
    st.session_state['nav'] = 'Investment Reports'
    st.session_state['_navigate_report'] = True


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
        if isinstance(url,str) and urlparse(url).scheme in ('http','https') and urlparse(url).netloc: st.link_button('Original source',url)


def model_notice(snapshot, mode):
    if not snapshot: st.info('Model unavailable — no compatible saved daily V2 snapshot.');return
    if mode=='live':
        try:
            from ml_engine.live_v2 import latest_cutoff
            if aware(snapshot['as_of']) != aware(latest_cutoff(pd.Timestamp.now(tz='UTC'))): st.warning('Daily model snapshot is stale. These are saved research signals, not current recommendations.')
        except Exception: st.caption('Current-session freshness could not be checked.')
    else: st.caption('Historical model snapshot. Not a current forecast.')


def overview(mode, reports, snapshot, news_at, articles):
    heading('Market intelligence','Market overview','Detect unusual developments, inspect the evidence and follow what happened next.')
    cutoff=snapshot.get('as_of') or (reports[0].get('as_of') if reports else None)
    if mode=='live': dax,_=live_history(BENCHMARK,'3mo')
    elif cutoff: dax=historical_history(BENCHMARK,cutoff,scenario=reports[0].get('scenario_id') if not snapshot and reports else None)
    else: dax=EMPTY.copy()
    daily=B.daily_change(dax)
    c=st.columns(3)
    c[0].metric('DAX · last close',fmt(dax.close.iloc[-1],decimals=2) if not dax.empty else '—',fmt(daily,'%',signed=True) if daily is not None else None)
    c[1].metric('Monitored companies',len(WATCHLIST))
    c[2].metric('Investment reports',len(reports))
    c=st.columns(3)
    c[0].metric('Observed relevant news · 72h',len(articles) if mode=='live' and news_at is not None else '—')
    c[1].metric('Unique detected events',len(B.unique_events(reports)))
    c[2].metric('Daily AI signals available',sum(r.get('market_status')=='evaluated' for r in snapshot['companies']) if snapshot else '—')
    st.caption('Daily market data: '+(str(dax.index[-1].date()) if not dax.empty else 'Unavailable')+' | Reports: '+mode.title())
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
    report_table(ranked,limit=5,key='overview')
    if snapshot:
        st.subheader('Daily AI watchlist')
        model_notice(snapshot,mode)
        candidates=[r for r in snapshot['companies'] if r.get('action')=='BUY']
        if candidates: dataframe([{'Company':company(r['ticker']),'Ticker':r['ticker'],'Signal':'BUY · Investigate','Last close €':number(r.get('price')),'Primary model':r.get('decision_source'),'Reason':r.get('reason')} for r in candidates])
        else: st.caption('No BUY research signals in this snapshot.')
        st.caption('Research signals only. Open Market Scanner for all companies.')


def scanner(mode,reports,snapshot):
    heading('Market scanner','Monitored companies','Compare prices and daily movements, then inspect available model signals or saved event reports.')
    if mode=='live':
        with st.spinner('Loading cached market data…'): watch=live_watch()
    else:
        cutoff=snapshot.get('as_of') or (reports[0].get('as_of') if reports else None)
        watch={}
        if cutoff:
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
        rows.append({'Company':name,'Ticker':t,'Close €':v.get('price'),'Day %':move,'vs DAX pp':move-dm if move is not None and dm is not None and v.get('date')==dax.get('date') else None,'Price date':v.get('date'),'AI signal':s.get('action','UNAVAILABLE'),'Opportunity /100':number(r.get('opportunity_score')),'Risk /100':number(B.obj(r.get('news')).get('risk_score')),'Last report':date_label(r.get('as_of')) if r else None})
    st.caption('Prices are completed daily bars; provider quotes are cached for up to 10 minutes in the scanner. AI signals and stored report scores have separate timestamps; report scores describe the last saved event, not today’s market.')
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
    if ticker in by: st.button('View latest investment report',on_click=open_report,args=(by[ticker]['report_id'],),key='scanner_report',type='primary')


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
        source_rows=[{'Model':s.title(),'Signal':v.get('direction_label'),'Status':label(v.get('status'))} for s,v in signals.items()]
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
                    if isinstance(url,str) and urlparse(url).scheme in ('https','http') and urlparse(url).netloc: st.link_button('Source',url)


def news_page(mode,reports,news_at,articles):
    heading('Financial intelligence','News intelligence','Inspect source quality, relevance and economic context. An article is evidence, not an investment instruction.')
    if mode=='replay':
        if not reports: st.info('No archived event reports in the database.');return
        report=st.selectbox('Historical event',reports,format_func=lambda r:f"{company(r['ticker'])} · {date_label(r['as_of'])}",key='news_replay')
        articles=B.report_articles(report)
        st.caption('Only evidence stored in the original historical report is displayed.')
    else: st.caption('Latest observed news scan: '+date_label(news_at)+' · Recent relevant articles from the existing news database (72 hours).')
    a,b=st.columns(2);t=a.selectbox('Company',['All',*WATCHLIST],format_func=lambda x:x if x=='All' else company(x),key='news_company');q=b.text_input('Search headlines',key='news_text')
    filtered=[r for r in articles if (t=='All' or t in B.seq(r.get('direct_tickers')) or (mode=='replay' and report['ticker']==t)) and q.casefold() in str(r.get('title','')).casefold()]
    st.caption(f'{len(filtered)} matching articles')
    if not filtered: st.info('No relevant observed articles in this selection. Missing coverage is not evidence of no news.');return
    limit=st.selectbox('Articles to show',[10,25,50],index=0,key='news_limit')
    for a in filtered[:limit]: show_article(a)


def reports_page(mode,reports,snapshot):
    heading('Explainable research','Investment reports','Understand the event, review the original market and news assessment, and inspect the suggested research steps.')
    if not reports: st.info('No actual investment reports saved in this mode. Start the existing report worker with a real news analyzer or generate the existing historical replay.');return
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
    summary_tab,evidence_tab,decision_tab=st.tabs(['Event overview','Evidence & scoring','AI & next steps'])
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
    with decision_tab:
        st.subheader('AI prediction')
        match=matching_forecast(snapshot,r)
        if match: prediction(match,snapshot)
        else:
            stored=B.obj(r.get('prediction') or r.get('ml_prediction'))
            if stored.get('trained') is True and stored.get('compatible') is True: st.write(stored.get('direction') or 'Stored model prediction');st.caption(f"Horizon: {stored.get('horizon_days','—')} trading days · Target: {stored.get('threshold_pct','—')}%")
            else: st.info('Model unavailable at this original report timestamp. No later forecast has been attached.')
        st.subheader('Suggested next steps');text_lines(r.get('next_steps'))


def event_page(mode,reports):
    heading('Verify outcomes','Event performance','Follow the latest three distinct market events. Returns describe market movements, never realized user profits.')
    events=B.unique_events(reports)[:3]
    if not events: st.info('No detected events to track in this mode. The tracker uses saved event reports, not simulated trades or BUY signals.');return
    for r in events:
        with st.container(border=True):
            st.subheader(company(r['ticker'])+' · '+r['ticker']);st.caption(f"Detected {date_label(r['as_of'])} · Original assessment: {label(r.get('assessment'))}")
            st.write(B.obj(r.get('news')).get('summary') or 'No event description stored.')
            stock=report_history(r,r['ticker'],True);dax=report_history(r,BENCHMARK,True)
            try: p=event_performance(r,stock,dax)
            except Exception as exc: st.info(f'Outcome unavailable: {exc}');continue
            if p.get('error'): st.info(p['error']);continue
            a,b,c=st.columns(3);a.metric('Reference price',fmt(p['reference'],' €'));b.metric('Latest completed close',fmt(p.get('latest'),' €'));c.metric('Return since detection',fmt(p.get('return'),'%',signed=True))
            a,b,c=st.columns(3);a.metric('After 1 trading day',fmt(p.get('r1'),'%',signed=True) if p.get('r1') is not None else p['r1_status']);b.metric('After 3 trading days',fmt(p.get('r3'),'%',signed=True) if p.get('r3') is not None else p['r3_status']);c.metric('DAX same period',fmt(p.get('benchmark'),'%',signed=True))
            direction=p.get('direction_correct');st.caption('Directional target: '+('Reached' if direction is True else 'Not reached' if direction is False else 'Not evaluable / pending')+' · '+p.get('benchmark_note',''))
            if p.get('latest_date') is not None: st.caption('Last evaluation date: '+str(p['latest_date'].date()))
            d=B.day(r['as_of']); end=B.day(pd.Timestamp.now(tz='Europe/Berlin'))
            if d is not None:
                plot_frame=B.as_of_history(stock,pd.Timestamp.now(tz='Europe/Berlin'))
                plot_frame=plot_frame.loc[(plot_frame.index>=d-pd.Timedelta(days=14))&(plot_frame.index<=end)]
                series_chart(plot_frame,ticker=r['ticker'],mark=r['as_of'],height=250)
                st.caption('Dotted line = detection date (daily resolution). Post-event prices are shown only in this evaluation view.')
            st.button('Original report',key='event_'+r['report_id'],on_click=open_report,args=(r['report_id'],))


def model_page():
    heading('Validation','AI model performance','Measured predictive quality from the trained V2 models. Research results are not proof of trading performance.')
    df=selected_metrics();required={'model_group','validation_skill','test_skill','target','horizon','algorithm'}
    if df.empty or not required.issubset(df.columns): st.info('Compatible V2 validation results unavailable.');return
    for cols in ('validation_skill','test_skill'): df[cols]=pd.to_numeric(df[cols],errors='coerce')
    a,b,c=st.columns(3)
    for col,source in zip((a,b,c),('market','news','combined')):
        d=df[df.model_group==source];col.metric(source.title()+' ML',f'{int((d.test_skill>0).sum())}/{len(d)}',help='Selected targets with positive held-out test skill')
    st.caption('Positive test skill means lower prediction error than the corresponding naive baseline. Market and news-window results use different sample scopes.')
    h=st.selectbox('Horizon (trading days)',list(HORIZONS),key='metrics_h');d=df[(df.horizon==h)&df.model_group.isin(['market','news','combined'])&df.target.isin(['upside_event','downside_event'])]
    fig=go.Figure()
    for target,color in [('upside_event',COLORS['accent']),('downside_event',COLORS['secondary'])]:
        sub=d[d.target==target];fig.add_bar(x=sub.model_group.str.title(),y=sub.test_skill*100,name=target.replace('_event','').title(),marker_color=color)
    fig.update_layout(barmode='group');plot(fig,height=280,percent=True)
    dataframe(d[['model_group','target','algorithm','validation_skill','test_skill','test_roc_auc']].copy() if 'test_roc_auc' in d else d[['model_group','target','algorithm','validation_skill','test_skill']]);st.caption('Skill columns in the table are fractions (0.05 = 5% improvement). Full technical results are in Developer.')


def dev_page(mode,reports,snapshot,news_at,errors):
    heading('Developer','Developer workspace','Technical diagnostics and research artifacts. No experimental strategy is activated from this interface.')
    t1,t2,t3=st.tabs(['System & data','Model diagnostics','Historical evaluation'])
    with t1:
        dataframe([{'Component':'Reports DB','State':'Available' if Path(DB_PATH).is_file() else 'Missing','Detail':str(DB_PATH.relative_to(ROOT))},{'Component':'News DB','State':'Available' if NEWS_DB.is_file() else 'Missing','Detail':date_label(news_at)},{'Component':'Daily V2 snapshot','State':'Loaded' if snapshot else 'Unavailable','Detail':date_label(snapshot.get('as_of'))},{'Component':'Model artifact','State':'Present (not loaded by UI)' if (RUN/'models.joblib').is_file() else 'Missing','Detail':'data/ml/v2-temporal/models.joblib'},{'Component':'Worker','State':'Heartbeat unavailable','Detail':'Report timestamp is not a successful scan heartbeat.'}])
        for e in errors:
            if e: st.warning(e)
        st.code('python -m ml_engine.live_v2 --replay\npython -m ml_engine.live_v2 --refresh-news\npython -m streamlit run dashboard/app.py',language='powershell')
        st.caption('Run the worker independently with your existing real-news adapter. The dashboard never starts, restarts or retrains backend components.')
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


with st.sidebar:
    st.markdown('<div class="ql-brand">Quant<span>Lab</span></div><div class="ql-sub">AI-POWERED MARKET INTELLIGENCE</div>',unsafe_allow_html=True)
    st.divider()
    default_mode=1 if (RUN/'replay.latest.json').is_file() and not (RUN/'live.latest.json').is_file() else 0
    mode_label=st.radio('Data mode',['Live','Historical Replay'],index=default_mode,key='mode_selector')
    mode='live' if mode_label=='Live' else 'replay'
    page=st.radio('Navigation',PAGES,key='nav',label_visibility='collapsed')
    st.divider()
    if st.button('Refresh saved data',use_container_width=True): st.cache_data.clear();st.rerun()
    st.caption('Read-only research · no execution\n\nSaved data refreshes every 30 seconds while the page is open.')


@st.fragment(run_every='30s')
def render():
    if st.session_state.pop('_navigate_report',False):
        st.rerun(scope='app')
    reports,report_error=report_store(mode);snapshot,snapshot_error=snapshot_store(mode)
    news_at,articles,news_error=current_news() if mode=='live' else (None,[],None)
    a,b=st.columns([1,2])
    a.caption('LIVE MODE · latest available saved data' if mode=='live' else 'HISTORICAL REPLAY · frozen evidence')
    b.caption('System data: '+('Available' if snapshot or reports else 'Awaiting backend output')+' | Model cutoff: '+date_label(snapshot.get('as_of')))
    st.caption(('Latest saved daily market run: ' if mode=='live' else 'Replay generated: ')+date_label(snapshot.get('generated_at'))+' · Latest saved news scan: '+date_label(news_at)+' · Latest event report: '+date_label(reports[0].get('as_of') if reports else None))
    if report_error: st.caption('Report store: '+report_error)
    if mode=='live' and news_error: st.caption('News store: '+news_error)
    if page=='Overview': overview(mode,reports,snapshot,news_at,articles)
    elif page=='Market Scanner': scanner(mode,reports,snapshot)
    elif page=='News Intelligence': news_page(mode,reports,news_at,articles)
    elif page=='Investment Reports': reports_page(mode,reports,snapshot)
    elif page=='Event Performance': event_page(mode,reports)
    elif page=='AI Model Performance': model_page()
    else: dev_page(mode,reports,snapshot,news_at,[report_error,snapshot_error,news_error])

render()
