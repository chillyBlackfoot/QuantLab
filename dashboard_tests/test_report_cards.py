from dashboard.report_cards import forecast_rows, event_highlight, display_number, validated_context


def cell(value,eligible=True,base=None):
    return {'value':value,'eligible':eligible,'validation_skill':.12,'base_rate':base}


def test_card_uses_only_qualified_forecast_cells():
    model={'status':'evaluated','forecasts':{'20':{'upside_probability':cell(.5779,base=.1704),
        'expected_return_pct':cell(99,False),'expected_relative_return_pp':cell(-.82)}}}
    rows=forecast_rows(model)
    assert rows==[{'Days':20,'Move target':'±10%','Upside':'57.8% (base 17.0%)','vs DAX':'-0.82 pp'}]
    assert forecast_rows(dict(model,status='unavailable'))==[]


def test_card_does_not_invent_event_or_probability():
    assert event_highlight({'action':'HOLD'}) is None
    assert event_highlight({'action':'BUY','decision_channel':'upside_event'}) is None
    assert display_number(None)=='—'


def test_card_event_uses_saved_channel_and_base():
    signal={'action':'BUY','decision_channel':'upside_event','decision_source':'market',
            'signals':{'market':{'status':'evaluated','decision_channel':'upside_event',
                'event_evidence':[{'target':'upside_event','horizon':20,'strength':.8}],
                'forecasts':{'20':{'upside_probability':cell(.5779,base=.1704)}}}}}
    event=event_highlight(signal)
    assert event['value']==.5779 and event['base']==.1704 and event['target']==10


def test_card_rejects_wrong_cutoff_and_market():
    at='2026-11-27T17:00:00+00:00'
    report={'ticker':'IFX.DE','mode':'live','as_of':at,'market':{'ticker':'IFX.DE','as_of':'2026-11-28T17:00:00+00:00','data_status':'ok','sources':[{'provider':'Yahoo'}]},'news':{}}
    signal={'ticker':'IFX.DE','as_of':'2026-11-28T17:00:00+00:00','market_status':'evaluated','research_only':True,'action':'BUY','reason':'Stored decision'}
    s,m,_,_=validated_context(report,signal)
    assert s=={} and m=={}
