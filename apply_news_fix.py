"""Apply the dual-cutoff news repair, with or without the preceding refactor.
Run from the QuantLab project root. Never stage or commit changes.
"""
from pathlib import Path
import hashlib
import subprocess
import sys

ROOT = Path.cwd()
PACKAGE = Path(__file__).resolve().parent
sys.path.insert(0,str(PACKAGE/'base_refactor'))
import apply_report_refactor as base

NEWS_BASE = {'intelligence_engine/news_evidence.py':'20b80c51943556054850c8598f0746a77bb8f419',
             'intelligence_engine/research_report_service.py':'12da3d6084b72989918fb438ae9f319b71204239'}
NEW_TEST='tests/test_current_news_context.py'
GEN='intelligence_engine/report_generator.py'
WORK='dashboard/workspace.py'


def blob(text):
    data=text.encode('utf-8')
    return hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()


def read(rel):
    return (ROOT/rel).read_text(encoding='utf-8-sig')


def packaged(rel,*,old=False):
    return (PACKAGE/('base_refactor' if old else '')/rel).read_text(encoding='utf-8')


def replace(s,old,new):
    if s.count(old)!=1:
        raise ValueError('Unexpected workspace version: '+old[:90])
    return s.replace(old,new,1)


def patch_workspace(s):
    s=replace(s,'def render_research(report):','def render_research(report, *, now=None):')
    s=replace(s,"    context=dict(report,report_layout='unified_v1')\n    return generate_research_report(context,news_features=features,articles=articles)",'''    context=dict(report,report_layout='unified_v1')
    # Live daily research may have new news since the last completed market session.
    # The original report and its forecast remain at the original cutoff.
    if mode=='live' and report.get('origin')=='daily_research':
        from intelligence_engine.news_evidence import analyze_news_context
        news_at=aware(now) if now is not None else pd.Timestamp.now(tz='UTC').floor('min')
        if news_at is not None and news_at>at:
            try:
                context['current_news_context']=analyze_news_context(ticker,news_at.to_pydatetime(),market_cutoff=at.to_pydatetime())
            except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):
                context['current_news_context']={'ticker':ticker,'as_of':news_at.isoformat(),'market_cutoff':at.isoformat(),'assessment_method':'news_context_v1','evidence_status':'read_error','sources':[]}
    return generate_research_report(context,news_features=features,articles=articles)''')
    return s



def patch_app(s):
    s=replace(s,"    ident=hashlib.sha256((scope+raw_report).encode('utf-8')).hexdigest()[:16]", "    from intelligence_engine.report_generator import without_current_news, refresh_current_news\n    ident=hashlib.sha256((scope+without_current_news(raw_report)).encode('utf-8')).hexdigest()[:16]")
    s=replace(s,"    canonical=st.session_state.get('llm_'+ident+'_result') or raw_report", "    canonical=refresh_current_news(st.session_state.get('llm_'+ident+'_result') or raw_report,raw_report)")
    return s

def main():
    if not (ROOT/'dashboard/app.py').is_file():
        raise SystemExit('Run from your QuantLab repository root.')
    if subprocess.run(['git','ls-files','-u'],capture_output=True,text=True,check=True).stdout.strip():
        raise SystemExit('Resolve the current merge before applying.')
    changes={}
    if blob(read(GEN))==base.BASE[GEN]:
        # Original shared 75e0c95 sources: apply the unified refactor in memory.
        for rel,sha in base.BASE.items():
            if blob(read(rel))!=sha:
                raise SystemExit(f'{rel} differs from known base; not overwriting.')
        for rel,fn in [(WORK,base.patch_workspace),('dashboard/app.py',base.patch_app),('dashboard_tests/test_workspace.py',base.patch_workspace_test)]:
            changes[rel]=fn(read(rel))
        for rel in ('intelligence_engine/report_presentation.py','tests/test_unified_research_report.py'):
            if rel.startswith('tests/') and (ROOT/rel).exists():
                raise SystemExit(f'{rel} already exists; not overwriting.')
            changes[rel]=packaged(rel,old=True)
        print('Including preceding unified report refactor.')
    else:
        # Already applied previous refactor (committed or exact uncommitted files).
        for rel in (GEN,'intelligence_engine/llm_research_analyst.py','intelligence_engine/report_presentation.py'):
            if read(rel)!=packaged(rel,old=True):
                raise SystemExit(f'{rel} differs from preceding refactor; not overwriting.')
        if "display_markdown(W.render_research(r),ticker,r['as_of'])" not in read('dashboard/app.py'):
            raise SystemExit('Expected unified dashboard integration missing.')
        changes[WORK]=read(WORK)
        changes['dashboard/app.py']=read('dashboard/app.py')
        print('Previous unified refactor detected.')
    for rel,sha in NEWS_BASE.items():
        if blob(read(rel))!=sha:
            raise SystemExit(f'{rel} differs from known base; not overwriting.')
    if (ROOT/NEW_TEST).exists():
        raise SystemExit(f'{NEW_TEST} already exists; not overwriting.')
    changes[WORK]=patch_workspace(changes[WORK])
    changes['dashboard/app.py']=patch_app(changes['dashboard/app.py'])
    for rel in (GEN,'intelligence_engine/llm_research_analyst.py',*NEWS_BASE,NEW_TEST):
        changes[rel]=packaged(rel)
    for rel,s in changes.items():compile(s,rel,'exec')
    for rel,s in changes.items():
        (ROOT/rel).write_text(s,encoding='utf-8',newline='\n')
        print('Updated:',rel)
    print('No Git commit created. Run python -m pytest -q.')

if __name__=='__main__':main()
