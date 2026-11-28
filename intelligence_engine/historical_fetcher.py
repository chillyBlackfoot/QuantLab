
"""Historical news acquisition using the existing Intelligence Engine.

Archives retrieved today are not historical observations.
The default export uses the actual observation timestamp.

--reconstruct explicitly opts into a research assumption:
the archived headline was available 24h after publication.

Never write reconstructed timestamps to the live news database.
"""

import argparse
import json
import os
import sqlite3
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlparse, parse_qs
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from configs.market import WATCHLIST
from configs.news_sources import NEWSROOM_IDS
from intelligence_engine.news_fetcher import clean_text
from intelligence_engine.news_pipeline import (
    process_articles,
    select_relevant_articles
)
from intelligence_engine.news_database import create_article_key


UTC = timezone.utc
BERLIN = ZoneInfo('Europe/Berlin')

ARCHIVE_IDS = {**NEWSROOM_IDS, 'Henkel': 9537}
BASE = 'https://www.presseportal.de'


def month_windows(start, end):
    """Half-open calendar intervals, including partial months."""

    while start < end:

        next_month = date(
            start.year + (start.month == 12),
            start.month % 12 + 1,
            1
        )

        stop = min(end, next_month)

        yield start, stop

        start = stop


def google_url(company, start, end):

    # Widen search by a day; enforce actual dates locally.
    query = (
        f'"{company}" site:handelsblatt.com '
        f'after:{start - timedelta(days=1)} '
        f'before:{end + timedelta(days=1)}'
    )

    return 'https://news.google.com/rss/search?' + urlencode({
        'q': query,
        'hl': 'de',
        'gl': 'DE',
        'ceid': 'DE:de'
    })


def parse_timestamp(value):

    dt = datetime.fromisoformat(
        value.replace('Z', '+00:00')
    )

    if dt.tzinfo is None:
        raise ValueError('Missing timezone')

    return dt.astimezone(UTC)


def request_with_retry(get, url, **kwargs):
    """Retry temporary failures without creating empty checkpoints."""

    for attempt in range(3):

        try:

            response = get(
                url,
                timeout=20,
                **kwargs
            )

            response.raise_for_status()

            return response

        except requests.RequestException as exc:

            status = (
                exc.response.status_code
                if exc.response is not None
                else None
            )

            if attempt == 2 or (
                status is not None
                and status not in (
                    408, 429, 500, 502, 503, 504
                )
            ):
                raise

            wait = 2 ** (attempt + 1)

            if status == 429:

                retry_after = exc.response.headers.get(
                    'Retry-After'
                )

                if retry_after:

                    if (
                        not retry_after.isdigit()
                        or int(retry_after) > 120
                    ):
                        raise

                    wait = max(wait, int(retry_after))

            print(
                f'Request failed; retry '
                f'{attempt + 1}/2 in {wait}s: {exc}',
                flush=True
            )

            time.sleep(wait)


def fetch_news(max_per_source, sources):
    """Strict RSS transport for historical jobs.

    The live fetcher suppresses HTTP failures.
    Historical requests require reliable checkpointing.
    """

    articles = []

    for name, url in sources.items():

        response = request_with_retry(requests.get, url)

        root = ET.fromstring(response.content)
        channel = root.find('channel')

        if root.tag != 'rss' or channel is None:
            raise ValueError('Expected Google News RSS channel')

        for item in channel.findall('item')[:max_per_source]:

            try:

                published = parsedate_to_datetime(
                    item.findtext('pubDate', '')
                )

                if published.tzinfo is None:
                    continue

            except (ValueError, TypeError, OverflowError):
                continue

            articles.append({
                'title': clean_text(
                    item.findtext('title', '')
                ),
                'source': name,
                'published_at':
                    published.astimezone(UTC).isoformat(),
                'updated_at': None,
                'url': item.findtext('link', ''),
                'summary': '',
                'content': ''
            })

    return articles


def fetch_google(ticker, start, end, delay):
    """Historical Google News queries are best effort."""

    for a, b in month_windows(start, end):

        name = f'Handelsblatt Google News {WATCHLIST[ticker]}'

        articles = fetch_news(
            max_per_source=100,
            sources={
                name: google_url(WATCHLIST[ticker], a, b)
            }
        )

        valid = []

        for article in articles:

            title = article.get('title', '')

            if (
                not title.endswith(' - Handelsblatt')
                or 'Kurs & News' in title
            ):
                continue

            try:

                published = parse_timestamp(
                    article['published_at']
                )

            except (
                KeyError,
                ValueError,
                TypeError,
                AttributeError
            ):
                continue

            if not a <= published.astimezone(BERLIN).date() < b:
                continue

            valid.append({
                **article,
                'title': title.removesuffix(' - Handelsblatt'),
                'summary': '',
                'content': '',
                'source': 'Handelsblatt',
                'retrieved_at': datetime.now(UTC).isoformat(),
                'discovery_source': 'Google News RSS'
            })

        print(
            f'{ticker} {a}..{b} Google: '
            f'{len(valid)} accepted / '
            f'{len(articles)} returned',
            flush=True
        )

        if len(articles) >= 100:

            print(
                '  Possible result cap; '
                'this is not exhaustive coverage.',
                flush=True
            )

        yield from valid

        time.sleep(delay)


def catalogue_days(html, year, newsroom_id):
    """Parse date links for the requested newsroom and year."""

    dates = set()

    soup = BeautifulSoup(html, 'html.parser')

    for link in soup.find_all('a', href=True):

        u = urlparse(
            urljoin(
                f'{BASE}/katalog/{newsroom_id}',
                link['href']
            )
        )

        q = parse_qs(u.query)

        if u.hostname != 'www.presseportal.de':
            continue

        if u.path != f'/katalog/{newsroom_id}' and not (
            u.path == '/katalog.htx'
            and q.get('firmaid') == [str(newsroom_id)]
        ):
            continue

        if q.get('action') != ['showDate']:
            continue

        try:

            day = datetime.strptime(
                q['date'][0],
                '%d.%m.%Y'
            ).date()

        except (KeyError, ValueError, IndexError):
            continue

        if day.year == year:
            dates.add(day)

    return sorted(dates)


def catalogue_articles(html, day, newsroom_id, company):
    """Extract publication times and original headline links."""

    soup = BeautifulSoup(html, 'html.parser')

    for row in soup.find_all('tr'):

        cells = row.find_all('td')

        if len(cells) < 2:
            continue

        match = re.fullmatch(
            r'\s*(\d{1,2}):(\d{2})\s*',
            cells[0].get_text(' ', strip=True)
        )

        if not match:
            continue

        try:

            published = datetime(
                day.year,
                day.month,
                day.day,
                int(match[1]),
                int(match[2]),
                tzinfo=BERLIN
            ).astimezone(UTC)

        except ValueError:
            continue

        for link in cells[1].find_all('a', href=True):

            u = urlparse(
                urljoin(BASE, link['href'])
            )

            title = clean_text(
                link.get_text(' ', strip=True)
            )

            if (
                u.hostname != 'www.presseportal.de'
                or not re.fullmatch(
                    rf'/pm/{newsroom_id}/\d+/?',
                    u.path
                )
                or not title
            ):
                continue

            yield {
                'title': title,
                'source': f'Presseportal {company}',
                'published_at': published.isoformat(),
                'updated_at': None,
                'url': f'{BASE}{u.path.rstrip("/")}',
                'summary': '',
                'content': '',
                'retrieved_at': datetime.now(UTC).isoformat(),
                'discovery_source':
                    'Presseportal newsroom catalogue'
            }


def fetch_catalogue(
    ticker,
    start,
    end,
    delay,
    year_cache=None
):
    """Fetch Presseportal archives with cached yearly catalogues."""

    company = WATCHLIST[ticker]
    newsroom_id = ARCHIVE_IDS.get(company)

    if newsroom_id is None:
        return

    year_cache = {} if year_cache is None else year_cache

    with requests.Session() as session:

        session.headers['User-Agent'] = (
            'QuantLab academic historical news research'
        )

        def get(params):

            time.sleep(delay)

            response = request_with_retry(
                session.get,
                f'{BASE}/katalog/{newsroom_id}',
                params=params
            )

            if urlparse(response.url).hostname != 'www.presseportal.de':
                raise ValueError('Unexpected redirect')

            return response.text

        for year in range(
            start.year,
            (end - timedelta(days=1)).year + 1
        ):

            key = (newsroom_id, year)

            # Fetch each yearly catalogue only once.
            if key not in year_cache:

                try:

                    html = get({
                        'action': 'showCompany',
                        'year': year
                    })

                    year_cache[key] = catalogue_days(
                        html,
                        year,
                        newsroom_id
                    )

                except requests.HTTPError as exc:

                    # Missing yearly archives are not fatal.
                    if (
                        exc.response is not None
                        and exc.response.status_code == 404
                    ):

                        year_cache[key] = None

                        print(
                            f'WARNING: {ticker} {year}: '
                            'Catalogue unavailable (404).',
                            flush=True
                        )

                    else:
                        raise

            # Skip unavailable yearly catalogues.
            if year_cache[key] is None:
                continue

            if not year_cache[key]:

                print(
                    f'{ticker} {year}: '
                    'no linked archive days; coverage unknown',
                    flush=True
                )

            days = [
                d for d in year_cache[key]
                if start <= d < end
            ]

            for day in days:

                html = get({
                    'action': 'showDate',
                    'date': day.strftime('%d.%m.%Y')
                })

                articles = list(
                    catalogue_articles(
                        html,
                        day,
                        newsroom_id,
                        company
                    )
                )

                if not articles:

                    raise ValueError(
                        f'{ticker} {day}: linked archive day '
                        'has no parseable rows'
                    )

                yield from articles


def export_rows(article, requested_ticker, reconstruct=False):
    """Reuse existing classification and relevance filtering."""

    try:

        published = parse_timestamp(
            article['published_at']
        )

        observed = parse_timestamp(
            article['retrieved_at']
        )

    except (
        KeyError,
        ValueError,
        TypeError,
        AttributeError
    ):
        return []

    if (
        published > observed
        or not article.get('url')
        or not article.get('title')
    ):
        return []

    available = (
        min(observed, published + timedelta(hours=24))
        if reconstruct
        else observed
    )

    # Classify the headline without using later article content.
    processed = process_articles(
        [{
            **article,
            'summary': '',
            'content': ''
        }],
        as_of=available
    )

    relevant = select_relevant_articles(processed)

    if (
        not relevant
        or requested_ticker not in
        relevant[0].get('direct_tickers', [])
    ):
        return []

    a = relevant[0]

    # Export only static text-derived scores.
    return [{
        'ticker': requested_ticker,
        'article_id': create_article_key(a),
        'provider': a.get('source') or 'Unknown',
        'url': a['url'],
        'title': a['title'],
        'text': '',
        'published_at': published.isoformat(),
        'available_at': available.isoformat(),
        'retrieved_at': observed.isoformat(),

        'availability_basis': (
            'assumed_publication_plus_24h'
            if reconstruct and available < observed
            else 'observed_at'
        ),

        'historical_version_verified': False,
        'discovery_source': a['discovery_source'],
        'scores_available_at': available.isoformat(),
        'relevance_score': a.get('relevance_score'),
        'economic_relevance_score': a.get('economic_score'),
        'source_score': a.get('source_score')
    }]


def make_jobs(tickers, start, end, provider):
    """One checkpoint per company, source and calendar month."""

    return [
        (ticker, source, a, b)

        for ticker in tickers

        for source in ('google', 'catalogue')

        if (
            provider == 'both'
            or source == provider
        )

        and (
            source != 'catalogue'
            or WATCHLIST[ticker] in ARCHIVE_IDS
        )

        for a, b in month_windows(start, end)
    ]


def backfill(
    output,
    tickers,
    start,
    end,
    provider,
    delay,
    reconstruct,
    *,
    resume=False
):

    # 1. Prepare output and checkpoint paths.

    output = Path(output)

    output.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    checkpoint = output.with_suffix(
        output.suffix + '.checkpoint.sqlite'
    )

    partial = output.with_suffix(
        output.suffix + '.partial'
    )

    if output.exists():

        raise ValueError(
            f'Output already exists: {output}; '
            'choose a new output'
        )

    if partial.exists():

        raise ValueError(
            f'Legacy partial export exists: {partial}; '
            'preserve it under another name'
        )

    if checkpoint.exists() and not resume:

        raise ValueError(
            f'Checkpoint exists: {checkpoint}; '
            'use --resume with the same options'
        )

    if resume and not checkpoint.exists():

        raise ValueError(
            f'No checkpoint to resume: {checkpoint}'
        )

    jobs = make_jobs(
        tickers,
        start,
        end,
        provider
    )

    if not jobs:

        raise ValueError(
            'No configured historical jobs for this selection'
        )

    # Preserve the existing checkpoint configuration format.

    config = json.dumps({
        'version': 1,
        'tickers': list(tickers),
        'start': str(start),
        'end': str(end),
        'provider': provider,
        'reconstruct': reconstruct,
        'jobs': [
            [t, p, str(a), str(b)]
            for t, p, a, b in jobs
        ]
    }, sort_keys=True)

    db = sqlite3.connect(
        checkpoint,
        timeout=5
    )

    try:

        # 2. Initialize or migrate checkpoint tables.

        db.executescript("""
            CREATE TABLE IF NOT EXISTS metadata (
                id INTEGER PRIMARY KEY CHECK(id=1),
                config TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS completed (
                job TEXT PRIMARY KEY,
                fetched INTEGER NOT NULL,
                accepted INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS articles (
                ticker TEXT NOT NULL,
                article_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY(ticker, article_id)
            );

            CREATE TABLE IF NOT EXISTS unavailable (
                job TEXT PRIMARY KEY,
                reason TEXT NOT NULL
            );
        """)

        # 3. Validate resume configuration.

        with db:

            existing = db.execute(
                'SELECT config FROM metadata WHERE id=1'
            ).fetchone()

            if existing and existing[0] != config:

                raise ValueError(
                    'Resume configuration differs; use original '
                    'dates, tickers, provider and reconstruction mode'
                )

            db.execute(
                'INSERT OR IGNORE INTO metadata VALUES (1, ?)',
                (config,)
            )

        done = db.execute(
            'SELECT COUNT(*) FROM completed'
        ).fetchone()[0]

        print(
            f'Historical backfill: '
            f'{len(tickers)} companies | '
            f'{len(jobs)} jobs | '
            f'{done} already completed',
            flush=True
        )

        cache = {}

        # 4. Process historical jobs.

        for ticker, source, a, b in jobs:

            job = f'{ticker}|{source}|{a}|{b}'

            # Everything belonging to this job is committed
            # together. Exceptions roll back the entire job.

            with db:

                db.execute('BEGIN IMMEDIATE')

                # Skip previously completed jobs.
                if db.execute(
                    'SELECT 1 FROM completed WHERE job=?',
                    (job,)
                ).fetchone():
                    continue

                print(
                    f'[{done + 1}/{len(jobs)}] '
                    f'{ticker} {source} {a}..{b}',
                    flush=True
                )

                fetched = 0
                accepted = 0

                if source == 'google':

                    stream = fetch_google(
                        ticker,
                        a,
                        b,
                        delay
                    )

                else:

                    stream = fetch_catalogue(
                        ticker,
                        a,
                        b,
                        delay,
                        year_cache=cache
                    )

                # Fetch, classify and store articles.

                for article in stream:

                    fetched += 1

                    for row in export_rows(
                        article,
                        ticker,
                        reconstruct
                    ):

                        cur = db.execute(
                            'INSERT OR IGNORE INTO articles '
                            'VALUES (?,?,?)',
                            (
                                ticker,
                                row['article_id'],
                                json.dumps(
                                    row,
                                    ensure_ascii=False,
                                    allow_nan=False
                                )
                            )
                        )

                        accepted += cur.rowcount

                # Record missing catalogue coverage.
                # IMPORTANT: Must remain INSIDE with db.

                if source == 'catalogue':

                    key = (
                        ARCHIVE_IDS[WATCHLIST[ticker]],
                        a.year
                    )

                    if key in cache and cache[key] is None:

                        db.execute(
                            'INSERT OR IGNORE INTO unavailable '
                            'VALUES (?,?)',
                            (
                                job,
                                'Catalogue unavailable: HTTP 404'
                            )
                        )

                # Save the completed checkpoint.
                # IMPORTANT: Must remain INSIDE with db.

                db.execute(
                    'INSERT INTO completed VALUES (?,?,?)',
                    (
                        job,
                        fetched,
                        accepted
                    )
                )

            # Transaction has now committed successfully.

            done += 1

            total = db.execute(
                'SELECT COUNT(*) FROM articles'
            ).fetchone()[0]

            print(
                f'  Progress {done}/{len(jobs)} '
                f'({100 * done / len(jobs):.1f}%) | '
                f'{accepted} new | '
                f'{total} saved',
                flush=True
            )

        # 5. Verify the completed dataset.

        total = db.execute(
            'SELECT COUNT(*) FROM articles'
        ).fetchone()[0]

        unavailable = db.execute(
            'SELECT COUNT(*) FROM unavailable'
        ).fetchone()[0]

        if not total:

            raise ValueError(
                'All jobs finished but no usable articles; '
                'coverage unknown. Inspect sources before training.'
            )

        # 6. Export final JSONL atomically.

        tmp = output.with_suffix(
            output.suffix + '.exporting'
        )

        with db:

            db.execute('BEGIN IMMEDIATE')

            if output.exists():

                raise ValueError(
                    f'Output already exists: {output}'
                )

            with tmp.open(
                'w',
                encoding='utf-8',
                newline='\n'
            ) as out:

                for (payload,) in db.execute(
                    'SELECT payload FROM articles '
                    'ORDER BY ticker, article_id'
                ):

                    out.write(payload + '\n')

                out.flush()
                os.fsync(out.fileno())

            tmp.replace(output)

        # 7. Final summary.

        print(
            '\n========== HISTORICAL BACKFILL COMPLETE ==========',
            flush=True
        )

        print(f'Completed jobs: {done}/{len(jobs)}', flush=True)
        print(f'Unavailable catalogue jobs: {unavailable}', flush=True)
        print(f'Unique ticker/article pairs: {total}', flush=True)
        print(f'Output: {output}', flush=True)
        print(f'Checkpoint: {checkpoint}', flush=True)

        print(
            'Coverage NOT verified. '
            'Historical headline versions NOT verified. '
            'Research only.',
            flush=True
        )

        return total

    finally:

        db.close()


def main():

    p = argparse.ArgumentParser(
        description=__doc__
    )

    p.add_argument(
        '--start',
        required=True,
        type=date.fromisoformat
    )

    p.add_argument(
        '--end',
        required=True,
        type=date.fromisoformat,
        help='Exclusive end date (Europe/Berlin)'
    )

    p.add_argument(
        '--tickers',
        nargs='+',
        choices=sorted(WATCHLIST),
        default=None
    )

    p.add_argument(
        '--provider',
        choices=['google', 'catalogue', 'both'],
        default='google'
    )

    p.add_argument(
        '--delay',
        type=float,
        default=2.0
    )

    p.add_argument(
        '--reconstruct',
        action='store_true',
        help=(
            'Explicitly assume historical headline '
            'availability; research only'
        )
    )

    p.add_argument('--output')

    p.add_argument(
        '--resume',
        action='store_true',
        help='Continue the same interrupted job configuration'
    )

    args = p.parse_args()

    if (
        args.start >= args.end
        or not 1 <= args.delay < float('inf')
    ):

        p.error(
            'Require start < end and a finite delay '
            'of at least one second'
        )

    output = Path(
        args.output or (
            'data/ml/articles.archive.reconstructed.jsonl'
            if args.reconstruct
            else 'data/ml/articles.archive.observed.jsonl'
        )
    )

    try:

        backfill(
            output,
            list(dict.fromkeys(args.tickers or WATCHLIST)),
            args.start,
            args.end,
            args.provider,
            args.delay,
            args.reconstruct,
            resume=args.resume
        )

    except KeyboardInterrupt:

        print(
            'Interrupted. Committed jobs preserved; '
            'restart with --resume.',
            flush=True
        )

        raise SystemExit(130)

    except (
        requests.RequestException,
        ET.ParseError,
        ValueError,
        sqlite3.Error,
        OSError
    ) as exc:

        p.exit(
            1,
            f'Backfill stopped: {exc}\n'
            'If a checkpoint was created, resume with '
            'the same options and --resume.\n'
        )


if __name__ == '__main__':
    main()
