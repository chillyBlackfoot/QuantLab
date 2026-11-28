"""Export observed news versions. This NEVER certifies archive coverage."""
import argparse
import json
from pathlib import Path
import sqlite3
from ml_engine.features import timestamp


def export_articles(db_path):
    path=Path(db_path).resolve()
    if not path.is_file(): raise FileNotFoundError(f'News database not found: {path}')
    # Read-only; do not initialize an empty database by mistake.
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
        conn.row_factory=sqlite3.Row
        rows=conn.execute('SELECT * FROM news_articles ORDER BY observed_at,id').fetchall()
    result=[]; skipped=0; seen=set()
    for row in rows:
        r=dict(row)
        try:
            published=timestamp(r['published_at']); observed=timestamp(r['observed_at'])
            tickers=json.loads(r['direct_tickers'] or '[]')
            if not isinstance(tickers,list) or observed<published or not r['title'] or not r['source'] or not r['url']:
                raise ValueError('Invalid article')
        except (ValueError,TypeError,KeyError):
            skipped+=1;continue
        for ticker in tickers:
            if not isinstance(ticker,str) or not ticker: continue
            key=(ticker,r['article_key'],observed.isoformat())
            if key in seen: continue
            seen.add(key)
            result.append(dict(ticker=ticker,article_id=r['article_key'],provider=r['publisher'] or r['source'],
                url=r['url'],title=r['title'],text='',published_at=published.isoformat(),available_at=observed.isoformat(),
                scores_available_at=observed.isoformat(),relevance_score=r['relevance_score'],
                economic_relevance_score=r['economic_score'],source_score=r['source_score'],priority_score=r['priority_score']))
    return result,skipped


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',default='data/quantlab_news.db')
    p.add_argument('--output',default='data/ml/articles.jsonl')
    a=p.parse_args(); rows,skipped=export_articles(a.db)
    if not rows: p.error('No usable observed articles; no archive was exported')
    path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in rows),encoding='utf-8')
    print(f'{len(rows)} ticker/article versions exported; {skipped} invalid article versions skipped')
    print('Coverage is NOT inferred from articles or snapshots. Provide independently verified coverage.csv.')

if __name__=='__main__': main()
