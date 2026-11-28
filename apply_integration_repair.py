"""Targeted repair for the unified report integration and exit diagnostics.
Run from QuantLab root. Leaves colleague's generator, presenter, and models untouched.
"""
from pathlib import Path
import re
import shutil
from datetime import datetime


def replace(s, old, new):
    if old not in s:
        if new in s: return s
        raise ValueError('Expected source anchor not found: '+old[:120])
    if s.count(old)!=1: raise ValueError('Ambiguous anchor: '+old[:120])
    return s.replace(old,new,1)


def workspace(s):
    if "report['v2_forecast']=signal" not in s:
        s=replace(s,"        report['v2_action']=signal.get('action');", "        report['v2_forecast']=signal\n        report['v2_action']=signal.get('action');")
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
    # Avoid reprinting report decisions, news, and market metrics outside the canonical report.
    start=s.index('    st.divider()\n    st.subheader(\'Decision at a glance\')',s.index('def reports_page(')) if "    st.divider()\n    st.subheader('Decision at a glance')" in s else -1
    if start!=-1:
        end=s.index("    if mode=='live':\n        now=pd.Timestamp.now",start)
        s=s[:start]+s[end:]
    # Preserve the existing navigation and chart; explain which policy is actually selected.
    s=s.replace("'renewal':'Reassess at the original forecast horizon; exit if positive evidence does not renew within five sessions. No fixed loss cap in this policy.'", "'renewal':'Reassess at the forecast horizon. A renewed thesis can extend the holding period even when the price falls. No trailing stop or fixed loss cap.'")
    # New optional comparison information, not a change to the backtest policy.
    old="        elif exit_status:st.caption(exit_status)"
    new="        elif exit_status:\n            st.caption(exit_status)\n            if policy=='renewal' and exit_status.startswith('No SELL'):\n                st.caption('To check protection against a reversal, select Profit protection or Combined safeguards above.')"
    s=replace(s,old,new)
    return s


def exit_review(s):
    s=replace(s,'    state=None\n    if review is None:', '    state=None\n    renewals=[]\n    initial_horizon=None\n    if review is None:')
    s=replace(s,"        state=PositionReview(entry_price=entry,entry_index=1,plan=plan)","        state=PositionReview(entry_price=entry,entry_index=1,plan=plan)\n        initial_horizon=plan.get('horizon')")
    s=replace(s,'        reason=review(row,decision)\n        if reason:',"        previous=state.renewals if state is not None else 0\n        reason=review(row,decision)\n        if state is not None and state.renewals>previous:\n            renewals.append(f\"{row['date']} → session {state.plan.get('expires_index')}\")\n        if reason:")
    s=replace(s,"    return None, 'No SELL signal within the reviewed sessions.'", "    status='No SELL signal within the reviewed sessions.'\n    if state is not None and policy in ('renewal','adaptive'):\n        status+=f' Initial forecast: {initial_horizon} sessions. Thesis renewals: {state.renewals}.'\n        if renewals: status+=' '+ '; '.join(renewals)+'.'\n        expires=state.plan.get('expires_index')\n        if expires is not None: status+=f' Current thesis expiry: session {expires}; five-session grace period if not renewed.'\n    return None,status")
    return s


def automation(s):
    old='        st.caption(f\'{label} · {state} · last successful: {time_label(record.get("last_success"))}\')'
    new='''        details=record.get('details') or {}
        coverage=details.get('evaluated')
        expected=details.get('expected')
        if coverage is not None and expected is not None:
            st.caption(f'{label} · {state} · {coverage}/{expected} companies evaluated')
        else:
            st.caption(f'{label} · {state}')
        if record.get('last_success'):
            st.caption('Last complete: '+time_label(record['last_success']))
        elif state=='partial':
            st.caption('Last partial update: '+time_label(record.get('finished_at'))+' · no complete update yet')
        if state in ('partial','failed'):
            with st.expander(label+' update details'):
                if record.get('error'): st.write(record['error'])
                for key,title in [('market_errors','Market data'),('news_errors','News'),('report_errors','Reports')]:
                    errors=details.get(key) or {}
                    if errors:
                        st.write(f'{title}: {len(errors)} errors')
                        for ticker,error in list(errors.items())[:8]: st.caption(f'{ticker}: {error}')
                if details.get('benchmark_error'): st.write(details['benchmark_error'])
                if details.get('event_probe_error'): st.write(details['event_probe_error'])
                if record.get('log'): st.caption('Log: '+str(record['log']))'''
    return replace(s,old,new)


def workspace_test(s):
    s=s.replace("    assert r['v2_action']=='BUY' and r['origin']=='daily_research' and seen[0]['data_status']=='partial'", "    assert r['v2_action']=='BUY' and r['origin']=='daily_research' and seen[0]['data_status']=='partial'\n    assert r['v2_forecast']==signal") if "assert r['v2_forecast']==signal" not in s else s
    s=s.replace("    assert 'v2_action' not in r2", "    assert 'v2_action' not in r2 and 'v2_forecast' not in r2") if "'v2_forecast' not in r2" not in s else s
    anchor="        assert report['as_of']==AT and news_features=={'ticker':'SAP.DE'} and articles==[{'title':'Evidence'}]"
    if "assert report['report_layout']=='unified_v1'" not in s:
        s=replace(s,anchor,anchor+"\n        assert report['report_layout']=='unified_v1' and report['v2_reason']=='Real reason'")
    return replace(s,"    assert 'Existing report generator output' in text and 'Signal: BUY' in text and 'Real reason' in text", "    assert text == 'Existing report generator output'")


def polish_test(s):
    old = """    assert daily.index('display_markdown(W.render_research(r)')<daily.index("st.subheader('Relevant news')")"""
    new = """    assert daily.index('display_markdown(W.render_research(r)')<daily.index("with st.expander('Price chart and model details')")
    assert "S.research_summary" not in daily
    assert "st.subheader('Relevant news')" not in daily"""
    return replace(s,old,new)


def main():
    root=Path.cwd()
    generator=(root/'intelligence_engine/report_generator.py').read_text(encoding='utf-8-sig')
    if 'def generate_company_report(' not in generator or 'unified_v1' not in generator:
        raise SystemExit('First pull the current developer-a branch with the unified report generator.')
    transforms={'dashboard/workspace.py':workspace,'dashboard/app.py':app,'dashboard/exit_review.py':exit_review,'dashboard/automation_status.py':automation,'dashboard_tests/test_workspace.py':workspace_test,'dashboard_tests/test_dashboard_polish.py':polish_test}
    changes={}
    for rel,fn in transforms.items():
        p=root/rel
        if rel=='dashboard_tests/test_dashboard_polish.py' and not p.exists():
            continue  # optional test from an earlier local dashboard package
        source=p.read_text(encoding='utf-8-sig'); new=fn(source)
        compile(new,rel,'exec')
        if source!=new: changes[rel]=new
    backup=root/'data'/'integration-backups'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    for rel,new in changes.items():
        b=backup/rel;b.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/rel,b)
    for rel,new in changes.items():
        (root/rel).write_text(new,encoding='utf-8',newline='\n');print('Updated:',rel)
    print('Backups:',backup,'\nNo Git commits or model changes.')

if __name__=='__main__':main()
