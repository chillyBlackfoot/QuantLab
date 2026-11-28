"""Optional Streamlit view for the precomputed historical strategy replay."""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def render_strategy_history(mode='market-only', profit_protection=False, ml_shadow=False):
    import plotly.graph_objects as go
    import streamlit as st

    if mode not in ('market-only', 'combined'):
        raise ValueError('Unknown history mode')
    path = ROOT / 'data' / 'history' / f'strategy.{mode}{".protected" if profit_protection else ""}.json'
    if ml_shadow:
        path = path.with_name(path.stem + '.ml-shadow.json')
    st.subheader('Historical Strategy Replay')
    if not path.exists():
        if ml_shadow:
            st.info('Generate ML shadow annotations with python -m ml_engine.shadow_replay for this replay.')
            return
        st.info(f'Generate the replay first: python -m demo.strategy_history --mode {mode}'
                + (' --profit-protection' if profit_protection else '')
                + (' --news-assessments data/history/news_assessments.jsonl' if mode == 'combined' else ''))
        return
    data = json.loads(path.read_text(encoding='utf-8'))
    st.caption('Profit protection: ' + ('ON' if data.get('profit_protection_enabled') else 'OFF'))
    st.caption(f"{data['start']} – {data['end']} | Ranked by {data['ranking']} at entry")
    if mode == 'market-only':
        st.warning('Market-only technical baseline, not AI or combined strategy results.')
    else:
        st.info('Retrospective replay of archived news assessments. Missing news is unknown evidence; '
                'archive completeness and AI hindsight are not certified.')
    st.caption(f"News reviews: {data['coverage']['news_reviews']} | "
               f"Eligible ticker-sessions: {data['coverage']['eligible_sessions']} | "
               f"Data gaps: {data['coverage']['data_gaps']}")
    trades = data['top_trades']
    if not trades:
        st.info('No eligible executed BUY signals in the selected period.')
        return
    cols = st.columns(len(trades))
    for i, (col, t) in enumerate(zip(cols, trades), 1):
        ret = t['return_pct']
        col.metric(f"#{i} {t['ticker']}", f"{ret:+.2f}%" if ret is not None else 'N/A')
        col.caption(f"{t['state']} | VaR: {t['entry_var_95_daily_pct']:.2f}%")
    selected = st.selectbox('Select historical position', range(len(trades)),
                            format_func=lambda i: trades[i]['ticker'], key=f'history_trade_{mode}_{profit_protection}')
    t = trades[selected]
    chart = t['chart']
    fig = go.Figure(go.Scatter(x=[r['date'] for r in chart], y=[r['close'] for r in chart],
                              name='Actual daily close', mode='lines', connectgaps=False))
    # Distinguish the decision close from the subsequent execution open.
    for action, color, symbol in [('BUY','#16a34a','triangle-up'), ('SELL','#dc2626','triangle-down')]:
        signals = [s for s in t['signals'] if s['action'] == action]
        if signals:
            fig.add_trace(go.Scatter(x=[s['date'] for s in signals], y=[s['price'] for s in signals],
                                     mode='markers', name=f'{action} signal', text=[s['reason'] for s in signals],
                                     marker=dict(color=color, symbol='circle-open', size=11)))
        date_key, price_key = ('entry_date','entry_price') if action == 'BUY' else ('exit_date','exit_price')
        if t.get(date_key):
            fig.add_trace(go.Scatter(x=[t[date_key]], y=[t[price_key]], mode='markers',
                                     name=f'{action} execution', marker=dict(color=color, symbol=symbol, size=14)))
    if st.checkbox('Show daily HOLD signals', key=f'history_hold_{mode}_{profit_protection}'):
        holds = [s for s in t['signals'] if s['action'] == 'HOLD']
        fig.add_trace(go.Scatter(x=[s['date'] for s in holds], y=[s['price'] for s in holds],
                                 mode='markers', name='HOLD', text=[s['reason'] for s in holds],
                                 marker=dict(color='#d97706', size=5)))
    trail = [s for s in t['signals'] if (s.get('profit_protection') or {}).get('stop') is not None]
    if trail:
        fig.add_trace(go.Scatter(x=[s['date'] for s in trail],
            y=[s['profit_protection']['stop'] for s in trail], mode='lines',
            name='Trailing stop', line=dict(color='#d97706', dash='dash', shape='hv')))
    news_events = [s for s in t['signals'] if (s.get('profit_protection') or {}).get('fresh_negative_news')]
    if news_events:
        fig.add_trace(go.Scatter(x=[s['date'] for s in news_events], y=[s['price'] for s in news_events],
            name='Negative news: tighter stop', mode='markers',
            text=[(s.get('news_context') or {}).get('summary') for s in news_events],
            marker=dict(color='#a855f7', symbol='diamond', size=10)))
    end = t.get('exit_date') or t.get('mark_date')
    if t.get('entry_date') and end:
        fig.add_vrect(x0=t['entry_date'], x1=end, fillcolor='#16a34a', opacity=.08,
                      line_width=0, layer='below')
    fig.update_layout(title=t['ticker'], yaxis_title='Price (EUR)', xaxis_title='Date',
                      legend=dict(orientation='h'), hovermode='closest')
    st.plotly_chart(fig, use_container_width=True, key=f'history_chart_{mode}_{profit_protection}')
    a,b,c,d = st.columns(4)
    a.metric('Return' if t['state']=='CLOSED' else 'Last marked return', f"{t['return_pct']:+.2f}%" if t['return_pct'] is not None else 'N/A')
    b.metric('Worst return vs entry', f"{t.get('min_return_pct', 0):+.2f}%")
    c.metric('DAX return', f"{t['benchmark_return_pct']:+.2f}%" if t['benchmark_return_pct'] is not None else 'N/A')
    d.metric('Holding sessions', t.get('holding_sessions', 0))
    if t['state'] == 'DATA_GAP':
        st.warning('Incomplete price history: position could not be tracked further; no sale assumed.')
    if t.get('entry_event'):
        st.markdown(f"**Entry event:** {t['entry_event']}")
        st.write(t.get('entry_summary') or '')
    if ml_shadow:
        import pandas as pd


        ai = data.get("ai_decision")

        if ai:

            st.subheader("AI Decision Review")

            a, b, c = st.columns(3)

            a.metric("Signals reviewed", ai["reviewed"])
            b.metric("ML evaluated", ai["evaluated"])
            c.metric("Proposed changes", ai["changed"])

            st.caption(
                "Research only: original trades "
                "and returns are unchanged."
            )

            with st.expander("All proposed decision changes"):

                changes = [
                    {
                        "ticker": trade["ticker"],
                        "date": s["date"],
                        "original": s["action"],
                        "AI": s["ai_decision"]["action"],
                        "reason": s["ai_decision"]["reason"]
                    }
                    for trade in data["trades"]
                    for s in trade["signals"]
                    if s.get("ai_decision", {}).get("changed")
                ]

                if changes:
                    st.dataframe(
                        pd.DataFrame(changes),
                        use_container_width=True
                    )
                else:
                    st.info("No proposed changes.")

            st.markdown(
                "**Selected position: AI recommendations**"
            )

            reviews = [
                {
                    "date": s["date"],
                    "original": s["action"],
                    "AI": s["ai_decision"]["action"],
                    "status": s["ai_decision"]["status"],
                    "reason": s["ai_decision"]["reason"],
                    "conflicting_horizons":
                        s["ai_decision"]["conflicting_horizons"]
                }
                for s in t["signals"]
                if "ai_decision" in s
            ]

            st.dataframe(
                pd.DataFrame(reviews),
                use_container_width=True
            )



        scores = [{'date': s['date'], 'horizon': int(h), **v}
                  for s in t['signals'] for h, v in s.get('ml_shadow', {}).items()]
        st.caption('Out-of-sample ML shadow scores (0–100; not calibrated probabilities). Signals are unchanged.')
        if scores:
            frame = pd.DataFrame(scores)
            h = st.selectbox('ML horizon (sessions)', sorted(frame.horizon.unique()),
                             key=f'ml_horizon_{mode}_{profit_protection}')
            plot = frame.loc[frame.horizon == h].set_index('date')[['upside_score','downside_score']]
            st.line_chart(plot)
            st.dataframe(frame, use_container_width=True)
        else:
            st.info('No time-compatible forecast for this position.')
    with st.expander('Signal history'):
        st.dataframe(t['signals'], use_container_width=True)
    st.caption('Gross hypothetical price returns; excludes fees, dividends, slippage and corporate-action adjustments. '
               'The DAX performance index is not a like-for-like total-return benchmark for raw stock prices.')
