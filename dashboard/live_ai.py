
"""Display current daily AI forecasts."""

import json
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from ml_engine.live_forecasts import OUTPUT, latest_cutoff
from ml_engine.features import timestamp
from ml_engine.targets import HORIZONS


def render_live_ai():

    st.subheader('Current daily AI forecasts')

    st.caption(
        'Market-only research scores. '
        'Not live trade instructions.'
    )

    if not OUTPUT.is_file():

        st.info(
            'Run python -m ml_engine.live_forecasts '
            'to generate forecasts.'
        )

        return

    try:

        data = json.loads(
            OUTPUT.read_text(encoding='utf-8')
        )

        cutoff = timestamp(data['as_of'])

        if cutoff != latest_cutoff(
            datetime.now(timezone.utc)
        ):

            st.warning(
                'Forecasts are stale. '
                'Refresh the daily scan.'
            )

        st.caption(
            f'Market cutoff: {data["as_of"]} | '
            f'Generated: {data["generated_at"]}'
        )

        rows = []

        for company in data['companies']:

            row = {
                'Company': company['name'],
                'Ticker': company['ticker'],
                'Status': company['status'],
                'Price': company.get('price')
            }

            for h in HORIZONS:

                scores = company.get(
                    'ml_shadow', {}
                ).get(str(h), {})

                row[f'{h}d up'] = scores.get(
                    'upside_score'
                )

                row[f'{h}d down'] = scores.get(
                    'downside_score'
                )

            row['Reason'] = company.get(
                'reason', ''
            )

            rows.append(row)

        st.dataframe(
            pd.DataFrame(rows),
            hide_index=True,
            use_container_width=True
        )

        st.caption(
            'Upside and downside can both be high. '
            'Scores are not calibrated probabilities.'
        )

    except (OSError, ValueError, KeyError, TypeError) as exc:

        st.warning(
            f'Forecast file unavailable: {exc}'
        )
