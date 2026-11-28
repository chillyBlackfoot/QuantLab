"""Apply the report refactor to the shared QuantLab checkout (base 75e0c95).
Run from the project root: python path/to/apply_report_refactor.py
No Git staging, commits, database modifications or network calls.
"""
from pathlib import Path
import hashlib
import subprocess
import sys
import re

ROOT = Path.cwd()
PACKAGE = Path(__file__).resolve().parent
BASE = {
    'intelligence_engine/report_generator.py': '82d12503cfc76e0ff9f35e4d7449e0787e68c2bf',
    'intelligence_engine/llm_research_analyst.py': '538e3f5a4a7da619ed82e283cd044662ca618124',
    'intelligence_engine/report_presentation.py': '3dbd56c23d0236c2f1818f7ce9d1df27e6ff6cf1',
    'dashboard/workspace.py': 'f34ca470e4ba38c747a1d4ad7f21a770993de49c',
    'dashboard/app.py': 'a74c1aaa03be30421abea90e509066577686e85b',
    'dashboard_tests/test_workspace.py': 'c57e70890cdbf46fc91a275d22a6d6bf663c1ffe',
}


def require_replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Expected exactly one match: '+old[:100])
    return text.replace(old,new,1)


def patch_workspace(s):
    anchor = "        report['v2_action']=signal.get('action');"
    s = require_replace(s,anchor,"        report['v2_forecast']=signal\n"+anchor)
    start=s.index('    text=generate_research_report(report,news_features=features,articles=articles)',s.index('def render_research(report):'))
    end=s.index('\n\ndef signal_report(',start)
    s=s[:start]+"    context=dict(report,report_layout='unified_v1')\n    return generate_research_report(context,news_features=features,articles=articles)\n"+s[end:]
    return s


def patch_app(s):
    s=require_replace(s,"display_markdown(W.render_research(r),ticker,r['as_of'],summary=S.research_summary(r,match))", "display_markdown(W.render_research(r),ticker,r['as_of'])")
    s=require_replace(s,"display_markdown(W.render_research(dict(r,research_articles=extra)),r['ticker'],r['as_of'],scope='original_event')", "display_markdown(W.render_research(dict(r,research_articles=extra,v2_forecast=matching_forecast(snapshot,r))),r['ticker'],r['as_of'],scope='original_event')")
    s=require_replace(s,'def display_markdown(raw_report,ticker,cutoff,scope="report",summary=None):','def display_markdown(raw_report,ticker,cutoff,scope="report"):')
    s=require_replace(s,'    if summary:\n        st.markdown(summary)\n','')
    start=s.index('        if summary:\n',s.index('def display_markdown('))
    end=s.index('        st.markdown(formatted)',start)
    s=s[:start]+s[end:]
    s=require_replace(s,"(summary+'\\n\\n---\\n\\n'+canonical) if summary else canonical",'canonical')
    return s


def patch_workspace_test(s):
    s=require_replace(s,"    assert r['v2_action']=='BUY' and r['origin']=='daily_research' and seen[0]['data_status']=='partial'", "    assert r['v2_action']=='BUY' and r['origin']=='daily_research' and seen[0]['data_status']=='partial'\n    assert r['v2_forecast']==signal")
    s=require_replace(s,"    assert 'v2_action' not in r2", "    assert 'v2_action' not in r2 and 'v2_forecast' not in r2")
    s=require_replace(s,"        assert report['as_of']==AT and news_features=={'ticker':'SAP.DE'} and articles==[{'title':'Evidence'}]", "        assert report['as_of']==AT and news_features=={'ticker':'SAP.DE'} and articles==[{'title':'Evidence'}]\n        assert report['report_layout']=='unified_v1' and report['v2_reason']=='Real reason'")
    s=require_replace(s,"    assert 'Existing report generator output' in text and 'Signal: BUY' in text and 'Real reason' in text", "    assert text == 'Existing report generator output'  # no extra summary generated in the adapter")
    return s


def git_blob(path):
    r=subprocess.run(['git','rev-parse','HEAD:'+path.relative_to(ROOT).as_posix()],cwd=ROOT,capture_output=True,text=True,check=True)
    return r.stdout.strip()


def main():
    if not (ROOT/'dashboard/app.py').is_file() or not (ROOT/'intelligence_engine/report_generator.py').is_file():
        raise SystemExit('Run from your QuantLab repository root.')
    # Do not overwrite colleague changes. Check all tracked target files for
    # staged or unstaged edits, then match the verified base revision.
    targets=list(BASE)+['tests/test_unified_research_report.py']
    status=subprocess.run(['git','status','--porcelain','--',*targets],capture_output=True,text=True,check=True).stdout.strip()
    if status:
        raise SystemExit('Target files have local changes. Commit or back them up before applying:\n'+status)
    changes={}
    for rel,sha in BASE.items():
        path=ROOT/rel
        if git_blob(path)!=sha:
            raise SystemExit(f'{rel} differs from verified base {sha[:8]}. Do not overwrite; inspect current code.')
    for rel,transform in [('dashboard/workspace.py',patch_workspace),('dashboard/app.py',patch_app),('dashboard_tests/test_workspace.py',patch_workspace_test)]:
        changes[rel]=transform((ROOT/rel).read_text(encoding='utf-8-sig'))
    for rel in ('intelligence_engine/report_generator.py','intelligence_engine/llm_research_analyst.py','intelligence_engine/report_presentation.py','tests/test_unified_research_report.py'):
        if rel.startswith('tests/') and (ROOT/rel).exists():
            raise SystemExit(f'{rel} already exists. Refusing to overwrite.')
        changes[rel]=(PACKAGE/rel).read_text(encoding='utf-8')
    # Compile every file before writing any changes.
    for rel,source in changes.items():compile(source,rel,'exec')
    for rel,source in changes.items():
        (ROOT/rel).write_text(source,encoding='utf-8',newline='\n')
        print('Updated:',rel)
    print('No Git commit created. Review git diff and run python -m pytest -q.')


if __name__=='__main__': main()
