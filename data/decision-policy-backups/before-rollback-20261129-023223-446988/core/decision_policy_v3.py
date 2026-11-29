"""Research-only entry/exit overlay; frozen V2 models remain unchanged."""
import os
from core.decision_ai_v2 import (SOURCES, MIN_SKILL, event_candidate, number, decide as decide_v2)

VARIANTS = ('v2', 'entry', 'exit', 'combined')
DEFAULT_VARIANT = 'v2'
LABELS = {'v2':'V2 safeguards (standard)', 'entry':'V3 stricter entry', 'exit':'V3 early exit', 'combined':'V3 combined experiment'}
ENTRY_MIN_PROBABILITY = .35
ENTRY_MIN_UPLIFT = .15
EXIT_MAX_UPLIFT = .05
REENTRY_SESSIONS = 5


def active_policy():
    value=os.environ.get('QUANTLAB_DECISION_POLICY', DEFAULT_VARIANT).strip().lower()
    if value not in VARIANTS: raise ValueError('Unknown QUANTLAB_DECISION_POLICY; use '+', '.join(VARIANTS))
    return value


def qualified_value(group, horizon, metric):
    cell = group.get('forecasts', {}).get(str(horizon), {}).get(metric, {})
    v, skill = number(cell.get('value')), number(cell.get('validation_skill'))
    if cell.get('eligible') is not True or v is None or skill is None or skill < MIN_SKILL:
        return None
    if metric.endswith('probability') and not 0 <= v <= 1:
        return None
    return v


def pair(group, horizon):
    up = qualified_value(group, horizon, 'upside_probability')
    down = qualified_value(group, horizon, 'downside_probability')
    if up is None or down is None:
        return None
    return up, down


def entry_evidence(decision):
    """Stricter primary upside gate. Missing risk is not zero or safety."""
    groups = decision.get('signals', {})
    primary = decision.get('primary_sources') or []
    if not primary:
        return False, 'No validation-qualified primary model for entry.'
    # Match the exact winning source used by entry_plan (including tied scores).
    winner=max(primary,key=lambda src: abs(number(groups.get(src,{}).get('strength')) or 0.0))
    for src in (winner,):
        g = groups.get(src, {})
        if decision.get('decision_channel') == 'upside_event':
            e = event_candidate([e for e in g.get('event_evidence', []) if e.get('target') == 'upside_event'])
            if not e:
                continue
            h = e['horizon']; p = pair(g, h)
            up, base = number(e.get('value')), number(e.get('base_rate'))
            if (up is not None and base is not None and 0 <= base <= 1 and ENTRY_MIN_PROBABILITY <= up <= 1
                    and up-base >= ENTRY_MIN_UPLIFT-1e-10
                    and (p is None or p[0]>p[1])):
                return True, f'{src.title()} AI: {h}d upside score {up:.1%} vs baseline {base:.1%}; stricter upside gate passed. Downside model is not used unless qualified.'
        elif decision.get('decision_channel') == 'direction':
            for h in (10,20,60):
                r = qualified_value(g,h,'expected_return_pct'); loss=qualified_value(g,h,'expected_max_loss_pct')
                if r is not None and loss is not None and r > 0 and r >= loss:
                    return True, f'{src.title()} AI: {h}d expected end return {r:+.2f}% vs estimated maximum entry loss {loss:.2f}%.'
    return False, 'Entry deferred: the primary model does not pass the stricter upside evidence gate.'


def exit_evidence(decision):
    """Loss of the original positive evidence is a reason to review an exit,
    not a prediction that price will fall. Require actual qualified 10/20d cells.
    Never turn missing forecasts or a failed downside model into a SELL.
    """
    groups=decision.get('signals', {})
    if any(g.get('signal')=='BUY' for g in groups.values()):
        return None  # do not call a still-positive qualified thesis exhausted
    covered=[]
    for src,g in groups.items():
        if src not in SOURCES or g.get('status') == 'unavailable':
            continue
        values=[]
        for h in (10,20):
            up=qualified_value(g,h,'upside_probability')
            cell=g.get('forecasts',{}).get(str(h),{}).get('upside_probability',{})
            base=number(cell.get('base_rate'))
            if up is not None and base is not None and 0<base<1:
                values.append((h,up,base))
        # Any still-qualified material upside prevents a thesis-fade exit.
        if any(up-base>EXIT_MAX_UPLIFT+1e-10 for _,up,base in values):
            return None
        if len(values)==2:
            covered.append((src,values))
    if covered:
        src,values=covered[0]
        h,up,base=max(values,key=lambda x:x[1]-x[2])
        return src, f'Positive thesis faded: {src.title()} AI {h}d upside score {up:.1%} vs baseline {base:.1%}; neither 10d nor 20d supports material upside. Review exit.'
    return None


def apply_policy(decision, *, in_position, variant=DEFAULT_VARIANT):
    if variant not in VARIANTS: raise ValueError('Unknown decision policy')
    if variant=='v2': return decision
    result={**decision,'decision_policy':variant,'v2_action':decision.get('action'),'v2_reason':decision.get('reason')}
    # Preserve actual V2/news SELL decisions and vetoes.
    if in_position and variant in ('exit','combined') and decision.get('action')=='HOLD':
        e=exit_evidence(decision)
        if e:
            src,reason=e
            return {**result,'action':'SELL','decision_source':src,'decision_channel':'v3_forecast_exit','primary_sources':[src],'reason':reason,'policy_exit':True}
    if not in_position and variant in ('entry','combined') and decision.get('action')=='BUY':
        allowed,reason=entry_evidence(decision)
        if not allowed:
            return {**result,'action':'HOLD','reason':reason,'entry_veto':True}
        result['entry_rationale']=reason
        result['reason']=reason
    return result


def decide(ticker, as_of, forecasts, quality, *, in_position=None, enabled_sources=SOURCES, variant=DEFAULT_VARIANT):
    base=decide_v2(ticker,as_of,forecasts,quality,in_position=in_position,enabled_sources=enabled_sources)
    return apply_policy(base,in_position=bool(in_position),variant=variant)
