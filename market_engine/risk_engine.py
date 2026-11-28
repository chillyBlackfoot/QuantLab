
import argparse
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd


# Risk estimation windows.
TREND_WINDOW = 60
TAIL_WINDOW = 252
MIN_TAIL_RETURNS = 60


def assess_quantitative_risk(
        bars,
        benchmark_bars,
        latest_bar_complete=False
):

    # Exclude incomplete daily candles.
    if not latest_bar_complete:

        bars = bars[:-1]
        benchmark_bars = benchmark_bars[:-1]

    result = {
        "data_status": "insufficient",
        "through_date": None,

        "volatility_annual_pct": None,
        "beta": None,
        "benchmark_correlation": None,

        "max_drawdown_60d_pct": None,

        "var_95_daily_pct": None,
        "expected_shortfall_95_daily_pct": None,

        "trend_samples": 0,
        "tail_samples": 0
    }

    if not bars or not benchmark_bars:
        return result

    # Require matching stock and benchmark dates.
    if bars[-1].trading_date != benchmark_bars[-1].trading_date:
        return result

    # -----------------------------------------
    # ALIGN HISTORICAL DATA
    # -----------------------------------------

    cal = xc.get_calendar("XETR")

    end = cal.date_to_session(
        str(bars[-1].trading_date)
    )

    stock = {
        b.trading_date: b.close
        for b in bars
    }

    bench = {
        b.trading_date: b.close
        for b in benchmark_bars
    }

    s, b = [], []

    # Collect consecutive trading sessions.
    # Stop if historical data is missing.
    for i in range(TAIL_WINDOW + 1):

        day = end.date()

        x = stock.get(day)
        y = bench.get(day)

        if (
            x is None
            or y is None
            or not np.isfinite([x, y]).all()
            or min(x, y) <= 0
        ):

            break

        s.append(x)
        b.append(y)

        if i < TAIL_WINDOW:
            end = cal.previous_session(end)

    # Restore chronological order.
    s = np.array(s[::-1])
    b = np.array(b[::-1])

    if len(s) < TREND_WINDOW + 1:
        return result

    # -----------------------------------------
    # DAILY RETURNS
    # -----------------------------------------

    r = s[1:] / s[:-1] - 1
    br = b[1:] / b[:-1] - 1

    recent = r[-TREND_WINDOW:]
    market = br[-TREND_WINDOW:]

    # -----------------------------------------
    # VOLATILITY & BETA
    # -----------------------------------------

    var_b = np.var(market, ddof=1)
    vol = np.std(recent, ddof=1)

    # -----------------------------------------
    # MAXIMUM DRAWDOWN
    # -----------------------------------------

    prices = s[-(TREND_WINDOW + 1):]

    peaks = np.maximum.accumulate(prices)

    drawdowns = prices / peaks - 1

    # -----------------------------------------
    # VALUE AT RISK & EXPECTED SHORTFALL
    # -----------------------------------------

    losses = -r

    quantile = np.quantile(losses, 0.95)

    tail = losses[losses >= quantile]

    # -----------------------------------------
    # BUILD RESULT
    # -----------------------------------------

    result.update({

        "data_status": (
            "ok"
            if len(r) >= TAIL_WINDOW
            else "partial"
        ),

        "through_date": (
            bars[-1].trading_date.isoformat()
        ),

        "volatility_annual_pct": float(
            vol * np.sqrt(252) * 100
        ),

        "beta": float(
            np.cov(recent, market, ddof=1)[0, 1]
            / var_b
        ) if var_b > 0 else None,

        "benchmark_correlation": float(
            np.corrcoef(recent, market)[0, 1]
        ) if var_b > 0 and vol > 0 else None,

        "max_drawdown_60d_pct": float(
            drawdowns.min() * 100
        ),

        "var_95_daily_pct": float(
            quantile * 100
        ) if len(r) >= MIN_TAIL_RETURNS else None,

        "expected_shortfall_95_daily_pct": float(
            tail.mean() * 100
        ) if len(r) >= MIN_TAIL_RETURNS else None,

        "trend_samples": len(recent),
        "tail_samples": len(r)

    })

    return result


# -----------------------------------------
# STOCK CORRELATION MATRIX
# -----------------------------------------

def correlation_matrix(
        prices,
        as_of,
        window=60
):

    if window < 2:
        raise ValueError("Window must be at least 2")

    data = prices.copy()

    data["date"] = pd.to_datetime(
        data["date"]
    ).dt.normalize()

    data["close"] = pd.to_numeric(
        data["close"],
        errors="coerce"
    )

    wide = data.pivot(
        index="date",
        columns="ticker",
        values="close"
    )

    cal = xc.get_calendar("XETR")

    last = cal.date_to_session(
        str(pd.Timestamp(as_of).date()),
        direction="previous"
    )

    days = cal.sessions_in_range(
        cal.session_offset(last, -window),
        last
    )

    if days.tz is not None:
        days = days.tz_localize(None)

    # No future prices or missing-value filling.
    wide = wide.reindex(days).replace(
        [np.inf, -np.inf],
        np.nan
    )

    wide = wide.where(wide > 0).dropna(axis=1)

    if wide.shape[1] < 2:

        raise ValueError(
            "Insufficient complete price histories"
        )

    return wide.pct_change(
        fill_method=None
    ).iloc[1:].corr()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--prices",
        default="data/ml/prices.csv"
    )

    parser.add_argument(
        "--as-of",
        required=True
    )

    parser.add_argument(
        "--output",
        default="data/ml/correlations.csv"
    )

    args = parser.parse_args()

    matrix = correlation_matrix(
        pd.read_csv(args.prices),
        args.as_of
    )

    Path(args.output).parent.mkdir(
        parents=True,
        exist_ok=True
    )

    matrix.to_csv(args.output)

    print(
        f"Saved {matrix.shape[0]} x "
        f"{matrix.shape[1]} correlation matrix"
    )


if __name__ == "__main__":
    main()
