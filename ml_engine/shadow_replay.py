
"""Annotate historical signals with ML and AI decisions."""

import argparse
import copy
import json

from pathlib import Path

import pandas as pd

from ml_engine.features import timestamp
from ml_engine.targets import HORIZONS
from core.ml_decision_engine import annotate_decisions


def annotate(replay, forecasts, *, forecast_mode=None):

    replay = copy.deepcopy(replay)

    mode = replay["mode"]
    forecast_mode = forecast_mode or mode

    # Validate forecast compatibility.
    if forecast_mode != mode and not (
        mode == "market-only"
        and forecast_mode == "event-only"
    ):
        raise ValueError("Forecast mode does not match replay")

    variant = (
        "market"
        if forecast_mode == "market-only"
        else "combined"
    )

    relevant = forecasts.loc[
        (forecasts.variant == variant)
        & (forecasts["mode"] == forecast_mode)
    ]

    if relevant.empty:
        raise ValueError("No matching forecasts")

    if set(relevant.price_basis) != {"raw"}:
        raise ValueError("Forecast price basis must match replay")

    if relevant.duplicated(
        ["ticker", "as_of", "horizon"]
    ).any():
        raise ValueError("Duplicate forecasts")

    # Index historical forecasts.
    index = {}

    for row in relevant.itertuples(index=False):

        as_of = timestamp(row.as_of)
        trained = timestamp(row.trained_label_end)

        if trained >= as_of:
            raise ValueError("Forecast uses unavailable labels")

        h = int(row.horizon)

        if h not in HORIZONS or not all(
            0 <= x <= 100
            for x in (
                row.upside_score,
                row.downside_score
            )
        ):
            raise ValueError("Invalid forecast")

        index.setdefault(
            (row.ticker, as_of), {}
        )[str(h)] = {
            "upside_score": round(row.upside_score, 2),
            "downside_score": round(row.downside_score, 2),
            "move_threshold_pct": HORIZONS[h],
            "trained_label_end": trained.isoformat()
        }

    # Match forecasts to historical decisions.
    matched = 0

    for trade in replay["trades"] + replay["top_trades"]:

        for signal in trade["signals"]:

            signal.pop("ml_shadow", None)
            signal.pop("ai_decision", None)

            scores = index.get((
                trade["ticker"],
                timestamp(signal["as_of"])
            ))

            if scores:

                signal["ml_shadow"] = scores
                matched += 1

    if not matched:
        raise ValueError("No exact matching signal cutoffs")

    # Store forecast metadata.
    replay["ml_shadow"] = {
        "variant": variant,
        "forecast_mode": forecast_mode,
        "score_type": "uncalibrated_model_score",
        "decision_policy_changed": False,
        "matched_signal_records": matched
    }

    # Evaluate AI recommendations.
    return annotate_decisions(replay)


def main():

    p = argparse.ArgumentParser(description=__doc__)

    p.add_argument(
        "--replay",
        default="data/history/strategy.market-only.protected.json"
    )

    p.add_argument(
        "--forecasts",
        default="data/ml/market-only/shadow_forecasts.csv"
    )

    p.add_argument(
        "--forecast-mode",
        choices=["market-only", "combined", "event-only"]
    )

    p.add_argument("--output")

    a = p.parse_args()

    src = Path(a.replay)

    result = annotate(
        json.loads(src.read_text(encoding="utf-8")),
        pd.read_csv(a.forecasts),
        forecast_mode=a.forecast_mode
    )

    suffix = (
        ".event-shadow.json"
        if a.forecast_mode == "event-only"
        else ".ml-shadow.json"
    )

    out = (
        Path(a.output)
        if a.output
        else src.with_name(src.stem + suffix)
    )

    out.parent.mkdir(parents=True, exist_ok=True)

    out.write_text(
        json.dumps(result, indent=2, allow_nan=False),
        encoding="utf-8"
    )

    print(f"Saved: {out}")

    print(
        "Matched signals:",
        result["ml_shadow"]["matched_signal_records"]
    )

    print(
        "AI decisions evaluated:",
        result["ai_decision"]["evaluated"]
    )

    print(
        "Proposed decision changes:",
        result["ai_decision"]["changed"]
    )


if __name__ == "__main__":
    main()
