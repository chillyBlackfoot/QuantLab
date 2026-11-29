"""Native, read-only presentation of the existing daily research evidence."""
from datetime import timedelta
from intelligence_engine import report_generator as G
from dashboard import simple_view as S

GROUPS = {'market':'Market AI', 'news':'News AI', 'combined':'Combined AI'}
HORIZONS = {3:5, 10:8, 20:10, 60:20}
METRICS = (
    ('expected_return_pct','End return','%',True),
    ('expected_relative_return_pp','vs DAX',' pp',True),
    ('upside_probability','Upside','',False),
    ('downside_probability','Downside','',False),
    ('profit_probability','Profit','',False),
    ('expected_max_loss_pct','Max entry loss','%',False),
    ('expected_recovery_pct','Recovery','%',False),
)


def display_number(value, suffix='', signed=False):
    v=G._number(value)
    return '—' if v is None else (f'{v:+.2f}{suffix}' if signed else f'{v:.2f}{suffix}')


def metric_value(col, label, value, suffix='', signed=False):
    v=G._number(value)
    color=('#34D399' if v>0 else '#F87171' if v<0 else '#F1F5F9') if signed and v is not None else '#F1F5F9'
    st_value=display_number(v,suffix,signed)
    col.caption(label)
    col.markdown(f'<span style="font-size:1.55rem;font-weight:700;color:{color};letter-spacing:-.035em">{st_value}</span>',unsafe_allow_html=True)


def validated_context(report, signal):
    """Use the same validation as the canonical report; never join different cutoffs."""
    data=dict(report)
    data['v2_forecast']=signal
    cutoff=G._timestamp(data.get('as_of'))
    if cutoff is None: raise ValueError('Missing report cutoff')
    s=G._matched_v2(data,cutoff)
    m=G._mapping(data.get('market'))
    if not (G._at_cutoff(m,data['ticker'],cutoff,'as_of') and
            m.get('data_status') in ('ok','partial') and m.get('sources')):
        m={}
    n=G._news_context(data,cutoff,[])
    return s,m,n,cutoff


def forecast_rows(model):
    """Only cells accepted by the existing canonical report's quality gate."""
    rows=[]
    if not isinstance(model,dict) or model.get('status')=='unavailable': return rows
    for h,threshold in HORIZONS.items():
        row={'Days':h,'Move target':f'±{threshold}%'}
        for key,label,unit,signed in METRICS:
            cell=G._mapping(G._mapping(G._mapping(model.get('forecasts')).get(str(h))).get(key))
            v=G._qualified(cell,key)
            if v is None: continue
            if key.endswith('probability'):
                base=G._bounded(cell.get('base_rate'),0,1)
                row[label]=f'{v:.1%}'+(f' (base {base:.1%})' if base is not None else '')
            else: row[label]=display_number(v,unit,signed)
        if len(row)>2: rows.append(row)
    return rows


def event_highlight(signal):
    """Show a stored qualified estimate in the winning channel, not a new signal."""
    if signal.get('action') not in ('BUY','SELL'): return None
    channel=signal.get('decision_channel')
    if channel not in ('upside_event','downside_event'): return None
    groups=G._mapping(signal.get('signals'))
    keys=[k for k in str(signal.get('decision_source') or '').split('+') if k in GROUPS]
    key='upside_probability' if channel=='upside_event' else 'downside_probability'
    candidates=[]
    for name in keys:
        model=G._mapping(groups.get(name))
        if model.get('status')!='evaluated' or model.get('decision_channel')!=channel: continue
        from core.decision_ai_v2 import event_candidate
        saved=[e for e in model.get('event_evidence',[]) or [] if isinstance(e,dict) and e.get('target')==channel and e.get('horizon') in HORIZONS and G._number(e.get('strength')) is not None]
        candidate=event_candidate(saved)
        for e in ([candidate] if candidate else []):
            h=e.get('horizon')
            if h not in HORIZONS: continue
            c=G._mapping(G._mapping(G._mapping(model.get('forecasts')).get(str(h))).get(key))
            v=G._qualified(c,key);base=G._bounded(c.get('base_rate'),0,1)
            strength=G._number(e.get('strength'))
            if v is not None and strength is not None:
                candidates.append((strength,h,name,v,base))
    if not candidates: return None
    _,h,name,v,base=max(candidates,key=lambda x:x[0])
    return {'horizon':h,'target':HORIZONS[h],'model':GROUPS[name],
            'direction':'upside' if channel=='upside_event' else 'downside',
            'value':v,'base':base}


def news_items(news, cutoff):
    items=[];seen=set()
    for row in news['rows']:
        a=row['article'];url=G._url(a.get('url'))
        key=url or a.get('article_id') or a.get('title')
        if not key or key in seen: continue
        seen.add(key);items.append((a,row['published'],url))
    for a,p,_ in news['source_rows']:
        url=G._url(a.get('url'))
        if url and url not in seen:
            seen.add(url);items.append((a,p,url))
    items.sort(key=lambda x:x[1],reverse=True)
    recent=[x for x in items if cutoff-timedelta(hours=72)<=x[1]<=cutoff]
    return recent,items

def investment_thesis(signal, market):
    action = signal.get("action")
    daily = G._number(market.get("daily_return_pct"))
    relative = G._number(market.get("relative_return_pp"))

    parts = []

    # Explain the current market situation.
    if daily is not None:
        if daily > 0:
            parts.append(
                f"The share price increased by {daily:.2f}% "
                "in the last trading session."
            )
        elif daily < 0:
            parts.append(
                f"The share price fell by {abs(daily):.2f}% "
                "in the last trading session."
            )
        else:
            parts.append("The share price remained unchanged.")

    if relative is not None and relative != 0:
        comparison = (
            "outperformed" if relative > 0
            else "underperformed"
        )

        parts.append(
            f"The stock {comparison} the DAX by "
            f"{abs(relative):.2f} percentage points."
        )

    # Explain the actual event-based model decision.
    event = event_highlight(signal)

    if event:
        direction = (
            "increase" if event["direction"] == "upside"
            else "decrease"
        )

        explanation = (
            f'{event["model"]} estimates a '
            f'{event["value"]:.1%} likelihood score of a '
            f'price {direction} of at least {event["target"]}% '
            f'within the next {event["horizon"]} trading days.'
        )

        if event["base"] is not None:
            explanation += (
                f' The historical training baseline is '
                f'{event["base"]:.1%}.'
            )

        parts.append(explanation)

    else:
        parts.append(S.plain_reason(signal))

    # Translate the decision into practical guidance.
    guidance = {
        "BUY": (
            "The model identifies a potential entry opportunity. "
            "Review the associated risks before investing."
        ),
        "HOLD": (
            "The model does not currently support a new entry "
            "or a clear exit. Continue monitoring the stock."
        ),
        "SELL": (
            "The model identifies downside risks. "
            "Avoid a new entry and review existing exposure."
        )
    }

    if action in guidance:
        parts.append(guidance[action])

    held = signal.get("if_held_action")

    if held == "HOLD":
        parts.append(
            "If you already own the stock, the model "
            "currently suggests holding your position."
        )
    elif held == "SELL":
        parts.append(
            "If you already own the stock, review "
            "whether an exit is appropriate."
        )

    return "\n\n".join(parts)

def render(st, report, signal, company_name, date_label, *, scope='report'):
    """Native layout only. The old full Markdown remains available for download."""
    s,m,n,cutoff=validated_context(report,signal)
    action=s.get('action')
    recent,all_news=news_items(n,cutoff)
    colors={'BUY':'#34D399','HOLD':'#FBBF24','SELL':'#F87171'}
    with st.container(border=True):
        left,right=st.columns([3,1])
        with left:
            st.subheader(company_name)
            st.caption(f"{report['ticker']} · {date_label(cutoff)} · {report['mode'].title()}")
        with right:
            st.caption('Decision AI')
            if action in colors:
                st.markdown(f'<span style="font-size:2rem;font-weight:750;color:{colors[action]}">{action}</span>',unsafe_allow_html=True)
            else: st.write('**Unavailable**')
        if m:
            for col,(label,value,unit,signed) in zip(st.columns(3),(
                ('Share price',m.get('price'),' €',False),
                ('Daily return',m.get('daily_return_pct'),'%',True),
                ('vs DAX',m.get('relative_return_pp'),' pp',True))):
                metric_value(col,label,value,unit,signed)
        if s:
            st.markdown('**Investment thesis**')
            st.markdown(investment_thesis(s, m))
            channel=s.get('decision_channel')
            if channel in ('upside_event','downside_event'):
                st.caption('Event-based signal: a price target may be reached during the horizon. This is not an end-return forecast.')
            source=' + '.join(GROUPS.get(k,k) for k in str(s.get('decision_source') or '').split('+') if k)
            held=s.get('if_held_action')
            st.caption(' · '.join(x for x in (f'Primary model: {source}' if source else '',f'Existing position: {held}' if held in colors else '') if x) or 'Research signal, not an executed trade.')
        elif report.get('origin')!='daily_research' and report.get('assessment') in ('INVESTIGATE','MONITOR','SKIP','HIGH_RISK','INSUFFICIENT_EVIDENCE'):
            st.write('Stored event assessment: '+str(report['assessment']).replace('_',' ').title())
            st.caption('No matching daily V2 decision for this event cutoff.')
        else: st.caption('No saved decision at this cutoff.')
    if m:
        st.subheader('Market performance')
        with st.container(border=True):
            for col,h in zip(st.columns(4),(5,10,20,60)):
                metric_value(col,f'{h} trading days',m.get(f'return_{h}d_pct'), '%', True)
            if all(G._number(m.get(f'return_{h}d_pct')) is not None and G._number(m.get(f'return_{h}d_pct'))<0 for h in (5,10,20,60)):
                st.caption('Negative returns across all four horizons. A reversal is not established.')
            with st.expander('Detailed market metrics'):
                _,_,_,table,_=G._market_content(m)
                if table: st.markdown(table)
                else: st.caption('No further market metrics available.')
    if s:
        st.subheader('AI forecast')
        with st.container(border=True):
            event=event_highlight(s)
            if event:
                h=event['horizon'];target=event['target'];v=event['value']
                sign='+' if event['direction']=='upside' else '−'
                st.markdown(f"**{event['model']} · {sign}{target}% within {h} trading days**")
                st.metric('Model event estimate',f'{v:.2%}')
                st.progress(v)
                if event['base'] is not None: st.caption(f"Historical baseline: {event['base']:.2%}")
                st.caption('A qualified estimate in the decision channel, not a guaranteed return.')
            groups=G._mapping(s.get('signals'))
            for col,(key,label) in zip(st.columns(3),GROUPS.items()):
                g=G._mapping(groups.get(key));status=g.get('signal')
                col.metric(label,status if status in colors and g.get('status')!='unavailable' else '—')
            tables={key:forecast_rows(groups.get(key)) for key in GROUPS}
            available=[k for k,rows in tables.items() if rows]
            with st.expander('Full model forecasts'):
                if not available: st.caption('No validation-qualified numerical estimates available.')
                for key in available:
                    st.markdown('**'+GROUPS[key]+'**')
                    st.dataframe(tables[key],hide_index=True,use_container_width=True)
                st.caption('Probabilities are uncalibrated model estimates. Base = training prevalence. End return is distinct from hitting a move target during the horizon.')
    st.subheader('News')
    with st.container(border=True):
        if recent:
            cols=st.columns(3)
            cols[0].metric('Articles · 72h',len(recent))
            cols[1].metric('Sentiment',display_number(n.get('sentiment'),'/100',True))
            cols[2].metric('Economic impact',display_number(n.get('impact'),'/100',True))
        else: st.caption('No matching news available in the last 72 hours.')
        if all_news:
            shown=recent or all_news
            if not recent: st.caption('Older context · not current news')
            for a,p,url in shown[:3]:
                st.write(str(a.get('title') or a.get('headline') or 'Source article'))
                st.caption(f"{a.get('publisher') or a.get('provider') or a.get('source') or 'Source'} · {date_label(p)}")
                if url: st.link_button('Read source',url)
        if report.get('mode')=='replay': st.caption('Historical news availability is reconstructed.')
    st.caption('Research only · Model estimates are not guaranteed returns.')
