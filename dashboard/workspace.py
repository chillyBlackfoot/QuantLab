"""Dashboard integration: use saved forecasts, price evidence and existing report services.
No training, simulated orders, fabricated risk scores or backdated observed news.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import timedelta
import sqlite3
import re
import pandas as pd
from dashboard.presentation import aware, price_frame, number


def replay_dates(path):
    if not Path(path).is_file(): return []
    df=pd.read_csv(path,usecols=['as_of','model_group','decision_eligible'])
    values=df.loc[(df.model_group=='market') & df.decision_eligible.astype(str).str.lower().eq('true'),'as_of'].unique()
    return sorted({t.isoformat() for v in values if (t:=aware(v)) is not None}, reverse=True)


def replay_snapshot(run, at, prices, articles, watchlist):
    """Reuse Decision AI and event guard, exactly as the saved V2 replay CLI."""
    from ml_engine.live_v2 import build_snapshot
    from core.critical_events import build_event_index
    from core.decision_ai_v2 import load_quality, load_forecasts, stamp
    at=stamp(at); run=Path(run)
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'session.csv'
        first=True
        cutoffs=set()
        for chunk in pd.read_csv(run/'forecasts.csv',chunksize=20000,dtype=str,keep_default_na=False):
            times=pd.to_datetime(chunk.as_of,utc=True)
            cutoffs.update(t.to_pydatetime() for t in times.unique() if t<=pd.Timestamp(at))
            selected=chunk.loc[times==pd.Timestamp(at)]
            if not selected.empty:
                selected.to_csv(path,index=False,mode='w' if first else 'a',header=first);first=False
        if first: raise ValueError('No saved forecasts for this session')
        forecasts=load_forecasts(path,require_base_rates=True)
    quality=load_quality(run/'selected_models.csv')
    day=pd.Timestamp(at).tz_convert('Europe/Berlin').date().isoformat()
    close={}
    if not prices.empty:
        for r in prices.loc[prices.date.astype(str)==day].itertuples():
            p=number(r.close)
            if p is not None and p>0: close[r.ticker]=p
    # Even the event audit excludes article versions not available at this replay cutoff.
    articles=[a for a in articles if (v:=aware(a.get('available_at'))) is not None and (pub:=aware(a.get('published_at'))) is not None and pub<=v<=pd.Timestamp(at)]
    events,diag=build_event_index(articles,cutoffs)
    counts={}
    if articles:
        from ml_engine.features import news_features_v2
        counts={t:int(news_features_v2(articles,t,at)['article_count_90d']) for t in watchlist}
    return build_snapshot(forecasts,quality,at,watchlist,mode='historical_replay',counts=counts,prices=close,news_status='reconstructed_archive' if articles else 'archive_missing',event_index=events,event_diagnostics=diag)


def archived_news(articles, at, hours=72):
    """Historical reconstruction only; do NOT pass it off as observed news."""
    cutoff=aware(at)
    if cutoff is None: return []
    found={}
    for a in articles:
        p,v=aware(a.get('published_at')),aware(a.get('available_at'))
        if p is None or v is None or not cutoff-pd.Timedelta(hours=hours)<p<=v<=cutoff: continue
        k=(a.get('ticker'),a.get('article_id'))
        if not all(k): continue
        if k not in found or v>found[k][0]: found[k]=(v,a)
    merged={}
    for _,a in found.values():
        b=dict(a, direct_tickers=[a['ticker']], verification_status='Reconstructed historical archive; original version not verified')
        # Never display a score computed after the selected cutoff.
        for key in ('sentiment_score','economic_impact_score','risk_score','sentiment_confidence'):
            s=aware(a.get('enrichment_scores_available_at') or a.get('scores_available_at'))
            if s is None or not aware(a['available_at'])<=s<=cutoff: b.pop(key,None)
        s=aware(a.get('scores_available_at'))
        if s is None or not aware(a['available_at'])<=s<=cutoff:
            for key in ('relevance_score','economic_relevance_score','source_score','priority_score'): b.pop(key,None)
        # Keep ticker-specific sentiment and evidence association separate.
        merged[(a['ticker'],a['article_id'])]=b
    return sorted(merged.values(),key=lambda a:(aware(a['published_at']),str(a['ticker'])),reverse=True)


def daily_market(stock, dax, ticker, at):
    """Run the actual backend daily assessment on common completed sessions only."""
    from ml_engine.dataset import assess_daily, session_cutoff
    import exchange_calendars as xc
    cutoff=aware(at)
    if cutoff is None: raise ValueError('Invalid cutoff')
    day=cutoff.tz_convert('Europe/Berlin').date()
    if aware(session_cutoff(day))!=cutoff: raise ValueError('Daily assessment requires the original daily cutoff')
    cal=xc.get_calendar('XETR')
    # A complete indicator window (253 sessions, same as market_frame).
    dates=cal.sessions_in_range(str(day-timedelta(days=550)),str(day))[-253:]
    dates=pd.DatetimeIndex(dates).tz_localize(None).normalize()
    if len(dates)!=253 or dates[-1].date()!=day: raise ValueError('No complete session window')
    a,b=price_frame(stock),price_frame(dax)
    required=['open','high','low','close']
    for f in (a,b):
        if not all(c in f for c in required) or not dates.isin(f.index).all(): raise ValueError('Incomplete daily price window')
        if not (f.loc[dates,required]>0).all().all(): raise ValueError('Invalid daily prices')
    a,b=a.loc[dates].copy(),b.loc[dates].copy()
    for f in (a,b):
        if 'volume' not in f:f['volume']=float('nan')
        f.index=f.index.date
    result=assess_daily(ticker,a,b,cutoff)
    result.update(ticker=ticker,as_of=cutoff.isoformat(),data_status='ok',sources=[{'provider':'Yahoo Finance via yfinance','ticker':ticker,'url':f'https://finance.yahoo.com/quote/{ticker}/history/','price_timestamp':cutoff.isoformat()}])
    return result


def research_context(ticker, mode, cutoff, market, signal=None, articles=()):
    """A daily research context, not a persisted worker InvestmentReport."""
    from core.decision_engine import build_report
    cutoff=aware(cutoff)
    if cutoff is None or market.get('ticker')!=ticker or aware(market.get('as_of'))!=cutoff: raise ValueError('Mismatched daily market context')
    at=cutoff.isoformat()
    articles=company_articles(articles,ticker,at)
    if mode=='live':
        from intelligence_engine.news_evidence import analyze_news
        try:news=analyze_news(ticker,at)
        except (OSError,sqlite3.Error,ValueError,TypeError,KeyError) as exc:
            news={'ticker':ticker,'as_of':at,'data_status':'unavailable','summary':f'News evidence unavailable: {type(exc).__name__}','sources':[],'opportunities':[],'risks':[]}
    else:
        news={'ticker':ticker,'as_of':at,'data_status':'partial' if articles else 'unavailable','assessment_method':'reconstructed_archive','summary':f'{len(articles)} matching historical headline records; reconstructed context, not a verified original NewsAssessment.','sources':[],'opportunities':[],'risks':[]}
    # The legacy opportunity engine must retain its real evidence gate.
    report=build_report(market,news,as_of=at,mode=mode)
    report.update(report_id=f'daily:{mode}:{ticker}:{at}',event_key=f'daily:{ticker}:{at}',origin='daily_research',trigger_origin='market' if market.get('triggered') else None)
    report['research_articles']=company_articles(articles,ticker,at)
    if signal is not None and signal.get('ticker')==ticker and aware(signal.get('as_of'))==cutoff:
        report['v2_action']=signal.get('action'); report['v2_reason']=signal.get('reason');report['v2_source']=signal.get('decision_source');report['v2_held_action']=signal.get('if_held_action');report['v2_held_reason']=signal.get('if_held_reason')
    return report


def _plain_md(value):
    return re.sub(r"([\\`*_{}\[\]<>|!#~$])",r"\\\1"," ".join(str(value or 'Unavailable').split()))


def render_research(report):
    from intelligence_engine.research_report_service import read_news_evidence
    from intelligence_engine.report_generator import generate_research_report
    at=aware(report.get('as_of')); ticker=report['ticker']; mode=report['mode']
    if at is None: raise ValueError('Invalid report cutoff')
    try:features,articles=read_news_evidence(ticker,at.to_pydatetime()) if mode=='live' else (None,[])
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):features,articles=None,[]
    text=generate_research_report(report,news_features=features,articles=articles)
    evidence=evidence_markdown(report.get('research_articles',[]),ticker,at,reconstructed=mode=='replay')
    if evidence:
        text=text.replace('Keine zulässige NewsAssessment-Zusammenfassung verfügbar.', 'Keine vollständige NewsAssessment; vorhandene Nachrichtenevidenz siehe zusätzlichen News-Abschnitt.')
        text+=evidence
    if report.get('v2_action') in ('BUY','HOLD','SELL','UNAVAILABLE'):
        text+='\n## Daily V2 Decision AI (separate research signal)\n\n'
        text+=f"- Signal: {_plain_md(report['v2_action'])}\n- Primary source: {_plain_md(report.get('v2_source'))}\n- Reason: {_plain_md(report.get('v2_reason'))}\n- If already held: {_plain_md(report.get('v2_held_action'))} — {_plain_md(report.get('v2_held_reason'))}\n\nThis is the saved daily model signal, not the legacy simulated Trading Engine signal or an executed order.\n"
    return text


def signal_report(ticker, mode, session=None):
    from intelligence_engine.research_report_service import read_saved_signal, render_saved_signal
    s=read_saved_signal(ticker,session=session,mode=mode)
    return (s,render_saved_signal(s)) if s is not None else (None,None)


def company_articles(articles, ticker, cutoff, *, hours=90*24):
    """Known article versions only, for one ticker and a stated evidence cutoff."""
    at=aware(cutoff)
    if at is None: return []
    selected={}
    for a in articles:
        if ticker not in (a.get('direct_tickers') or [a.get('ticker')]): continue
        pub=aware(a.get('published_at')); seen=aware(a.get('available_at') or a.get('observed_at'))
        if pub is None or seen is None or not at-pd.Timedelta(hours=hours)<pub<=seen<=at: continue
        key=a.get('article_id') or a.get('article_key') or a.get('url') or a.get('title')
        if not key: continue
        if key not in selected or seen>selected[key][0]: selected[key]=(seen,a)
    return sorted([a for _,a in selected.values()],key=lambda a:aware(a['published_at']),reverse=True)


def observed_news_rows(path, cutoff):
    """Use the actual inference input converter, including stored FinBERT scores."""
    from ml_engine.live_v2 import observed_articles
    at=aware(cutoff)
    if at is None: return []
    rows,_=observed_articles(path,at.to_pydatetime())
    return [dict(a,direct_tickers=[a['ticker']],verification_status='Observed in news database; not independently verified') for a in rows]


def evidence_markdown(articles, ticker, cutoff, *, reconstructed=False, max_articles=8):
    from urllib.parse import urlsplit
    rows=company_articles(articles,ticker,cutoff)
    if not rows: return ''
    recent=company_articles(rows,ticker,cutoff,hours=72)
    scope='Reconstructed historical headlines' if reconstructed else 'Observed news records'
    out=['','## Additional company news evidence','',f'{scope}: {len(recent)} records in the last 72 hours; {len(rows)} in the last 90 days at the stated cutoff.', 'Older headlines are context, not new events. Evidence is not a complete NewsAssessment and was not necessarily an input to the original decision.','']
    for a in rows[:max_articles]:
        out.append(f"- **{_plain_md(a.get('title') or a.get('headline'))}** — {_plain_md(a.get('publisher') or a.get('provider') or a.get('source'))}; {_plain_md(a.get('published_at'))}")
        url=a.get('url')
        if isinstance(url,str) and not any(c.isspace() or c in '<>' for c in url):
            try:
                parts=urlsplit(url)
                if parts.scheme in ('https','http') and parts.hostname: out[-1]+=f' — [Source](<{url}>)'
            except ValueError: pass
        scores=[]
        for label,key in [('Economic relevance','economic_relevance_score'),('Source score','source_score'),('Sentiment','sentiment_score'),('Economic impact','economic_impact_score')]:
            n=number(a.get(key))
            if n is not None: scores.append(f'{label}: {n:.1f}')
        if scores: out.append('  '+ '; '.join(scores))
    return '\n'.join(out)+'\n'


def snapshot_signal_rows(snapshot):
    """One row per saved decision, explicitly distinguishing entry and held-position review."""
    return [{'ticker':r['ticker'],'entry':r.get('action') or 'UNAVAILABLE','held':r.get('if_held_action') or 'UNAVAILABLE','source':r.get('decision_source'),'reason':r.get('reason'),'price':r.get('price')} for r in snapshot.get('companies',[]) if r.get('ticker')]


def signal_candidates(snapshot):
    return [r for r in snapshot.get('companies',[]) if r.get('market_status')=='evaluated' and (r.get('action')=='BUY' or r.get('if_held_action')=='SELL')]


def compact_research(report, signal=None):
    """Render one English report; keep live news separate from the saved decision."""
    from datetime import datetime, timezone
    import sqlite3
    import re
    from dashboard.presentation import aware
    from intelligence_engine.report_generator import generate_company_report

    data = dict(report)
    data.pop('v2_forecast', None)
    data.pop('current_news_context', None)

    at = aware(data.get('as_of'))

    if at is None:
        raise ValueError('Invalid report cutoff')

    matched = (
        isinstance(signal, dict)
        and signal.get('ticker') == data.get('ticker')
        and aware(signal.get('as_of')) == at
        and data.get('mode') in ('live', 'replay')
        and signal.get('research_only') is True
        and signal.get('market_status') == 'evaluated'
        and signal.get('action') in ('BUY', 'HOLD', 'SELL')
        and isinstance(signal.get('reason'), str)
        and bool(signal['reason'].strip())
    )

    if matched:
        data['v2_forecast'] = signal

    # Read existing news without changing the original model cutoff.
    if (
        data.get('mode') == 'live'
        and data.get('origin') == 'daily_research'
    ):
        from intelligence_engine.news_evidence import analyze_news_context

        now = datetime.now(timezone.utc)

        if now > at.to_pydatetime():
            try:
                data['current_news_context'] = analyze_news_context(
                    data['ticker'],
                    now,
                    market_cutoff=at.to_pydatetime()
                )

            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                data['current_news_context'] = {
                    'ticker': data['ticker'],
                    'as_of': now.isoformat(),
                    'market_cutoff': at.isoformat(),
                    'assessment_method': 'news_context_v1',
                    'evidence_status': 'read_error',
                    'windows': {},
                    'sources': [],
                }

    raw = generate_company_report(data)

    # Preserve the compact dashboard layout.
    allowed = {
        'Executive Summary',
        'Market Analysis',
        'News Analysis',
        'Sources'
    }

    if matched and any(
        isinstance(g, dict) and g.get('forecasts')
        for g in (signal.get('signals') or {}).values()
    ):
        allowed.add('AI Forecast')

    original = data.get('assessment')
    event_note = ''

    if (
        data.get('origin') != 'daily_research'
        and not matched
        and original in (
            'INVESTIGATE',
            'MONITOR',
            'SKIP',
            'HIGH_RISK',
            'INSUFFICIENT_EVIDENCE'
        )
    ):
        event_note = (
            '\n\n**Stored event assessment:** '
            + original
            + '. No separate V2 signal for this event cutoff.'
        )

    sections = re.split(r'(?m)(?=^## )', raw)
    out = [sections[0].rstrip()]

    for part in sections[1:]:
        heading = part.splitlines()[0][3:].strip()

        if heading not in allowed:
            continue

        body = part.rstrip()

        if heading == 'Executive Summary' and event_note:
            body += event_note

        out.append(body)

    return '\n\n'.join(out).rstrip() + '\n'
