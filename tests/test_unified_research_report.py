"""The unified daily/original-event report consumes actual structured evidence."""
import json
import re
from copy import deepcopy
from intelligence_engine.report_generator import generate_research_report
from intelligence_engine import llm_research_analyst as analyst
from intelligence_engine.report_presentation import format_research_report, market_metrics_markdown

AT='2026-11-27T17:00:00+00:00'
HEADINGS=['Executive Summary','Market Analysis','News Analysis','AI Forecast','Bull & Bear Case','Final Assessment','Sources']


def cell(v,skill=.12,eligible=True,base=None):
    return {'value':v,'validation_skill':skill,'eligible':eligible,'base_rate':base}


def article(**kw):
    a={'ticker':'SAP.DE','article_id':'a','direct_tickers':['SAP.DE'],'title':'Observed article','provider':'News provider','url':'https://example.com/article','published_at':'2026-11-27T10:00:00+00:00','available_at':'2026-11-27T11:00:00+00:00','enrichment_scores_available_at':'2026-11-27T12:00:00+00:00','sentiment_status':'analyzed','sentiment_score':25,'economic_impact_score':10,'risk_score':60}
    return dict(a,**kw)


def report():
    return {'ticker':'SAP.DE','as_of':AT,'mode':'live','report_layout':'unified_v1','assessment':'INSUFFICIENT_EVIDENCE','opportunity_score':None,'reasons':['Market or news evidence unavailable or unverified.'],'market':{'ticker':'SAP.DE','as_of':AT,'data_status':'ok','sources':[{'provider':'Yahoo Finance'}],'price':95,'daily_return_pct':-5,'benchmark_return_pct':-1,'relative_return_pp':-4,'return_5d_pct':-6,'return_10d_pct':-7,'return_20d_pct':-10,'return_60d_pct':8,'volume_ratio':2.1,'anomaly_score':82,'triggered':True},'news':{'ticker':'SAP.DE','as_of':AT,'data_status':'partial','assessment_method':'news_evidence_v1','sources':[]},'research_articles':[article()], 'v2_forecast':{'ticker':'SAP.DE','as_of':AT,'research_only':True,'market_status':'evaluated','action':'HOLD','reason':'No sufficiently strong validation-qualified signal','if_held_action':'SELL','if_held_reason':'Stored downside reason','decision_source':'market','signals':{'market':{'status':'evaluated','signal':'HOLD','forecasts':{'3':{'expected_return_pct':cell(0),'expected_relative_return_pp':cell(-1.3),'expected_max_loss_pct':cell(99,eligible=False),'upside_probability':cell(.35,base=.20)},'60':{'expected_return_pct':cell(4.5)}}},'news':{'status':'unavailable','signal':'UNAVAILABLE'},'combined':{'status':'evaluated','signal':'HOLD','forecasts':{'20':{'expected_return_pct':cell(-2),'downside_probability':cell(.4,base=.21)}}}}}}


def sections(text): return re.findall(r'^## (.+)$',text,re.M)


def test_single_report_real_inputs_and_forecasts():
    r=report();old=deepcopy(r);text=generate_research_report(r)
    assert sections(text)==HEADINGS
    assert 'V2-Einstiegssignal (Research): HOLD' in text and 'Bestehende Position: SELL' in text
    assert 'Originalbegründung: No sufficiently strong validation-qualified signal' in text
    assert 'Rendite am Ende: +0,00 %' in text and 'Rendite am Ende: +4,50 %' in text
    assert '99,00' not in text and 'Anstieg ≥ 5 %: 35,00/100' in text
    assert '60,00/100' in text and 'kein Unternehmensrisiko' in text
    assert 'INSUFFICIENT_EVIDENCE' in text and 'gegenläufig' in text
    assert 'Die separate V2-Bewertung' in text
    assert text.count('https://example.com/article')==1 and r==old


def test_missing_or_mismatched_signal_not_hold():
    for change in ({'as_of':'2026-11-28T17:00:00+00:00'},{'ticker':'BMW.DE'},{'market_status':'unavailable'},{'research_only':False}):
        r=report();r['v2_forecast'].update(change);t=generate_research_report(r)
        assert 'Kein Handelssignal verfügbar' in t and 'Rendite am Ende:' not in t
        assert 'Keine passende V2-Prognose' in t


def test_news_versions_cutoff_and_no_risk_imputation():
    r=report();r['research_articles']=[article(risk_score=None),article(article_id='b',title='Future article',available_at='2026-11-28T12:00:00Z'),article(article_id='c',title='Late score',url='https://example.com/late',enrichment_scores_available_at='2026-11-28T12:00:00Z',risk_score=99),article(article_id='d',ticker='BMW.DE',direct_tickers=['BMW.DE'],title='Wrong ticker')]
    t=generate_research_report(r)
    assert 'Future article' not in t and 'Wrong ticker' not in t
    assert 'Late score' in t and '99,00' not in t
    assert 'Kein zulässiger Nachrichten-Risikowert' in t


def test_raw_sentiment_and_duplicate_version():
    r=report();r['research_articles']=[];raw=article(article_key='a',sentiment_ticker='SAP.DE',sentiment_score=-.5,economic_score=80,observed_at='2026-11-27T11:00:00Z')
    t=generate_research_report(r,articles=[raw,raw])
    assert 'Mittleres Artikelsentiment (72h): -50,00/100' in t and '-40,00/100' in t
    assert t.count('https://example.com/article')==1


def test_partial_news_without_fake_legacy_assessment():
    r=report();r['research_articles']=[];r['news'].update(sentiment_score=-10,economic_impact_score=-15,sources=[dict(article(),available_at=AT)])
    t=generate_research_report(r)
    assert 'Gewichtetes 72h-Sentiment: -10,00/100' in t
    assert 'INSUFFICIENT_EVIDENCE' in t and 'kein Unternehmensrisiko' not in t
    r['news']['sources'][0]['available_at']='2026-11-28T12:00:00Z'
    assert 'Gewichtetes 72h-Sentiment: -10,00/100' not in generate_research_report(r)


def test_mock_isolation_and_no_future_market():
    r=report();r['mode']='mock';t=generate_research_report(r)
    assert 'Simulationsdaten' in t and 'Observed article' not in t and 'Rendite am Ende:' not in t
    r=report();r['market']['as_of']='2026-11-28T12:00:00Z';t=generate_research_report(r)
    assert 'Der erfasste Kurs beträgt' not in t and 'Aktuelle Kursdaten fehlen' in t


def test_display_hides_only_market_table():
    raw=generate_research_report(report());shown=format_research_report(raw)
    assert sections(shown)==HEADINGS and shown.count('## Executive Summary')==1
    assert '| Kurs | 95,00 |' not in shown and '| Kurs | 95,00 |' in market_metrics_markdown(raw)
    assert 'Der erfasste Kurs beträgt 95,00' in shown and 'Rendite am Ende: +4,50 %' in shown


def test_llm_integrates_into_existing_sections():
    raw=generate_research_report(report())
    e=analyst.evidence_from_report(raw);context=analyst.comparison_context(e)
    assert len(context['historical_returns']['observations'])==4
    assert len(context['market_news']['comparisons'])==2
    def transport(payload):
        e=json.loads(payload['messages'][1]['content'])['evidence']
        res={k:[] for k in payload['response_format']['json_schema']['schema']['required']}
        ref=lambda section,needle: next(k for k,v in e.items() if v['section']==section and needle in v['text'])
        res['decision_rationale']=[{'text':'Das gespeicherte Signal ist HOLD.','evidence_ids':[ref('Executive Summary','Originalbegründung:')]}]
        res['market_analysis']=[{'text':'Die Aktie blieb hinter dem Vergleichsindex.','evidence_ids':[ref('Market Analysis','- Relative Performance:')]}]
        res['forecast_analysis']=[{'text':'Das Marktmodell schätzt langfristig eine positive Rendite.','evidence_ids':[ref('AI Forecast','Markt, 60 Handelstage:')]}]
        return json.dumps(res)
    text=analyst.enrich_report(raw,transport=transport)
    assert sections(text)==HEADINGS
    assert 'Das Marktmodell schätzt langfristig' in text and 'Originalbegründung: No sufficiently' in text
    assert 'Referenzierte Report-Evidenz' in text
    assert analyst.enrich_report(text,transport=lambda _:None)==text


def test_llm_fallback_retains_forecasts_and_seven_headings():
    raw=generate_research_report(report())
    def offline(_):raise analyst.AnalystError('offline')
    t=analyst.enrich_report(raw,transport=offline)
    assert sections(t)==HEADINGS and 'KI-Zusatzinterpretation nicht verfügbar' in t and 'Rendite am Ende: +4,50 %' in t
