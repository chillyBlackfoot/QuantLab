"""Read-only per-event replay of the existing V2 risk/guard policy.
The marker is a decision at a completed close, not a fill or hindsight peak.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import pandas as pd
from dashboard.presentation import aware, number, price_frame
from configs import profit_protection as cfg
from core.decision_policy_v3 import apply_policy, VARIANTS


def first_exit(rows, stock, decision_for, *, initial_decision=None, policy="risk", review=None, decision_variant="v2"):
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
        review=lambda row,decision: review_position(state,row['price'],row['day'],decision,policy,min_hold=MIN_HOLD_SESSIONS,decision_variant=decision_variant)
    missing=[]
    for row in rows[1:]:
        decision=decision_for(row['date'])
        if decision is None:
            missing.append(row['date'])
        reason=review(row,decision)
        if reason:
            detail = ((decision or {}).get('reason') if reason=='ml_sell' else
                      f'Close-based {cfg.V2_HARD_STOP_PCT:g}% loss limit reached.' if reason=='hard_loss_limit' else
                      f'Profit protection: confirmed {cfg.V2_TRAIL_DISTANCE_PCT:g}% trailing-stop breach.' if reason=='confirmed_trailing_stop' else
                      f'Forecast horizon plus {cfg.V2_GRACE_SESSIONS} sessions expired without a qualified positive thesis within the {cfg.V2_RENEWAL_MAX_LOSS_PCT:g}% original-entry loss limit.' if reason=='thesis_expired_without_renewal' else
                      'Profitable active forecast target reached; early-exit policy recommends taking profit.' if reason=='v3_target_reached' else reason)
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


def replay_exit(run, ticker, rows, stock, articles, *, policy="risk", decision_variant="v2", exit_variant=None):
    """Load only selected ticker and post-event sessions from the saved forecast CSV."""
    if decision_variant not in VARIANTS or (exit_variant is not None and exit_variant not in VARIANTS): raise ValueError('Unknown decision policy')
    exit_variant=decision_variant if exit_variant is None else exit_variant
    from core.decision_ai_v2 import load_quality,load_forecasts,decide,stamp
    from ml_engine.dataset import session_cutoff
    from ml_engine.live_v2 import current_events
    from core.critical_events import apply_events
    if len(rows)<2: return None,'No completed follow-up session.'
    run=Path(run); path=run/'forecasts.csv'
    if not path.is_file():return None,'Historical forecasts unavailable.'
    cutoffs={r['date']:stamp(session_cutoff(pd.Timestamp(r['date']).date())) for r in rows}
    wanted={pd.Timestamp(t) for t in cutoffs.values()}
    with TemporaryDirectory() as tmp:
        selected=Path(tmp)/'selected.csv';first=True
        for chunk in pd.read_csv(path,chunksize=20000,dtype=str,keep_default_na=False):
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
    event_index,_=current_events(eligible,end)
    def decision_for(date,held=True):
        at=cutoffs[date]
        if 'market' not in forecasts.get((ticker,at),{}):return None
        base=decide(ticker,at,forecasts,quality,in_position=held)
        guarded=apply_events(base,event_index.get((ticker,at),[]),in_position=held,mode='guard')
        return apply_policy(guarded,in_position=held,variant=exit_variant if held else decision_variant)
    original=decision_for(rows[0]['date'],held=False)
    if not original or original.get('action')!='BUY':return None,'Original BUY could not be reproduced from the saved daily forecasts.'
    result,status=first_exit(rows,stock,decision_for,initial_decision=original,policy=policy,decision_variant=exit_variant)
    if not articles:status+=' Historical news archive unavailable; news guard could not be reviewed.'
    return result,status
