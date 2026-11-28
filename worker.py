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
from core.trading_engine import init_trading, process_trading_snapshot

logger = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def partial_evidence_allowed(news, ticker, cutoff):
    """Only the existing real evidence adapter may return an incomplete assessment.

    The Decision Engine still rejects it for a numerical Opportunity Score.
    This opt-in only permits storage of the detected research event.
    """
    if (news.get('assessment_method') != 'news_evidence_v1'
            or news.get('data_status') not in ('partial', 'unavailable')
            or news.get('ticker') != ticker or news.get('is_mock')):
        return False
    try:
        at = datetime.fromisoformat(news['as_of'])
        limit = datetime.fromisoformat(cutoff)
        if at.utcoffset() is None or limit.utcoffset() is None or at > limit:
            return False
        for src in news.get('sources', []):
            pub = datetime.fromisoformat(src['published_at'])
            obs = datetime.fromisoformat(src['available_at'])
            if pub.utcoffset() is None or obs.utcoffset() is None or not pub <= obs <= at:
                return False
            if not src.get('provider') or not src.get('url'):
                return False
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    return True


def scan_once(news_probe=None, news_analyzer=None, db_path=DB_PATH, *,
              mode='mock', enable_signals=False, allow_partial_evidence=False,
              target=None, stats=None) -> int:
    if allow_partial_evidence and (mode != 'live' or enable_signals):
        raise ValueError('Partial evidence is research-only and cannot enable trading')
    if enable_signals:
        init_trading(db_path)
    if mode not in ('mock', 'live'):
        raise ValueError('Worker mode must be mock or live')
    if mode == 'live' and not callable(news_analyzer):
        raise ValueError('Live mode requires a real news analyzer')
    init_db(db_path)
    saved = 0
    info = stats if stats is not None else {}
    info.update(benchmark_ok=False, evaluated=0, expected=len(WATCHLIST),
                market_errors={}, news_errors={}, report_errors={}, reports_saved=0,
                companies={}, detected_events=0)
    try:
        target = target if target is not None else scan_target()
        info['as_of'] = target.end.isoformat() if hasattr(target.end, 'isoformat') else str(target.end)
        benchmark = get_live_snapshot(BENCHMARK, target)
        info['benchmark_ok'] = True
        if getattr(benchmark, 'bars', None):
            info['benchmark_price'] = float(benchmark.bars[-1].close)
        logger.info('Shared market cutoff: %s', target.end)
    except Exception as exc:
        info['benchmark_error'] = str(exc)
        logger.exception('Benchmark download failed')
        return 0
    for i, (ticker, name) in enumerate(WATCHLIST.items(), start=1):
        logger.info('[%s/%s] Scanning %s (%s)', i, len(WATCHLIST), name, ticker)
        try:
            stock = get_live_snapshot(ticker, target)
            market = assess_live_market(stock, benchmark)
            info['evaluated'] += 1
            # Publish only market outputs; no new scoring logic.
            info['companies'][ticker] = {k: market.get(k) for k in (
                'price','daily_return_pct','benchmark_return_pct','relative_return_pp',
                'anomaly_score','stabilization_score','triggered','triggers','as_of')}
        except Exception as exc:
            info['market_errors'][ticker] = str(exc)
            logger.exception('Market scan failed for %s', ticker)
            continue
        try:
            observed_at = utc_now()
            event_id = None
            if news_probe is not None:
                try:
                    event_id = news_probe(ticker, observed_at)
                except Exception as exc:
                    info['news_errors'][ticker] = str(exc)
                    logger.exception('News probe failed for %s', ticker)
            if enable_signals:
                try:
                    signal = process_trading_snapshot(mode, stock, benchmark, market,
                                                      event_id, news_analyzer, db_path)
                    if signal is not None:
                        action, reason = signal
                        logger.info('%s | Trading Signal: %s | %s', ticker, action, reason)
                except Exception:
                    logger.exception('Trading review failed for %s', ticker)
            if event_id:
                event_key = f'news:{event_id}'
            elif market['triggered']:
                event_key = f"market:{market['trading_date']}"
            else:
                continue
            info['detected_events'] += 1
            existing_id = find_report_id(mode, ticker, event_key, db_path)
            if existing_id is not None:
                logger.info('Event already stored: %s', existing_id)
                continue
            news = (mock_news_assessment(ticker, observed_at) if news_analyzer is None
                    else news_analyzer(ticker, observed_at, event_id))
            if mode == 'live':
                if not (allow_partial_evidence and partial_evidence_allowed(news, ticker, observed_at)):
                    validate_news(news, ticker, observed_at)
                if news.get('assessment_method') == 'manual_demo_rubric':
                    raise ValueError('Manual replay scores are not live news')
            report = build_report(market, news, as_of=observed_at, mode=mode)
            report['event_key'] = event_key
            report['trigger_origin'] = 'news' if event_id else 'market'
            report_id = save_report(report, event_key, db_path)
            if report_id == report['report_id']:
                saved += 1
                logger.info('Saved %s: %s | %s', ticker, report_id, report['assessment'])
            else:
                logger.info('Duplicate event: %s', report_id)
        except Exception as exc:
            info['report_errors'][ticker] = str(exc)
            logger.exception('Scan failed for %s', ticker)
    info['reports_saved'] = saved
    logger.info('Scan complete. New reports: %s', saved)
    return saved


def run_forever(**scan_options):
    if SCAN_INTERVAL <= 0:
        raise ValueError('SCAN_INTERVAL must be positive')
    while True:
        started = time.monotonic()
        try:
            scan_once(**scan_options)
        except Exception:
            logger.exception('Scan cycle failed')
        wait = max(1, SCAN_INTERVAL - (time.monotonic() - started))
        logger.info('Next scan in %.0f seconds', wait)
        time.sleep(wait)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='QuantLab market scanner')
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--mode', choices=['mock', 'live'], default='mock')
    parser.add_argument('--news-module', help='Module exporting analyze_news and optionally find_relevant_event')
    parser.add_argument('--signals', action='store_true', help='Enable simulated BUY/HOLD/SELL strategy')
    parser.add_argument('--research-evidence', action='store_true', help='Store partial real news evidence; no simulated trading')
    args = parser.parse_args()
    options = dict(mode=args.mode, enable_signals=args.signals, allow_partial_evidence=args.research_evidence)
    if args.news_module:
        module = import_module(args.news_module)
        options.update(news_analyzer=module.analyze_news, news_probe=getattr(module, 'find_relevant_event', None))
    if args.mode == 'live' and not args.news_module:
        parser.error('--mode live requires --news-module')
    if args.research_evidence and (args.mode != 'live' or args.signals):
        parser.error('--research-evidence requires live mode without --signals')
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s',
                        handlers=[logging.StreamHandler(), logging.FileHandler(DB_PATH.parent / 'worker.log', encoding='utf-8')])
    try:
        if args.once:
            scan_once(**options)
        else:
            run_forever(**options)
    except KeyboardInterrupt:
        logger.info('Worker stopped')
