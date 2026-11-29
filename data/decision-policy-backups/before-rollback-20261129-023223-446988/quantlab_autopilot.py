"""QuantLab autonomous research supervisor. Run separately from Streamlit.

Three independently scheduled jobs reuse the existing engines. Never train,
execute orders, use mock data or alter the historical archive.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
RUN = DATA / 'ml' / 'v2-temporal'
STATUS = DATA / 'automation.status.json'
MARKET = DATA / 'market.latest.json'
LOGS = DATA / 'automation_logs'
JOBS = ('news', 'market', 'ai')
TIMEOUTS = {'news': 2700, 'market': 1800, 'ai': 1800}
log = logging.getLogger(__name__)


def now_utc():
    return datetime.now(timezone.utc)


def iso(value):
    return value.isoformat()


def read_json(path):
    try:
        with Path(path).open(encoding='utf-8') as f:
            result = json.load(f)
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, allow_nan=False, indent=2)
        # Windows readers occasionally hold the destination briefly open.
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(.1)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def process_lock(path):
    """OS-owned lock released automatically on normal exit or process death."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as f:
        if f.tell() == 0:
            f.write(b'0'); f.flush()
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('QuantLab automation is already running.') from exc
            try:
                yield
            finally:
                f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError('QuantLab automation is already running.') from exc
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


def elapsed(now, stamp):
    try:
        return max(0.0, (now - datetime.fromisoformat(stamp)).total_seconds())
    except (TypeError, ValueError):
        return float('inf')


def due(job, record, now, key, news_seconds, retry_seconds):
    """Calendar keys are frozen by the existing market/ML cutoff functions."""
    if job != 'news' and not key:
        return False
    if record.get('state') == 'running':
        return False
    last_attempt = elapsed(now, record.get('finished_at') or record.get('last_attempt'))
    if record.get('state') in ('failed', 'partial') and last_attempt < retry_seconds:
        # A fresh market/session key takes precedence over an old failed attempt.
        if job == 'news' or key == record.get('attempt_key'):
            return False
    if job == 'news':
        return (record.get('state') in ('failed', 'partial')
                or elapsed(now, record.get('last_success')) >= news_seconds)
    return record.get('last_success_key') != key or record.get('state') in ('failed', 'partial')


def news_triggers_market(news, market):
    if not news.get('details', {}).get('pending_news_events') or not news.get('finished_at'):
        return False
    try:
        return (not market.get('last_attempt') or datetime.fromisoformat(news['finished_at']) > datetime.fromisoformat(market['last_attempt']))
    except (ValueError, TypeError):
        return False


def snapshot_coverage(snapshot):
    return len({r.get('ticker') for r in snapshot.get('companies', [])
                if r.get('market_status') == 'evaluated' and r.get('ticker')})


def valid_snapshot(snapshot, folder, expected):
    if snapshot.get('mode') != 'live_daily' or snapshot.get('research_only') is not True:
        raise ValueError('Invalid live snapshot mode')
    at = datetime.fromisoformat(snapshot.get('as_of', ''))
    requested = datetime.fromisoformat(expected)
    if at.utcoffset() is None or requested.utcoffset() is None or at != requested:
        raise ValueError('Live inference cutoff differs from requested session')
    name = snapshot.get('price_artifact')
    if not isinstance(name, str) or Path(name).name != name or not (folder / name).is_file():
        raise ValueError('Missing matching live price artifact')
    if snapshot_coverage(snapshot) == 0:
        raise ValueError('No usable company predictions')
    return snapshot_coverage(snapshot)


def publish_snapshot(stage, destination, expected):
    """Never replace a newer or better same-session snapshot with a failed scan."""
    stage, destination = Path(stage), Path(destination)
    new = read_json(stage)
    count = valid_snapshot(new, stage.parent, expected)
    old = read_json(destination)
    if old.get('mode') == 'live_daily' and old.get('as_of'):
        try:
            old_at = datetime.fromisoformat(old['as_of'])
            new_at = datetime.fromisoformat(new['as_of'])
            old_count = valid_snapshot(old, destination.parent, old['as_of'])
        except (ValueError, TypeError):
            old_at, old_count = None, 0
        if old_at is not None and (old_at > new_at or (old_at == new_at and old_count > count)):
            return old, False
    atomic_json(destination, new)
    return new, True


def job_news():
    from intelligence_engine.news_pipeline import run_news_pipeline
    r = run_news_pipeline()
    total = int(r.get('total_count', 0))
    pending = []
    probe_error = None
    try:
        from configs.market import WATCHLIST
        from intelligence_engine.news_evidence import find_relevant_event
        from core.database import DB_PATH, find_report_id
        at = iso(now_utc())
        for ticker in WATCHLIST:
            event_id = find_relevant_event(ticker, at)
            if event_id and (not Path(DB_PATH).is_file() or not find_report_id('live', ticker, f'news:{event_id}', DB_PATH)):
                pending.append(ticker)
    except Exception as exc:
        probe_error = str(exc)
    return {'complete': total > 0 and bool(r.get('company_scores')),
            'pending_news_events': pending, 'event_probe_error': probe_error,
            'articles_received': total, 'unique_articles': r.get('unique_count'),
            'companies': len(r.get('company_scores') or {}),
            'note': 'No articles returned; provider availability is uncertain' if not total else None}


def job_market(anchor):
    from market_engine.live_data import scan_target
    from intelligence_engine.news_evidence import analyze_news, find_relevant_event
    from worker import scan_once
    target = scan_target(anchor)
    stats = {}
    scan_once(news_probe=find_relevant_event, news_analyzer=analyze_news,
              mode='live', enable_signals=False, allow_partial_evidence=True,
              target=target, stats=stats)
    if not stats.get('benchmark_ok') or not stats.get('evaluated'):
        raise RuntimeError(stats.get('benchmark_error') or 'No usable market snapshots')
    # If a repeat scan has lower coverage, keep the better same-cutoff artifact.
    old = read_json(MARKET)
    if (not old.get('as_of') or datetime.fromisoformat(old['as_of']) < datetime.fromisoformat(stats['as_of'])
            or (old.get('as_of') == stats['as_of'] and old.get('evaluated', 0) <= stats['evaluated'])):
        atomic_json(MARKET, {**stats, 'generated_at': iso(now_utc()), 'mode': 'live_market'})
    complete = (stats['evaluated'] == stats['expected'] and not stats['news_errors'] and not stats['report_errors'])
    return {k: v for k, v in stats.items() if k != 'companies'} | {'complete': complete}


def job_ai(expected):
    from ml_engine import live_v2
    from configs.market import WATCHLIST
    RUN.mkdir(parents=True, exist_ok=True)
    stage = RUN / ('.autopilot-' + uuid.uuid4().hex + '.json')
    original = sys.argv
    try:
        # Reuse the existing CLI exactly; publish only after validating the result.
        sys.argv = ['ml_engine.live_v2', '--run-dir', str(RUN), '--output', str(stage)]
        live_v2.main()
        result, published = publish_snapshot(stage, RUN / 'live.latest.json', expected)
        from core.decision_policy_v3 import active_policy
        count = snapshot_coverage(result)
        return {'complete': count == len(WATCHLIST) and result.get('decision_policy','v2')==active_policy(), 'as_of': result['as_of'],
                'evaluated': count, 'expected': len(WATCHLIST), 'published': published,
                'actions': result.get('actions'), 'news_status': result.get('news_status')}
    finally:
        sys.argv = original
        stage.unlink(missing_ok=True)


def run_job(args):
    logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
    try:
        if args.job == 'news':
            result = job_news()
        elif args.job == 'market':
            result = job_market(datetime.fromisoformat(args.anchor))
        else:
            result = job_ai(args.key)
        atomic_json(args.result, result)
        return 0
    except Exception as exc:
        log.exception('%s failed', args.job)
        atomic_json(args.result, {'complete': False, 'error': str(exc)})
        return 1


def cutoff_keys(now):
    def market_cutoff():
        from market_engine.live_data import scan_target
        return scan_target(now).end
    def ai_cutoff():
        from ml_engine.live_v2 import latest_cutoff
        return latest_cutoff(now)
    keys = {'news': None, 'market': None, 'ai': None}
    errors = {}
    for job, fn in [('market', market_cutoff), ('ai', ai_cutoff)]:
        try:
            keys[job] = iso(fn())
        except Exception as exc:
            errors[job] = str(exc)
    return keys, errors


def restore(now):
    state = read_json(STATUS)
    records = {job: dict(state.get('jobs', {}).get(job, {})) for job in JOBS}
    for r in records.values():
        if r.get('state') == 'running':
            r.update(state='failed', error='Previous supervisor stopped before job completion')
    # Reuse verified on-disk daily snapshot after restart; no redundant training/inference.
    snapshot = read_json(RUN / 'live.latest.json')
    try:
        from configs.market import WATCHLIST
        from core.decision_policy_v3 import active_policy
        if snapshot.get('decision_policy','v2') != active_policy(): raise ValueError('Stored snapshot uses another decision policy')
        count = valid_snapshot(snapshot, RUN, snapshot['as_of'])
        if count == len(WATCHLIST):
            r = records['ai']
            r.update(state='success', last_success_key=iso(datetime.fromisoformat(snapshot['as_of'])),
                     last_success=snapshot.get('generated_at') or iso(now),
                     details={'as_of': snapshot['as_of'], 'evaluated': count, 'expected': len(WATCHLIST), 'actions': snapshot.get('actions')})
    except (KeyError, ValueError, TypeError):
        records['ai'].pop('last_success_key', None)
    market = read_json(MARKET)
    if market.get('as_of') != records['market'].get('last_success_key'):
        records['market'].pop('last_success_key', None)
    if not (DATA / 'quantlab_news.db').is_file():
        records['news'].pop('last_success', None)
    return records


def stop_process(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait()


def supervisor(args):
    records = restore(now_utc())
    active = {}
    attempted = set()
    started = iso(now_utc())
    errors = {}
    LOGS.mkdir(parents=True, exist_ok=True)
    def heartbeat(running):
        atomic_json(STATUS, {'schema_version': 1, 'running': running, 'pid': os.getpid(),
            'started_at': started, 'heartbeat_at': iso(now_utc()), 'jobs': records,
            'calendar_errors': errors, 'news_interval_minutes': args.news_minutes,
            'research_only': True})
    try:
        while True:
            now = now_utc()
            keys, errors = cutoff_keys(now)
            for job, (proc, result_path, launched, key, handle) in list(active.items()):
                code = proc.poll()
                if code is None and time.monotonic() - launched > TIMEOUTS[job]:
                    stop_process(proc); code = -1
                if code is None:
                    continue
                handle.close()
                result = read_json(result_path); result_path.unlink(missing_ok=True)
                r = records[job]
                r.update(state='success' if code == 0 and result.get('complete') else 'partial' if code == 0 and result else 'failed',
                         finished_at=iso(now), details=result, error=result.get('error') or ('Job failed or timed out; see log' if code else None))
                if r['state'] == 'success':
                    actual_key = result.get('as_of') if job != 'news' else key
                    if actual_key:
                        actual_key = iso(datetime.fromisoformat(actual_key))
                    r.update(last_success=iso(now), last_success_key=actual_key or key)
                log.info('%s: %s', job, r['state'])
                del active[job]
            for job in JOBS:
                if job in active or (args.once and job in attempted):
                    continue
                key = keys[job]
                if not (job == 'news' or key):
                    if args.once:
                        attempted.add(job); records[job].update(state='failed', error=errors.get(job, 'Cutoff unavailable'))
                    continue
                news_event_due = job == 'market' and news_triggers_market(records['news'], records['market'])
                if not args.once and not news_event_due and not due(job, records[job], now, key, args.news_minutes*60, args.retry_minutes*60):
                    continue
                attempted.add(job)
                ident = uuid.uuid4().hex[:10]
                result_path = LOGS / f'.{job}-{ident}.json'
                logfile = LOGS / f'{job}-{now:%Y%m%d-%H%M%S}-{ident}.log'
                cmd = [sys.executable, '-u', '-m', 'quantlab_autopilot', '--job', job,
                       '--result', str(result_path), '--anchor', iso(now)]
                if key:
                    cmd.extend(['--key', key])
                handle = logfile.open('w', encoding='utf-8')
                try:
                    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT)
                except OSError as exc:
                    handle.close(); records[job].update(state='failed', error=str(exc), last_attempt=iso(now), attempt_key=key)
                    continue
                records[job].pop('finished_at', None)
                records[job].update(state='running', last_attempt=iso(now), attempt_key=key,
                                    log=str(logfile.relative_to(ROOT)), error=None)
                active[job] = (proc, result_path, time.monotonic(), key, handle)
                log.info('Started %s (%s)', job, key or 'news refresh')
            heartbeat(True)
            if args.once and len(attempted) == len(JOBS) and not active:
                return int(any(records[j].get('state') != 'success' for j in JOBS))
            time.sleep(args.poll_seconds)
    except KeyboardInterrupt:
        log.info('Stopping automation')
        return 0
    finally:
        for job, (proc, path, _, _, handle) in active.items():
            stop_process(proc); handle.close(); path.unlink(missing_ok=True)
            records[job].update(state='failed', error='Supervisor stopped during job')
        heartbeat(False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--once', action='store_true', help='Run each job once then stop')
    p.add_argument('--news-minutes', type=float, default=30)
    p.add_argument('--retry-minutes', type=float, default=5)
    p.add_argument('--poll-seconds', type=float, default=10)
    p.add_argument('--job', choices=JOBS, help=argparse.SUPPRESS)
    p.add_argument('--result', type=Path, help=argparse.SUPPRESS)
    p.add_argument('--anchor', help=argparse.SUPPRESS)
    p.add_argument('--key', help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.job:
        if not a.result or not a.anchor or (a.job == 'ai' and not a.key):
            p.error('Missing internal job arguments')
        try:
            with process_lock(DATA / f'automation-{a.job}.lock'):
                return run_job(a)
        except RuntimeError as exc:
            atomic_json(a.result, {'complete': False, 'error': str(exc)})
            return 1
    if min(a.news_minutes, a.retry_minutes, a.poll_seconds) <= 0:
        p.error('Intervals must be positive')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
    try:
        with process_lock(DATA / 'automation.lock'):
            return supervisor(a)
    except RuntimeError as exc:
        log.error('%s', exc); return 1


if __name__ == '__main__':
    raise SystemExit(main())
