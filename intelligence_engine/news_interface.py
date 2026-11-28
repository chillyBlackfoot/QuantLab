import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from intelligence_engine.news_database import DATABASE_PATH
import json

def get_news_features(ticker, as_of, db_path=DATABASE_PATH):

    if as_of.tzinfo is None:
        raise ValueError("as_of must include timezone")

    as_of = as_of.astimezone(timezone.utc)

    if not Path(db_path).exists():
        return None

    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row

    try:

        row = connection.execute("""
            SELECT *
            FROM company_snapshots
            WHERE ticker = ?
            AND snapshot_at <= ?
            ORDER BY snapshot_at DESC
            LIMIT 1
        """, (
            ticker,
            as_of.isoformat()
        )).fetchone()

    finally:

        connection.close()

    if row is None:
        return None

    features = dict(row)

    features.pop("id", None)
    for window in ("24h", "72h"):

        key = f"term_counts_{window}"

        features[key] = json.loads(
            features.get(key) or "null"
        )
    features.pop("risk_score_24h", None)
    features.pop("risk_score_72h", None)

    features["has_news_72h"] = (
        features["article_count_72h"] > 0
    )

    features["has_news_24h"] = (
        features["article_count_24h"] > 0
    )

    snapshot_time = datetime.fromisoformat(
        features["snapshot_at"]
    )

    features["snapshot_age_hours"] = round(
        (as_of - snapshot_time).total_seconds() / 3600,
        2
    )

    return features