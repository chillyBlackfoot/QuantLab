"""Targeted, idempotent QuantLab report repair. Run from repository root.
Backs up changed files; no model, trading rule, database or Git modifications.
"""
from pathlib import Path
from datetime import datetime
import shutil


def replace(s, old, new):
    if new in s:
        return s
    if old not in s:
        raise ValueError('Expected source anchor missing: ' + old[:120])
    if s.count(old) != 1:
        raise ValueError('Ambiguous source anchor: ' + old[:120])
    return s.replace(old, new, 1)


RATIONALE = '''def _decision_rationale(s, action, reason, held, trading_signal):
    """Explain saved decisions without deriving new signals or inventing quality."""
    if not s:
        if trading_signal:
            return [f'Gespeichertes Strategie-Signal: {action}.',
                    'Originalbegründung: ' + _text(reason),
                    'Keine passende V2-Bewertung; die ältere Strategie wird nicht als V2-Entscheidung ausgegeben.']
        return ['Keine passende gespeicherte Entscheidung für diesen Stichtag. Daraus folgt kein HOLD-Signal.']
    from core.decision_ai_v2 import MIN_EVIDENCE, ACTION_THRESHOLD, MIN_SKILL
    body = [f'**Einstieg: {action}.** ' + _text(_REASONS.get(reason, reason))]
    labels = {'market': 'Marktmodell', 'news': 'Nachrichtenmodell', 'combined': 'Kombiniertes Modell'}
    groups = _mapping(s.get('signals'))
    for source, name in labels.items():
        g = _mapping(groups.get(source))
        if not g or g.get('status') == 'unavailable':
            body.append(f'**{name}:** Keine Prognose für diesen Stichtag; keine Stimme in der Entscheidung.')
            continue
        signal = g.get('signal')
        line = f'**{name}: {signal if signal in ("BUY", "HOLD", "SELL") else "kein Richtungssignal"}.**'
        if g.get('reason'):
            line += ' ' + _text(_REASONS.get(g['reason'], g['reason']))
        weight = _number(g.get('evidence_weight'))
        strength = _number(g.get('strength'))
        if weight is not None and weight >= 0:
            line += f' Richtungs-Evidenz: {weight:.4f} ({weight/MIN_EVIDENCE:.0%} des erforderlichen Gewichts; Mindestwert {_fmt(MIN_EVIDENCE)}).'
        if strength is not None:
            line += f' Signalstärke: {strength:+.4f} (Aktionsschwelle im Betrag {_fmt(ACTION_THRESHOLD)}).'
        # Event evidence is an independent decision channel, not another vote.
        event_status = g.get('event_status')
        if event_status == 'insufficient_quality_or_base_rate':
            line += f' Ereigniskanal: keine ausreichend qualifizierte Ereignisprognose mit gültiger Basisrate (Mindestskill {_fmt(MIN_SKILL*100, " %")}).'
        elif event_status == 'no_elevated_event':
            line += ' Ereigniskanal: keine qualifizierte Prognose mit ausreichender Erhöhung gegenüber der Basisrate.'
        elif event_status == 'elevated':
            line += ' Ereigniskanal: erhöhte qualifizierte Ereigniswahrscheinlichkeit; allein noch kein zwingender Einstieg oder Ausstieg.'
        for key, title in [('opportunity_flags', 'Chancenhinweise'), ('risk_flags', 'Risikohinweise'), ('recovery_flags', 'Erholungshinweise')]:
            flags = g.get(key)
            if isinstance(flags, list) and flags:
                line += ' ' + title + ': ' + '; '.join(_text(x) for x in flags) + '.'
        body.append(line)
    for key, label in [('primary_sources', 'Primäre Modellquellen'), ('supporting_sources', 'Unterstützende Modellquellen'), ('opposing_sources', 'Gegenläufige Modellquellen'), ('risk_sources', 'Risikobegrenzende Modellquellen'), ('recovery_sources', 'Erholungshinweise aus')]:
        sources = s.get(key)
        if isinstance(sources, list) and sources:
            body.append(label + ': ' + ', '.join(labels.get(x, _text(x)) for x in sources if isinstance(x, str)) + '.')
    if s.get('critical_event_action') not in (None, 'none'):
        body.append('Gespeicherte Intervention des News-Risikofilters: ' + _text(s['critical_event_action']) + '.')
        for e in s.get('critical_events', []) or []:
            if isinstance(e, dict) and e.get('gate') == 'critical_candidate' and e.get('title'):
                body.append('Berücksichtigter kritischer Nachrichtenkandidat: ' + _text(e['title']) + '.')
    if s.get('decision_source') == 'conflict':
        body.append('Die gespeicherte Entscheidung enthält einen Konflikt; es wird keine künstliche Mehrheit aus korrelierten Modellen berechnet.')
    if s.get('decision_channel'):
        channel = {'direction': 'Richtungsprognose', 'upside_event': 'erhöhte Aufwärtsereignis-Wahrscheinlichkeit', 'downside_event': 'erhöhte Abwärtsereignis-Wahrscheinlichkeit'}.get(s['decision_channel'], _text(s['decision_channel']))
        body.append('Entscheidungskanal: ' + channel + '.')
    if held:
        held_reason = s.get('if_held_reason')
        body.append(f'**Bestehende Position: {held}.**' + (' ' + _text(_REASONS.get(held_reason, held_reason)) if held_reason else ''))
    body.append('Markt- und Nachrichtenkennzahlen sind ergänzender Kontext. Fehlende Alt-Engine-Scores werden nicht geschätzt; sie ändern die gespeicherte V2-Entscheidung nicht.')
    return body


'''


def generator(s):
    if 'def generate_company_report(' not in s or 'unified_v1' not in s:
        raise ValueError('Unified generator missing; pull current developer-a first.')
    if 'def _decision_rationale(s, action, reason, held, trading_signal):' not in s:
        s = replace(s, 'def generate_company_report(report, *, trading_signal=None, news_features=None, articles=(), max_articles=5):', RATIONALE + 'def generate_company_report(report, *, trading_signal=None, news_features=None, articles=(), max_articles=5):')
    s = replace(s, "('Executive Summary',[decision,summary_market,n['summary'],forecast_summary,relationship,rec])", "('Executive Summary',[decision,summary_market,n['summary'],forecast_summary,rec])")
    s = replace(s, "('Bull & Bear Case',[relationship,'**Chancen:** '", "('Market-News Relationship',[relationship or 'Ein gerichteter Vergleich ist mangels zeitlich passender Markt- und Nachrichtenevidenz nicht möglich.']),\n              ('Bull & Bear Case',['**Chancen:** '")
    # Preserve older original report behavior; only alter the unified section list.
    s = replace(s, "              ('Final Assessment',[f'Dokumentiertes Signal: {action}.'", "              ('Decision Rationale',_decision_rationale(s,action,reason,held,trading_signal)),\n              ('Final Assessment',[f'Dokumentiertes Signal: {action}.'")
    return s


def workspace(s):
    if "report['v2_forecast']=signal" not in s:
        s = replace(s,"        report['v2_action']=signal.get('action');", "        report['v2_forecast']=signal\n        report['v2_action']=signal.get('action');")
    if "report_layout='unified_v1'" not in s:
        start=s.index('    text=generate_research_report(report,news_features=features,articles=articles)',s.index('def render_research(report):'))
        end=s.index('\n\ndef signal_report(',start)
        s=s[:start]+"    context=dict(report,report_layout='unified_v1')\n    return generate_research_report(context,news_features=features,articles=articles)\n"+s[end:]
    return s


def app(s):
    s=replace(s,"display_markdown(W.render_research(r),ticker,r['as_of'],summary=S.research_summary(r,match))","display_markdown(W.render_research(r),ticker,r['as_of'])")
    s=replace(s,"display_markdown(W.render_research(dict(r,research_articles=extra)),r['ticker'],r['as_of'],scope='original_event')","display_markdown(W.render_research(dict(r,research_articles=extra,v2_forecast=matching_forecast(snapshot,r))),r['ticker'],r['as_of'],scope='original_event')")
    s=replace(s,'def display_markdown(raw_report,ticker,cutoff,scope="report",summary=None):','def display_markdown(raw_report,ticker,cutoff,scope="report"):')
    if '    if summary:\n        st.markdown(summary)\n' in s:
        s=s.replace('    if summary:\n        st.markdown(summary)\n','',1)
        start=s.index('        if summary:\n',s.index('def display_markdown(')); end=s.index('        st.markdown(formatted)',start)
        s=s[:start]+s[end:]
    s=replace(s,"(summary+'\\n\\n---\\n\\n'+canonical) if summary else canonical",'canonical')
    old="    if match:\n        st.caption('Daily AI signal: '+str(match.get('action','UNAVAILABLE'))+' · the report’s original Opportunity Engine assessment is separate.')\n"
    s=s.replace(old,'',1)
    start=s.find("    st.divider()\n    st.subheader('Decision at a glance')",s.index('def reports_page('))
    if start!=-1:
        end=s.index("    if mode=='live':\n        now=pd.Timestamp.now",start)
        s=s[:start]+s[end:]
    return s


def analyst(s):
    # Keep enriching old unified downloads as well as new ones.
    s=replace(s,"'decision_rationale':'Final Assessment','market_analysis'", "'decision_rationale':('Decision Rationale' if '\\n## Decision Rationale\\n' in report else 'Final Assessment'),'market_analysis'")
    s=replace(s,"'market_news_relationship':'Bull & Bear Case','counterarguments'", "'market_news_relationship':('Market-News Relationship' if '\\n## Market-News Relationship\\n' in report else 'Bull & Bear Case'),'counterarguments'")
    return s


def unified_tests(s):
    s=replace(s,"HEADINGS=['Executive Summary','Market Analysis','News Analysis','AI Forecast','Bull & Bear Case','Final Assessment','Sources']", "HEADINGS=['Executive Summary','Market Analysis','News Analysis','AI Forecast','Market-News Relationship','Bull & Bear Case','Decision Rationale','Final Assessment','Sources']")
    return s


def workspace_tests(s):
    if "assert r['v2_forecast']==signal" not in s:
        s=replace(s,"    assert r['v2_action']=='BUY' and r['origin']=='daily_research' and seen[0]['data_status']=='partial'", "    assert r['v2_action']=='BUY' and r['origin']=='daily_research' and seen[0]['data_status']=='partial'\n    assert r['v2_forecast']==signal")
    if "'v2_forecast' not in r2" not in s:
        s=replace(s,"    assert 'v2_action' not in r2", "    assert 'v2_action' not in r2 and 'v2_forecast' not in r2")
    anchor="        assert report['as_of']==AT and news_features=={'ticker':'SAP.DE'} and articles==[{'title':'Evidence'}]"
    if "assert report['report_layout']=='unified_v1'" not in s:
        s=replace(s,anchor,anchor+"\n        assert report['report_layout']=='unified_v1' and report['v2_reason']=='Real reason'")
    return replace(s,"    assert 'Existing report generator output' in text and 'Signal: BUY' in text and 'Real reason' in text", "    assert text == 'Existing report generator output'")


def polish_tests(s):
    old="    assert daily.index('display_markdown(W.render_research(r)')<daily.index(\"st.subheader('Relevant news')\")"
    new="    assert daily.index('display_markdown(W.render_research(r)')<daily.index(\"with st.expander('Price chart and model details')\")\n    assert \"S.research_summary\" not in daily\n    assert \"st.subheader('Relevant news')\" not in daily"
    return replace(s,old,new)


NEW_TESTS = '''"""Regression tests for the real unified report's decision rationale."""
from copy import deepcopy
from intelligence_engine.report_generator import generate_research_report
from test_unified_research_report import report


def rationale(text):
    return text.split('## Decision Rationale\\n',1)[1].split('\\n## Final Assessment',1)[0]


def test_rationale_preserves_decision_and_explains_evidence():
    r=report()
    g=r['v2_forecast']['signals']['market']
    g.update(evidence_weight=.01546,strength=-.021,event_status='no_elevated_event',reason='Insufficient validation-qualified directional evidence',risk_flags=['20d observed risk flag'])
    before=deepcopy(r)
    text=generate_research_report(r)
    sec=rationale(text)
    assert '**Einstieg: HOLD.**' in sec and '**Bestehende Position: SELL.**' in sec
    assert 'Mindestwert 0,08' in sec and 'Aktionsschwelle im Betrag 0,35' in sec
    assert 'Nachrichtenmodell:** Keine Prognose' in sec and 'observed risk flag' in sec
    assert 'keine qualifizierte Prognose mit ausreichender Erhöhung' in sec
    assert text.count('## Decision Rationale\\n')==1 and text.count('## Market-News Relationship\\n')==1
    assert before==r


def test_rationale_does_not_infer_hold_from_missing_or_future_forecast():
    r=report();r['v2_forecast']['as_of']='2026-11-28T17:00:00+00:00'
    sec=rationale(generate_research_report(r))
    assert 'Daraus folgt kein HOLD-Signal' in sec and '**Einstieg: HOLD.**' not in sec


def test_rationale_retains_actual_buy_and_conflict_reasons():
    r=report();s=r['v2_forecast'];s.update(action='BUY',reason='market provides strongest qualified BUY signal',primary_sources=['market'],decision_channel='upside_event')
    sec=rationale(generate_research_report(r));assert '**Einstieg: BUY.**' in sec and 'Primäre Modellquellen: Marktmodell' in sec and 'Aufwärtsereignis' in sec
    s.update(action='HOLD',reason='Material disagreement between model sources',decision_source='conflict',opposing_sources=['combined'])
    sec=rationale(generate_research_report(r));assert '**Einstieg: HOLD.**' in sec and 'Gegenläufige Modellquellen: Kombiniertes Modell' in sec and 'keine künstliche Mehrheit' in sec
'''


def main():
    root=Path.cwd()
    transforms={'intelligence_engine/report_generator.py':generator,'dashboard/workspace.py':workspace,'dashboard/app.py':app,'intelligence_engine/llm_research_analyst.py':analyst,'tests/test_unified_research_report.py':unified_tests,'dashboard_tests/test_workspace.py':workspace_tests}
    if (root/'dashboard_tests/test_dashboard_polish.py').is_file():
        transforms['dashboard_tests/test_dashboard_polish.py']=polish_tests
    changes={}
    try:
        for rel,fn in transforms.items():
            source=(root/rel).read_text(encoding='utf-8-sig'); new=fn(source); compile(new,rel,'exec')
            if new!=source: changes[rel]=new
        rel='tests/test_report_rationale.py'; compile(NEW_TESTS,rel,'exec')
        if not (root/rel).exists(): changes[rel]=NEW_TESTS
        elif (root/rel).read_text(encoding='utf-8-sig')!=NEW_TESTS:
            raise ValueError('Existing rationale test differs; refusing overwrite.')
    except (ValueError,OSError,SyntaxError) as exc:
        raise SystemExit('No files changed: '+str(exc))
    backup=root/'data'/'report-backups'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    for rel in changes:
        p=root/rel
        if p.exists():
            b=backup/rel; b.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(p,b)
    for rel,new in changes.items():
        (root/rel).write_text(new,encoding='utf-8',newline='\n');print('Updated:',rel)
    print('Backups:',backup if changes else 'None needed; already applied')
    print('Run: python -m pytest dashboard_tests/test_workspace.py tests/test_unified_research_report.py tests/test_report_rationale.py -q')

if __name__=='__main__': main()
