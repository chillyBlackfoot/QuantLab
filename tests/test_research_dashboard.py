import json
import sqlite3
from dashboard.research_data import archived_evidence, news_snapshot, decision_diagnostics


def test_archived_evidence_respects_availability(tmp_path):
    p=tmp_path/'archive.jsonl'
    a={'ticker':'SAP.DE','article_id':'a','published_at':'2026-03-02T10:00:00Z','available_at':'2026-03-03T10:00:00Z','title':'Original'}
    p.write_text('\n'.join(json.dumps(x) for x in [a,dict(a,title='Later version',available_at='2026-03-04T10:00:00Z'),dict(a,ticker='BMW.DE')]))
    assert [x['title'] for x in archived_evidence('SAP.DE','2026-03-03T17:00:00Z',p)]==['Original']
    assert not archived_evidence('SAP.DE','2026-03-02T17:00:00Z',p)


def test_news_snapshot_no_future_or_old(tmp_path):
    p=tmp_path/'news.db'
    with sqlite3.connect(p) as db:
        db.executescript('CREATE TABLE news_articles(id INTEGER, article_key TEXT, title TEXT, published_at TEXT, observed_at TEXT, direct_tickers TEXT, relevance_score REAL, priority_score REAL); CREATE TABLE company_snapshots(snapshot_at TEXT);')
        db.execute('INSERT INTO company_snapshots VALUES (?)',('2026-03-04T12:00:00Z',))
        db.executemany('INSERT INTO news_articles VALUES (?,?,?,?,?,?,?,?)',[(1,'a','current','2026-03-04T10:00:00Z','2026-03-04T11:00:00Z','["SAP.DE"]',90,90),(2,'a','future version','2026-03-04T10:00:00Z','2026-03-05T11:00:00Z','["SAP.DE"]',90,90),(3,'b','old','2026-02-01T10:00:00Z','2026-03-04T11:00:00Z','[]',90,90)])
    latest, rows=news_snapshot(p,now='2026-03-04T17:00:00Z')
    assert latest.isoformat()=='2026-03-04T12:00:00+00:00'
    assert [r['title'] for r in rows]==['current']


def test_news_attribution():
    summary={'closed':0,'open':0,'win_rate_pct':None,'mean_closed_return_pct':None,'mean_closed_relative_pp':None,'mean_open_return_pct':None,'worst_closed_return_pct':None,'event_sessions':1}
    def strategy(action,source):
        return {'summary':summary,'company_history':{'SAP.DE':{'signals':[{'as_of':'2026-03-04','action':action,'baseline_action':'BUY','ai_decision':{'forecast_source':source,'changed':action!='BUY'}}]}}}
    rows, compare=decision_diagnostics({'strategies':{'Event-control AI':strategy('BUY','event-window'),'Market + News AI':strategy('HOLD','event-window')}})
    assert compare['different_actions']==1
    assert rows[-1]['Overrides in news windows']==1
