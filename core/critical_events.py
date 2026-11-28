"""Research-only, point-in-time headline catalyst filter. No LLM calls or model training.

Source scores are heuristic, not independent verification. News never masquerades
as an ML forecast. Public endorsements and management changes are review-only.
"""
from bisect import bisect_left, bisect_right
from collections import defaultdict, Counter
from datetime import timedelta
import re
from core.decision_ai_v2 import stamp, number, decide, SOURCES

SOURCE_MIN = 80
RELEVANCE_MIN = 90
ECONOMIC_MIN = 80
SENTIMENT_MIN = 60
IMPACT_MIN = 50
CONFIDENCE_MIN = 70
RISK_MIN = 65
MAX_PUBLICATION_AGE = timedelta(hours=96)
MAX_READY_AGE = timedelta(hours=72)
MAX_REACTION_PCT = 5.0

# Narrow title patterns; an unknown event is not automatically benign.
RULES = (
    ('insolvency', -1, r'\b(?:meldet insolvenz an|beantragt insolvenz|insolvenzantrag gestellt|files for bankruptcy|filed for bankruptcy|files for insolvency)\b'),
    ('profit_warning', -1, r'\b(?:gewinnwarnung|senkt (?:die )?(?:jahres)?prognose|kassiert (?:die )?prognose|cuts (?:annual |full.year )?(?:guidance|profit forecast)|profit warning|withdraws guidance)\b'),
    ('operational_disruption', -1, r'\b(?:produktionsstopp|stoppt (?:die )?produktion|shuts down production|halts production|production halt)\b'),
    ('guidance_raise', 1, r'\b(?:hebt (?:die )?(?:jahres)?prognose an|erhöht (?:die )?(?:jahres)?prognose|raises (?:annual |full.year )?(?:guidance|profit forecast)|lifts guidance)\b'),
    ('major_order', 1, r'\b(?:erhält (?:einen )?großauftrag|gewinnt (?:einen )?großauftrag|milliardenauftrag|wins (?:a )?(?:major|billion.dollar) (?:contract|order)|secures (?:a )?major contract)\b'),
    ('regulatory_approval', 1, r'\b(?:erhält (?:die )?zulassung|fda (?:approves|approval)|wins regulatory approval)\b'),
    ('management_change', 0, r'\b(?:ceo|vorstandschef(?:in)?|geschäftsführer(?:in)?)\b.{0,60}\b(?:abgesetzt|entlassen|gesperrt|tritt zurück|zurückgetreten|fired|ousted|banned|resigns|removed|steps down)\b'),
    ('public_endorsement', 0, r'\b(?:kaufempfehlung|zum kauf auf|zum aktienkauf auf|(?:urges|tells|encourages).{0,45}\bbuy\b|endorses.{0,40}\bstock\b)\b'),
    ('investigation', 0, r'\b(?:betrug|fraud|ermittlungen|investigation|klage|lawsuit|rückruf|recall)\b'),
)
UNCERTAIN = re.compile(r'\b(?:gerücht\w*|spekulation\w*|möglich\w*|könnte\w*|droht|befürchtet|kein\w*|nicht|dementiert|erwartet|wiederholt|rumou?r\w*|might|could|may|possible|denies|denied|no|not|averts|avoids|expected|reiterates)\b|\?', re.I)
SURPRISE = re.compile(r'\b(?:unerwartet|überraschend|unexpected(?:ly)?|surprise)\b', re.I)


def score(a, key, lo=0, hi=100):
    v = number(a.get(key))
    return v if v is not None and lo <= v <= hi else None


def classify_article(a):
    """Returns a diagnostic event or None, never a calibrated probability."""
    title = a['title']
    matches = [(name, direction) for name, direction, pattern in RULES if re.search(pattern, title, re.I)]
    if not matches:
        return None
    categories = [name for name, _ in matches]
    directions = {d for _, d in matches if d}
    direction = next(iter(directions)) if len(directions) == 1 and not any(d == 0 for _, d in matches) else 0
    reasons = []
    if UNCERTAIN.search(title): reasons.append('uncertain_negated_or_expected_headline')
    if direction == 0: reasons.append('ambiguous_or_review_only_event_type')
    for key, threshold in [('source_score', SOURCE_MIN), ('relevance_score', RELEVANCE_MIN), ('economic_relevance_score', ECONOMIC_MIN), ('sentiment_confidence', CONFIDENCE_MIN)]:
        v = score(a, key)
        if v is None or v < threshold: reasons.append(key + '_below_gate_or_missing')
    sent, impact = score(a, 'sentiment_score', -100), score(a, 'economic_impact_score', -100)
    risk = score(a, 'risk_score')
    if a.get('sentiment_status') != 'analyzed': reasons.append('sentiment_not_company_qualified')
    if direction and (sent is None or direction*sent < SENTIMENT_MIN): reasons.append('sentiment_not_strong_or_conflicting')
    if direction and (impact is None or direction*impact < IMPACT_MIN): reasons.append('impact_not_strong_or_conflicting')
    if direction < 0 and (risk is None or risk < RISK_MIN): reasons.append('risk_below_gate_or_missing')
    return {'ticker':a['ticker'], 'article_id':a['article_id'], 'title':title,
            'url':a.get('url'), 'provider':a['provider'], 'categories':categories,
            'direction':direction, 'gate':'watch' if reasons else 'critical_candidate',
            'gate_reasons':reasons, 'source_score':score(a,'source_score'),
            'economic_relevance_score':score(a,'economic_relevance_score'),
            'sentiment_score':sent, 'economic_impact_score':impact, 'risk_score':risk,
            'explicit_surprise_word':bool(SURPRISE.search(title)),
            'surprise_verified':False, 'independently_verified':False,
            'published_at':stamp(a['published_at']).isoformat(),
            'available_at':stamp(a['available_at']).isoformat(),
            'historical_version_verified':a.get('historical_version_verified') is True,
            'availability_basis':a.get('availability_basis'), 'research_only':True}


def build_event_index(articles, cutoffs):
    """One opportunity per article ID and normalized headline at first eligible cutoff.

    Wait for both static and enriched scores. Missing/future scores cannot trade.
    Freshness is relative to historical cutoff, not today's clock.
    """
    cutoffs = sorted({stamp(x) if isinstance(x,str) else stamp(x.isoformat()) for x in cutoffs})
    candidates = defaultdict(list)
    diagnostics = Counter()
    for a in articles:
        event = classify_article(a)
        if event is None:
            diagnostics['unmatched_articles'] += 1
            continue
        pub, avail = stamp(a['published_at']), stamp(a['available_at'])
        if avail < pub: raise ValueError('Article available before publication')
        score_times = [a.get('scores_available_at'), a.get('enrichment_scores_available_at') or a.get('scores_available_at')]
        if not all(score_times):
            event['gate'] = 'watch'; event['gate_reasons'].append('missing_score_timestamp')
            ready = max([avail, *(stamp(x) for x in score_times if x)])
        else:
            times = [stamp(x) for x in score_times]
            if any(x < avail for x in times):
                event['gate'] = 'watch'; event['gate_reasons'].append('score_before_available')
            ready = max([avail, *times])
        # Do not use scores for a watch report before their recorded availability.
        if not all(score_times):
            for key in ('source_score','economic_relevance_score','sentiment_score','economic_impact_score','risk_score'):
                event[key] = None
        idx = bisect_left(cutoffs, ready)
        if idx == len(cutoffs):
            diagnostics['after_last_cutoff'] += 1; continue
        at = cutoffs[idx]
        if at-pub > MAX_PUBLICATION_AGE or at-ready > MAX_READY_AGE:
            diagnostics['stale_before_first_cutoff'] += 1; continue
        event['as_of'] = at.isoformat(); event['ready_at'] = ready.isoformat()
        event['publication_age_hours'] = (at-pub).total_seconds()/3600
        candidates[(a['ticker'],a['article_id'],at)].append(event)
    result = defaultdict(list); seen_ids=set(); seen_titles=set()
    # At the same cutoff prefer latest observed version; never revisit on later days.
    for (ticker,aid,at), versions in sorted(candidates.items(),key=lambda kv:(kv[0][2],kv[0][0],kv[0][1])):
        e=max(versions,key=lambda x:(stamp(x['available_at']),stamp(x['ready_at'])))
        norm = re.sub(r'\W+',' ',e['title'].casefold()).strip()
        title_key=(ticker,norm)
        if (ticker,aid) in seen_ids or title_key in seen_titles:
            diagnostics['duplicate_events'] += 1; continue
        seen_ids.add((ticker,aid)); seen_titles.add(title_key)
        result[(ticker,at)].append(e)
        diagnostics[e['gate']] += 1
    return dict(result),dict(diagnostics)


class MarketReaction:
    """Close-to-close proxy relative to DAX, using completed cutoff timestamps."""
    def __init__(self, prices, cutoffs, day_of, benchmark='^GDAXI'):
        self.prices=prices; self.cutoffs=sorted(set(cutoffs));self.day_of=day_of;self.benchmark=benchmark
    def __call__(self, ticker, event, at):
        pub=stamp(event['published_at'])
        if pub>at: return {'status':'unavailable'}
        pos=bisect_left(self.cutoffs,pub)-1
        if pos<0: return {'status':'unavailable'}
        before=self.cutoffs[pos]
        a,b=self.day_of(before),self.day_of(at)
        vals=[self.prices.get((t,d),(None,None))[1] for t,d in ((ticker,a),(ticker,b),(self.benchmark,a),(self.benchmark,b))]
        if any(v is None or v<=0 for v in vals): return {'status':'unavailable'}
        s0,s1,d0,d1=vals
        stock=(s1/s0-1)*100; dax=(d1/d0-1)*100
        return {'status':'observed_close_proxy','reference_at':before.isoformat(), 'stock_return_pct':stock,'dax_return_pct':dax,'relative_return_pp':stock-dax}


def apply_events(base, events, *, in_position, mode, reaction=None):
    """Guard: negative veto/exit only. Experimental: additionally fresh positive entries.

    An event does not overwrite the individual ML signals or their validation quality.
    """
    if mode not in ('guard','experimental'): raise ValueError('Unknown event mode')
    out={**base,'critical_events':events,'critical_event_mode':mode,'critical_event_action':'none'}
    if not events: return out
    strong=[e for e in events if e['gate']=='critical_candidate']
    pos=[e for e in strong if e['direction']==1]; neg=[e for e in strong if e['direction']==-1]
    if not strong:
        return {**out,'critical_event_action':'review_only'}
    if pos and neg:
        # Don't block a pre-existing risk exit, but do not enter on contradictory evidence.
        if base['action']=='BUY' and not in_position:
            return {**out,'action':'HOLD','decision_source':'critical_event','decision_channel':'event_conflict_veto','primary_sources':[], 'critical_event_action':'veto','reason':'Conflicting critical headline candidates; no new entry'}
        return {**out,'critical_event_action':'conflict_review'}
    if neg:
        if base['action']=='SELL': return {**out,'critical_event_action':'negative_support'}
        if in_position:
            return {**out,'action':'SELL','decision_source':'critical_event','decision_channel':'critical_negative_event','primary_sources':[],'critical_event_action':'risk_exit','reason':'Research-only critical adverse headline risk override'}
        if base['action']=='BUY':
            return {**out,'action':'HOLD','decision_source':'critical_event','decision_channel':'critical_negative_veto','primary_sources':[],'critical_event_action':'veto','reason':'Critical adverse headline blocks new entry'}
        return {**out,'critical_event_action':'avoid_entry'}
    if base['action']=='BUY': return {**out,'critical_event_action':'positive_support'}
    if mode=='guard' or in_position or base['action']!='HOLD': return {**out,'critical_event_action':'positive_review'}
    if base.get('decision_source')=='conflict' or base.get('risk_sources') or any(s.get('signal')=='SELL' or s.get('risk_flags') or s.get('event_conflict') for s in base.get('signals',{}).values()):
        return {**out,'critical_event_action':'positive_blocked_by_ml_risk'}
    eligible=[]
    for e in pos:
        r = reaction(e) if reaction else {'status':'unavailable'}
        if r.get('status')=='observed_close_proxy' and abs(r['stock_return_pct'])<MAX_REACTION_PCT and abs(r['relative_return_pp'])<MAX_REACTION_PCT:
            eligible.append(e)
    if not eligible: return {**out,'critical_event_action':'positive_blocked_by_reaction'}
    return {**out,'action':'BUY','decision_source':'critical_event','decision_channel':'critical_positive_event','primary_sources':[],'critical_event_action':'experimental_entry','reason':'Research-only strong positive headline candidate; limited observed market reaction'}
