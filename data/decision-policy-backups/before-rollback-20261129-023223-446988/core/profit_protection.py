"""Shared daily-close profit protection for live simulation and replay."""
from datetime import datetime
from math import isfinite
from configs import profit_protection as cfg


def timestamp(value):
    t = datetime.fromisoformat(value)
    if t.utcoffset() is None:
        raise ValueError('Timezone required')
    return t


def negative_news(report, previous_cutoff, as_of):
    # Only a validated, fresh and materially adverse assessment tightens the stop.
    if not report or report.get('assessment') not in {'INVESTIGATE', 'MONITOR', 'SKIP', 'HIGH_RISK'}:
        return False
    try:
        n = report['news']
        prev, now = timestamp(previous_cutoff), timestamp(as_of)
        assessed = timestamp(n['as_of'])
        if not prev < assessed <= now or n.get('data_status') != 'ok':
            return False
        if n.get('is_mock') or n.get('assessment_method') in {'mock','manual_demo_rubric'}:
            return False
        fresh = False
        for s in n['sources']:
            published = timestamp(s['published_at'])
            available = timestamp(s.get('available_at', s['published_at']))
            if not published <= available <= assessed:
                return False
            # Require a new publication, not just rescoring an old article.
            fresh |= prev < published <= now
        quality, uncertainty, risk, outlook, impact = (n[k] for k in (
            'source_quality_score','uncertainty_score','risk_score',
            'business_outlook_score','economic_impact_score'))
        if not all(type(x) in (int,float) and isfinite(x) for x in (quality,uncertainty,risk,outlook,impact)):
            return False
        if not all(0 <= x <= 100 for x in (quality,uncertainty,risk,outlook)) or not -100 <= impact <= 100:
            return False
        return (fresh and quality >= cfg.NEWS_MIN_QUALITY and uncertainty <= cfg.NEWS_MAX_UNCERTAINTY
                and impact <= cfg.NEWS_MAX_IMPACT and (risk >= cfg.NEWS_MIN_RISK or outlook <= cfg.NEWS_MAX_OUTLOOK))
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def review_profit(entry, close, *, peak=None, stop=None, streak=0, consecutive=True,
                  report=None, previous_cutoff=None, as_of=None,
                  activation_pct=None, trail_distance_pct=None, minimum_stop=None):
    # Called once per completed session, after entry execution.
    if not all(isfinite(x) and x > 0 for x in (entry, close)):
        raise ValueError('Invalid price')
    activation_pct = cfg.ACTIVATION_PCT if activation_pct is None else activation_pct
    trail_distance_pct = cfg.TRAIL_DISTANCE_PCT if trail_distance_pct is None else trail_distance_pct
    if not (0 < cfg.NEWS_TRAIL_DISTANCE_PCT <= trail_distance_pct < 100
            and activation_pct > 0 and cfg.CONFIRM_SESSIONS >= 1):
        raise ValueError('Invalid profit protection configuration')
    peak = max(entry, close, peak if peak is not None else entry)
    adverse = negative_news(report, previous_cutoff, as_of) if previous_cutoff and as_of else False
    active = stop is not None or peak >= entry * (1 + activation_pct / 100) - 1e-10
    if active:
        distance = cfg.NEWS_TRAIL_DISTANCE_PCT if adverse else trail_distance_pct
        candidate = peak * (1 - distance / 100)
        if minimum_stop is not None:
            if not isfinite(minimum_stop) or minimum_stop <= 0:
                raise ValueError('Invalid minimum stop')
            candidate = max(candidate, minimum_stop)
        # Never lower an already armed stop, even after positive news.
        stop = max(candidate, stop) if stop is not None else candidate
        streak = (streak if consecutive else 0) + 1 if close <= stop else 0
    else:
        streak = 0
    triggered = active and streak >= cfg.CONFIRM_SESSIONS
    return {'peak': peak, 'stop': stop, 'streak': streak, 'active': active,
            'fresh_negative_news': adverse, 'triggered': bool(triggered)}


def apply_profit_policy(action, reason, protection, held, min_hold):
    # Existing emergency/fundamental/technical exits take precedence.
    if action == 'HOLD' and protection['triggered'] and held >= min_hold:
        return 'SELL', 'Profit protection: confirmed trailing stop breach'
    return action, reason
