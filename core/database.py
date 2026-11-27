import json
import sqlite3

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


# Absolute path to the database.
# Independent of the current working directory.
DB_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "quantlab.db"
)


# DATABASE CONNECTION
# Opens a connection, commits changes and closes it.
# Automatically rolls back changes if an error occurs.
@contextmanager
def connection(db_path=DB_PATH):

    conn = sqlite3.connect(db_path, timeout=10)
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        with conn:
            yield conn

    finally:
        conn.close()


# INITIALIZE DATABASE
# Creates the database and tables if they do not exist.
def init_db(db_path=DB_PATH):

    Path(db_path).parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with connection(db_path) as conn:

        # Allow simultaneous reading and writing.
        conn.execute("PRAGMA journal_mode = WAL")

        conn.executescript("""

            CREATE TABLE IF NOT EXISTS reports (
                report_id TEXT PRIMARY KEY NOT NULL,
                ticker TEXT NOT NULL,
                as_of TEXT NOT NULL,
                mode TEXT NOT NULL,
                event_key TEXT,
                payload TEXT NOT NULL,

                UNIQUE (mode, ticker, event_key)
            );

            CREATE TABLE IF NOT EXISTS decisions (
                report_id TEXT PRIMARY KEY NOT NULL
                    REFERENCES reports(report_id),

                choice TEXT NOT NULL
                    CHECK (choice IN ('BUY', 'MONITOR', 'SKIP')),

                decided_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outcomes (
                report_id TEXT PRIMARY KEY NOT NULL
                    REFERENCES decisions(report_id),

                payload TEXT NOT NULL
            );

        """)


# TIMESTAMP NORMALIZATION
# Convert timestamps to a consistent UTC format.
def utc_timestamp(value: str) -> str:

    stamp = datetime.fromisoformat(value)

    if stamp.utcoffset() is None:
        raise ValueError("Timezone required")

    return stamp.astimezone(timezone.utc).isoformat(
        timespec="microseconds"
    )


# SAVE REPORT
# Stores the entire Investment Report as JSON.
def save_report(
        report: dict,
        event_key: str | None = None,
        db_path=DB_PATH
) -> str:

    with connection(db_path) as conn:

        conn.execute("""
            INSERT INTO reports (
                report_id, ticker, as_of,
                mode, event_key, payload
            )

            VALUES (?, ?, ?, ?, ?, ?)

            ON CONFLICT DO NOTHING

        """, (
            report["report_id"],
            report["ticker"],
            utc_timestamp(report["as_of"]),
            report["mode"],
            event_key,
            json.dumps(report, allow_nan=False)
        ))

        # Return the report ID if already stored.
        row = conn.execute("""
            SELECT report_id
            FROM reports
            WHERE report_id = ?
        """, (report["report_id"],)).fetchone()

        # Return existing ID when the event is duplicated.
        if row is None:

            row = conn.execute("""
                SELECT report_id
                FROM reports
                WHERE mode = ?
                AND ticker = ?
                AND event_key = ?
            """, (
                report["mode"],
                report["ticker"],
                event_key
            )).fetchone()

        if row is None:
            raise RuntimeError("Report could not be saved")

        return row[0]


# GET ALL REPORTS
# Optionally filter by live, replay or mock mode.
def get_reports(
        mode: str | None = None,
        db_path=DB_PATH
) -> list[dict]:

    with connection(db_path) as conn:

        if mode is None:

            rows = conn.execute("""
                SELECT payload
                FROM reports
                ORDER BY as_of DESC, report_id
            """).fetchall()

        else:

            rows = conn.execute("""
                SELECT payload
                FROM reports
                WHERE mode = ?
                ORDER BY as_of DESC, report_id
            """, (mode,)).fetchall()

    return [json.loads(row[0]) for row in rows]


# GET SINGLE REPORT
# Find a report using its unique ID.
def get_report(
        report_id: str,
        db_path=DB_PATH
) -> dict | None:

    with connection(db_path) as conn:

        row = conn.execute("""
            SELECT payload
            FROM reports
            WHERE report_id = ?
        """, (report_id,)).fetchone()

    return json.loads(row[0]) if row else None


# SAVE USER DECISION
# BUY represents a virtual investment only.
# The original decision cannot be overwritten.
def save_decision(
        report_id: str,
        choice: str,
        db_path=DB_PATH
) -> bool:

    if choice not in ("BUY", "MONITOR", "SKIP"):
        raise ValueError("Invalid decision")

    with connection(db_path) as conn:

        cursor = conn.execute("""
            INSERT INTO decisions (
                report_id, choice, decided_at
            )

            VALUES (?, ?, ?)

            ON CONFLICT(report_id) DO NOTHING

        """, (
            report_id,
            choice,
            datetime.now(timezone.utc).isoformat()
        ))

        return cursor.rowcount == 1


# GET USER DECISION
def get_decision(
        report_id: str,
        db_path=DB_PATH
) -> dict | None:

    with connection(db_path) as conn:

        row = conn.execute("""
            SELECT choice, decided_at
            FROM decisions
            WHERE report_id = ?
        """, (report_id,)).fetchone()

    return {
        "choice": row[0],
        "decided_at": row[1]
    } if row else None


# SAVE HISTORICAL OUTCOME
# Only permitted after the user has made a decision.
def save_outcome(
        report_id: str,
        outcome: dict,
        db_path=DB_PATH
) -> bool:

    with connection(db_path) as conn:

        row = conn.execute("""
            SELECT r.as_of
            FROM reports r
            JOIN decisions d USING (report_id)
            WHERE r.report_id = ?
        """, (report_id,)).fetchone()

        if row is None:
            raise ValueError(
                "Save a decision before revealing the outcome"
            )

        # Outcome must happen after the report cutoff.
        if utc_timestamp(outcome["as_of"]) <= row[0]:
            raise ValueError(
                "Outcome must be after the report cutoff"
            )

        cursor = conn.execute("""
            INSERT INTO outcomes (report_id, payload)

            VALUES (?, ?)

            ON CONFLICT(report_id) DO NOTHING

        """, (
            report_id,
            json.dumps(outcome, allow_nan=False)
        ))

        return cursor.rowcount == 1


# GET HISTORICAL OUTCOME
# Only returns an outcome if a decision exists.
def get_outcome(
        report_id: str,
        db_path=DB_PATH
) -> dict | None:

    with connection(db_path) as conn:

        row = conn.execute("""
            SELECT o.payload
            FROM outcomes o
            JOIN decisions d USING (report_id)
            WHERE o.report_id = ?
        """, (report_id,)).fetchone()

    return json.loads(row[0]) if row else None





# Find an existing report before running another analysis.
def find_report_id(
        mode: str,
        ticker: str,
        event_key: str,
        db_path=DB_PATH
) -> str | None:

    with connection(db_path) as conn:

        row = conn.execute("""
            SELECT report_id FROM reports
            WHERE mode = ?
            AND ticker = ?
            AND event_key = ?
        """, (mode, ticker, event_key)).fetchone()

    return row[0] if row else None