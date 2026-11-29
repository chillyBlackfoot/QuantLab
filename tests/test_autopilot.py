from datetime import datetime, timezone, timedelta
import json
import sys
from types import SimpleNamespace
import pytest
import quantlab_autopilot as A

NOW = datetime(2026, 11, 28, 20, tzinfo=timezone.utc)
AT = '2026-11-27T17:00:00+00:00'


def test_news_independent_of_market():
    assert A.due('news', {}, NOW, None, 1800, 300)
    assert not A.due('market', {}, NOW, None, 1800, 300)
    assert not A.due('news', {'last_success': NOW.isoformat()}, NOW, None, 1800, 300)


def test_daily_and_market_deduplicate():
    for job in ('ai','market'):
        assert not A.due(job, {'state':'success','last_success_key':AT}, NOW, AT, 1800,300)
        assert A.due(job, {'state':'success','last_success_key':AT}, NOW, 'new', 1800,300)


def test_retry_after_finish_and_new_cutoff():
    r = {'state':'partial', 'finished_at':NOW.isoformat(), 'attempt_key':AT}
    assert not A.due('ai', r, NOW+timedelta(minutes=4), AT,1800,300)
    assert A.due('ai', r, NOW+timedelta(minutes=5), AT,1800,300)
    assert A.due('ai', r, NOW, 'new',1800,300)
    assert not A.due('news', {'state':'running'}, NOW,None,1800,300)


def test_news_event_requests_new_market_scan():
    n = {'details':{'pending_news_events':['SAP.DE']},'finished_at':NOW.isoformat()}
    assert A.news_triggers_market(n, {'last_attempt':(NOW-timedelta(minutes=1)).isoformat()})
    assert not A.news_triggers_market(n, {'last_attempt':NOW.isoformat()})
    assert not A.news_triggers_market({'details':{}}, {})


def snapshot(at, n, artifact='prices.csv'):
    return {'mode':'live_daily','research_only':True,'as_of':at,'price_artifact':artifact,
            'companies':[{'ticker':str(i),'market_status':'evaluated'} for i in range(n)]}


def test_atomic_snapshot_preserve_better(tmp_path):
    (tmp_path/'prices.csv').write_text('real test fixture')
    stage, dest = tmp_path/'stage.json',tmp_path/'live.latest.json'
    A.atomic_json(dest,snapshot(AT,2))
    A.atomic_json(stage,snapshot(AT,1))
    result,published=A.publish_snapshot(stage,dest,AT)
    assert not published and A.snapshot_coverage(result)==2
    A.atomic_json(stage,snapshot(AT,3))
    result,published=A.publish_snapshot(stage,dest,AT)
    assert published and A.snapshot_coverage(A.read_json(dest))==3


def test_empty_or_bad_artifact_cannot_replace(tmp_path):
    (tmp_path/'prices.csv').write_text('test fixture')
    stage,dest=tmp_path/'stage.json',tmp_path/'live.latest.json'
    A.atomic_json(dest,snapshot(AT,2))
    for item in (snapshot(AT,0),snapshot(AT,1,'missing.csv'),snapshot('2026-11-26T17:00:00+00:00',2)):
        A.atomic_json(stage,item)
        with pytest.raises(ValueError): A.publish_snapshot(stage,dest,AT)
        assert A.snapshot_coverage(A.read_json(dest))==2


def test_no_replace_newer(tmp_path):
    (tmp_path/'prices.csv').write_text('test fixture')
    stage,dest=tmp_path/'stage.json',tmp_path/'live.latest.json'
    A.atomic_json(dest,snapshot(AT,2))
    older='2026-11-26T17:00:00+00:00'
    A.atomic_json(stage,snapshot(older,3))
    result,published=A.publish_snapshot(stage,dest,older)
    assert not published and result['as_of']==AT


def test_process_lock(tmp_path):
    with A.process_lock(tmp_path/'auto.lock'):
        with pytest.raises(RuntimeError):
            with A.process_lock(tmp_path/'auto.lock'): pass
    with A.process_lock(tmp_path/'auto.lock'): pass


def test_atomic_json_rejects_nan(tmp_path):
    p=tmp_path/'status.json'; A.atomic_json(p,{'ok':True})
    with pytest.raises(ValueError): A.atomic_json(p,{'bad':float('nan')})
    assert A.read_json(p)=={'ok':True}


def test_news_job_reuses_existing_pipeline(monkeypatch):
    monkeypatch.setitem(sys.modules,'intelligence_engine.news_pipeline',SimpleNamespace(run_news_pipeline=lambda:{'total_count':12,'unique_count':10,'company_scores':{'SAP.DE':{}}}))
    monkeypatch.setitem(sys.modules,'configs.market',SimpleNamespace(WATCHLIST={'SAP.DE':'SAP'}))
    monkeypatch.setitem(sys.modules,'intelligence_engine.news_evidence',SimpleNamespace(find_relevant_event=lambda t,at:None))
    monkeypatch.setitem(sys.modules,'core.database',SimpleNamespace(DB_PATH='missing.db',find_report_id=lambda *a:None))
    r=A.job_news(); assert r['complete'] and r['unique_articles']==10


@pytest.fixture
def worker_fixture(monkeypatch, tmp_path):
    import importlib.util
    from pathlib import Path
    saved = []
    configs = SimpleNamespace(WATCHLIST={'A.DE':'A','B.DE':'B'}, BENCHMARK='^GDAXI', SCAN_INTERVAL=900)
    db = SimpleNamespace(DB_PATH=tmp_path/'db', init_db=lambda *a:None,
                         find_report_id=lambda mode,t,key,db:next((r['report_id'] for r in saved if r['ticker']==t and r['event_key']==key),None),
                         save_report=lambda r,key,db:(saved.append(r) or r['report_id']))
    def report(market, news, *, as_of, mode):
        return {'report_id':market['ticker'], 'ticker':market['ticker'], 'market':market,
                'news':news, 'as_of':as_of, 'mode':mode, 'assessment':'INSUFFICIENT_EVIDENCE'}
    def strict(*a): raise ValueError('Strict legacy gate')
    market = SimpleNamespace(scan_target=lambda:SimpleNamespace(end=AT),
        get_live_snapshot=lambda ticker,target:SimpleNamespace(ticker=ticker),
        assess_live_market=lambda stock,benchmark:{'ticker':stock.ticker,'trading_date':'2026-11-27','triggered':stock.ticker=='A.DE'})
    for name, obj in {'configs.market':configs, 'core.database':db,
        'core.decision_engine':SimpleNamespace(build_report=report),
        'core.news_contract':SimpleNamespace(validate_news=strict),
        'demo.mock_news':SimpleNamespace(mock_news_assessment=lambda *a:{}),
        'market_engine.live_data':market,
        'core.trading_engine':SimpleNamespace(init_trading=lambda *a:None,process_trading_snapshot=lambda *a:None)}.items():
        monkeypatch.setitem(sys.modules,name,obj)
    spec=importlib.util.spec_from_file_location('worker_autopilot_test',Path(A.__file__).with_name('worker.py'))
    w=importlib.util.module_from_spec(spec);spec.loader.exec_module(w)
    return w,saved


def real_partial(ticker, cutoff, event_id):
    return {'ticker':ticker,'as_of':cutoff,'data_status':'partial','assessment_method':'news_evidence_v1','sources':[]}


def test_worker_saves_partial_only_in_explicit_research_mode(worker_fixture):
    w,saved=worker_fixture
    assert w.scan_once(mode='live',news_analyzer=real_partial)==0
    stats={}
    assert w.scan_once(mode='live',news_analyzer=real_partial,allow_partial_evidence=True,stats=stats)==1
    assert stats['evaluated']==2 and stats['reports_saved']==1
    assert saved[0]['assessment']=='INSUFFICIENT_EVIDENCE'
    assert w.scan_once(mode='live',news_analyzer=real_partial,allow_partial_evidence=True)==0
    with pytest.raises(ValueError):w.scan_once(mode='live',news_analyzer=real_partial,allow_partial_evidence=True,enable_signals=True)


def test_partial_future_or_mock_rejected(worker_fixture):
    w,_=worker_fixture
    n=real_partial('A.DE',AT,None)
    assert w.partial_evidence_allowed(n,'A.DE',AT)
    assert not w.partial_evidence_allowed(n,'B.DE',AT)
    assert not w.partial_evidence_allowed(dict(n,is_mock=True),'A.DE',AT)
    assert not w.partial_evidence_allowed(dict(n,sources=[{'provider':'X','url':'https://example.com','published_at':AT,'available_at':'2026-11-28T00:00:00+00:00'}]),'A.DE',AT)


def test_worker_benchmark_failure_not_success(worker_fixture,monkeypatch):
    w,_=worker_fixture
    def fail(*a):raise RuntimeError('provider down')
    monkeypatch.setattr(w,'get_live_snapshot',fail)
    s={}
    assert w.scan_once(mode='live',news_analyzer=real_partial,stats=s)==0
    assert not s['benchmark_ok'] and s['evaluated']==0


def test_worker_news_event_without_anomaly(worker_fixture):
    w,saved=worker_fixture
    assert w.scan_once(mode='live',news_analyzer=real_partial,allow_partial_evidence=True,
                       news_probe=lambda t,at:'article' if t=='B.DE' else None)==2
    assert saved[1]['trigger_origin']=='news'


def test_cutoff_error_isolated(monkeypatch):
    monkeypatch.setitem(sys.modules,'market_engine.live_data',None)
    monkeypatch.setitem(sys.modules,'ml_engine.live_v2',SimpleNamespace(latest_cutoff=lambda now:datetime.fromisoformat(AT)))
    keys,errors=A.cutoff_keys(NOW)
    assert keys['ai']==AT and keys['market'] is None and 'market' in errors
    assert A.due('news',{},NOW,None,1800,300)
