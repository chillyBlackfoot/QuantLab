"""Read-only per-event replay of the existing V2 risk/guard policy.
The marker is a decision at a completed close, not a fill or hindsight peak.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import pandas as pd
from dashboard.presentation import aware, number, price_frame
from configs import preferred_strategy as preferred_cfg
from configs import profit_protection as cfg


def first_exit(rows, stock, decision_for, *, initial_decision=None, policy="risk", review=None, hard_stop_pct=None, grace_sessions=None):
    """Review one hypothetical entry at next session open, then daily closes.
    Missing forecasts are flagged, but independent price safeguards still run.
    """
    if len(rows)<2: return None, 'No completed follow-up session.'
    frame=price_frame(stock)
    day=pd.Timestamp(rows[1]['date'])
    entry=number(frame.loc[day,'open']) if day in frame.index and 'open' in frame else None
    if entry is None or entry<=0: return None, 'Next-session opening price unavailable.'
    state=None
    if review is None:
        from demo.adaptive_policy import PositionReview, make_plan, review_position
        from configs.trading import MIN_HOLD_SESSIONS
        if policy not in ("risk", "trailing", "renewal", "adaptive"): raise ValueError("Unsupported exit policy")
        if policy in ("trailing", "renewal", "adaptive") and not initial_decision: return None,"Original entry decision unavailable."
        plan=make_plan(initial_decision,rows[0]['price'],0) if initial_decision else {}
        state=PositionReview(entry_price=entry,entry_index=1,plan=plan)
        params={}
        if hard_stop_pct is not None: params['hard_stop_pct']=hard_stop_pct
        if grace_sessions is not None: params['grace_sessions']=grace_sessions
        review=lambda row,decision: review_position(state,row['price'],row['day'],decision,policy,min_hold=MIN_HOLD_SESSIONS,**params)
    missing=[]
    for row in rows[1:]:
        decision=decision_for(row['date'])
        if decision is None:
            missing.append(row['date'])
        reason=review(row,decision)
        if reason:
            detail=decision.get('reason') if reason=='ml_sell' else (f'Close-based {hard_stop_pct:g}% loss limit reached.' if hard_stop_pct is not None else 'Close-based loss limit reached.') if reason=='hard_loss_limit' else 'Existing profit protection: confirmed trailing stop breach.' if reason=='confirmed_trailing_stop' else 'Original forecast horizon expired without renewed positive evidence.' if reason=='thesis_expired_without_renewal' else reason
            result={**row,'reason':detail or reason,'rule':reason,'entry_price':entry,
                    'missing_forecast_dates':missing.copy(),
                    **({'peak':state.peak,'stop':state.stop,'streak':state.streak,'renewals':state.renewals,'expires_index':state.plan.get('expires_index')} if state is not None else {})}
            # Match the backtest: execute only at the first available later open,
            # never at the signal close and never beyond the revealed window.
            for later in rows:
                if later['day']<=row['day']:continue
                d=pd.Timestamp(later['date'])
                o=number(frame.loc[d,'open']) if d in frame.index and 'open' in frame else None
                if o is not None and o>0:
                    fee=cfg.V2_COST_BPS_PER_SIDE/10000
                    result.update(execution_date=later['date'],execution_price=o,
                                  net_return_pct=100*((o/entry)*(1-fee)/(1+fee)-1),
                                  cost_bps_per_side=cfg.V2_COST_BPS_PER_SIDE)
                    break
            status='Exit signal detected.'
            if missing:
                status += f' Incomplete ML coverage ({len(missing)} missing session(s)); an earlier ML exit cannot be ruled out.'
            return result,status
    if missing:
        return None,f'Exit review incomplete: {len(missing)} missing daily forecast(s). No exit triggered by the available evidence; earlier ML exits cannot be ruled out.'
    return None, 'No SELL signal within the reviewed sessions.'


def replay_exit(run, ticker, rows, stock, articles, *, policy=preferred_cfg.EXIT_POLICY):
    """Load only selected ticker and post-event sessions from the saved forecast CSV."""
    from core.decision_ai_v2 import load_quality,load_forecasts,decide,stamp
    from ml_engine.dataset import session_cutoff
    from core.critical_events import build_event_index
    from core.preferred_strategy import preferred_decision
    if len(rows)<2: return None,'No completed follow-up session.'
    run=Path(run); path=run/'forecasts.csv'
    if not path.is_file():return None,'Historical forecasts unavailable.'
    cutoffs={r['date']:stamp(session_cutoff(pd.Timestamp(r['date']).date())) for r in rows}
    wanted={pd.Timestamp(t) for t in cutoffs.values()}
    with TemporaryDirectory() as tmp:
        selected=Path(tmp)/'selected.csv';first=True
        all_cutoffs=set()
        end=max(cutoffs.values())
        for chunk in pd.read_csv(path,chunksize=20000,dtype=str,keep_default_na=False):
            times=pd.to_datetime(chunk.as_of,utc=True)
            all_cutoffs.update(t.to_pydatetime() for t in times.unique() if t<=pd.Timestamp(end))
            part=chunk.loc[chunk.ticker.eq(ticker)].copy()
            part=part.loc[pd.to_datetime(part.as_of,utc=True).isin(wanted)]
            if not part.empty:
                part.to_csv(selected,index=False,mode='w' if first else 'a',header=first);first=False
        if first:return None,'Historical forecasts unavailable for the follow-up sessions.'
        forecasts=load_forecasts(selected,require_base_rates=True)
    quality=load_quality(run/'selected_models.csv')
    end=max(cutoffs.values())
    eligible=[]
    for a in articles:
        available=aware(a.get('available_at'));published=aware(a.get('published_at'))
        if a.get('ticker')==ticker and published is not None and available is not None and published<=available<=pd.Timestamp(end): eligible.append(a)
    event_index,_=build_event_index(eligible,all_cutoffs)
    def decision_for(date,held=True):
        at=cutoffs[date]
        if 'market' not in forecasts.get((ticker,at),{}):return None
        return preferred_decision(ticker,at,forecasts,quality,in_position=held,events=event_index.get((ticker,at),[]))
    original=decision_for(rows[0]['date'],held=False)
    if not original or original.get('action')!='BUY':return None,'Original BUY could not be reproduced from the saved daily forecasts.'
    result,status=first_exit(rows,stock,decision_for,initial_decision=original,policy=policy,hard_stop_pct=preferred_cfg.HARD_STOP_PCT,grace_sessions=preferred_cfg.GRACE_SESSIONS)
    if not articles:status+=' Historical news archive unavailable; news guard could not be reviewed.'
    return result,status
