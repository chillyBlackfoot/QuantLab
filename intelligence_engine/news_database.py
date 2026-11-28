import sqlite3
from pathlib import Path
import hashlib
import json
from datetime import timezone
from intelligence_engine.temporal_filter import classify_time
from intelligence_engine.priority_score import calculate_priority_score

DATABASE_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "quantlab_news.db"
)


def initialize_database(db_path=DATABASE_PATH):

    db_path = Path(db_path)

    db_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    connection = sqlite3.connect(db_path)

    try:

        connection.execute("""
            CREATE TABLE IF NOT EXISTS news_articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                article_key TEXT NOT NULL,
                title TEXT,
                source TEXT,
                publisher TEXT,
                url TEXT,
                published_at TEXT,
                observed_at TEXT NOT NULL,
                direct_tickers TEXT,
                relevance_score REAL,
                economic_score REAL,
                source_score REAL,
                priority_score REAL,

                UNIQUE(article_key, observed_at)
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS company_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                snapshot_at TEXT NOT NULL,

                article_count_total INTEGER,
                article_count_72h INTEGER,
                article_count_24h INTEGER,

                source_count_72h INTEGER,
                source_count_24h INTEGER,

                high_impact_count_72h INTEGER,
                high_impact_count_24h INTEGER,

                priority_score_72h REAL,
                priority_score_24h REAL,
                news_score REAL,

                UNIQUE(ticker, snapshot_at)
            )
        """)

        connection.commit()

    finally:

        connection.close()

    return db_path
def create_article_key(article):

    url = article.get("url") or ""

    if url:
        identifier = url.strip()

    else:
        identifier = "|".join([
            article.get("source") or "",
            article.get("title") or "",
            article.get("published_at") or ""
        ])

    return hashlib.sha256(
        identifier.encode("utf-8")
    ).hexdigest()
def save_news_snapshot(
    articles,
    company_scores,
    snapshot_at,
    db_path=DATABASE_PATH
):

    if snapshot_at.tzinfo is None:
        raise ValueError("snapshot_at must include timezone")

    timestamp = snapshot_at.astimezone(
        timezone.utc
    ).isoformat()

    db_path = initialize_database(db_path)

    connection = sqlite3.connect(db_path)

    try:

        with connection:

            for article in articles:

                connection.execute("""
                    INSERT INTO news_articles (
                        article_key,
                        title,
                        source,
                        publisher,
                        url,
                        published_at,
                        observed_at,
                        direct_tickers,
                        relevance_score,
                        economic_score,
                        source_score,
                        priority_score
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(article_key, observed_at)
                    DO NOTHING
                """, (
                    create_article_key(article),
                    article.get("title"),
                    article.get("source"),
                    article.get("publisher"),
                    article.get("url"),
                    article.get("published_at"),
                    timestamp,
                    json.dumps(
                        article.get("direct_tickers", [])
                    ),
                    article.get("relevance_score"),
                    article.get("economic_score"),
                    article.get("source_score"),
                    article.get("priority_score")
                ))

            for ticker, company in company_scores.items():

                connection.execute("""
                    INSERT INTO company_snapshots (
                        ticker,
                        snapshot_at,
                        article_count_total,
                        article_count_72h,
                        article_count_24h,
                        source_count_72h,
                        source_count_24h,
                        high_impact_count_72h,
                        high_impact_count_24h,
                        priority_score_72h,
                        priority_score_24h,
                        news_score
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(ticker, snapshot_at)
                    DO NOTHING
                """, (
                    ticker,
                    timestamp,
                    company["article_count_total"],
                    company["article_count_72h"],
                    company["article_count_24h"],
                    company["source_count_72h"],
                    company["source_count_24h"],
                    company["high_impact_count_72h"],
                    company["high_impact_count_24h"],
                    company["priority_score_72h"],
                    company["priority_score_24h"],
                    company["news_score"]
                ))

    finally:

        connection.close()

    print("\n========== DATABASE ==========")
    print("Articles processed:", len(articles))
    print("Company snapshots processed:", len(company_scores))
    print("Snapshot:", timestamp)

    def load_news_history(as_of, db_path=DATABASE_PATH):

        if as_of.tzinfo is None:
            raise ValueError("as_of must include timezone")

        timestamp = as_of.astimezone(timezone.utc).isoformat()

        db_path = initialize_database(db_path)

        connection = sqlite3.connect(db_path)
        connection.row_factory = sqlite3.Row

        try:

            rows = connection.execute("""
                                      SELECT *
                                      FROM news_articles
                                      WHERE observed_at <= ?
                                      ORDER BY observed_at DESC, id DESC
                                      """, (timestamp,)).fetchall()

        finally:

            connection.close()

        articles = []
        seen_keys = set()

        for row in rows:

            article = dict(row)

            key = article["article_key"]

            if key in seen_keys:
                continue

            seen_keys.add(key)

            article["direct_tickers"] = json.loads(
                article["direct_tickers"] or "[]"
            )

            article["summary"] = ""
            article["content"] = ""

            article = classify_time(
                article,
                as_of=as_of
            )

            if article["publication_status"] in (
                    "unknown_date",
                    "not_yet_published"
            ):
                continue

            article = calculate_priority_score(article)

            articles.append(article)

        return articles
def load_news_history(as_of, db_path=DATABASE_PATH):

    if as_of.tzinfo is None:
        raise ValueError("as_of must include timezone")

    timestamp = as_of.astimezone(timezone.utc).isoformat()

    db_path = initialize_database(db_path)

    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row

    try:

        rows = connection.execute("""
            SELECT *
            FROM news_articles
            WHERE observed_at <= ?
            ORDER BY observed_at DESC, id DESC
        """, (timestamp,)).fetchall()

    finally:

        connection.close()

    articles = []
    seen_keys = set()

    for row in rows:

        article = dict(row)

        key = article["article_key"]

        if key in seen_keys:
            continue

        seen_keys.add(key)

        article["direct_tickers"] = json.loads(
            article["direct_tickers"] or "[]"
        )

        article["summary"] = ""
        article["content"] = ""

        article = classify_time(
            article,
            as_of=as_of
        )

        if article["publication_status"] in (
            "unknown_date",
            "not_yet_published"
        ):
            continue

        article = calculate_priority_score(article)

        articles.append(article)

    return articles
if __name__ == "__main__":

    path = initialize_database()

    print("Database initialized successfully")
    print("Path:", path)