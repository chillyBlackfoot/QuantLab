from core.decision_ai_v2 import decide, stamp, SOURCES, HORIZONS, COLUMNS

AT = '2026-01-05T17:00:00Z'
KEY = ('SAP.DE', stamp(AT))


def scenario(directions, skill=.20):
    forecasts, quality = {KEY: {}}, {}
    for source, direction in directions.items():
        forecasts[KEY][source] = {}
        for h in HORIZONS:
            row = {}
            for target, value in [('future_return_pct', 8*direction),
                                  ('future_relative_return_pp', 4*direction),
                                  ('profitable_event', .5 + .2*direction)]:
                column = COLUMNS[target]
                row[column] = value
                row[column + '_skill'] = skill
                row[column + '_algorithm'] = 'linear'
                quality[(source, h, target)] = (skill, 3.0, 'linear')
            forecasts[KEY][source][h] = row
    return forecasts, quality


def test_market_only():
    f, q = scenario({'market': 1})
    r = decide('SAP.DE', AT, f, q)
    assert r['action'] == 'BUY' and r['decision_source'] == 'market'
    assert r['signals']['news']['signal'] == 'UNAVAILABLE'


def test_news_only():
    f, q = scenario({'news': -1})
    r = decide('SAP.DE', AT, f, q, in_position=True)
    assert r['action'] == 'SELL' and r['decision_source'] == 'news'


def test_combined_only():
    f, q = scenario({'combined': 1})
    assert decide('SAP.DE', AT, f, q)['decision_source'] == 'combined'


def test_confirmation_not_added():
    f, q = scenario(dict.fromkeys(SOURCES, 1))
    r = decide('SAP.DE', AT, f, q)
    assert r['action'] == 'BUY' and set(r['primary_sources']) == set(SOURCES)
    assert r['signals']['market']['strength'] == r['signals']['combined']['strength']


def test_conflict():
    f, q = scenario({'market': 1, 'news': -1})
    assert decide('SAP.DE', AT, f, q)['action'] == 'HOLD'


def test_weak_quality():
    f, q = scenario({'market': 1}, skill=-.1)
    assert decide('SAP.DE', AT, f, q)['action'] == 'HOLD'


def test_existing_position():
    f, q = scenario({'market': 1})
    assert decide('SAP.DE', AT, f, q, in_position=True)['action'] == 'HOLD'


def test_missing_cutoff():
    f, q = scenario({'market': 1})
    r = decide('SAP.DE', '2026-01-06T17:00:00Z', f, q)
    assert r['action'] == 'HOLD' and r['decision_source'] is None


def test_risk_defers_entry():
    f, q = scenario({'market': 1})
    row = f[KEY]['market'][3]
    col = COLUMNS['downside_event']
    row.update({col: .8, col+'_skill': .2, col+'_algorithm': 'linear'})
    q[('market', 3, 'downside_event')] = (.2, .1, 'linear')
    assert decide('SAP.DE', AT, f, q)['action'] == 'HOLD'


def test_no_future_trained_forecasts(tmp_path):
    import csv
    import pytest
    from core.decision_ai_v2 import load_forecasts
    p = tmp_path/'f.csv'
    row = dict(ticker='SAP.DE', as_of=AT, trained_label_end=AT,
               horizon=3, model_group='market', decision_eligible='True')
    with p.open('w', newline='') as out:
        writer = csv.DictWriter(out, fieldnames=row)
        writer.writeheader(); writer.writerow(row)
    with pytest.raises(ValueError): load_forecasts(p)


def test_news_can_override_weaker_market():
    f, q = scenario({'market': 1, 'news': -1})
    # Market signals retain a positive direction, but have limited qualified evidence.
    for h, row in f[KEY]['market'].items():
        for target in ('future_return_pct', 'future_relative_return_pp', 'profitable_event'):
            col = COLUMNS[target]
            row[col] = 1.2 if target != 'profitable_event' else .56
    r = decide('SAP.DE', AT, f, q)
    assert r['action'] == 'SELL' and r['decision_source'] == 'news'
    assert 'market' in r['opposing_sources']


def test_relative_return_alone_does_not_trigger_purchase():
    f, q = scenario({'news': 1})
    q = {key: value for key, value in q.items() if key[2] == 'future_relative_return_pp'}
    assert decide('SAP.DE', AT, f, q)['action'] == 'HOLD'


def test_csv_import_and_source_attribution(tmp_path):
    import csv
    from core.decision_ai_v2 import load_forecasts, load_quality
    f, q = scenario({'news': 1})
    forecast_rows = [dict(row, ticker='SAP.DE', as_of=AT, horizon=h,
                         model_group='news', decision_eligible=True, price_basis='raw',
                         trained_label_end='2025-12-01T17:00:00Z')
                     for h, row in f[KEY]['news'].items()]
    quality_rows = [dict(model_group=s, horizon=h, target=t, selected=True,
                         validation_skill=v[0], validation_error=v[1], algorithm=v[2])
                    for (s,h,t),v in q.items()]
    paths = [tmp_path/'forecasts.csv', tmp_path/'selected_models.csv']
    for path, rows in zip(paths, (forecast_rows, quality_rows)):
        with path.open('w', newline='') as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
    r = decide('SAP.DE', AT, load_forecasts(paths[0]), load_quality(paths[1]))
    assert r['action'] == 'BUY' and r['decision_source'] == 'news'


def test_short_term_weakness_does_not_automatically_sell():
    f, q = scenario({'market': -1})
    q = {k:v for k,v in q.items() if k[1] < 20}
    r = decide('SAP.DE', AT, f, q, in_position=True)
    assert r['signals']['market']['signal'] == 'SELL' and r['action'] == 'HOLD'


def events(source, items):
    f, q = {KEY: {source: {}}}, {}
    for h, target, value, base, skill in items:
        row = f[KEY][source].setdefault(h, {})
        col = COLUMNS[target]
        row.update({col: value, col+'_base_rate': base, col+'_skill': skill,
                    col+'_algorithm': 'catboost'})
        q[(source, h, target)] = (skill, .15, 'catboost')
    return f, q


def test_upside_relative_event_independently_buys():
    f, q = events('market', [(20, 'upside_event', .30, .10, .08)])
    r = decide('SAP.DE', AT, f, q)
    assert r['action'] == 'BUY' and r['decision_source'] == 'market'
    assert r['decision_channel'] == 'upside_event'
    assert r['signals']['market']['event_evidence'][0]['uplift_pp'] > 19.9


def test_news_downside_independently_sells():
    f, q = events('news', [(60, 'downside_event', .45, .15, .08)])
    r = decide('SAP.DE', AT, f, q, in_position=True)
    assert r['action'] == 'SELL' and r['decision_source'] == 'news'
    assert r['decision_channel'] == 'downside_event'


def test_combined_event_independently_buys():
    f, q = events('combined', [(20, 'upside_event', .30, .10, .08)])
    r = decide('SAP.DE', AT, f, q)
    assert r['action'] == 'BUY' and r['decision_source'] == 'combined'


def test_low_upside_not_sell_and_low_downside_not_buy():
    f, q = events('market', [(20, 'upside_event', .05, .20, .10),
                             (20, 'downside_event', .02, .20, .10)])
    r = decide('SAP.DE', AT, f, q)
    assert r['action'] == 'HOLD'
    assert not r['signals']['market']['event_evidence']


def test_no_base_rate_no_relative_event_trade():
    f, q = events('market', [(20, 'upside_event', .80, None, .20)])
    assert decide('SAP.DE', AT, f, q)['action'] == 'HOLD'


def test_tiny_absolute_increase_not_trade():
    f, q = events('market', [(20, 'upside_event', .02, .01, .20)])
    assert decide('SAP.DE', AT, f, q)['action'] == 'HOLD'


def test_both_path_events_elevated_conflict():
    f, q = events('combined', [(20, 'upside_event', .40, .10, .10),
                               (20, 'downside_event', .40, .10, .10)])
    r = decide('SAP.DE', AT, f, q)
    assert r['action'] == 'HOLD' and r['decision_source'] == 'conflict'
    assert r['signals']['combined']['status'] == 'conflict'


def test_weak_event_skill_not_trade():
    f, q = events('market', [(20, 'upside_event', .90, .10, .005)])
    assert decide('SAP.DE', AT, f, q)['action'] == 'HOLD'


def test_single_short_event_not_trade():
    f, q = events('market', [(3, 'downside_event', .80, .10, .20)])
    r = decide('SAP.DE', AT, f, q, in_position=True)
    assert r['action'] == 'HOLD' and r['signals']['market']['risk_flags']


def test_profit_probability_needs_absolute_and_relative_agreement():
    f, q = events('news', [(20, 'profitable_event', .60, .75, .20),
                            (60, 'profitable_event', .60, .75, .20)])
    assert decide('SAP.DE', AT, f, q)['action'] == 'HOLD'


def test_no_available_vs_insufficient_quality():
    f, q = events('market', [(20, 'upside_event', .60, .10, -.1)])
    r = decide('SAP.DE', AT, f, q)
    assert r['signals']['market']['status'] == 'insufficient_quality'
    assert r['signals']['news']['status'] == 'unavailable'


def test_strict_csv_requires_base_rates(tmp_path):
    import csv
    import pytest
    from core.decision_ai_v2 import load_forecasts
    p = tmp_path / 'f.csv'
    row = dict(ticker='SAP.DE', as_of=AT, trained_label_end='2025-12-01T17:00:00Z',
               horizon=20, model_group='market', decision_eligible='True', price_basis='raw')
    with p.open('w', newline='') as out:
        writer = csv.DictWriter(out, fieldnames=row)
        writer.writeheader(); writer.writerow(row)
    with pytest.raises(ValueError, match='base_rate'):
        load_forecasts(p, require_base_rates=True)
    row.update(upside_probability_base_rate=.1, downside_probability_base_rate=.1, profit_probability_base_rate=.5)
    with p.open('w', newline='') as out:
        writer = csv.DictWriter(out, fieldnames=row)
        writer.writeheader(); writer.writerow(row)
    assert KEY in load_forecasts(p, require_base_rates=True)
