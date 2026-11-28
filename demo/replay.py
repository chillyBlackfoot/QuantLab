"""Offline, daily-bar replay of the Siemens Energy event of 26 Oct 2023."""
import argparse
import json
from importlib import import_module
from datetime import date, datetime, time, timezone
from pathlib import Path
from pprint import pprint
from zoneinfo import ZoneInfo
from uuid import uuid4

from core.news_contract import validate_news

import exchange_calendars as xc
import pandas as pd

from core.database import (
    DB_PATH, init_db, save_report, get_report, get_decision,
    save_decision, save_outcome, get_outcome,
)

TICKER = "ENR.DE"
BENCHMARK = "^GDAXI"
SCENARIO = "enr-2023-10-26-v1"
EVENT_DATE = date(2023, 10, 26)
BASELINE_DATE = date(2023, 10, 25)
HORIZON = 15  # Trading sessions, starting with next session.
DATA_DIR = Path(__file__).resolve().parent / "historical_data" / SCENARIO
ZONE = ZoneInfo("Europe/Berlin")
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def timestamp(day: date, hour: int = 18) -> str:
    # Daily data only: run the simulated analysis after core trading.
    return datetime.combine(day, time(hour), ZONE).isoformat()


def filenames(ticker: str, data_dir=DATA_DIR):
    name = "DAX" if ticker == BENCHMARK else "ENR"
    return Path(data_dir) / f"{name}_history.csv", Path(data_dir) / f"{name}_outcome.csv"


def prepare_data(data_dir=DATA_DIR):
    # Only this command needs internet access. No fabricated prices.
    import yfinance as yf

    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    frames = {}
    for ticker in (TICKER, BENCHMARK):
        frame = yf.Ticker(ticker).history(
            start="2022-01-01", end="2023-12-01", interval="1d",
            auto_adjust=False, actions=False, timeout=20, raise_errors=True,
        )
        if frame.empty:
            raise ValueError(f"No historical data for {ticker}")
        # Use exchange-local session labels, not UTC calendar dates.
        if frame.index.tz is not None:
            frame.index = frame.index.tz_convert(ZONE).tz_localize(None)
        frame.index = frame.index.normalize()
        frame = frame[COLUMNS].sort_index()
        if frame.index.has_duplicates:
            raise ValueError(f"Duplicate sessions for {ticker}")
        for day in (BASELINE_DATE, EVENT_DATE, *outcome_sessions()):
            if pd.Timestamp(day) not in frame.index:
                raise ValueError(f"Missing {ticker} session: {day}")
        frames[ticker] = frame

    # Separate pre-decision inputs from the later outcome physically.
    for ticker, frame in frames.items():
        history, future = filenames(ticker, data_dir)
        frame.loc[frame.index <= pd.Timestamp(EVENT_DATE)].to_csv(history, index_label="Date")
        frame.loc[frame.index > pd.Timestamp(EVENT_DATE)].to_csv(future, index_label="Date")
    (data_dir / "metadata.json").write_text(json.dumps({
        "provider": "Yahoo Finance via yfinance",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "auto_adjust": False,
        "interval": "1d",
    }, indent=2), encoding="utf-8")


def read_frame(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, index_col="Date", parse_dates=["Date"]).sort_index()
    if frame.index.has_duplicates:
        raise ValueError(f"Duplicate sessions: {path}")
    return frame


def load_history(ticker: str, day: date, data_dir=DATA_DIR):
    # The analysis never opens the file containing future prices.
    from market_engine.collector import to_market_bars
    history, _ = filenames(ticker, data_dir)
    frame = read_frame(history)
    frame = frame.loc[frame.index <= pd.Timestamp(day)]
    bars = to_market_bars(ticker, frame)
    if not bars or bars[-1].trading_date != day:
        raise ValueError(f"Missing valid decision-day bar for {ticker}: {day}")
    return bars


def historical_news() -> dict:
    # Real contemporaneous sources, manually assigned illustrative rubric scores.
    # No later government decision or price recovery is used here.
    sources = [
        {
            "provider": "Siemens Energy / EQS",
            "title": "Siemens Energy comments on media reports",
            "url": "https://www.eqs-news.com/news/ad-hoc/siemens-energy-ag-siemens-energy-comments-on-media-reports/c4d11d9c-7040-4ced-a0cb-cd158afb3b84_en",
            "published_at": "2023-10-26T10:41:00+02:00",
        },
        {
            "provider": "Reuters via MarketScreener",
            "title": "Germany in talks with Siemens Energy on state guarantees",
            "url": "https://www.marketscreener.com/quote/stock/SIEMENS-AG-56358595/news/Germany-in-talks-with-Siemens-Energy-on-state-guarantees-45155996/",
            "published_at": "2023-10-26T11:51:00+02:00",
        },
    ]
    return {
        "ticker": TICKER,
        "as_of": timestamp(EVENT_DATE),
        "event_type": "GUARANTEE_NEGOTIATIONS",
        "sentiment_score": -65,
        "economic_impact_score": -50,
        "business_outlook_score": 55,
        "overreaction_score": 50,
        "source_quality_score": 80,
        "risk_score": 70,
        "uncertainty_score": 65,
        "summary": (
            "The company confirmed preliminary discussions about project guarantees. "
            "Gas and power operations had a favorable outlook, but the wind division "
            "faced worse-than-expected losses and cash outflows. No financing decision "
            "had been made. Scores are manual illustrative research judgments, not AI "
            "outputs or empirically calibrated probabilities."
        ),
        "opportunities": ["Growth in gas and power orders may support future business."],
        "risks": ["Wind division losses and cash outflows", "Uncertain access to project guarantees"],
        "sources": sources,
        "data_status": "ok",  # Sources available; does not certify numerical judgments.
        "assessment_method": "manual_demo_rubric",
        "score_notes": {
            "overreaction": "Neutral: no proof of mispricing at the cutoff.",
            "business_outlook": "Mixed segment outlook.",
            "source_quality": "Issuer disclosure plus contemporaneous reporting; not independent verification of all claims.",
            "risk_and_uncertainty": "Material financing and operational uncertainty.",
        },
    }


def historical_evidence() -> dict:
    # Frozen contemporaneous facts only: no manual scores or future prices.
    return {
        "ticker": TICKER,
        "as_of": timestamp(EVENT_DATE),
        "facts": [
            "Preliminary discussions with banks and the German government about project guarantees.",
            "Gas and power operations had a favorable outlook.",
            "Wind division losses and cash outflows were worse than expected.",
            "No financing decision had been made at the cutoff.",
        ],
        "sources": historical_news()["sources"],
    }


def historical_adapter(analyzer):
    # The adapter must not query current news or later price data.
    def analyze(ticker, cutoff):
        evidence = historical_evidence()
        if ticker != evidence["ticker"] or cutoff != evidence["as_of"]:
            raise ValueError("Historical evidence does not match scenario")
        return analyzer(ticker, cutoff, evidence)
    return analyze


def market_source(ticker: str, day: date, data_dir=DATA_DIR) -> dict:
    meta = json.loads((Path(data_dir) / "metadata.json").read_text(encoding="utf-8"))
    return {
        "provider": meta["provider"], "ticker": ticker,
        "url": f"https://finance.yahoo.com/quote/{ticker}/history/",
        "retrieved_at": meta["retrieved_at"],
        "trading_date": day.isoformat(), "price_timestamp": None,
        "timestamp_type": "daily_session_date_only",
    }


def replay_step(day: date, data_dir=DATA_DIR, db_path=DB_PATH, news_analyzer=None, *, run_id=None) -> dict:
    from market_engine.market_assessment import assess_market
    from core.decision_engine import build_report

    # A baseline step and an event step; no subsequent analysis steps exposed.
    if day not in (BASELINE_DATE, EVENT_DATE):
        raise ValueError("Select the baseline or event date")
    bars = load_history(TICKER, day, data_dir)
    benchmark = load_history(BENCHMARK, day, data_dir)
    cutoff = timestamp(day)
    market = assess_market(bars, benchmark, latest_bar_complete=True)
    market.update({
        "as_of": cutoff, "data_status": "partial",
        "sources": [market_source(t, day, data_dir) for t in (TICKER, BENCHMARK)],
    })
    result = {"market": market, "report": None}
    if day == BASELINE_DATE:
        return result

    # News triggers a report even if a market threshold was not exceeded.
    news = historical_news() if news_analyzer is None else news_analyzer(TICKER, cutoff)
    # The supplied analyzer must work from archived evidence only.
    validate_news(news, TICKER, cutoff)
    if news_analyzer is not None and news.get("assessment_method") == "manual_demo_rubric":
        # Explicitly preserve manual labeling if the caller returns manual scores.
        method = "manual"
    else:
        method = "manual" if news_analyzer is None else "external"
    report = build_report(market, news, as_of=cutoff, mode="replay")
    report.update({"scenario_id": SCENARIO, "trigger_origin": "news_and_market" if market["triggered"] else "news"})
    # Preserve the original manual event key for backward compatibility.
    # External assessments and new demo runs do not overwrite earlier decisions.
    key = f"replay:{SCENARIO}"
    if method == "external":
        key += ":external"
    if run_id is not None:
        key += f":{run_id}"
    report["replay_run_id"] = run_id
    init_db(db_path)
    report_id = save_report(report, key, db_path)
    # Return consistent market data from the canonical stored report.
    result["report"] = get_report(report_id, db_path)
    result["market"] = result["report"]["market"]
    return result


def outcome_sessions() -> list[date]:
    cal = xc.get_calendar("XETR")
    sessions = cal.sessions_in_range("2023-10-27", "2023-11-30")[:HORIZON]
    return [session.date() for session in sessions]


def reveal_outcome(report_id: str, data_dir=DATA_DIR, db_path=DB_PATH) -> dict:
    report = get_report(report_id, db_path)
    if (not report or report["mode"] != "replay" or report["ticker"] != TICKER
            or report.get("scenario_id") != SCENARIO or report["as_of"] != timestamp(EVENT_DATE)):
        raise ValueError("Report does not belong to this replay")
    decision = get_decision(report_id, db_path)
    if decision is None:
        raise ValueError("Save a decision before revealing the outcome")
    existing = get_outcome(report_id, db_path)
    if existing is not None:
        return existing

    # No future file is read before a decision exists.
    sessions = pd.DatetimeIndex(outcome_sessions())
    stock = read_frame(filenames(TICKER, data_dir)[1]).reindex(sessions)
    dax = read_frame(filenames(BENCHMARK, data_dir)[1]).reindex(sessions)
    for frame in (stock, dax):
        if frame[["Open", "Close"]].isna().any().any() or (frame[["Open", "Close"]] <= 0).any().any():
            raise ValueError("Missing or invalid outcome data")
    # Decision after event-day close: next session's open is first assumed fill.
    entry = float(stock.iloc[0]["Open"])
    end = float(stock.iloc[-1]["Close"])
    stock_return = (end / entry - 1) * 100
    dax_return = (float(dax.iloc[-1]["Close"]) / float(dax.iloc[0]["Open"]) - 1) * 100
    outcome = {
        "as_of": timestamp(sessions[-1].date()),
        "entry_date": sessions[0].date().isoformat(),
        "exit_date": sessions[-1].date().isoformat(),
        "horizon_sessions": HORIZON,
        "entry_price": entry, "exit_price": end,
        "stock_return_pct": round(stock_return, 2),
        "benchmark_return_pct": round(dax_return, 2),
        "relative_return_pp": round(stock_return - dax_return, 2),
        "choice": decision["choice"],
        "virtual_return_pct": round(stock_return, 2) if decision["choice"] == "BUY" else 0.0,
        "price_path": [{"date": d.date().isoformat(), "close": float(row["Close"])} for d, row in stock.iterrows()],
        "method": "Next session open to 15th session close; price-only, no fees or slippage.",
        "source": "Yahoo Finance via yfinance",
    }
    save_outcome(report_id, outcome, db_path)
    return get_outcome(report_id, db_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare")
    step = commands.add_parser("step")
    step.add_argument("day", choices=["baseline", "event"])
    step.add_argument("--new-run", action="store_true", help="Create a fresh decision without deleting earlier runs")
    step.add_argument("--news-module", help="Module exporting analyze_historical_news")
    decide = commands.add_parser("decide")
    decide.add_argument("report_id")
    decide.add_argument("choice", choices=["BUY", "MONITOR", "SKIP"])
    reveal = commands.add_parser("reveal")
    reveal.add_argument("report_id")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare_data()
        print("Historical files downloaded.")
    elif args.command == "step":
        analyzer = None
        if args.news_module:
            analyzer = historical_adapter(import_module(args.news_module).analyze_historical_news)
        result = replay_step(BASELINE_DATE if args.day == "baseline" else EVENT_DATE,
                             db_path=args.db, news_analyzer=analyzer,
                             run_id=str(uuid4()) if args.new_run else None)
        pprint(result)
        if result["report"]:
            print("Report ID:", result["report"]["report_id"])
    elif args.command == "decide":
        report = get_report(args.report_id, args.db)
        if not report or report.get("mode") != "replay" or report.get("scenario_id") != SCENARIO:
            raise ValueError("Invalid replay report")
        print("Decision saved" if save_decision(args.report_id, args.choice, args.db) else "Decision already locked")
    else:
        pprint(reveal_outcome(args.report_id, db_path=args.db))


if __name__ == "__main__":
    main()
