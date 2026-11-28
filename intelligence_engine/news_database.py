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


ARTICLE_SENTIMENT_COLUMNS = {
    "sentiment": "TEXT",
    "sentiment_score": "REAL",
    "sentiment_confidence": "REAL",
    "sentiment_probabilities": "TEXT",
    "sentiment_ticker": "TEXT",
    "sentiment_status": "TEXT"
}


COMPANY_SENTIMENT_COLUMNS = {}

for window in ("24h", "72h"):

    COMPANY_SENTIMENT_COLUMNS.update({
        f"sentiment_{window}": "REAL",
        f"weighted_sentiment_{window}": "REAL",
        f"sentiment_confidence_{window}": "REAL",
        f"sentiment_count_{window}": "INTEGER",
        f"positive_count_{window}": "INTEGER",
        f"negative_count_{window}": "INTEGER",
        f"neutral_count_{window}": "INTEGER",
        f"sentiment_coverage_{window}": "REAL",
        f"economic_impact_{window}": "REAL"
    })


ARTICLE_TEXT_COLUMNS = {
    "term_counts": "TEXT"
}


COMPANY_TEXT_COLUMNS = {
    "term_counts_24h": "TEXT",
    "term_counts_72h": "TEXT"
}


def add_missing_columns(connection, table, columns):

    existing_columns = {
        row[1]
        for row in connection.execute(
            f"PRAGMA table_info({table})"
        ).fetchall()
    }

    for name, column_type in columns.items():

        if name not in existing_columns:

            connection.execute(
                f"ALTER TABLE {table} "
                f"ADD COLUMN {name} {column_type}"
            )


def migrate_sentiment_schema(connection):

    add_missing_columns(
        connection,
        "news_articles",
        ARTICLE_SENTIMENT_COLUMNS
    )

    add_missing_columns(
        connection,
        "company_snapshots",
        COMPANY_SENTIMENT_COLUMNS
    )

    add_missing_columns(
        connection,
        "news_articles",
        ARTICLE_TEXT_COLUMNS
    )

    add_missing_columns(
        connection,
        "company_snapshots",
        COMPANY_TEXT_COLUMNS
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

        migrate_sentiment_schema(connection)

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

                probabilities = article.get(
                    "sentiment_probabilities"
                )

                values = {
                    "article_key": create_article_key(article),
                    "title": article.get("title"),
                    "source": article.get("source"),
                    "publisher": article.get("publisher"),
                    "url": article.get("url"),
                    "published_at": article.get("published_at"),
                    "observed_at": timestamp,
                    "direct_tickers": json.dumps(
                        article.get("direct_tickers", [])
                    ),
                    "relevance_score": article.get("relevance_score"),
                    "economic_score": article.get("economic_score"),
                    "source_score": article.get("source_score"),
                    "priority_score": article.get("priority_score")
                }

                for column in ARTICLE_SENTIMENT_COLUMNS:

                    values[column] = article.get(column)

                values["sentiment_probabilities"] = (
                    json.dumps(probabilities)
                    if probabilities is not None
                    else None
                )

                term_counts = article.get("term_counts")

                values["term_counts"] = (
                    json.dumps(
                        term_counts,
                        ensure_ascii=False
                    )
                    if term_counts is not None
                    else None
                )

                columns = ", ".join(values)

                placeholders = ", ".join(
                    "?" for _ in values
                )

                connection.execute(
                    f"""
                    INSERT INTO news_articles ({columns})
                    VALUES ({placeholders})
                    ON CONFLICT(article_key, observed_at)
                    DO NOTHING
                    """,
                    tuple(values.values())
                )

            for ticker, company in company_scores.items():

                values = {
                    "ticker": ticker,
                    "snapshot_at": timestamp,
                    "article_count_total": company["article_count_total"],
                    "article_count_72h": company["article_count_72h"],
                    "article_count_24h": company["article_count_24h"],
                    "source_count_72h": company["source_count_72h"],
                    "source_count_24h": company["source_count_24h"],
                    "high_impact_count_72h": company["high_impact_count_72h"],
                    "high_impact_count_24h": company["high_impact_count_24h"],
                    "priority_score_72h": company["priority_score_72h"],
                    "priority_score_24h": company["priority_score_24h"],
                    "news_score": company["news_score"]
                }

                for column in COMPANY_SENTIMENT_COLUMNS:

                    values[column] = company.get(column)

                for column in COMPANY_TEXT_COLUMNS:

                    term_counts = company.get(column)

                    values[column] = (
                        json.dumps(
                            term_counts,
                            ensure_ascii=False
                        )
                        if term_counts is not None
                        else None
                    )

                columns = ", ".join(values)

                placeholders = ", ".join(
                    "?" for _ in values
                )

                connection.execute(
                    f"""
                    INSERT INTO company_snapshots ({columns})
                    VALUES ({placeholders})
                    ON CONFLICT(ticker, snapshot_at)
                    DO NOTHING
                    """,
                    tuple(values.values())
                )

    finally:

        connection.close()

    print("\n========== DATABASE ==========")
    print("Articles processed:", len(articles))
    print("Company snapshots processed:", len(company_scores))
    print("Snapshot:", timestamp)


def load_news_history(as_of, db_path=DATABASE_PATH):

    if as_of.tzinfo is None:
        raise ValueError("as_of must include timezone")

    timestamp = as_of.astimezone(
        timezone.utc
    ).isoformat()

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

        probabilities = article.get(
            "sentiment_probabilities"
        )

        article["sentiment_probabilities"] = (
            json.loads(probabilities)
            if probabilities
            else None
        )

        article["term_counts"] = json.loads(
            article.get("term_counts") or "null"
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