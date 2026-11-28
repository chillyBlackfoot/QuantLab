import json
import sys
from types import ModuleType

import pytest
from intelligence_engine import llm_research_analyst as analyst

REPORT = '''# Research Report: SAP.DE
Stand: 2026-11-28T15:00:00+00:00 | Modus: live
## Executive Summary
**Simuliertes Trading-Signal: HOLD**
Originalbegründung: No eligible entry
## Market Analysis
- Relative Performance: -2,00 Prozentpunkte
## News Analysis
- Sentiment (-100 bis +100): +60,00
## Sources
- SAP erhöht Prognose — [Quelle](<https://example.com/sap>)
'''


def valid_response(payload):
    evidence = json.loads(payload['messages'][1]['content'])['evidence']
    decision = next(k for k, v in evidence.items() if 'Originalbegründung' in v['text'])
    market = next(k for k, v in evidence.items() if v['section'] == 'Market Analysis')
    news = next(k for k, v in evidence.items() if v['section'] == 'News Analysis')
    result = {key: [] for key in analyst.SECTIONS}
    result['decision_rationale'] = [{'text': 'Kein zulässiger Einstieg nach der Strategie.', 'evidence_ids': [decision]}]
    result['market_analysis'] = [{'text': 'Die Aktie bleibt relativ hinter dem Markt zurück.', 'evidence_ids': [market]}]
    result['market_news_relationship'] = [{'text': 'Die Signale widersprechen sich; eine Überreaktion ist nicht bewiesen.', 'evidence_ids': [market, news]}]
    return json.dumps(result)


def test_report_preserved_and_refs():
    def transport(payload):
        assert payload['model'] == 'openai/gpt-oss-120b'
        assert payload['stream'] is False
        assert payload['response_format']['type'] == 'json_schema'
        assert payload['response_format']['json_schema']['strict'] is True
        assert payload['response_format']['json_schema']['schema']['type'] == 'object'
        return valid_response(payload)
    result = analyst.enrich_report(REPORT, transport=transport)
    assert result.startswith(REPORT)
    assert 'Kein zulässiger Einstieg' in result
    assert 'Referenzierte Report-Evidenz' in result
    assert 'Relative Performance' in result


@pytest.mark.parametrize('kind', ['unknown_id', 'extra_action', 'missing_refs', 'url', 'bad_json'])
def test_invalid_response_fallback(kind):
    def transport(payload):
        if kind == 'bad_json':
            return 'not json'
        value = json.loads(valid_response(payload))
        claim = value['decision_rationale'][0]
        if kind == 'unknown_id': claim['evidence_ids'] = ['E999']
        if kind == 'extra_action': value['action'] = 'BUY'
        if kind == 'missing_refs': claim['evidence_ids'] = []
        if kind == 'url': claim['text'] = 'https://invented.example'
        return json.dumps(value)
    result = analyst.enrich_report(REPORT, transport=transport)
    assert result.startswith(REPORT)
    assert 'Nicht verfügbar' in result
    assert 'Referenzierte Report-Evidenz' not in result


def test_offline_fallback():
    def transport(payload):
        raise analyst.AnalystError('Server offline')
    assert analyst.enrich_report(REPORT, transport=transport).startswith(REPORT)
    assert 'Nicht verfügbar' in analyst.enrich_report(REPORT, transport=transport)


def test_no_signal_no_model(monkeypatch):
    # Isolate this wrapper without requiring any database or scanner.
    service = ModuleType('intelligence_engine.research_report_service')
    service.get_signal_research_report = lambda *a, **kw: None
    monkeypatch.setitem(sys.modules, service.__name__, service)
    def transport(payload):
        pytest.fail('No signal must not call model')
    assert analyst.get_llm_research_report('SAP.DE', transport=transport) is None


def test_http_groq_and_no_redirect(monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', 'test-key-not-real')
    class Response:
        status_code = 200
        def json(self):
            return {'choices': [{'finish_reason': 'stop', 'message': {'content': '{}'}}]}
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, url, **kwargs):
            assert url == 'https://api.groq.com/openai/v1/chat/completions'
            assert not self.trust_env
            assert kwargs['allow_redirects'] is False
            assert kwargs['headers']['Authorization'] == 'Bearer test-key-not-real'
            return Response()
    monkeypatch.setattr(analyst.requests, 'Session', Session)
    assert analyst._request_groq({}) == '{}'


def test_missing_key_no_request(monkeypatch):
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.setattr(analyst.requests, 'Session', lambda: pytest.fail('No key must not call API'))
    with pytest.raises(analyst.AnalystError, match='GROQ_API_KEY'):
        analyst._request_groq({})


@pytest.mark.parametrize('status', [401, 429, 500])
def test_http_error_does_not_expose_key(monkeypatch, status):
    monkeypatch.setenv('GROQ_API_KEY', 'test-secret')
    class Response:
        status_code = status
        def json(self):
            pytest.fail('Error body must not be inspected')
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs): return Response()
    monkeypatch.setattr(analyst.requests, 'Session', Session)
    with pytest.raises(analyst.AnalystError, match=str(status)) as exc:
        analyst._request_groq({})
    assert 'test-secret' not in str(exc.value)


def test_truncated_response(monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', 'test-key')
    class Response:
        status_code = 200
        def json(self):
            return {'choices': [{'finish_reason': 'length', 'message': {'content': '{}'}}]}
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs): return Response()
    monkeypatch.setattr(analyst.requests, 'Session', Session)
    with pytest.raises(analyst.AnalystError, match='Unvollständige'):
        analyst._request_groq({})


def test_cache_success_only(monkeypatch):
    calls = []
    def transport(payload):
        calls.append(payload)
        if len(calls) == 1:
            raise analyst.AnalystError('Rate limit')
        return valid_response(payload)
    analyst._cached_analysis.cache_clear()
    monkeypatch.setattr(analyst, '_request_groq', transport)
    try:
        assert 'Nicht verfügbar' in analyst.enrich_report(REPORT)
        result = analyst.enrich_report(REPORT)
        assert 'Kein zulässiger Einstieg' in result
        assert analyst.enrich_report(REPORT) == result
        assert len(calls) == 2
    finally:
        analyst._cached_analysis.cache_clear()


def test_oversized_input_not_silently_truncated():
    with pytest.raises(analyst.AnalystError):
        analyst.evidence_from_report('x' * (analyst.MAX_REPORT_CHARS + 1))


def test_demo_explicit_mock():
    report = analyst.demo_report()
    assert 'Modus: mock' in report
    assert 'Simulationsdaten' in report
    assert 'Fiktives Unternehmen' in report
    assert 'Simuliertes Trading-Signal: HOLD' in report


def test_rationale_must_reference_original_reason():
    def transport(payload):
        evidence = json.loads(payload['messages'][1]['content'])['evidence']
        data = json.loads(valid_response(payload))
        market = next(k for k, v in evidence.items() if v['section'] == 'Market Analysis')
        data['decision_rationale'][0]['evidence_ids'] = [market]
        return json.dumps(data)
    result = analyst.enrich_report(REPORT, transport=transport)
    assert result.startswith(REPORT)
    assert 'Nicht verfügbar' in result


@pytest.mark.parametrize('kind', ['empty', 'news_only'])
def test_market_analysis_must_reference_numeric_market_evidence(kind):
    def transport(payload):
        data = json.loads(valid_response(payload))
        if kind == 'empty':
            data['market_analysis'] = []
        else:
            data['market_analysis'][0]['evidence_ids'] = data['market_news_relationship'][0]['evidence_ids'][1:]
        return json.dumps(data)
    result = analyst.enrich_report(REPORT, transport=transport)
    assert result.startswith(REPORT)
    assert 'Nicht verfügbar' in result


def test_no_market_data_allows_empty_market_analysis():
    report = REPORT.replace('- Relative Performance: -2,00 Prozentpunkte', '- Relative Performance: nicht verfügbar')
    def transport(payload):
        data = json.loads(valid_response(payload))
        data['market_analysis'] = []
        return json.dumps(data)
    result = analyst.enrich_report(report, transport=transport)
    assert result.startswith(report)
    assert 'Technische Markt- und Kursanalyse' in result
    assert 'Keine zusätzliche begründete Aussage ausgegeben.' in result
    assert 'Referenzierte Report-Evidenz' in result


def test_demo_passes_multi_horizon_market_data():
    evidence = analyst.evidence_from_report(analyst.demo_report())
    market = [entry['text'] for entry in evidence.values() if entry['section'] == 'Market Analysis']
    for period in (5, 10, 20, 60):
        assert any(line.startswith(f'- Rendite über {period} Perioden:') and 'nicht verfügbar' not in line for line in market)
    assert any(line.startswith('- Momentum-Veränderung:') and 'nicht verfügbar' not in line for line in market)
    assert any(line.startswith('- Anomaly Score:') and 'nicht verfügbar' not in line for line in market)


def test_duplicate_known_references_normalized_without_retry():
    calls = []
    def transport(payload):
        calls.append(payload)
        data = json.loads(valid_response(payload))
        refs = data['decision_rationale'][0]['evidence_ids']
        data['decision_rationale'][0]['evidence_ids'] = refs * 6
        return json.dumps(data)
    data, _ = analyst.analyze_report(REPORT, transport=transport)
    assert len(data['decision_rationale'][0]['evidence_ids']) == 1
    assert len(calls) == 1


def test_unknown_id_not_removed_during_dedup():
    calls = []
    def transport(payload):
        calls.append(payload)
        data = json.loads(valid_response(payload))
        refs = data['decision_rationale'][0]['evidence_ids']
        data['decision_rationale'][0]['evidence_ids'] = refs * 2 + ['E999']
        return json.dumps(data)
    with pytest.raises(analyst.AnalysisValidationError, match='Unknown or invalid'):
        analyst.analyze_report(REPORT, transport=transport)
    assert len(calls) == 2


def test_too_many_distinct_ids_rejected():
    def transport(payload):
        data = json.loads(valid_response(payload))
        evidence = json.loads(payload['messages'][1]['content'])['evidence']
        data['decision_rationale'][0]['evidence_ids'] = list(evidence)[:6]
        return json.dumps(data)
    with pytest.raises(analyst.AnalysisValidationError, match='More than five distinct'):
        analyst.analyze_report(REPORT, transport=transport)


def test_validation_retry_success():
    calls = []
    def transport(payload):
        calls.append(payload)
        data = json.loads(valid_response(payload))
        if len(calls) == 1:
            data['market_analysis'][0]['evidence_ids'] = ['E999']
        return json.dumps(data)
    result = analyst.enrich_report(REPORT, transport=transport)
    assert len(calls) == 2
    assert 'KORREKTURVERSUCH' in calls[1]['messages'][0]['content']
    assert calls[0]['messages'][1] == calls[1]['messages'][1]
    assert 'E999' not in calls[1]['messages'][0]['content']
    assert 'Technische Markt- und Kursanalyse' in result
    assert 'Referenzierte Report-Evidenz' in result
    assert 'Nicht verfügbar' not in result


def test_no_retry_for_transport_error():
    calls = []
    def transport(payload):
        calls.append(payload)
        raise analyst.AnalystError('Groq HTTP 429: Rate Limit')
    assert 'Nicht verfügbar' in analyst.enrich_report(REPORT, transport=transport)
    assert len(calls) == 1



def test_demo_context_precomputes_divergence_and_horizons():
    context = analyst.comparison_context(analyst.evidence_from_report(analyst.demo_report()))
    history = context['historical_returns']['observations']
    assert [(x['periods'], x['value_pct']) for x in history] == [(5,-6),(10,-7),(20,-10),(60,8)]
    assert [x['direction'] for x in history] == ['negativ','negativ','negativ','positiv']
    assert context['historical_returns']['comparison_pair'] == [history[0]['ref'], history[-1]['ref']]
    comps = context['market_news']['comparisons']
    assert len(comps) == 2
    assert all(x['relationship'] == 'gegenläufig' for x in comps)
    assert comps[0]['news'] == 'NewsAssessment-Sentiment'


def test_weighted_72h_preferred_and_zero_not_replaced():
    report = REPORT.replace('## Sources', '- 72h: 3 Artikel; gewichtetes Sentiment 0,00; Economic Impact -12,00\n## Sources')
    comps = analyst.comparison_context(analyst.evidence_from_report(report))['market_news']['comparisons']
    assert comps[0]['news'].startswith('Gewichtetes Sentiment')
    assert comps[0]['relationship'] == 'neutral'
    assert comps[1]['relationship'] == 'gleichgerichtet'


def test_missing_news_and_relative_fallback_to_absolute():
    report = REPORT.replace('- Relative Performance: -2,00 Prozentpunkte', '- Relative Performance: nicht verfügbar\n- Tagesrendite: +1,00 %')
    comps = analyst.comparison_context(analyst.evidence_from_report(report))['market_news']['comparisons']
    assert comps[0]['market'] == 'Absolute Tagesrendite (Prozent)'
    assert comps[0]['relationship'] == 'gleichgerichtet'
    report = report.replace('+60,00', 'nicht verfügbar')
    assert not analyst.comparison_context(analyst.evidence_from_report(report))['market_news']['comparisons']


def test_empty_snapshot_does_not_override_assessment():
    report = REPORT.replace('## Sources', '- 72h: 0 Artikel; gewichtetes Sentiment -0,50; Economic Impact -80,00\n## Sources')
    comps = analyst.comparison_context(analyst.evidence_from_report(report))['market_news']['comparisons']
    assert len(comps) == 1 and comps[0]['news'] == 'NewsAssessment-Sentiment'
    assert comps[0]['relationship'] == 'gegenläufig'


def _demo_response(payload):
    data = json.loads(valid_response(payload))
    context = json.loads(payload['messages'][1]['content'])['comparison_context']
    data['market_analysis'] = [{'text': 'Kürzere Zeiträume sind negativ, der längste ist positiv.', 'evidence_ids': context['historical_returns']['required_refs']}]
    data['market_news_relationship'] = [{'text': 'Die Richtungen widersprechen sich; Ursache offen.', 'evidence_ids': context['market_news']['required_refs']}]
    return data


def test_missing_horizons_keep_analysis_and_label_partial():
    calls = []
    def transport(payload):
        calls.append(payload)
        data = _demo_response(payload)
        data['market_analysis'][0]['evidence_ids'].pop(1)
        return json.dumps(data)
    result = analyst.enrich_report(analyst.demo_report(), transport=transport)
    assert len(calls) == 1
    assert 'Historische Perioden nicht referenziert: 10' in result
    assert '10 Perioden: -7,00 %' in result
    assert 'Kein zulässiger Einstieg' in result
    assert 'Referenzierte Report-Evidenz' in result
    assert 'Nicht verfügbar: Groq' not in result


def test_separate_horizons_are_labeled_not_joint():
    def transport(payload):
        data = _demo_response(payload)
        refs = data['market_analysis'][0]['evidence_ids']
        data['market_analysis'] = [{'text': 'Kurze Perioden', 'evidence_ids': refs[:2]}, {'text': 'Lange Perioden', 'evidence_ids': refs[2:]}]
        return json.dumps(data)
    result = analyst.enrich_report(analyst.demo_report(), transport=transport)
    assert 'Kürzester und längster Horizont wurden nicht gemeinsam referenziert.' in result
    assert 'Kurze Perioden' in result and 'Lange Perioden' in result


def test_missing_joint_market_news_omits_only_incomplete_section():
    calls = []
    def transport(payload):
        calls.append(payload)
        data = _demo_response(payload)
        data['market_news_relationship'][0]['evidence_ids'].pop()
        data['market_news_relationship'][0]['text'] = 'Unvollständiger Vergleich'
        return json.dumps(data)
    result = analyst.enrich_report(analyst.demo_report(), transport=transport)
    assert len(calls) == 1
    assert 'Keine vollständige KI-Einordnung' in result
    assert 'Unvollständiger Vergleich' not in result
    assert 'gegenläufig' in result
    assert 'Kürzere Zeiträume sind negativ' in result
    assert 'Kein zulässiger Einstieg' in result


def test_partial_coverage_does_not_allow_unknown_refs():
    def transport(payload):
        data = _demo_response(payload)
        data['market_analysis'][0]['evidence_ids'].pop(1)
        data['economic_analysis'] = [{'text': 'Unbekannte Quelle', 'evidence_ids': ['E999']}]
        return json.dumps(data)
    result = analyst.enrich_report(analyst.demo_report(), transport=transport)
    assert 'Nicht verfügbar: Groq' in result
    assert 'Unbekannte Quelle' not in result
    assert 'gegenläufig' in result


def test_market_news_fully_valid_and_base_preserved():
    report = analyst.demo_report()
    result = analyst.enrich_report(report, transport=lambda payload: json.dumps(_demo_response(payload)))
    assert result.startswith(report)
    assert 'Quantitativer Vergleich (Python)' in result
    assert 'gegenläufig' in result
    assert 'Kürzester Horizont (5): negativ; längster Horizont (60): positiv' in result
    assert 'Referenzierte Report-Evidenz' in result


def test_python_comparison_survives_api_error():
    def transport(payload):
        raise analyst.AnalystError('offline')
    report = analyst.demo_report()
    result = analyst.enrich_report(report, transport=transport)
    assert result.startswith(report)
    assert 'gegenläufig' in result
    assert 'Nicht verfügbar' in result
    assert 'Referenzierte Report-Evidenz' not in result


def _mock_rate_responses(monkeypatch, responses):
    monkeypatch.setenv('GROQ_API_KEY', 'test-key')
    calls, waits = [], []
    class Response:
        def __init__(self, code, headers):
            self.status_code, self.headers = code, headers
        def json(self):
            assert self.status_code == 200
            return {'choices': [{'finish_reason': 'stop', 'message': {'content': '{}'}}]}
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs):
            calls.append(kwargs)
            return Response(*responses.pop(0))
    monkeypatch.setattr(analyst.requests, 'Session', Session)
    monkeypatch.setattr(analyst.time, 'sleep', waits.append)
    return calls, waits


def test_rate_limit_retry_after_recovers(monkeypatch):
    calls, waits = _mock_rate_responses(monkeypatch, [(429, {'retry-after': '22'}), (200, {})])
    assert analyst._request_groq({}) == '{}'
    assert len(calls) == 2 and waits == [23]
    assert calls[0] == calls[1]


@pytest.mark.parametrize('header', [{}, {'retry-after': '3600'}, {'retry-after': 'nan'}, {'retry-after': '-1'}, {'retry-after': 'bad'}])
def test_rate_limit_no_wait_for_unusable_header(monkeypatch, header):
    calls, waits = _mock_rate_responses(monkeypatch, [(429, header)])
    with pytest.raises(analyst.AnalystError, match='429'):
        analyst._request_groq({})
    assert len(calls) == 1 and waits == []


def test_rate_limit_only_one_retry(monkeypatch):
    calls, waits = _mock_rate_responses(monkeypatch, [(429, {'retry-after': '22'}), (429, {'retry-after': '22'})])
    with pytest.raises(analyst.AnalystError, match='429'):
        analyst._request_groq({})
    assert len(calls) == 2 and waits == [23]


def test_validation_diagnostic_and_budget(caplog):
    calls = []
    def transport(payload):
        calls.append(payload)
        assert payload['max_completion_tokens'] == 2048
        data = json.loads(valid_response(payload))
        if len(calls) == 1:
            data['market_analysis'] = []
        return json.dumps(data)
    assert 'Referenzierte Report-Evidenz' in analyst.enrich_report(REPORT, transport=transport)
    assert 'Missing reference to available numeric market evidence' in caplog.text
    assert len(calls) == 2
