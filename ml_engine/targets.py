
import argparse
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd

from numpy.lib.stride_tricks import sliding_window_view
from ml_engine.dataset import session_cutoff, BENCHMARK


HORIZONS = {
    3: 5,
    10: 8,
    20: 10,
    60: 20
}

REGRESSION_TARGETS = (
    "future_return_pct",
    "future_max_loss_pct",
    "future_relative_return_pp",
    "future_recovery_pct",
)

CLASSIFICATION_TARGETS = (
    "upside_event",
    "downside_event",
    "profitable_event",
)

ALL_TARGETS = REGRESSION_TARGETS + CLASSIFICATION_TARGETS


def build_targets(prices):

    prices = prices.copy()

    prices["date"] = pd.to_datetime(
        prices["date"]
    ).dt.normalize()

    prices["close"] = pd.to_numeric(
        prices["close"],
        errors="coerce"
    )

    if prices.duplicated(["ticker", "date"]).any():
        raise ValueError("Duplicate price rows")

    wide = prices.pivot(
        index="date",
        columns="ticker",
        values="close"
    )

    if BENCHMARK not in wide.columns:
        raise ValueError("Missing benchmark")

    benchmark = wide[BENCHMARK].dropna()

    if benchmark.empty:
        raise ValueError("Missing benchmark")

    cal = xc.get_calendar("XETR")

    days = cal.sessions_in_range(
        benchmark.index.min(),
        benchmark.index.max()
    )

    if days.tz is not None:
        days = days.tz_localize(None)

    # Missing sessions remain missing.
    wide = wide.reindex(days)

    stamps = np.array([
        session_cutoff(d.date()).isoformat()
        for d in days
    ])

    b = wide[BENCHMARK].to_numpy(dtype=float)

    frames = []

    for ticker in wide.columns.drop(BENCHMARK):

        p = wide[ticker].to_numpy(dtype=float)

        for horizon, threshold in HORIZONS.items():

            if len(p) <= horizon:
                continue

            # Current price plus future closing prices.
            sw = sliding_window_view(p, horizon + 1)
            bw = sliding_window_view(b, horizon + 1)

            # Reject incomplete or invalid price windows.
            valid = (
                np.isfinite(sw).all(axis=1)
                & (sw > 0).all(axis=1)
                & np.isfinite(bw).all(axis=1)
                & (bw > 0).all(axis=1)
            )

            idx = np.flatnonzero(valid)

            if not len(idx):
                continue

            s = sw[valid]
            bench = bw[valid]

            # Returns relative to the initial price.
            moves = (
                s[:, 1:] / s[:, :1] - 1
            ) * 100

            final = moves[:, -1]
            maximum = moves.max(axis=1)
            minimum = moves.min(axis=1)

            # Benchmark return.
            dax = (
                bench[:, -1] / bench[:, 0] - 1
            ) * 100

            # Maximum loss relative to entry price.
            max_loss = np.maximum(0.0, -minimum)

            # Lowest closing price including entry.
            trough = s.min(axis=1)

            # Recovery from the lowest price.
            recovery = np.where(
                minimum < -1e-10,
                (s[:, -1] / trough - 1) * 100,
                0.0
            )

            # Profitable investment at horizon end.
            profitable = (
                final > 1e-10
            ).astype(int)

            frames.append(pd.DataFrame({

                "ticker": ticker,
                "as_of": stamps[idx],
                "label_end": stamps[idx + horizon],

                "horizon": horizon,
                "move_pct": threshold,

                # Original targets.
                "final_return_pct": final,

                "max_future_return_pct": maximum,
                "min_future_return_pct": minimum,

                "benchmark_future_return_pct": dax,
                "relative_future_return_pp": final - dax,

                "upside_event": (
                    maximum >= threshold - 1e-10
                ).astype(int),

                "downside_event": (
                    minimum <= -threshold + 1e-10
                ).astype(int),

                # Extended ML targets.
                "future_return_pct": final,

                "future_max_loss_pct": max_loss,

                "future_relative_return_pp": final - dax,

                "future_recovery_pct": recovery,

                "profitable_event": profitable,

            }))

    if not frames:
        raise ValueError("No complete target windows")

    return pd.concat(
        frames,
        ignore_index=True
    ).sort_values(
        ["as_of", "ticker", "horizon"]
    ).reset_index(drop=True)


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--prices",
        default="data/ml/prices.csv"
    )

    parser.add_argument(
        "--output",
        default="data/ml/targets.csv"
    )

    args = parser.parse_args()

    targets = build_targets(
        pd.read_csv(args.prices)
    )

    Path(args.output).parent.mkdir(
        parents=True,
        exist_ok=True
    )

    targets.to_csv(args.output, index=False)

    summary = targets.groupby("horizon").agg(

        observations=("ticker", "size"),

        companies=("ticker", "nunique"),

        mean_return_pct=("future_return_pct", "mean"),

        mean_max_loss_pct=("future_max_loss_pct", "mean"),

        mean_relative_pp=("future_relative_return_pp", "mean"),

        mean_recovery_pct=("future_recovery_pct", "mean"),

        profitable_pct=("profitable_event", "mean"),

        upside=("upside_event", "sum"),

        downside=("downside_event", "sum")
    )

    summary["profitable_pct"] *= 100

    print("\nTarget distribution:\n")
    print(summary.round(2).to_string())

    print(
        f"\nSaved {len(targets)} targets to {args.output}"
    )


if __name__ == "__main__":
    main()
