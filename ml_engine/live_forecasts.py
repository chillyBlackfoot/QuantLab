
"""Current daily ML forecasts without executing trades."""

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import exchange_calendars as xc
import joblib
import numpy as np
import pandas as pd

from configs.market import WATCHLIST, BENCHMARK
from ml_engine.dataset import session_cutoff
from ml_engine.features import timestamp
from ml_engine.market_frame import market_frame
from ml_engine.targets import HORIZONS


ROOT = Path(__file__).resolve().parents[1]

MODEL = ROOT / 'data/ml/market-only/models.joblib'
OUTPUT = ROOT / 'data/ml/live_forecasts.json'


def latest_cutoff(now):

    # Identify the latest completed daily decision session.

    now = timestamp(now)
    cal = xc.get_calendar('XETR')

    day = now.tz_convert('Europe/Berlin').date()

    session = cal.date_to_session(
        str(day),
        direction='previous'
    )

    cutoff = session_cutoff(session.date())

    if cutoff > now:

        cutoff = session_cutoff(
            cal.previous_session(session).date()
        )

    return cutoff


def validate_models(bundles, cutoff):

    # Ensure compatibility with the training configuration.

    for h, threshold in HORIZONS.items():

        b = bundles[h]

        if (
            b.get('mode') != 'market-only'
            or b.get('price_basis') != 'raw'
            or b.get('model_type') != 'daily_logistic_regression_v2'
            or b.get('horizon') != h
            or b.get('move_pct') != threshold
            or timestamp(b['trained_label_end']) >= cutoff
        ):

            raise ValueError(
                f'Incompatible or future-trained model: {h}d'
            )


def predict(frame, bundles):

    # Generate upside and downside scores for each horizon.

    scores = {}

    for h, threshold in HORIZONS.items():

        b = bundles[h]

        s = {
            'move_threshold_pct': threshold,
            'trained_label_end': b['trained_label_end']
        }

        for direction in ('upside', 'downside'):

            model = b['models'][
                f'{direction}_event'
            ]['market']

            index = list(model.classes_).index(1)

            score = float(
                model.predict_proba(frame)[0, index]
            ) * 100

            if (
                not np.isfinite(score)
                or not 0 <= score <= 100
            ):
                raise ValueError('Invalid model score')

            s[f'{direction}_score'] = round(score, 2)

        scores[str(h)] = s

    return scores


def generate(bundles, *, now=None, collector=None):

    # Reuse the existing Market Engine.

    if collector is None:

        from market_engine.collector import get_market_bars

        collector = get_market_bars

    cutoff = latest_cutoff(
        now if now is not None
        else datetime.now(timezone.utc)
    )

    day = cutoff.tz_convert('Europe/Berlin').date()

    validate_models(bundles, cutoff)

    def collect(ticker):

        # Exclude incomplete or future market sessions.

        bars = [
            b for b in collector(ticker)
            if b.trading_date <= day
        ]

        if (
            not bars
            or max(b.trading_date for b in bars) != day
        ):
            raise ValueError(
                'Latest completed daily bar unavailable'
            )

        return [
            {
                'ticker': ticker,
                'date': b.trading_date.isoformat(),
                'open': b.open,
                'high': b.high,
                'low': b.low,
                'close': b.close,
                'volume': b.volume
            }

            for b in bars
        ]

    # Collect benchmark only once.

    benchmark = collect(BENCHMARK)

    results = []

    for ticker, name in WATCHLIST.items():

        row = {
            'ticker': ticker,
            'name': name,
            'status': 'unavailable'
        }

        try:

            stock = collect(ticker)

            # Same feature calculation as ML training.

            features = market_frame(
                pd.DataFrame(benchmark + stock)
            )

            current = features.loc[
                features.as_of.map(timestamp) == cutoff
            ]

            if len(current) != 1:

                raise ValueError(
                    'Incomplete 253-session feature window'
                )

            row.update(
                status='evaluated',
                ml_shadow=predict(current, bundles),
                price=next(
                    b['close'] for b in stock
                    if b['date'] == day.isoformat()
                )
            )

        except Exception as exc:

            row.update(
                status='unavailable',
                reason=str(exc)
            )

        results.append(row)

        print(
            f'{ticker}: {row["status"]}',
            flush=True
        )

    return {
        'as_of': cutoff.isoformat(),
        'generated_at':
            datetime.now(timezone.utc).isoformat(),
        'forecast_mode': 'market-only',
        'research_only': True,
        'score_type': 'uncalibrated_model_score',
        'companies': results
    }


def save(result, path=OUTPUT):

    # Atomic export; dashboard never reads a partial file.

    path = Path(path)

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    fd, tmp = tempfile.mkstemp(
        dir=path.parent,
        suffix='.tmp'
    )

    try:

        with os.fdopen(
            fd, 'w', encoding='utf-8'
        ) as out:

            json.dump(
                result,
                out,
                ensure_ascii=False,
                allow_nan=False,
                indent=2
            )

        os.replace(tmp, path)

    finally:

        Path(tmp).unlink(missing_ok=True)


def main():

    p = argparse.ArgumentParser(
        description=__doc__
    )

    p.add_argument(
        '--model',
        type=Path,
        default=MODEL
    )

    args = p.parse_args()

    # Load our own locally trained models.

    result = generate(
        joblib.load(args.model)
    )

    save(result)

    n = sum(
        r['status'] == 'evaluated'
        for r in result['companies']
    )

    print(
        f'Saved {n}/{len(result["companies"])} '
        f'forecasts to {OUTPUT}'
    )

    if not n:

        p.exit(
            1,
            'No usable forecasts. Check prices and models.\n'
        )


if __name__ == '__main__':
    main()
