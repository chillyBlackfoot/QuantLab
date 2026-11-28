"""Extract historically archived GDELT GKG headlines, not current article pages."""
import argparse
import csv
from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from configs.market import WATCHLIST

# Conservative title-only entity matching. Prefer precision to exhaustive coverage.
ALIASES = {ticker: (name,) for ticker, name in WATCHLIST.items()}
ALIASES.update({
    'CON.DE': ('Continental AG', 'Continental Aktie', 'Continental stock'),
    'MRK.DE': ('Merck KGaA', 'Merck Darmstadt'),
    'DHL.DE': ('DHL Group', 'Deutsche Post'),
    'DB1.DE': ('Deutsche Börse', 'Deutsche Boerse'),
    'HNR1.DE': ('Hannover Rück', 'Hannover Re'),
    'HEI.DE': ('Heidelberg Materials', 'HeidelbergCement'),
    'MUV2.DE': ('Munich Re', 'Münchener Rück', 'Münchner Rück'),
    'G1A.DE': ('GEA Group', 'GEA Aktie'),
    'VOW3.DE': ('Volkswagen',),
    'MBG.DE': ('Mercedes-Benz', 'Mercedes Benz'),
    'G24.DE': ('Scout24', 'Scout 24'),
    'EOAN.DE': ('E.ON',),
})
# Avoid treating lowercase words like "sap" as a ticker/company.
UPPERCASE = {'SAP', 'BMW', 'BASF', 'RWE'}
PATTERNS = [(ticker, re.compile(r'(?<!\w)' + re.escape(alias) + r'(?!\w)',
                                0 if alias in UPPERCASE else re.IGNORECASE))
            for ticker, aliases in ALIASES.items() for alias in aliases]
# A longer entity such as Siemens Energy takes precedence over Siemens at that span.
def match_tickers(title):
    matches = sorted([(m.start(), m.end(), ticker) for ticker, pattern in PATTERNS
                      for m in pattern.finditer(title)], key=lambda m: (-(m[1]-m[0]), m[0], m[2]))
    accepted = []
    for start, end, ticker in matches:
        if not any(start < b and end > a for a, b, _ in accepted):
            accepted.append((start, end, ticker))
    return sorted({ticker for _, _, ticker in accepted})

# The GKG record ID encodes its original 15-minute update batch.
# Use a conservative 24h availability buffer; this is a research assumption,
# not proof of the exact delivery time to QuantLab.
AVAILABILITY_DELAY = timedelta(days=1)
QUERY = r"""
WITH candidates AS (
  SELECT GKGRECORDID AS record_id, DocumentIdentifier AS url,
         SourceCommonName AS provider,
         REGEXP_EXTRACT(Extras, r'<PAGE_TITLE>(.*?)</PAGE_TITLE>') AS title,
         REGEXP_EXTRACT(Extras, r'<PAGE_PRECISEPUBTIMESTAMP>([0-9]{14})</PAGE_PRECISEPUBTIMESTAMP>') AS published,
         SAFE_CAST(SPLIT(V2Tone, ',')[SAFE_OFFSET(0)] AS FLOAT64) AS tone
  FROM `gdelt-bq.gdeltv2.gkg_partitioned`
  WHERE _PARTITIONTIME >= TIMESTAMP(@start) AND _PARTITIONTIME < TIMESTAMP(@end)
)
SELECT * FROM candidates
WHERE published IS NOT NULL AND title IS NOT NULL
  AND REGEXP_CONTAINS(title, @pattern)
  AND REGEXP_CONTAINS(url, r'^https?://')
ORDER BY record_id, url
"""


def query_pattern():
    aliases = sorted({html.escape(x, quote=False) for a in ALIASES.values() for x in a} |
                     {x for a in ALIASES.values() for x in a}, key=lambda x: (-len(x), x))
    # Broad prefilter; Python handles exact boundaries and ambiguous entity names.
    return '(?i)(' + '|'.join(re.escape(x).replace(r'\ ', ' ').replace(r'\-', '-') for x in aliases) + ')'


def parse_batch(value):
    if not re.fullmatch(r'\d{14}-T?\d+', str(value)):
        raise ValueError('Invalid GKG record ID')
    return datetime.strptime(value[:14], '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)


def convert(row):
    batch = parse_batch(row['record_id'])
    published = datetime.strptime(str(row['published']), '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)
    if published > batch:
        raise ValueError('Publication later than archived batch')
    available = batch + AVAILABILITY_DELAY
    url = str(row['url']).strip()
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('Invalid source URL')
    title = html.unescape(str(row['title'] or '')).strip()
    if not title:
        raise ValueError('Missing headline')
    provider = str(row.get('provider') or parts.hostname)
    article_id = hashlib.sha256(url.encode()).hexdigest()
    result = []
    for ticker in match_tickers(title):
        article = dict(ticker=ticker, article_id=article_id, provider=provider,
                       url=url, title=title, text='', published_at=published.isoformat(),
                       available_at=available.isoformat(), archive_batch_at=batch.isoformat(),
                       archive_record_id=row['record_id'], archive_source='gdelt_gkg',
                       availability_method='batch_plus_24h_research_buffer')
        # Archived document-wide tone, NOT ticker-specific economic impact.
        try:
            tone = float(row.get('tone'))
            if -100 <= tone <= 100:
                article.update(sentiment_score=tone, scores_available_at=available.isoformat(),
                               sentiment_method='gdelt_document_tone')
        except (TypeError, ValueError):
            pass
        result.append(article)
    return result


def export_rows(rows, output):
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    seen = set(); counts = {}; rejected = 0; n = 0
    try:
        with temp.open('w', encoding='utf-8') as f:
            for row in rows:
                try:
                    articles = convert(dict(row))
                except (ValueError, TypeError, KeyError, OverflowError):
                    rejected += 1
                    continue
                for article in articles:
                    key = (article['ticker'], article['article_id'], article['available_at'])
                    if key in seen:
                        continue
                    seen.add(key)
                    f.write(json.dumps(article, ensure_ascii=False, allow_nan=False)+'\n')
                    counts[article['ticker']] = counts.get(article['ticker'], 0)+1
                    n += 1
        if not n:
            raise ValueError('No matched archived headlines; existing export preserved')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    print(f'{n} archived ticker/article versions; {rejected} invalid source rows skipped')
    print(json.dumps(counts, sort_keys=True))
    print('No coverage.csv generated. Use event-only training for this archive.')
    return counts


def bigquery_rows(args):
    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)
    params = [bigquery.ScalarQueryParameter('start', 'DATE', date.fromisoformat(args.start)),
              bigquery.ScalarQueryParameter('end', 'DATE', date.fromisoformat(args.end)),
              bigquery.ScalarQueryParameter('pattern', 'STRING', query_pattern())]
    if args.start >= args.end or args.max_gib <= 0:
        raise ValueError('Invalid date range or scan budget')
    dry = client.query(QUERY, job_config=bigquery.QueryJobConfig(query_parameters=params, dry_run=True, use_query_cache=False), location='US')
    cap = int(args.max_gib * 1024**3)
    print(f'Estimated scan: {dry.total_bytes_processed/1024**3:.2f} GiB; cap: {args.max_gib} GiB')
    if not args.execute:
        return None
    if dry.total_bytes_processed > cap:
        raise ValueError('Estimated scan exceeds cap; narrow dates or explicitly change budget')
    job = client.query(QUERY, job_config=bigquery.QueryJobConfig(query_parameters=params, maximum_bytes_billed=cap), location='US')
    return job.result(page_size=10000)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--csv', nargs='+', help='Import one or more CSV exports from the documented GKG query')
    p.add_argument('--sql', action='store_true', help='Print console-ready SQL instead of executing')
    p.add_argument('--project', help='Your Google Cloud project ID')
    p.add_argument('--start', default='2022-01-01')
    p.add_argument('--end', default='2026-11-27', help='Exclusive partition date')
    p.add_argument('--max-gib', type=float, default=100)
    p.add_argument('--execute', action='store_true', help='Run query after cost estimate; otherwise dry run only')
    p.add_argument('--output', default='data/ml/articles.gdelt.jsonl')
    args = p.parse_args()
    if args.sql:
        start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
        if start >= end:
            p.error('Invalid date range')
        print(QUERY.replace('@start', f"DATE '{start}'").replace('@end', f"DATE '{end}'")
              .replace('@pattern', "r'" + query_pattern() + "'"))
    elif args.csv:
        def rows():
            for path in args.csv:
                with open(path, encoding='utf-8-sig', newline='') as f:
                    yield from csv.DictReader(f)
        export_rows(rows(), args.output)
    elif args.project:
        rows = bigquery_rows(args)
        if rows is not None:
            export_rows(rows, args.output)
    else:
        p.error('Provide --csv or --project. No data are fabricated.')

if __name__ == '__main__':
    main()
