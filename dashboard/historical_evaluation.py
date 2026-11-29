"""Read-only presentation of saved historical evaluation artifacts."""
import json
from math import isfinite
from pathlib import Path

RUNS = (
    ('backtest', 'V2 original'),
    ('backtest-adaptive-risk', 'Earlier risk protection'),
    ('backtest-safeguards-v2-adaptive', 'Combined safeguards V2'),
)
LABELS = {'decision_v2': 'Decision AI V2', 'market_ai': 'Market AI V2',
          'market_ai_guard': 'QuantLab – Preferred Strategy',
          'combined_ai': 'Combined AI', 'news_ai': 'News AI',
          'buy_hold': 'Buy & Hold', 'dax': 'DAX'}


def numeric(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return float(value)
    return None


def percent(value, signed=False):
    n = numeric(value)
    return '—' if n is None else format(n, '+.2f' if signed else '.2f') + '%'


def read_summary(path):
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(raw, dict) and isinstance(raw.get('strategies'), dict):
            return raw
    except (OSError, ValueError, UnicodeError):
        pass
    return None


def preferred_key(report):
    key = report.get('preferred_strategy_key')
    strategies = report.get('strategies', {})
    if isinstance(key, str) and key in strategies:
        return key
    if 'market_ai_guard' in strategies:
        return 'market_ai_guard'
    # Never label an ordinary unguarded run as the preferred strategy.
    if report.get('preferred_strategy', {}).get('news_guard') is True and 'market_ai' in strategies:
        return 'market_ai'
    return None


def period(report):
    return str(report.get('start') or '—') + ' – ' + str(report.get('end') or '—')


def row(report, key, *, name=None, run=None):
    s = report['strategies'][key]
    result = {'Strategy': name or LABELS.get(key, key),
              'Return': percent(s.get('return_pct'), signed=True),
              'Max. drawdown': percent(s.get('max_drawdown_pct')),
              'Avg. exposure': percent(s.get('average_exposure_pct'))}
    if run is not None:
        result = {'Run': run, **result, 'Period': period(report)}
    return result


def delta(value, base):
    a, b = numeric(value), numeric(base)
    return None if a is None or b is None else f'{a-b:+.2f} pp vs DAX'


def render(run_dir, earlier_runs=RUNS):
    import streamlit as st
    run_dir = Path(run_dir)
    st.subheader('Historical performance')
    st.caption('Research backtest · not live trading performance. Parameters selected on the same inspected period; no independent validation.')
    report = read_summary(run_dir / 'backtest-preferred' / 'summary.json')
    key = preferred_key(report) if report else None
    if report and key:
        strategies = report['strategies']
        final = strategies[key]
        dax = strategies.get('dax', {})
        st.caption('Backtest period: ' + period(report))
        with st.container(border=True):
            st.markdown('**QuantLab – Preferred Strategy**')
            st.caption('Market AI V2 + News Guard · Adaptive position management')
            a, b, c = st.columns(3)
            a.metric('Total return', percent(final.get('return_pct'), True), delta(final.get('return_pct'), dax.get('return_pct')))
            b.metric('Max. drawdown', percent(final.get('max_drawdown_pct')), delta(final.get('max_drawdown_pct'), dax.get('max_drawdown_pct')), delta_color='inverse')
            c.metric('Average exposure', percent(final.get('average_exposure_pct')))
            settings = report.get('preferred_strategy') or {}
            hard, grace, fee = (numeric(settings.get(k)) for k in ('hard_stop_pct','grace_sessions','cost_bps_per_side'))
            parts = []
            if hard is not None: parts.append(f'Hard stop {hard:g}%')
            if grace is not None: parts.append(f'Thesis grace {grace:g} trading days')
            if fee is not None: parts.append(f'Transaction cost {fee/100:.2f}% per side')
            if parts: st.caption(' · '.join(parts))
        st.markdown('**Benchmark comparison**')
        rows = [row(report, key, name='QuantLab – Preferred Strategy')]
        rows += [row(report, k) for k in ('buy_hold', 'dax') if k in strategies]
        st.dataframe(rows, hide_index=True, use_container_width=True)
        st.caption('Exposure = average invested capital share; lower exposure is not itself proof of risk-adjusted outperformance.')
        alternatives = [row(report, k) for k in ('decision_v2','combined_ai','news_ai','market_ai','market_ai_guard') if k in strategies and k != key]
        if alternatives:
            with st.expander('Other models · same backtest', expanded=False):
                st.dataframe(alternatives, hide_index=True, use_container_width=True)
    else:
        st.info('Preferred backtest not available. Run: python -m demo.backtest_preferred')

    with st.expander('Earlier strategy versions', expanded=False):
        rows = []
        for folder, name in earlier_runs:
            older = read_summary(run_dir / folder / 'summary.json')
            if not older:
                continue
            for k in ('decision_v2','market_ai','combined_ai','news_ai','market_ai_guard','buy_hold','dax'):
                if k not in older['strategies']:
                    continue
                # Suppress only identical benchmarks for the same dates and results.
                if k in ('buy_hold','dax') and report and key and period(older) == period(report):
                    other = report['strategies'].get(k, {})
                    fields = ('return_pct','max_drawdown_pct')
                    if all(numeric(other.get(f)) is not None and numeric(older['strategies'][k].get(f)) is not None and abs(other[f]-older['strategies'][k][f]) < 1e-8 for f in fields):
                        continue
                rows.append(row(older, k, run=name))
        if rows:
            st.dataframe(rows, hide_index=True, use_container_width=True)
        else:
            st.caption('No earlier evaluations available.')
    guard = run_dir / 'backtest-critical-risk' / 'summary.json'
    if guard.is_file():
        with st.expander('Earlier Critical Event Guard diagnostics', expanded=False):
            try: st.json(json.loads(guard.read_text(encoding='utf-8')), expanded=False)
            except (OSError, ValueError, UnicodeError): st.caption('Invalid saved summary.')
    st.caption('Limitations: raw prices may omit dividends and include splits; historical news availability is reconstructed; benchmark has no transaction costs. Results do not predict future performance.')
