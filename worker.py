import argparse
import logging
from importlib import import_module
import time
from datetime import datetime, timezone

from configs.market import WATCHLIST, BENCHMARK, SCAN_INTERVAL
from core.database import DB_PATH, init_db, save_report, find_report_id
from core.decision_engine import build_report
from core.news_contract import validate_news
from demo.mock_news import mock_news_assessment
from market_engine.live_data import scan_target, get_live_snapshot, assess_live_market

from core.trading_engine import (init_trading,process_trading_snapshot)

logger = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def scan_once(
        news_probe=None,
        news_analyzer=None,
        db_path=DB_PATH,
        *,
        mode="mock",
        enable_signals=False
) -> int:

    # Initialize trading tables when enabled.
    if enable_signals:
        init_trading(db_path)

    # Real mode is opt-in; never silently fall back to synthetic news.
    if mode not in ("mock", "live"):
        raise ValueError("Worker mode must be mock or live")
    if mode == "live" and not callable(news_analyzer):
        raise ValueError("Live mode requires a real news analyzer")
    init_db(db_path)
    saved = 0

    # Download benchmark only once per scan.
    try:
        target = scan_target()
        benchmark = get_live_snapshot(BENCHMARK, target)
        logger.info("Shared market cutoff: %s", target.end)
    except Exception:
        logger.exception("Benchmark download failed")
        return 0

    for i, (ticker, name) in enumerate(WATCHLIST.items(), start=1):
        logger.info("[%s/%s] Scanning %s (%s)", i, len(WATCHLIST), name, ticker)

        try:
            stock = get_live_snapshot(ticker, target)
            market = assess_live_market(stock, benchmark)
            # News cutoff is the actual observation time, not the older price interval.
            observed_at = utc_now()

            # News can trigger analysis independently of price movements.
            # Callback returns a stable event ID or None.
            event_id = None
            if news_probe is not None:
                try:
                    event_id = news_probe(ticker, observed_at)
                except Exception:
                    logger.exception("News probe failed for %s", ticker)

            # Independent trading position management.
            if enable_signals:

                try:

                    signal = process_trading_snapshot(
                        mode,
                        stock,
                        benchmark,
                        market,
                        event_id,
                        news_analyzer,
                        db_path
                    )

                    if signal is not None:
                        action, reason = signal

                        logger.info(
                            "%s | Trading Signal: %s | %s",
                            ticker,
                            action,
                            reason
                        )

                except Exception:

                    logger.exception(
                        "Trading review failed for %s",
                        ticker
                    )

            # One report per stock per scan; prioritize news if both trigger.
            if event_id:
                event_key = f"news:{event_id}"
            elif market["triggered"]:
                event_key = f"market:{market['trading_date']}"
            else:
                continue

            # Skip existing events before expensive AI analysis.
            existing_id = find_report_id(mode, ticker, event_key, db_path)
            if existing_id is not None:
                logger.info("Event already stored: %s", existing_id)
                continue

            # Mock news until our colleague provides the real analyzer.
            if news_analyzer is None:
                news = mock_news_assessment(ticker, observed_at)
            else:
                news = news_analyzer(ticker, observed_at, event_id)

            if mode == "live":
                # Invalid/missing news is retried on a later scan, not deduplicated.
                validate_news(news, ticker, observed_at)
                if news.get("assessment_method") == "manual_demo_rubric":
                    raise ValueError("Manual replay scores are not live news")

            report = build_report(market, news, as_of=observed_at, mode=mode)
            report["event_key"] = event_key
            report["trigger_origin"] = "news" if event_id else "market"

            # SQLite also enforces uniqueness if two workers race.
            report_id = save_report(report, event_key, db_path)
            if report_id == report["report_id"]:
                saved += 1
                logger.info("Saved %s: %s | %s", ticker, report_id, report["assessment"])
            else:
                logger.info("Duplicate event: %s", report_id)

        except Exception:
            # A failed ticker does not stop the remaining scan.
            logger.exception("Scan failed for %s", ticker)

    logger.info("Scan complete. New reports: %s", saved)
    return saved


def run_forever(**scan_options):
    if SCAN_INTERVAL <= 0:
        raise ValueError("SCAN_INTERVAL must be positive")

    while True:
        started = time.monotonic()
        try:
            scan_once(**scan_options)
        except Exception:
            logger.exception("Scan cycle failed")

        # Measure interval from scan start, not scan completion.
        elapsed = time.monotonic() - started
        wait = max(1, SCAN_INTERVAL - elapsed)
        logger.info("Next scan in %.0f seconds", wait)
        time.sleep(wait)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="QuantLab market scanner")
    parser.add_argument("--once", action="store_true", help="Run one scan and exit")
    parser.add_argument("--mode", choices=["mock", "live"], default="mock")
    parser.add_argument("--news-module", help="Module exporting analyze_news and optionally find_relevant_event")
    parser.add_argument("--signals",action="store_true",help="Enable simulated BUY/HOLD/SELL strategy")
    args = parser.parse_args()
    options = {"mode": args.mode,"enable_signals": args.signals}
    if args.news_module:
        module = import_module(args.news_module)
        options["news_analyzer"] = module.analyze_news
        options["news_probe"] = getattr(module, "find_relevant_event", None)
    if args.mode == "live" and not args.news_module:
        parser.error("--mode live requires --news-module")

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(DB_PATH.parent / "worker.log", encoding="utf-8")
        ]
    )

    try:
        if args.once:
            scan_once(**options)
        else:
            run_forever(**options)
    except KeyboardInterrupt:
        logger.info("Worker stopped")
