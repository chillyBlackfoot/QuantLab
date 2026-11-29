"""Read persisted trading signals and render their original decision context.

No trading logic, no downloads, no database migrations or writes.
News-engine data is supplemental, never retroactively a decision input.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from contextlib import closing

from core.database import DB_PATH
from intelligence_engine.news_database import DATABASE_PATH
from intelligence_engine.report_generator import generate_research_report

MODES = ('live', 'replay', 'mock')


def _utc(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.utcoffset() is not None:
            return stamp.astimezone(timezone.utc)
    except (ValueError, TypeError):
        pass
    return None


def _read_only(path):
    conn = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _table(conn, name):
    return conn.execute('SELECT 1 FROM sqlite_master WHERE type=? AND name=?', ('table', name)).fetchone() is not None


def read_saved_signal(ticker, *, session=None, mode='live', db_path=DB_PATH):
    """Return exactly one saved signal or None; no signal is not HOLD."""
    if mode not in MODES:
        raise ValueError('Invalid mode')
    if session is not None:
        session = date.fromisoformat(session).isoformat()
    if not Path(db_path).is_file():
        return None
    with closing(_read_only(db_path)) as conn:
        if not _table(conn, 'trading_signals'):
            return None
        query = 'SELECT * FROM trading_signals WHERE mode=? AND ticker=?'
        params = [mode, ticker]
        if session is not None:
            query += ' AND session=?'
            params.append(session)
        row = conn.execute(query + ' ORDER BY session DESC, signal_at DESC LIMIT 1', params).fetchone()
    if row is None:
        return None
    result = dict(row)
    result['details'] = json.loads(result['details'])
    return result


def read_news_evidence(ticker, cutoff, *, db_path=DATABASE_PATH, lookback_hours=72):
    """Use only rows already observed by cutoff, without calling DB migrations.

    Article priorities are the stored values at observation, not recomputed.
    Python checks exact timestamps after the SQL prefilter (SQLite can round).
    """
    if type(lookback_hours) is not int or not 1 <= lookback_hours <= 90*24:
        raise ValueError("lookback_hours must be between 1 and 2160")
    if cutoff.utcoffset() is None:
        raise ValueError('Timezone required')
    cutoff = cutoff.astimezone(timezone.utc)
    if not Path(db_path).is_file():
        return None, []
    features, articles = None, []
    with closing(_read_only(db_path)) as conn:
        # Consistent view of both tables even when the pipeline writes concurrently.
        conn.execute('BEGIN')
        if _table(conn, 'company_snapshots'):
            rows = conn.execute('SELECT * FROM company_snapshots WHERE ticker=? AND julianday(snapshot_at)<=julianday(?)', (ticker, cutoff.isoformat()))
            latest = None
            for row in rows:
                stamp = _utc(row['snapshot_at'])
                if stamp is None or stamp > cutoff:
                    continue
                key = (stamp, row['id'])
                if latest is None or key > latest:
                    latest, features = key, dict(row)
        if _table(conn, 'news_articles'):
            latest_articles = {}
            rows = conn.execute('SELECT * FROM news_articles WHERE julianday(observed_at)<=julianday(?)', (cutoff.isoformat(),))
            for row in rows:
                stamp = _utc(row['observed_at'])
                if stamp is None or stamp > cutoff:
                    continue
                key = row['article_key']
                rank = (stamp, row['id'])
                if key not in latest_articles or rank > latest_articles[key][0]:
                    latest_articles[key] = (rank, dict(row))
            for (observed, _), article in latest_articles.values():
                published = _utc(article.get('published_at'))
                if published is None or not cutoff - timedelta(hours=lookback_hours) <= published <= observed:
                    continue
                tickers = json.loads(article.get('direct_tickers') or '[]')
                if not isinstance(tickers, list) or ticker not in tickers:
                    continue
                article['direct_tickers'] = tickers
                articles.append(article)
    return features, articles


_REASON_CONTEXT = {
    'Positive investment thesis': 'Die Einstiegsbedingungen der Trading Engine waren erfüllt: positives Opportunity Assessment sowie die geforderten Outlook- und Risikowerte.',
    'No eligible entry': 'Es lag kein zulässiger Einstieg nach der Handelsstrategie vor. HOLD bedeutet hier keinen neuen Kauf, nicht zwingend das Halten einer vorhandenen Aktie.',
    'Awaiting simulated execution': 'Eine bereits vorgemerkte simulierte Order wartet auf die Ausführung.',
    'Severe deterioration of investment thesis': 'Die Notfallregel für eine erhebliche Verschlechterung der Investmentthese wurde ausgelöst.',
    'Optional hard stop reached': 'Die konfigurierte Verlustgrenze wurde erreicht.',
    'Persistent technical or fundamental deterioration': 'Die Strategie hat eine anhaltende technische oder fundamentale Verschlechterung bestaetigt. Ohne die Einzelentscheidungen lässt sich nicht sicher trennen, welcher Zweig ausgelöst hat.',
    'Waiting for confirmation': 'Eine Verschlechterung wurde erkannt, die Bedingungen für einen bestaetigten regulaeren Ausstieg waren noch nicht vollstaendig erfüllt.',
    'No confirmed exit': 'Die Strategie hat keinen bestaetigten Ausstieg festgestellt.',
    'Profit protection: confirmed trailing stop breach': 'Die Gewinnabsicherung hat einen bestaetigten Bruch des nachgezogenen Stop-Niveaus festgestellt.',
}


def _fmt(value):
    if type(value) in (int, float) and isfinite(value):
        return f'{value:.2f}'.replace('.', ',')
    return 'nicht verfügbar'


def _bool(value):
    return 'ja' if value is True else 'nein' if value is False else 'nicht verfügbar'


def render_saved_signal(signal, *, news_db_path=DATABASE_PATH):
    """Render the exact persisted market/report pair, never another event report."""
    ticker, mode = signal['ticker'], signal['mode']
    if mode not in MODES:
        raise ValueError('Invalid mode')
    signal_at = _utc(signal['signal_at'])
    if signal_at is None:
        raise ValueError('Invalid signal timestamp')
    details = signal['details']
    market = details['market']
    market_at = _utc(market.get('as_of'))
    if market.get('ticker') != ticker or market_at is None or market_at > signal_at:
        raise ValueError('Market snapshot does not match signal')
    original = details.get('report')
    if original is None:
        # HOLD and price-only SELL are legitimate without an InvestmentReport.
        report = {'ticker': ticker, 'mode': mode, 'as_of': signal_at.isoformat(), 'market': market, 'news': {}}
        cutoff = signal_at
    else:
        report = original
        cutoff = _utc(report.get('as_of'))
        if (report.get('ticker') != ticker or report.get('mode') != mode or cutoff is None
                or cutoff > signal_at or market_at > cutoff or report.get('market') != market):
            raise ValueError('Investment report does not match saved signal')
    # Never mix real database context into a mock demonstration. Replay is also
    # restricted by original observation time, not merely publication time.
    features, articles = (None, []) if mode == 'mock' else read_news_evidence(ticker, cutoff, db_path=news_db_path)
    text = generate_research_report(report, trading_signal=(signal['action'], signal['reason']),
                                    news_features=features, articles=articles)
    section = ['## Trading Decision Details', '',
               f'- Handelssitzung: {date.fromisoformat(signal["session"]).isoformat()}',
               f'- Signalzeitpunkt: {signal_at.isoformat()}',
               f'- Informationsstichtag: {cutoff.isoformat()}',
               f'- Gehaltene Handelssitzungen: {_fmt(details.get("held_sessions"))}',
               f'- Negative Bewertungen in Folge (bad_streak): {_fmt(details.get("bad_streak"))}', '']
    if signal['reason'] in _REASON_CONTEXT:
        section.append(_REASON_CONTEXT[signal['reason']])
    if original is None:
        section.append('Kein Investment Assessment für dieses Signal gespeichert. Die Nachrichten unten sind nur zusätzlicher Kontext und wurden nicht als Eingabe der Entscheidung nachgewiesen.')
    else:
        section.append('Das gespeicherte Investment Assessment bleibt unverändert. Zusätzliche News-Engine-Artikel sind Kontext, keine nachträgliche Entscheidungsgründe.')
    if market.get('data_status') in ('ok', 'partial') and (mode == 'mock' or market.get('sources')):
        section += ['', '**Technische Eingaben der Handelsstrategie**',
                    f'- Kurzfristiger gleitender Durchschnitt: {_fmt(market.get("moving_average_short"))}',
                    f'- Mittelfristiger gleitender Durchschnitt: {_fmt(market.get("moving_average_medium"))}',
                    f'- 20-Perioden-Rendite: {_fmt(market.get("return_20d_pct"))} %',
                    f'- 60-Perioden-Rendite: {_fmt(market.get("return_60d_pct"))} %']
    protection = details.get('profit_protection')
    if isinstance(protection, dict):
        section += ['', '**Gewinnabsicherung**',
                    f'- Aktiv: {_bool(protection.get("active"))}',
                    f'- Bisheriger Höchstkurs: {_fmt(protection.get("peak"))}',
                    f'- Trailing Stop: {_fmt(protection.get("stop"))}',
                    f'- Unterschreitungen in Folge: {_fmt(protection.get("streak"))}',
                    f'- Frische negative Nachrichten: {_bool(protection.get("fresh_negative_news"))}',
                    f'- Schutzsignal ausgelöst: {_bool(protection.get("triggered"))}']
    section += ['', 'Der Report verwendet ausschließlich den gespeicherten Entscheidungsstand; spätere Kursentwicklungen und heutige Positionswerte werden nicht als damalige Evidenz dargestellt.', '']
    supplemental = '\n'.join(section)
    return text.replace('## Market Analysis', supplemental + '\n## Market Analysis', 1)


def get_signal_research_report(ticker, *, session=None, mode='live', db_path=DB_PATH, news_db_path=DATABASE_PATH):
    signal = read_saved_signal(ticker, session=session, mode=mode, db_path=db_path)
    if signal is None:
        return None
    return render_saved_signal(signal, news_db_path=news_db_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ticker', required=True)
    parser.add_argument('--session', help='YYYY-MM-DD; default: latest saved session')
    parser.add_argument('--mode', choices=MODES, default='live')
    parser.add_argument('--output', type=Path, help='Optional Markdown output path')
    args = parser.parse_args()
    report = get_signal_research_report(args.ticker, session=args.session, mode=args.mode)
    if report is None:
        print('No saved signal for this ticker/session/mode. No HOLD inferred.')
        return 1
    if args.output:
        args.output.write_text(report, encoding='utf-8')
        print(f'Report saved: {args.output}')
    else:
        print(report)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
