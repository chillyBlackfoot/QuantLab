"""All-company historical evaluation; read-only Streamlit view."""
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from configs.market import WATCHLIST
from demo.strategy_evaluation import OUTPUT
from dashboard.research_data import decision_diagnostics, archived_evidence
from urllib.parse import urlparse


@st.cache_data(show_spinner=False)
def load(path, modified):
    return json.loads(path.read_text(encoding='utf-8'))


def render_evaluation():
    st.subheader('Historical evaluation — all 40 companies')
    if not OUTPUT.is_file():
        st.info('Run python -m demo.strategy_evaluation first.')
        return
    data = load(OUTPUT, OUTPUT.stat().st_mtime_ns)
    strategies = data['strategies']
    st.caption(f"{data['start']} – {data['end']} | Next-session open executions | Independent strategy runs")
    if not data['news_included']:
        st.warning('News training is pending. Current results are market-only; news performance is not yet available.')
    else:
        st.info('Market + News AI uses combined scores on matched archived-news windows. Event-control AI uses market-only scores trained on the same news-window sample. Both fall back to daily market ML elsewhere.')
    rows, comparison = decision_diagnostics(data)
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                 column_config={k:st.column_config.NumberColumn(format='%.2f') for k in ('Win rate %','Avg. closed %','vs DAX (pp)','Avg. open %','Worst closed %')})
    if comparison:
        a,b,c = st.columns(3)
        a.metric('Matched news windows', comparison['matched'])
        b.metric('Different final actions', comparison['different_actions'])
        c.metric('Differences on same baseline', comparison['different_actions_same_baseline'])
        if not comparison['different_actions']:
            st.warning('News forecasts changed no final actions on matched event windows. Identical returns are not evidence of an improved strategy.')
        st.caption('Event-control vs Combined isolates the feature change on matched windows. State differences can propagate to later decisions; the same-baseline count is diagnostic, not a causal effect estimate.')
    name = st.selectbox('Strategy', list(strategies), index=len(strategies)-1, key='eval_strategy')
    result = strategies[name]
    favorites = st.multiselect('Favorites (optional)', list(WATCHLIST), format_func=lambda t: f'{WATCHLIST[t]} ({t})', key='eval_favorites')
    only = st.checkbox('Show favorites only', value=False, key='eval_only_favorites')
    tickers = favorites if only else list(WATCHLIST)
    if not tickers:
        st.info('Choose at least one favorite.'); return
    rows = [{'Ticker':t,'Company':WATCHLIST[t], **{k:result['companies'][t][k] for k in ('closed','open','win_rate_pct','mean_closed_return_pct','mean_open_return_pct','mean_closed_relative_pp','event_sessions','overrides')}} for t in tickers]
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    ticker = st.selectbox('Company', tickers, format_func=lambda t: f'{WATCHLIST[t]} ({t})', key='eval_company')
    history = result['company_history'].get(ticker)
    if not history:
        st.warning('No price history for this company in the replay.'); return
    chart = history['chart']
    trades = [t for t in result['trades'] if t['ticker'] == ticker]
    signals = history['signals']
    fig = go.Figure(go.Scatter(x=[r['date'] for r in chart], y=[r['close'] for r in chart], name='Daily close', mode='lines', connectgaps=False))
    for action, date_key, price_key, symbol, color in [('BUY','entry_date','entry_price','triangle-up','#16a34a'), ('SELL','exit_date','exit_price','triangle-down','#dc2626')]:
        fills = [t for t in trades if t.get(date_key) and t.get(price_key) is not None]
        fig.add_trace(go.Scatter(x=[t[date_key] for t in fills], y=[t[price_key] for t in fills], mode='markers', name=f'{action} execution', marker=dict(symbol=symbol,color=color,size=13)))
        decisions = [s for s in signals if s['action']==action]
        fig.add_trace(go.Scatter(x=[s['date'] for s in decisions], y=[s['price'] for s in decisions], text=[s['reason'] for s in decisions], mode='markers', name=f'{action} signal', marker=dict(symbol='circle-open',color=color,size=9)))
    events = [s for s in signals if s.get('ai_decision',{}).get('forecast_source')=='event-window']
    if events and st.checkbox('Show archived-news forecast windows', value=True, key='eval_event_windows'):
        fig.add_trace(go.Scatter(x=[s['date'] for s in events], y=[s['price'] for s in events], mode='markers', name='News window', marker=dict(color='#a855f7',size=5, symbol='diamond')))
    fig.update_layout(title=f'{WATCHLIST[ticker]} — {name}', yaxis_title='Raw price (EUR)', legend=dict(orientation='h'))
    st.plotly_chart(fig,use_container_width=True,key='eval_price_chart')
    st.markdown('**Company comparison across strategies**')
    st.dataframe(pd.DataFrame([{'Strategy': n, **r['companies'][ticker]} for n,r in strategies.items()]), hide_index=True, use_container_width=True)
    if trades:
        fields=['state','buy_signal_date','entry_date','entry_price','sell_signal_date','exit_date','exit_price','return_pct','relative_return_pp','min_return_pct','holding_sessions']
        st.dataframe(pd.DataFrame([{k:t.get(k) for k in fields} for t in trades]), hide_index=True, use_container_width=True)
    else:
        st.info('No positions in this strategy for the selected company.')
    with st.expander('Daily decisions and AI overrides'):
        st.dataframe(pd.DataFrame([{'date':s['date'],'baseline':s.get('baseline_action',s['action']),'final':s['action'],'reason':s['reason'],'forecast_source':s.get('ai_decision',{}).get('forecast_source','none'),'changed':s.get('ai_decision',{}).get('changed',False)} for s in signals]),hide_index=True,use_container_width=True)
    if events:
        with st.expander('News evidence and ML scores at a decision'):
            chosen = st.selectbox('News forecast date', [s['date'] for s in events], key='eval_evidence_date')
            signal = next(s for s in events if s['date'] == chosen)
            st.write(f"Baseline: {signal.get('baseline_action')} | Final: {signal['action']} | {signal['reason']}")
            scores = signal['ai_decision'].get('scores',{})
            st.dataframe(pd.DataFrame([{'Horizon':h,'Upside':v['upside_score'],'Downside':v['downside_score']} for h,v in scores.items()]),hide_index=True,use_container_width=True)
            st.caption('Reconstructed headlines eligible at this cutoff; not independently verified historical versions.')
            try:
                evidence=archived_evidence(ticker,signal['as_of'])
                if not evidence:
                    st.info('No matching archive evidence file or records available.')
                for article in evidence:
                    st.write(article['title'])
                    st.caption(f"{article['provider']} · {article['published_at']} · Economic relevance: {article.get('economic_relevance_score','—')}")
                    url=article.get('url','')
                    if urlparse(url).scheme in ('http','https') and urlparse(url).netloc:
                        st.link_button('Original source',url)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                st.warning(f'Archive evidence unavailable: {exc}')
    st.caption('Gross per-trade returns, not portfolio performance. Open positions are shown separately. No fees, dividends or slippage. Reconstructed archive availability and already-reviewed holdout mean research results only.')
