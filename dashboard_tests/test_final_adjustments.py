import pandas as pd
import pytest
from dashboard.simple_view import signal_score, model_indicator, news_risk_context, research_summary
from dashboard.exit_review import first_exit

AT='2026-11-26T17:00:00+00:00'

def source(strength):
    return {'status':'insufficient_quality','signal':'HOLD','strength':strength,'evidence_weight':.03,'forecasts':{'20':{'upside_probability':{'value':.2}}}}

def signal(*strengths):
    return {'ticker':'ADS.DE','as_of':AT,'market_status':'evaluated','action':'HOLD','signals':{str(i):source(v) for i,v in enumerate(strengths)}}

def test_no_neutral_placeholder():
    assert signal_score(signal(0)) is None
    assert model_indicator(source(0))[0] is None
    assert signal_score(signal(.1,-.1)) is None
    assert signal_score(signal(.001))==50.05
    assert signal_score(signal(.00001))>50


def article(**kw):
    return dict({'ticker':'ADS.DE','article_id':'a','title':'Headline','published_at':'2026-11-25T10:00:00Z','available_at':'2026-11-25T11:00:00Z','enrichment_scores_available_at':'2026-11-25T12:00:00Z','sentiment_status':'analyzed','risk_score':80,'economic_impact_score':-50},**kw)


def test_news_risk_uses_existing_scores_and_cutoff():
    articles=[article(),article(article_id='b',risk_score=20,economic_impact_score=20),article(article_id='future',risk_score=99,enrichment_scores_available_at='2026-11-27T12:00:00Z'),article(article_id='old',published_at='2026-11-15T10:00:00Z'),article(article_id='wrong',ticker='BMW.DE'),article(article_id='ambiguous',sentiment_status='ambiguous',risk_score=99)]
    r=news_risk_context(articles,'ADS.DE',AT)
    assert r['records']==4 and r['risk_count']==2 and r['max_risk']==80
    assert r['mean_impact']==-15 and r['impact_count']==2
    assert news_risk_context([], 'ADS.DE',AT)['max_risk'] is None


def test_report_contains_actual_risk():
    report={'ticker':'ADS.DE','as_of':AT,'mode':'replay','assessment':'INSUFFICIENT_EVIDENCE','market':{'quantitative_risk':{'volatility_annual_pct':22,'max_drawdown_60d_pct':-9}},'research_articles':[article()]}
    summary=research_summary(report,signal(.01))
    assert '80.0/100' in summary and '-50.0/100' in summary and '22.0%' in summary
    assert 'not company-wide risk' in summary
    assert 'Legacy assessment incomplete' in summary


def test_renewal_reuses_existing_expiry_rule():
    dates=pd.bdate_range('2026-06-01',periods=27)
    rows=[{'day':i,'date':d.date().isoformat(),'price':100+i/10,'stock':i/10,'dax':0.} for i,d in enumerate(dates)]
    stock=pd.DataFrame({'open':[100]*len(dates),'close':[r['price'] for r in rows]},index=dates)
    result,status=first_exit(rows,stock,lambda _: {'action':'HOLD'},policy='renewal',initial_decision={'action':'BUY'})
    assert result['day']==25 and result['rule']=='thesis_expired_without_renewal'
    assert result['expires_index']==20
    assert result['renewals']==0
