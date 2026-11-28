"""Display-only mappings; never modify the investment or trading decisions."""
import pandas as pd
from dashboard.presentation import aware, number, price_frame


def source_strength(source):
    """Existing V2 context strength, even when it did not qualify as a trade.

    Reuse V2's weak-event context rule; do not add overlapping horizons or
    independent-looking but correlated model sources. No forecast = no score.
    """
    source = source or {}
    if source.get('status') in ('unavailable', 'conflict') or source.get('event_conflict'):
        return None
    strength = number(source.get('strength'))
    if strength is None or abs(strength) > 1:
        return None
    if source.get('signal') in ('BUY', 'SELL'):
        return strength if (strength > 0) == (source['signal'] == 'BUY') and strength != 0 else None
    if source.get('signal') != 'HOLD' or not source.get('forecasts'):
        return None
    up = max((n for e in source.get('event_evidence', []) if e.get('target') == 'upside_event' and (n := number(e.get('strength'))) is not None and 0 <= n <= 1), default=0.)
    down = max((n for e in source.get('event_evidence', []) if e.get('target') == 'downside_event' and (n := number(e.get('strength'))) is not None and 0 <= n <= 1), default=0.)
    if not (number(source.get('evidence_weight')) or 0) > 0 and not (up or down):
        return None
    return up-down if abs(up-down) > abs(strength) else strength


def signal_score(signal):
    """Directional research indicator, not the legacy opportunity score.

    Preserve weak HOLD context. Do not infer a numerical strength for an
    unavailable or conflicting signal or a rule-only veto.
    """
    if not signal or signal.get('market_status') != 'evaluated':
        return None
    action=signal.get('action'); sources=signal.get('signals') or {}
    if signal.get('decision_source') in ('critical_event','conflict') or signal.get('critical_event_action') in ('veto','buy_veto','risk_exit'):
        return None
    if action not in ('BUY','HOLD','SELL'):
        return None
    if action in ('BUY','SELL'):
        selected=[source_strength(sources.get(k)) for k in signal.get('primary_sources') or [] if (sources.get(k) or {}).get('signal')==action]
    else:
        selected=[source_strength(v) for v in sources.values()]
    values=[n for n in selected if n is not None]
    if not values:
        return None
    # A zero-strength or exactly opposed tie is not a directional opportunity.
    best=max(values,key=abs)
    if best == 0 or any(v == -best for v in values):
        return None
    return directional_score(best)


def directional_score(strength):
    """Keep the signed evidence; never fabricate a neutral score."""
    if strength is None or strength == 0:
        return None
    # Avoid rounding a genuinely nonzero but tiny signal to an apparent 50.
    # Display may use fewer decimals, but no fictitious directional increment.
    return 50 + 50*strength if round(50+50*strength,2)==50 else round(50+50*strength,2)


def score_color(score):
    def score_color(score):
        score = number(score)

        if score is None or not 0 <= score <= 100:
            return '#94A3B8'
        colors = [
            '#EF4444',  # 0–9
            '#F87171',  # 10–19
            '#FB923C',  # 20–29
            '#F59E0B',  # 30–39
            '#FBBF24',  # 40–49
            '#EAB308',  # 50–59
            '#A3E635',  # 60–69
            '#84CC16',  # 70–79
            '#34D399',  # 80–89
            '#10B981',  # 90–100
        ]
        return colors[min(int(score // 10), 9)]


def signal_label(signal):
    if not signal or signal.get('market_status') != 'evaluated': return 'No signal'
    if signal.get('if_held_action') == 'SELL': return 'SELL · review exit'
    return {'BUY':'BUY · consider entry','HOLD':'HOLD · monitor','SELL':'SELL · avoid entry'}.get(signal.get('action'),'No signal')


def plain_reason(signal):
    if not signal: return 'No model decision for this date.'
    reason = str(signal.get('reason') or '')
    if 'strongest qualified BUY' in reason:
        source = str(signal.get('decision_source') or 'model').replace('+',' + ').title()
        return f'{source} model sees enough upside evidence to investigate a possible entry.'
    if 'strongest qualified SELL' in reason: return 'The models identify a sufficiently strong negative signal.'
    if 'No sufficiently strong' in reason: return 'The models do not find enough evidence for a clear entry or exit signal.'
    if 'disagreement' in reason.lower() or 'conflicting' in reason.lower(): return 'The evidence disagrees. Wait for more information.'
    if 'defer entry' in reason: return 'Positive evidence exists, but short-term risk argues against entering now.'
    if 'critical' in reason.lower(): return 'A critical news rule blocks or flags the opportunity. Review the source before acting.'
    return reason or 'No explanation stored.'


def outcome_path(report, stock, dax, *, horizon=3, now=None):
    """One endpoint for chart, return and price. Stop at first missing session.

    Use actual detection price for day zero. Benchmark only for a daily cutoff
    (event-day close), never claim synchronized intraday benchmark data.
    """
    from dashboard.outcomes import session_dates
    at = aware(report.get('as_of'))
    now = aware(now if now is not None else pd.Timestamp.now(tz='UTC'))
    reference = number((report.get('market') or {}).get('price'))
    if at is None or now is None or now < at or reference is None or reference <= 0:
        return [], 'Detection price or timestamp unavailable'
    if horizon not in (3, 20, 60): raise ValueError('Invalid display horizon')
    day = at.tz_convert('Europe/Berlin').tz_localize(None).normalize()
    local_now = now.tz_convert('Europe/Berlin')
    effective = local_now if local_now.hour >= 18 else local_now.normalize() - pd.Timedelta(seconds=1)
    # Existing session_dates is limited to 45 calendar days; use the same calendar
    # and delay contract for longer display windows, without altering evaluation.
    if horizon == 3:
        dates = session_dates(at.isoformat(), now=effective.to_pydatetime(), horizon=horizon)
    else:
        import exchange_calendars as xc
        cal = xc.get_calendar('XETR')
        first = day + pd.Timedelta(days=1)
        planned = cal.sessions_in_range(first.date().isoformat(), (first+pd.Timedelta(days=150)).date().isoformat())[:horizon]
        dates = [s.date() for s in planned if cal.session_close(s)+pd.Timedelta(minutes=15)<=effective]
    stock, dax = price_frame(stock), price_frame(dax)
    daily = at.tz_convert('Europe/Berlin').hour >= 18
    base = number(dax.loc[day,'close']) if daily and day in dax.index else None
    rows = [{'day':0,'date':day.date().isoformat(),'price':reference,'stock':0.,'dax':0. if base else None}]
    for i,d in enumerate(dates,1):
        stamp = pd.Timestamp(d)
        if stamp not in stock.index: return rows, 'Price data missing for a trading day'
        close = number(stock.loc[stamp,'close'])
        if close is None or close<=0: return rows, 'Price data missing for a trading day'
        bench = number(dax.loc[stamp,'close']) if base and stamp in dax.index else None
        rows.append({'day':i,'date':d.isoformat(),'price':close,'stock':(close/reference-1)*100,'dax':(bench/base-1)*100 if bench is not None else None})
    return rows, 'Complete' if len(dates)==horizon else 'Pending'


def model_indicator(source, *, news_count=None, name=None):
    """Show what exists, why it cannot act, and weak directional context."""
    from core.decision_ai_v2 import MIN_EVIDENCE, MIN_SKILL, MIN_EVENT_UPLIFT, MIN_EVENT_RELATIVE_UPLIFT
    source=source or {}; status=source.get('status'); signal=source.get('signal')
    if not source.get('forecasts') or status=='unavailable' or signal=='UNAVAILABLE':
        if name in ('news','combined'):
            if news_count == 0:
                return None,'No company-matched news was available in the model’s 90-day window at this cutoff.'
            if news_count is not None and news_count > 0:
                return None,f'{news_count} news records exist, but no compatible forecast was saved for this model and date.'
            return None,'No saved forecast for this date. News coverage is unknown; missing forecasts do not mean negative news.'
        return None,'No compatible market forecast was saved for this date.'
    if status=='conflict' or source.get('event_conflict'):
        return None,'The qualified positive and negative signals disagree.'
    strength=source_strength(source)
    score=directional_score(strength)
    if status=='insufficient_quality':
        weight=number(source.get('evidence_weight'))
        why='Forecasts exist, but validation-qualified evidence is too weak for an actionable signal.'
        if weight is not None and weight<MIN_EVIDENCE:
            why+=f' Directional support: {100*weight/MIN_EVIDENCE:.0f}% of the required minimum.'
        event=source.get('event_status')
        if event=='no_elevated_event':why+=f' No price-move estimate met both uplift checks: at least {MIN_EVENT_UPLIFT*100:.0f} percentage points and {MIN_EVENT_RELATIVE_UPLIFT:.0%} above its historical base rate.'
        elif event=='insufficient_quality_or_base_rate':why+=f' No event model met the minimum {MIN_SKILL:.0%} validation improvement and valid base-rate requirements.'
        elif event=='elevated':why+=' An elevated event estimate exists, but it does not qualify as an independent trade signal.'
        if score is not None: why+=' The bar shows weak research context only, not a recommendation.'
        return score,why
    if status!='evaluated':return None,str(source.get('reason') or 'Model status unavailable.')
    if signal=='HOLD':return score,'Usable forecasts, but no sufficiently clear entry or exit signal.'
    return score,str(source.get('reason') or ('Positive evidence.' if signal=='BUY' else 'Negative evidence.'))


def event_estimates(source, horizon=20):
    """Read only recorded predictions, not a new model or a decision."""
    from core.decision_ai_v2 import MIN_SKILL, MIN_EVENT_UPLIFT, MIN_EVENT_RELATIVE_UPLIFT
    f=(source or {}).get('forecasts',{}).get(str(horizon),{})
    out=[]
    for direction in ('upside','downside'):
        v=f.get(direction+'_probability') or {}
        value=number(v.get('value'));base=number(v.get('base_rate'));skill=number(v.get('validation_skill'))
        if value is None or not 0<=value<=1:continue
        quality=bool(v.get('eligible')) and skill is not None and skill>=MIN_SKILL and base is not None and 0<base<1
        uplift=quality and value-base>=MIN_EVENT_UPLIFT and (value-base)/base>=MIN_EVENT_RELATIVE_UPLIFT
        out.append({'direction':direction,'value':value,'base':base,'skill':skill,'quality':quality,'uplift':bool(uplift)})
    return out


def news_risk_context(articles, ticker, cutoff):
    """Describe existing article-level scores, not a new company risk model."""
    from dashboard.workspace import company_articles
    at=aware(cutoff)
    recent=company_articles(articles,ticker,cutoff,hours=72)
    def eligible(a, key, lo, hi):
        if a.get('sentiment_status')!='analyzed':
            return None
        if a.get('sentiment_ticker') not in (None,ticker):
            return None
        seen=aware(a.get('available_at') or a.get('observed_at'))
        scored=aware(a.get('enrichment_scores_available_at') or a.get('scores_available_at'))
        if at is None or seen is None or scored is None or not seen<=scored<=at:
            return None
        n=number(a.get(key))
        return n if n is not None and lo<=n<=hi else None
    risks=[(v,a) for a in recent if (v:=eligible(a,'risk_score',0,100)) is not None]
    impacts=[v for a in recent if (v:=eligible(a,'economic_impact_score',-100,100)) is not None]
    peak=max(risks,key=lambda item:item[0]) if risks else None
    return {'records':len(recent),'risk_count':len(risks),'max_risk':peak[0] if peak else None,
            'risk_headline':peak[1].get('title') if peak else None,
            'impact_count':len(impacts),'mean_impact':sum(impacts)/len(impacts) if impacts else None}


def research_summary(report, signal):
    """Decision-first presentation of the *same cutoff*; no invented assessment."""
    from dashboard.workspace import company_articles
    signal=signal or {}
    market=report.get('market') or {}; at=report.get('as_of'); ticker=report['ticker']
    if signal.get('ticker')!=ticker or aware(at) is None or aware(signal.get('as_of'))!=aware(at):
        signal={}
    action=signal.get('action') if signal.get('market_status')=='evaluated' else None
    lines=['## Executive Summary', '', f'**Daily AI decision: {action or "Unavailable"}**', '', plain_reason(signal)]
    if signal.get('if_held_action')=='SELL':lines+=['','**If already invested:** review an exit.']
    move=number(market.get('daily_return_pct')); relative=number(market.get('relative_return_pp'))
    if move is not None:
        lines+=['',f'**Market:** {move:+.2f}% in the last trading session.'+(f' Relative to the DAX: {relative:+.2f} percentage points.' if relative is not None else '')]
    recent=company_articles(report.get('research_articles',[]),ticker,at,hours=72)
    context=company_articles(report.get('research_articles',[]),ticker,at)
    lines+=['',f'**News evidence:** {len(recent)} matching records in the last 72 hours, {len(context)} in 90 days at the selected cutoff. '+('Historical headlines are reconstructed, not verified original versions.' if report.get('mode')=='replay' else 'Newer news is not part of this earlier decision.')]
    if context:
        eligible=[a for a in (recent or context) if a.get('sentiment_status')=='analyzed' and number(a.get('sentiment_score')) is not None]
        if eligible:
            vals=[number(a['sentiment_score']) for a in eligible]
            lines+=['',f'Available sentiment in the {"72-hour" if recent else "90-day"} context: {sum(v>0 for v in vals)} positive, {sum(v<0 for v in vals)} negative, {sum(v==0 for v in vals)} neutral scored records.']
        else:lines+=['','No company-specific sentiment score for these records.']
    risk=news_risk_context(report.get('research_articles',[]),ticker,at)
    if risk['max_risk'] is not None:
        lines+=['',f"**News risk (72h):** highest existing article risk {risk['max_risk']:.1f}/100 ({risk['risk_count']} of {risk['records']} records scored). This is article-level concern, not company-wide risk or a loss probability."]
        if risk['risk_headline']:
            from dashboard.workspace import _plain_md
            lines+=['',f"Highest-risk headline: {_plain_md(risk['risk_headline'])}"]
    else:
        lines+=['','**News risk (72h):** unavailable — no eligible scored article. Missing news risk does not mean low risk.']
    if risk['mean_impact'] is not None:
        lines+=['',f"**Economic impact (72h):** mean signed article score {risk['mean_impact']:+.1f}/100 across {risk['impact_count']} scored records. This is not a return estimate."]
    q=market.get('quantitative_risk') or {}
    vol=number(q.get('volatility_annual_pct')); dd=number(q.get('max_drawdown_60d_pct'))
    parts=[]
    if vol is not None:parts.append(f'annualized historical volatility {vol:.1f}%')
    if dd is not None:parts.append(f'60-session maximum drawdown {dd:.1f}%')
    if parts:lines+=['','**Market risk:** '+ '; '.join(parts)+'.']
    if report.get('assessment')=='INSUFFICIENT_EVIDENCE':
        news=report.get('news') or {}
        required={'sentiment_score':'sentiment','economic_impact_score':'economic impact','business_outlook_score':'business outlook','overreaction_score':'overreaction','source_quality_score':'source quality','risk_score':'risk','uncertainty_score':'uncertainty'}
        missing=[name for key,name in required.items() if number(news.get(key)) is None]
        lines+=['','**Legacy assessment incomplete (not used to derive the V2 decision):** '+('Missing assessment fields: '+', '.join(missing)+'. ' if missing else '')+('Stored assessment reason: '+str(report['reasons'][0])+'. ' if report.get('reasons') else '')+'This does not invalidate a separate V2 model signal. No missing assessment values are invented.']
    sources=signal.get('signals') or {}
    if sources:
        lines+=['','**Model evidence**']
        for name in ('market','news','combined'):
            model=sources.get(name) or {}; score,why=model_indicator(model,news_count=signal.get('news_count_90d'),name=name)
            h=20
            if model.get('event_evidence'):
                strongest=max(model['event_evidence'],key=lambda e:number(e.get('strength')) or 0)
                h=strongest.get('horizon') if strongest.get('horizon') in (3,10,20,60) else 20
            details=[]
            for e in event_estimates(model,h):
                base=f" vs {e['base']:.0%} usual" if e['base'] is not None else ''
                details.append(f"{e['direction']} {e['value']:.0%}{base}"+(' (weak validation)' if not e['quality'] else ''))
            lines+=['',f'- **{name.title()}:** {model.get("signal") or "Unavailable"}'+(f' · indicator {score:.2f}/100' if score is not None else '')+f'. {why}'+(f' {h}-session estimates: '+ '; '.join(details)+'.' if details else '')]
    lines+=['','**Next step:** '+('Investigate the company and confirm its investment thesis before entering.' if action=='BUY' else 'Review the downside evidence and existing exposure.' if action=='SELL' or signal.get('if_held_action')=='SELL' else 'Monitor; wait for stronger validated directional evidence or relevant new company information.' if action=='HOLD' else 'Update the data or select a date with saved forecasts.'),'','Model estimates are uncalibrated research scores, not guaranteed returns.']
    return '\n'.join(lines)
