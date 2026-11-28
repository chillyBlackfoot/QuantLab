from __future__ import annotations

import html
import sys
from pathlib import Path
from urllib.parse import urlparse

# Supports `python -m streamlit run dashboard/app.py` from repository root.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dashboard import backend as B

st.set_page_config(page_title='QuantLab | Market Intelligence', page_icon='📈', layout='wide', initial_sidebar_state='expanded')

C = dict(bg='#0B1120', card='#151F30', border='#263449', text='#F1F5F9', muted='#94A3B8', cyan='#38BDF8', violet='#818CF8', green='#34D399', red='#F87171', amber='#FBBF24')
PAGES = ['Overview', 'Market Scanner', 'News Intelligence', 'Investment Reports', 'Event Performance', 'Historical Strategy', 'AI Model Performance']

st.markdown('''<style>
.stApp {background:#0B1120; color:#F1F5F9;}
[data-testid="stSidebar"] {background:#0F172A; border-right:1px solid #263449;}
[data-testid="stHeader"] {background:rgba(11,17,32,.88);}
.block-container {max-width:1600px;padding-top:2rem;padding-bottom:3rem;}
[data-testid="stMetric"] {background:#151F30;border:1px solid #263449;border-radius:12px;padding:14px;min-height:115px;}
[data-testid="stMetricLabel"] {color:#94A3B8;font-size:12px;}
[data-testid="stMetricValue"] {font-size:1.7rem;letter-spacing:-.04em;}
[data-testid="stVerticalBlockBorderWrapper"] {border-color:#263449!important;border-radius:14px;}
[data-testid="stSidebar"] [data-testid="stRadio"] label {padding:.25rem 0;}
h1,h2,h3 {letter-spacing:-.035em;}
.ql-hero {background:linear-gradient(115deg,#151F30,#111B33 65%,#172341);border:1px solid #263449;border-radius:16px;padding:22px 26px;margin-bottom:18px;}
.ql-logo {font-weight:800;font-size:26px;letter-spacing:-1px;color:#F1F5F9;}
.ql-logo span {color:#38BDF8;}
.ql-kicker {font-size:11px;letter-spacing:.15em;text-transform:uppercase;color:#38BDF8;font-weight:700;}
.ql-muted {color:#94A3B8;font-size:13px;}
.ql-status {border:1px solid #263449;background:#0F172A;border-radius:8px;padding:5px 10px;font-size:12px;white-space:nowrap;}
.ql-flex {display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;}
.ql-score {font-size:29px;line-height:1.2;font-weight:700;color:#38BDF8;}
.ql-track {height:6px;background:#263449;border-radius:5px;overflow:hidden;margin:8px 0 2px;}
.ql-track div {height:100%;background:linear-gradient(90deg,#38BDF8,#818CF8);border-radius:5px;}
</style>''', unsafe_allow_html=True)


def esc(x): return html.escape(str(x))

def fmt(x, digits=2, suffix=''):
    n = B.num(x)
    return f'{n:,.{digits}f}{suffix}' if n is not None else '—'

def pct(x, suffix='%'):
    n = B.num(x)
    return f'{n:+.2f}{suffix}' if n is not None else '—'

def time_label(x):
    t = B.stamp(x)
    return t.strftime('%d %b %Y · %H:%M %Z') if t is not None else 'Unavailable'

def date_label(x):
    d = B.day(x)
    return d.strftime('%d %b %Y') if d is not None else 'Unavailable'

def text_value(x):
    if x is None or x == '': return 'Not available in report.'
    return str(x).replace('_', ' ') if isinstance(x, str) and x.isupper() else str(x)

def items(x):
    if isinstance(x, dict):
        for k, v in x.items(): st.write(f'**{k.replace("_", " ").title()}:**', v)
    else:
        for v in B.seq(x): st.write('•', v)
    if not x: st.caption('No information supplied.')

def metric(label, value, delta=None): st.metric(label, value, delta=delta)

def heading(kicker, title, sub):
    st.markdown(f'<div class="ql-kicker">{esc(kicker)}</div>', unsafe_allow_html=True)
    st.header(title)
    st.caption(sub)

def score(value):
    n = B.num(value)
    if n is None:
        st.caption('Score unavailable'); return
    if not 0 <= n <= 100:
        st.write(fmt(n)); return
    st.markdown(f'<div class="ql-score">{n:.1f}<span class="ql-muted"> / 100</span></div><div class="ql-track"><div style="width:{n:.2f}%"></div></div>', unsafe_allow_html=True)

@st.cache_data(ttl=30, show_spinner=False)
def load_reports(mode): return B.reports(mode)

@st.cache_data(ttl=300, show_spinner=False)
def load_history(ticker, period): return B.history(ticker, period)

@st.cache_data(ttl=60, show_spinner=False)
def load_config(): return B.watchlist()

@st.cache_data(ttl=300, show_spinner=False)
def load_snapshot(tickers):
    # No Streamlit calls in threads. Calls the existing collector, not a new scanner.
    return B.watch_snapshot(tickers, lambda ticker: B.history(ticker, '5d'))

@st.cache_data(ttl=60, show_spinner=False)
def load_metrics(): return B.model_metrics()

@st.cache_data(ttl=30, show_spinner=False)
def load_report(report_id): return B.report(report_id)

@st.cache_data(ttl=30, show_spinner=False)
def load_outcome(report_id): return B.outcome(report_id)


def safe(fn, *args, default=None, message=None):
    try: return fn(*args)
    except Exception as e:
        st.caption(f'{message or "Data unavailable"}: {type(e).__name__}: {e}')
        return default


def hist(ticker, period='3mo', cutoff=None):
    d = safe(load_history, ticker, period, default=None, message=f'{ticker} price history unavailable')
    if d is None: return pd.DataFrame(columns=['close'], index=pd.DatetimeIndex([]))
    return B.as_of_history(d, cutoff)


def period_for(cutoff, normal='3mo'):
    return 'max' if cutoff is not None else normal


def figure(fig, ytitle=None, height=350):
    fig.update_layout(template='plotly_dark', paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                      font=dict(color=C['muted'], size=12), margin=dict(l=8,r=8,t=20,b=10), height=height,
                      hovermode='x unified', legend=dict(orientation='h', y=1.09, x=0), yaxis_title=ytitle)
    fig.update_xaxes(gridcolor='rgba(38,52,73,.5)', showline=False)
    fig.update_yaxes(gridcolor='rgba(38,52,73,.6)', zerolinecolor=C['border'])
    return fig


def price_chart(df, ticker, benchmark=None, event=None, key=None):
    if df.empty:
        st.info('No price history available for this period.'); return
    fig = go.Figure()
    if benchmark is not None and not benchmark.empty:
        joined = pd.concat([df.close.rename('stock'),benchmark.close.rename('dax')],axis=1,join='inner').dropna()
        if not joined.empty and (joined.iloc[0] > 0).all():
            normalized = (joined/joined.iloc[0]-1)*100
            fig.add_scatter(x=normalized.index,y=normalized.stock,name=ticker,line=dict(color=C['cyan'],width=2.5))
            fig.add_scatter(x=normalized.index,y=normalized.dax,name='DAX',line=dict(color=C['violet'],width=2,dash='dot'))
            label='Return from first common session (%)'
        else:
            fig.add_scatter(x=df.index,y=df.close,name=ticker,line=dict(color=C['cyan'],width=2.5)); label='Price'
    else:
        fig.add_scatter(x=df.index,y=df.close,name=ticker,line=dict(color=C['cyan'],width=2.5),fill='tozeroy',fillcolor='rgba(56,189,248,.08)'); label='Price / index points'
        if df.close.min() > 0: fig.update_yaxes(range=[float(df.close.min()*.985),float(df.close.max()*1.015)])
    d = B.day(event)
    if d is not None:
        fig.add_shape(type='line', x0=d,x1=d,y0=0,y1=1,yref='paper',line=dict(color=C['amber'],dash='dash',width=2))
        fig.add_annotation(x=d,y=1,yref='paper',text='Detected',showarrow=False,yshift=10,font=dict(color=C['amber']))
    st.plotly_chart(figure(fig,label),use_container_width=True,key=key)


def article_table(articles):
    if not articles:
        st.info('No article-level evidence stored for this selection.'); return
    for a in articles:
        title = B.first(a,'title','headline','name') or 'Source / article'
        publisher = B.first(a,'publisher','source','provider') or 'Unknown publisher'
        pub = B.first(a,'published_at','published','publication_date','date')
        with st.container(border=True):
            st.markdown(f'**{esc(title)}**')
            st.caption(f'{publisher} · {time_label(pub)} · Verification: {a.get("verification", a.get("verification_status", "not provided"))}')
            values = [('Relevance', B.first(a,'relevance_score','relevance')), ('Economic', B.first(a,'economic_impact_score','economic_score')), ('Source', B.first(a,'source_score','source_quality_score')), ('Temporal', B.first(a,'temporal_score','temporal_relevance_score')), ('Priority',a.get('priority_score'))]
            for col,(label,val) in zip(st.columns(5),values):
                col.caption(label); col.write(fmt(val,1))
            if B.first(a,'sentiment','sentiment_score') is not None: st.write('Sentiment:', B.first(a,'sentiment','sentiment_score'))
            if a.get('summary'): st.write(a['summary'])
            url = B.first(a,'url','source_url','link')
            if isinstance(url,str) and urlparse(url).scheme in ('http','https') and urlparse(url).netloc: st.link_button('Open original source',url)


def row_data(r, names):
    m,n = B.obj(r.get('market')),B.obj(r.get('news'))
    ticker=r.get('ticker','—')
    return {'Company':names.get(ticker,ticker),'Ticker':ticker,'Price':B.num(m.get('price')),'Move %':B.num(m.get('daily_return_pct')),'vs DAX (pp)':B.num(m.get('relative_return_pp')),'News relevance':B.num(B.first(n,'relevance_score','priority_score','company_priority_score')),'Opportunity':B.num(r.get('opportunity_score')),'Risk score':B.num(n.get('risk_score')),'Assessment':r.get('assessment'),'Explanation':n.get('summary') or m.get('event_type') or r.get('event_type'),'Detected':time_label(r.get('as_of')),'Report ID':r.get('report_id')}


def navigate(page, report_id=None):
    st.session_state['page']=page
    if report_id: st.session_state['selected_report']=report_id


def opportunity_list(rows,names,limit=6, prefix='op'):
    if not rows:
        st.info('No stored reports match this selection. Start the existing worker or generate a replay report.'); return
    ranked=sorted(rows,key=lambda r:B.num(r.get('opportunity_score')) if B.num(r.get('opportunity_score')) is not None else -1,reverse=True)
    for i in range(0,min(len(ranked),limit),2):
        cols=st.columns(2)
        for col,r in zip(cols,ranked[i:min(i+2,limit)]):
            d=row_data(r,names); n=B.obj(r.get('news'))
            with col.container(border=True):
                a,b=st.columns([3,1.15]);
                with a:
                    st.markdown(f'**{esc(d["Company"])}**')
                    st.caption(f'{d["Ticker"]} · {d["Detected"]}')
                    st.write(text_value(d['Assessment']))
                with b:
                    st.caption('Opportunity'); score(d['Opportunity'])
                a,b,c=st.columns(3)
                a.metric('Last price',fmt(d['Price'])); b.metric('Market move',pct(d['Move %'])); c.metric('vs DAX',pct(d['vs DAX (pp)'],' pp'))
                st.caption(f'News relevance: {fmt(d["News relevance"],1)} · Risk: {n.get("risk_level") or fmt(d["Risk score"],1)}')
                st.write(d['Explanation'] or 'No explanation supplied.')
                rid=r.get('report_id')
                if rid and st.button('View report',key=f'{prefix}_{rid}',on_click=navigate,args=('Investment Reports',rid),use_container_width=True):
                    st.rerun()


def market_table(rows,names,mode,cutoff,fetch=False):
    latest={}
    for r in rows: latest.setdefault(r.get('ticker'),r)
    snapshot=safe(load_snapshot,tuple(names),default={}) if fetch and mode=='live' else {}
    data=[]
    for ticker,name in names.items():
        market=B.obj(latest.get(ticker,{}).get('market')); live=snapshot.get(ticker,{})
        change=live.get('change') if 'change' in live else B.num(market.get('daily_return_pct'))
        data.append({'Company':name,'Ticker':ticker,'Last price':live.get('price') if 'price' in live else B.num(market.get('price')),'Daily %':change,'Date':live.get('date') or (date_label(latest[ticker].get('as_of')) if ticker in latest else None),'Source':'Collector' if live and 'error' not in live else ('Stored report' if market else 'Unavailable')})
    if not data: st.info('Watchlist unavailable.'); return
    st.dataframe(pd.DataFrame(data).sort_values('Daily %',ascending=False,na_position='last'),hide_index=True,use_container_width=True,column_config={'Daily %':st.column_config.NumberColumn(format='%+.2f%%'),'Last price':st.column_config.NumberColumn(format='%.2f')})


def overview(rows,names,benchmark,mode,cutoff):
    heading('01 / Market overview','Market intelligence','Detect unusual developments, understand the evidence and verify what happened next.')
    dax=hist(benchmark,period_for(cutoff),cutoff)
    change=B.daily_change(dax)
    all_articles=[]
    for r in rows: all_articles.extend(B.report_articles(r))
    article_keys={str(a.get('url') or a.get('source_url') or (a.get('title'),a.get('published_at'))) for a in all_articles}
    values=[('DAX · latest bar',fmt(dax.close.iloc[-1],1) if len(dax) else '—'),('DAX · daily move',pct(change)),('Monitored companies',str(len(names)) if names else '—'),('News in reports',str(len(article_keys)) if all_articles else '—'),('Detected events',str(len(B.unique_events(rows)))),('Available reports',str(len(rows)))]
    for col,(label,value) in zip(st.columns(6),values):
        with col: metric(label,value)
    st.caption('News count covers distinct stored report sources, not total scanner throughput. Price data uses the collector’s daily bars; it is not a live tick feed.')
    with st.container(border=True):
        a,b=st.columns([3,2]); a.subheader('DAX benchmark')
        span=b.radio('Range',['1 Day','1 Week','1 Month','3 Months'],horizontal=True,index=2,label_visibility='collapsed',key='dax_range')
        if not dax.empty:
            sessions={'1 Day':2,'1 Week':5,'1 Month':22,'3 Months':66}[span]
            price_chart(dax.tail(sessions),benchmark,key='dax_chart')
            st.caption(f'Last bar: {date_label(dax.index[-1])}. 1 Day shows the last two daily observations, not an intraday chart.')
    st.subheader('Priority opportunities'); opportunity_list(B.unique_events(rows),names,prefix='overview')
    st.subheader('Monitored companies')
    fetch=st.checkbox('Load current daily bars for the complete watchlist',key='watch_overview',disabled=mode!='live')
    market_table(rows,names,mode,cutoff,fetch)


def scanner(rows,names,mode,cutoff):
    heading('02 / Detection','Market scanner','Latest stored assessments from the autonomous worker. No scanner is started by this page.')
    data=[row_data(r,names) for r in B.unique_events(rows)]
    if not data: st.info('No market events stored.'); market_table(rows,names,mode,cutoff); return
    df=pd.DataFrame(data)
    a,b,c,d=st.columns(4)
    selected=a.multiselect('Company',sorted(df.Ticker.dropna().unique()))
    direction=b.selectbox('Market movement',['All','Positive','Negative'])
    minimum=c.slider('Minimum opportunity score',0,100,0)
    risk=d.selectbox('Risk score',['All','0–39','40–69','70–100','Unavailable'])
    filtered=df.copy()
    if selected: filtered=filtered[filtered.Ticker.isin(selected)]
    if direction!='All': filtered=filtered[filtered['Move %'].gt(0) if direction=='Positive' else filtered['Move %'].lt(0)]
    if minimum>0: filtered=filtered[filtered.Opportunity.ge(minimum)]
    if risk!='All':
        if risk=='Unavailable': filtered=filtered[filtered['Risk score'].isna()]
        else:
            lo,hi=map(int,risk.split('–')); filtered=filtered[filtered['Risk score'].ge(lo) & (filtered['Risk score'].le(100) if hi==100 else filtered['Risk score'].lt(hi+1))]
    st.caption('Risk bands are display filters only; they are not backend classifications.')
    st.dataframe(filtered.sort_values('Opportunity',ascending=False).drop(columns='Report ID'),hide_index=True,use_container_width=True)
    ids=set(filtered['Report ID'].dropna())
    opportunity_list([r for r in rows if r.get('report_id') in ids],names,limit=10,prefix='scanner')
    st.subheader('Watchlist'); fetch=st.checkbox('Load full watchlist prices',key='watch_scanner',disabled=mode!='live'); market_table(rows,names,mode,cutoff,fetch)


def news_page(rows,names):
    heading('03 / Evidence','News intelligence','Article-level evidence stored by the financial intelligence engine. No new scoring is performed here.')
    tickers=sorted({r.get('ticker') for r in rows if r.get('ticker')})
    selected=st.multiselect('Filter companies',tickers,format_func=lambda x:f'{names.get(x,x)} · {x}')
    search=st.text_input('Search headlines or publishers')
    seen={}
    for r in rows:
        if selected and r.get('ticker') not in selected: continue
        for a in B.report_articles(r):
            key=str(a.get('url') or a.get('source_url') or (a.get('title'),a.get('published_at')))
            seen.setdefault(key,a)
    articles=[a for a in seen.values() if not search or search.casefold() in str(a).casefold()]
    articles.sort(key=lambda a:B.num(a.get('priority_score')) if B.num(a.get('priority_score')) is not None else -1,reverse=True)
    st.caption(f'{len(articles)} distinct evidence entries in this selection.')
    count=st.selectbox('Show up to',[10,25,50,100],index=1)
    article_table(articles[:count])


def report_page(rows,names,benchmark,mode):
    heading('04 / Assessment','Investment reports','Trace each assessment back to the market data and the supporting evidence.')
    lookup={r['report_id']:r for r in rows if r.get('report_id')}
    if not lookup: st.info('No investment reports available.'); return
    ids=list(lookup)
    if st.session_state.get('selected_report') not in ids: st.session_state['selected_report']=ids[0]
    rid=st.selectbox('Choose report',ids,key='selected_report',format_func=lambda x:f'{names.get(lookup[x].get("ticker"),lookup[x].get("ticker"))} · {date_label(lookup[x].get("as_of"))} · {lookup[x].get("assessment","—")}')
    r=safe(load_report,rid,default={}) or lookup[rid]
    ticker=r.get('ticker'); m=B.obj(r.get('market')); n=B.obj(r.get('news'))
    with st.container(border=True):
        a,b,c=st.columns([2,1,1]);
        with a:
            st.subheader(names.get(ticker,ticker)); st.caption(f'{ticker} · {time_label(r.get("as_of"))}'); st.write(text_value(r.get('assessment')))
        with b: st.caption('Opportunity score'); score(r.get('opportunity_score'))
        with c: metric('Risk score',fmt(n.get('risk_score'),1)); st.caption('Assessment, not a probability of loss.')
    st.subheader('What happened?'); st.write(n.get('summary') or r.get('event_description') or m.get('event_type') or 'No event summary stored.')
    if r.get('reasons'): items(r['reasons'])
    st.subheader('Market reaction')
    cols=st.columns(5)
    for col,(label,val) in zip(cols,[('Price at assessment',fmt(m.get('price'))),('Daily return',pct(m.get('daily_return_pct'))),('DAX return',pct(m.get('benchmark_return_pct'))),('Relative return',pct(m.get('relative_return_pp'),' pp')),('Volume ratio',fmt(m.get('volume_ratio'),2,'×'))]): col.metric(label,val)
    cutoff=r.get('as_of'); stock=hist(ticker,'max',cutoff); dax=hist(benchmark,'max',cutoff)
    price_chart(stock.tail(66),ticker,dax.tail(66),event=cutoff,key='report_chart')
    st.caption('Chart is limited to daily bars available at the assessment cutoff. Subsequent prices are shown separately in Event Performance.')
    a,b=st.columns(2); a.metric('Anomaly score',fmt(m.get('anomaly_score'),1)); b.metric('Stabilization score',fmt(m.get('stabilization_score'),1))
    indicators={k:v for k,v in m.items() if k.lower().startswith(('rsi','sma','ema','volatility','atr','macd'))}
    if indicators: st.write(indicators)
    st.subheader('Why does it matter?'); st.write(n.get('economic_explanation') or n.get('explanation') or n.get('summary') or 'No economic explanation available.')
    st.caption('The analysis below reflects stored backend interpretations; consult the original sources for verified facts.')
    a,b=st.columns(2)
    with a.container(border=True): st.markdown('**Opportunities**'); items(n.get('opportunities') or r.get('opportunities'))
    with b.container(border=True): st.markdown('**Risks**'); items(n.get('risks') or r.get('risks'))
    st.subheader('Explainable scoring')
    parts=B.obj(r.get('score_breakdown')); factors=[]
    for name,v in parts.items():
        detail=B.obj(v)
        if detail: factors.append({'Factor':name.replace('_',' ').title(),'Score':B.num(detail.get('score')),'Weight':B.num(detail.get('weight')),'Contribution':B.num(detail.get('contribution'))})
    if factors:
        f=pd.DataFrame(factors); fig=go.Figure(go.Bar(x=f.Contribution,y=f.Factor,orientation='h',marker_color=C['cyan'],text=[fmt(v,2) for v in f.Contribution],textposition='auto'))
        st.plotly_chart(figure(fig,'',height=max(220,len(f)*55)),use_container_width=True,key='breakdown'); st.dataframe(f,hide_index=True,use_container_width=True)
        st.caption('Raw factor values, weights and contributions as stored by the decision engine. Scores are heuristic, not calibrated probabilities.')
    else: st.info('No score breakdown stored.');
    st.subheader('AI prediction'); prediction(r)
    st.subheader('Suggested next steps'); items(r.get('next_steps'))
    st.subheader('News intelligence'); article_table(B.report_articles(r))
    with st.expander('Raw stored report (debug)'): st.json(r)


def prediction(r):
    p=B.obj(r.get('prediction') or r.get('ml_prediction'))
    if p.get('trained') is not True or p.get('compatible') is not True or B.num(p.get('horizon_days'))!=3 or B.num(p.get('threshold_pct'))!=5 or not p.get('model_type'):
        st.info('Model unavailable — no compatible trained prediction attached to this report.'); return
    st.caption(f'{p["model_type"]} · next 3 trading days · ±5% threshold')
    a,b=st.columns(2)
    a.metric('Upside model output',fmt(p.get('upside_probability'),3)); b.metric('Downside model output',fmt(p.get('downside_probability'),3))
    st.caption('Raw model outputs on the backend scale; not guaranteed outcomes or calibrated probabilities.')
    if p.get('direction'): st.write('Direction:',p['direction'])
    if p.get('validation_metrics'): st.json(p['validation_metrics'])


def performance_page(rows,names,benchmark,mode):
    heading('05 / Verification','Event performance','Follow the latest three distinct detected events. Returns are observed market returns, not investment profits.')
    events=B.unique_events(rows)[:3]
    if not events: st.info('No detected events to track.'); return
    if mode=='replay' and not st.checkbox('Reveal subsequent market data (end of replay)',key='replay_reveal'):
        st.info('Future prices remain hidden until you explicitly reveal them.'); return
    for r in events:
        ticker=r.get('ticker'); cutoff=r.get('as_of'); d=B.day(cutoff)
        with st.container(border=True):
            st.subheader(f'{names.get(ticker,ticker)} · {ticker}')
            st.caption(f'Detected: {time_label(cutoff)} · Original assessment: {text_value(r.get("assessment"))}')
            st.write(B.obj(r.get('news')).get('summary') or r.get('event_description') or 'Event description unavailable.')
            if d is None: st.warning('Missing event timestamp.'); continue
            period='max' if (pd.Timestamp.now().normalize()-d).days>70 else '3mo'
            stock=hist(ticker,period); dax=hist(benchmark,period)
            p=B.performance(r,stock,dax)
            if p.get('error'): st.warning(p['error']); continue
            cols=st.columns(4)
            for col,(label,val) in zip(cols,[('Detection price',fmt(p['reference'])),('Latest price',fmt(p['latest'])),('Since detection',pct(p['return'])),('DAX since event close',pct(p['benchmark']))]): col.metric(label,val)
            cols=st.columns(3)
            for col,(label,val) in zip(cols,[('After 1 trading day',pct(p['r1']) if p['r1'] is not None else 'Pending / unavailable'),('After 3 trading days',pct(p['r3']) if p['r3'] is not None else 'Pending / unavailable'),('Prediction correct', 'Yes' if p['direction_correct'] is True else 'No' if p['direction_correct'] is False else 'Not evaluated')]): col.metric(label,val)
            st.caption(f'Latest observation: {date_label(p["latest_date"])}. Stock returns use the original report price. DAX return is close-to-close from the detection date; intraday bases may differ. Horizons use completed sessions strictly after detection.')
            price_chart(stock.loc[stock.index>=d-pd.Timedelta(days=10)],ticker,event=cutoff,key=f'performance_{r.get("report_id")}')
            recorded=safe(load_outcome,r.get('report_id'),default={}) if r.get('report_id') else {}
            if recorded:
                with st.expander('Stored backend outcome'): st.json(recorded)


def ml_page(mode):
    heading('06 / Model validation','AI model performance','Inspect existing model artifacts. This page never trains models or generates predictions.')
    if mode=='replay': st.caption('Current model artifacts are shown for engineering validation only; they are not historical evidence for the selected replay cutoff.')
    metrics=safe(load_metrics,default=[])
    if not metrics: st.info('Model unavailable — no model metrics artifact found.'); return
    for path,exists,data in metrics:
        with st.container(border=True):
            st.subheader('Market-only baseline' if data.get('mode') == 'market-only' or 'model.market.' in path else 'Combined model' if data.get('mode') == 'combined' else 'Model artifact · type must be verified')
            st.caption(path)
            st.write('Paired model file present' if exists else 'Model unavailable — paired model file missing')
            st.caption('Artifact presence does not establish compatibility or predictive validity.')
            if data.get('horizons'):
                rows=[]
                for h, report in data['horizons'].items():
                    for target, models in report['models'].items():
                        for variant, scores in models.items():
                            rows.append({'Horizon': int(h), 'Direction': target.replace('_event',''), 'Model': variant,
                                'Event rate': scores['test_event_rate'], 'Average precision': scores['average_precision'],
                                'ROC-AUC': scores['roc_auc'], 'Test rows': report['test_rows']})
                st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
                st.caption('Research only · scores are not calibrated probabilities or evidence of profitable trading.')
            with st.expander('Raw validation metrics'): st.json(data)


def strategy_page():
    from demo.history_view import render_strategy_history
    heading('07 / Strategy replay', 'Historical strategy', 'Full-period retrospective simulation, separate from the event replay cutoff.')
    variant = st.radio('Strategy inputs', ['market-only','combined'], horizontal=True)
    protection = st.checkbox('Profit protection', value=True)
    shadow = st.checkbox('Show ML shadow scores', value=False)
    render_strategy_history(mode=variant, profit_protection=protection, ml_shadow=shadow)


with st.sidebar:
    st.markdown('<div class="ql-logo">Quant<span>Lab</span></div><div class="ql-muted">MARKET INTELLIGENCE</div>',unsafe_allow_html=True)
    st.divider()
    mode=st.radio('Analysis mode',['live','replay'],format_func=lambda x:'Live mode' if x=='live' else 'Historical replay',horizontal=False)
    if 'page' not in st.session_state: st.session_state['page']='Overview'
    page=st.radio('Navigation',PAGES,key='page',label_visibility='collapsed')
    st.divider()
    auto=st.toggle('Auto-refresh',value=True)
    if st.button('Refresh data',use_container_width=True): st.cache_data.clear(); st.rerun()
    st.caption('Worker runs separately. Read-only research interface. No virtual trades.')


def render():
    errors=[]
    try: rows=load_reports(mode); db_ok=True
    except Exception as e: rows=[]; db_ok=False; errors.append(f'Report store: {type(e).__name__}: {e}')
    try: names,benchmark=load_config()
    except Exception as e: names,benchmark={},'^GDAXI'; errors.append(f'Watchlist: {type(e).__name__}: {e}')
    cutoff=None
    if mode=='replay' and rows:
        options=list(dict.fromkeys(str(r.get('as_of')) for r in rows if B.stamp(r.get('as_of')) is not None))
        if options:
            cutoff=st.selectbox('Replay information cutoff',options,format_func=time_label,key='replay_cutoff')
            rows=[r for r in rows if B.stamp(r.get('as_of')) is not None and B.stamp(r.get('as_of'))<=B.stamp(cutoff)]
    newest=rows[0].get('as_of') if rows else None
    status='REPORT STORE CONNECTED' if db_ok else 'REPORT STORE UNAVAILABLE'
    st.markdown(f'<div class="ql-hero"><div class="ql-flex"><div><div class="ql-kicker">QuantLab / Research terminal</div><div class="ql-logo">AI-Powered <span>Market Intelligence</span></div><div class="ql-muted">Detect → Understand → Assess → Verify</div></div><div><div class="ql-status">{esc(mode.upper())} · {esc(status)}</div><div class="ql-muted" style="margin-top:7px">Latest stored assessment: {esc(time_label(newest))}</div></div></div></div>',unsafe_allow_html=True)
    st.caption('Last successful market/news scans: unavailable unless the worker exposes dedicated status timestamps. A connected report store does not imply that the scanner is running.')
    for e in errors: st.warning(e)
    if page=='Overview': overview(rows,names,benchmark,mode,cutoff)
    elif page=='Market Scanner': scanner(rows,names,mode,cutoff)
    elif page=='News Intelligence': news_page(rows,names)
    elif page=='Investment Reports': report_page(rows,names,benchmark,mode)
    elif page=='Event Performance': performance_page(rows,names,benchmark,mode)
    elif page=='Historical Strategy': strategy_page()
    elif page=='AI Model Performance': ml_page(mode)
    st.divider(); st.caption('QuantLab · Research assistance, not an investment execution platform. Market data may be delayed; reports may contain uncertain interpretations.')

# Fragment refreshes only the content; navigation remains responsive.
if auto:
    st.fragment(run_every='60s')(render)()
else:
    render()
