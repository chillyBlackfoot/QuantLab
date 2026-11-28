"""Optional small status panel; no changes to the dashboard main frame."""
from datetime import datetime, timezone
from pathlib import Path
import json
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / 'data' / 'automation.status.json'


def read_status():
    try:
        with STATUS.open(encoding='utf-8') as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def time_label(value):
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromisoformat(value).astimezone(ZoneInfo('Europe/Berlin')).strftime('%d %b · %H:%M %Z')
    except (ValueError, TypeError):
        return '—'


def active(status):
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(status['heartbeat_at'])).total_seconds()
        return status.get('running') is True and 0 <= age < 45
    except (KeyError, ValueError, TypeError):
        return False


@st.fragment(run_every='15s')
def render_automation_status():
    data = read_status()
    if active(data):
        st.caption('● Automatic updates active')
    else:
        st.caption('Automatic updates stopped / not verified')
    for key, label in [('news','News'), ('market','Market'), ('ai','Daily AI')]:
        record = data.get('jobs', {}).get(key, {})
        state = record.get('state', 'not started')
        st.caption(f'{label} · {state} · last successful: {time_label(record.get("last_success"))}')
        if key != 'news' and record.get('details', {}).get('as_of'):
            st.caption('Data cutoff: ' + time_label(record['details']['as_of']))
    if data.get('calendar_errors'):
        st.caption('Calendar/cutoff unavailable; see automation log.')


@st.fragment(run_every='30s')
def render_intraday_market():
    """Optional separate live-market view; never substitute intraday data for a daily signal."""
    import pandas as pd
    path = ROOT / 'data' / 'market.latest.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('mode') != 'live_market':
            return
    except (OSError, ValueError, AttributeError):
        return
    with st.expander('Latest market scan', expanded=False):
        st.caption('Market cutoff: ' + time_label(data.get('as_of')) + ' · separate from daily AI predictions')
        rows = []
        from configs.market import WATCHLIST
        for ticker, m in data.get('companies', {}).items():
            rows.append({'Company': WATCHLIST.get(ticker, ticker), 'Price €': m.get('price'),
                         'Day %': m.get('daily_return_pct'), 'Anomaly': m.get('anomaly_score')})
        st.caption(f"Companies evaluated: {data.get('evaluated',0)}/{data.get('expected',0)}")
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                         column_config={'Price €':st.column_config.NumberColumn(format='%.2f'),
                                        'Day %':st.column_config.NumberColumn(format='%+.2f %%'),
                                        'Anomaly':st.column_config.NumberColumn(format='%.1f')})
