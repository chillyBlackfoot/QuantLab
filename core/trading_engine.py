from datetime import datetime, timezone
from uuid import uuid4
import json
import sqlite3

from configs import trading as cfg

from core.database import (
    DB_PATH,
    connection,
    utc_timestamp
)


# Initialize additional trading tables.
def init_trading(db_path=DB_PATH):

    with connection(db_path) as conn:

        conn.executescript("""

            CREATE TABLE IF NOT EXISTS trades (
                trade_id TEXT PRIMARY KEY,
                mode TEXT NOT NULL,
                ticker TEXT NOT NULL,
                state TEXT NOT NULL,

                buy_at TEXT NOT NULL,
                buy_session TEXT NOT NULL,
                entry_price REAL,
                entry_benchmark REAL,

                sell_at TEXT,
                sell_session TEXT,
                exit_price REAL,
                exit_benchmark REAL,

                mark_price REAL,
                mark_benchmark REAL,
                mark_at TEXT,

                bad_streak INTEGER NOT NULL DEFAULT 0,
                last_review TEXT,

                entry_thesis TEXT NOT NULL
            );

            CREATE UNIQUE INDEX IF NOT EXISTS one_active_trade
            ON trades(mode, ticker)
            WHERE state != 'CLOSED';

            CREATE TABLE IF NOT EXISTS trading_signals (
                mode TEXT NOT NULL,
                ticker TEXT NOT NULL,
                session TEXT NOT NULL,
                signal_at TEXT NOT NULL,

                action TEXT NOT NULL,
                reason TEXT NOT NULL,

                trade_id TEXT REFERENCES trades(trade_id),
                details TEXT NOT NULL,

                PRIMARY KEY(mode, ticker, session)
            );

        """)


# Retrieve the current active position.
def active_trade(conn, mode, ticker):

    conn.row_factory = sqlite3.Row

    return conn.execute("""

        SELECT * FROM trades

        WHERE mode = ?
        AND ticker = ?
        AND state != 'CLOSED'

    """, (mode, ticker)).fetchone()


# Calculate percentage performance.
def return_pct(current, entry):

    return (current / entry - 1) * 100



def decide_signal(
        position,
        market,
        report,
        held,
        streak
):

    # Only use news after evidence validation.
    news = (
        report["news"]
        if report and
        report["assessment"] != "INSUFFICIENT_EVIDENCE"
        else None
    )

    # -----------------------------------------
    # BUY LOGIC
    # -----------------------------------------

    if position is None:

        if (
            news
            and report["assessment"] == "INVESTIGATE"
            and news["business_outlook_score"] >= cfg.BUY_MIN_OUTLOOK
            and news["risk_score"] <= cfg.BUY_MAX_RISK
        ):

            return "BUY", "Positive investment thesis", 0

        return "HOLD", "No eligible entry", 0

    # Avoid multiple pending orders.
    if position["state"] != "OPEN":

        return "HOLD", "Awaiting simulated execution", 0

    # Current unrealized performance.
    pnl = return_pct(
        market["price"],
        position["entry_price"]
    )

    # -----------------------------------------
    # EMERGENCY EXIT
    # -----------------------------------------

    emergency = (
        news
        and news["risk_score"] >= cfg.EMERGENCY_RISK
        and (
            news["business_outlook_score"] <= cfg.EMERGENCY_OUTLOOK
            or news["economic_impact_score"] <= cfg.EMERGENCY_IMPACT
        )
    )

    if emergency:

        return (
            "SELL",
            "Severe deterioration of investment thesis",
            0
        )

    # Optional hard stop.
    if (
        cfg.HARD_STOP_PCT is not None
        and pnl <= -cfg.HARD_STOP_PCT
    ):

        return "SELL", "Optional hard stop reached", 0

    # -----------------------------------------
    # TECHNICAL DETERIORATION
    # -----------------------------------------

    ma20 = market.get("moving_average_short")
    ma50 = market.get("moving_average_medium")

    r20 = market.get("return_20d_pct")
    r60 = market.get("return_60d_pct")

    technical = (
        all(v is not None for v in (ma20, ma50, r20, r60))
        and pnl <= cfg.TECHNICAL_LOSS_PCT
        and market["price"] < ma50
        and ma20 < ma50
        and r20 <= cfg.TREND_20_LIMIT
        and r60 < 0
    )

    # -----------------------------------------
    # FUNDAMENTAL DETERIORATION
    # -----------------------------------------

    # Retrieve the original investment thesis.
    original = json.loads(
        position["entry_thesis"]
    )["business_outlook_score"]

    fundamental = (
        news
        and news["economic_impact_score"] <= cfg.THESIS_MAX_IMPACT
        and (
            news["business_outlook_score"] <= cfg.THESIS_MIN_OUTLOOK
            or (
                original - news["business_outlook_score"]
                >= cfg.THESIS_DROP_POINTS

                and news["business_outlook_score"]
                <= cfg.THESIS_WEAK_OUTLOOK
            )
        )
    )

    # Count consecutive negative daily assessments.
    streak = streak + 1 if technical or fundamental else 0

    # -----------------------------------------
    # CONFIRMED SELL
    # -----------------------------------------

    if (
        held >= cfg.MIN_HOLD_SESSIONS
        and streak >= cfg.SELL_CONFIRM_SESSIONS
    ):

        return (
            "SELL",
            "Persistent technical or fundamental deterioration",
            streak
        )

    # -----------------------------------------
    # HOLD
    # -----------------------------------------

    return (
        "HOLD",
        "Waiting for confirmation" if streak else "No confirmed exit",
        streak
    )


# Execute pending orders and update position performance.
def advance_trade(
        mode,
        stock,
        benchmark,
        db_path=DB_PATH
):

    with connection(db_path) as conn:

        conn.execute("BEGIN IMMEDIATE")

        p = active_trade(conn, mode, stock.ticker)

        if p is None:
            return

        sid = p["trade_id"]

        day = (
            p["buy_session"]
            if p["state"] == "PENDING_BUY"
            else p["sell_session"]
        )

        # Execute at the scheduled trading session.
        if p["state"] in ("PENDING_BUY", "PENDING_SELL"):

            a = next(
                (
                    b for b in stock.bars
                    if b.trading_date.isoformat() == day
                ),
                None
            )

            b = next(
                (
                    bar for bar in benchmark.bars
                    if bar.trading_date.isoformat() == day
                ),
                None
            )

            if (
                a is not None
                and b is not None
                and a.open > 0
                and b.open > 0
            ):

                # Execute virtual BUY.
                if p["state"] == "PENDING_BUY":

                    conn.execute("""

                        UPDATE trades

                        SET state = 'OPEN',
                            entry_price = ?,
                            entry_benchmark = ?

                        WHERE trade_id = ?

                    """, (a.open, b.open, sid))

                # Execute virtual SELL.
                else:

                    conn.execute("""

                        UPDATE trades

                        SET state = 'CLOSED',
                            exit_price = ?,
                            exit_benchmark = ?

                        WHERE trade_id = ?

                    """, (a.open, b.open, sid))

                    return

        # Update current market value of open positions.
        stamp = utc_timestamp(
            stock.target.end.isoformat()
        )

        conn.execute("""

            UPDATE trades

            SET mark_price = ?,
                mark_benchmark = ?,
                mark_at = ?

            WHERE trade_id = ?
            AND state IN ('OPEN', 'PENDING_SELL')
            AND (mark_at IS NULL OR mark_at < ?)

        """, (
            stock.bars[-1].close,
            benchmark.bars[-1].close,
            stamp,
            sid,
            stamp
        ))

# Evaluate and store one trading signal per session.
def review_session(
        mode,
        ticker,
        session,
        signal_at,
        market,
        report,
        cal,
        db_path=DB_PATH
):

    day = session.date().isoformat()

    with connection(db_path) as conn:

        conn.execute("BEGIN IMMEDIATE")

        # Prevent multiple reviews during the same day.
        existing = conn.execute("""

            SELECT 1 FROM trading_signals

            WHERE mode = ?
            AND ticker = ?
            AND session = ?

        """, (mode, ticker, day)).fetchone()

        if existing:
            return

        p = active_trade(conn, mode, ticker)

        held = 0
        streak = 0

        if p and p["state"] == "OPEN":

            # Count trading sessions since entry.
            held = len(
                cal.sessions_in_range(
                    p["buy_session"],
                    session
                )
            ) - 1

            # Only consecutive trading days count.
            previous = cal.previous_session(
                session
            ).date().isoformat()

            if p["last_review"] == previous:

                streak = p["bad_streak"]

        # Calculate the new trading decision.
        action, reason, streak = decide_signal(
            p,
            market,
            report,
            held,
            streak
        )

        trade_id = p["trade_id"] if p else None

        next_day = cal.next_session(
            session
        ).date().isoformat()

        # Create a new pending position.
        if action == "BUY":

            trade_id = str(uuid4())

            conn.execute("""

                INSERT INTO trades (
                    trade_id,
                    mode,
                    ticker,
                    state,
                    buy_at,
                    buy_session,
                    entry_thesis
                )

                VALUES (?, ?, ?, 'PENDING_BUY', ?, ?, ?)

            """, (
                trade_id,
                mode,
                ticker,
                signal_at,
                next_day,
                json.dumps(
                    report["news"],
                    allow_nan=False
                )
            ))

        # Schedule the position's exit.
        elif action == "SELL":

            conn.execute("""

                UPDATE trades

                SET state = 'PENDING_SELL',
                    sell_at = ?,
                    sell_session = ?

                WHERE trade_id = ?

            """, (
                signal_at,
                next_day,
                trade_id
            ))

        # Preserve confirmation history.
        elif p and p["state"] == "OPEN":

            conn.execute("""

                UPDATE trades

                SET bad_streak = ?,
                    last_review = ?

                WHERE trade_id = ?

            """, (
                streak,
                day,
                trade_id
            ))

        # Preserve complete decision evidence.
        details = json.dumps({
            "market": market,
            "report": report,
            "held_sessions": held,
            "bad_streak": streak
        }, allow_nan=False)

        # Save the signal independently of event reports.
        conn.execute("""

            INSERT INTO trading_signals

            VALUES (?, ?, ?, ?, ?, ?, ?, ?)

        """, (
            mode,
            ticker,
            day,
            signal_at,
            action,
            reason,
            trade_id,
            details
        ))

        return action, reason


# Retrieve trades and calculate performance.
def get_trades(mode="live", db_path=DB_PATH):

    with connection(db_path) as conn:

        conn.row_factory = sqlite3.Row

        rows = conn.execute("""

            SELECT * FROM trades

            WHERE mode = ?

            ORDER BY buy_at DESC

        """, (mode,)).fetchall()

    result = []

    for row in rows:

        trade = dict(row)

        closed = trade["state"] == "CLOSED"

        price = (
            trade["exit_price"]
            if closed
            else trade["mark_price"]
        )

        benchmark = (
            trade["exit_benchmark"]
            if closed
            else trade["mark_benchmark"]
        )

        entry = trade["entry_price"]

        # Stock performance.
        trade["return_pct"] = (
            round(return_pct(price, entry), 2)
            if price and entry
            else None
        )

        # Benchmark performance.
        trade["benchmark_return_pct"] = (
            round(
                return_pct(
                    benchmark,
                    trade["entry_benchmark"]
                ),
                2
            )
            if benchmark and trade["entry_benchmark"]
            else None
        )

        # Relative performance against the DAX.
        trade["relative_return_pp"] = (
            round(
                trade["return_pct"]
                - trade["benchmark_return_pct"],
                2
            )
            if (
                trade["return_pct"] is not None
                and trade["benchmark_return_pct"] is not None
            )
            else None
        )

        result.append(trade)

    return result


# Retrieve historical trading signals.
def get_signals(mode="live", db_path=DB_PATH):

    with connection(db_path) as conn:

        conn.row_factory = sqlite3.Row

        rows = conn.execute("""

            SELECT * FROM trading_signals

            WHERE mode = ?

            ORDER BY signal_at DESC

        """, (mode,)).fetchall()

    return [
        {
            **dict(row),
            "details": json.loads(row["details"])
        }
        for row in rows
    ]

# Connect the trading strategy to the existing worker.
def process_trading_snapshot(
        mode,
        stock,
        benchmark,
        market,
        event_id,
        news_analyzer,
        db_path=DB_PATH
):

    from zoneinfo import ZoneInfo

    from core.decision_engine import build_report
    from core.news_contract import validate_news

    from demo.mock_news import mock_news_assessment
    from market_engine.live_data import calendar

    # Require aligned market data.
    if stock.target != benchmark.target:

        raise ValueError("Mismatched market cutoffs")

    if market.get("data_status") not in ("ok", "partial"):

        return

    # Update existing positions on every scan.
    advance_trade(
        mode,
        stock,
        benchmark,
        db_path
    )

    now = datetime.now(timezone.utc)

    session = stock.target.session
    day = session.date().isoformat()

    berlin = ZoneInfo("Europe/Berlin")

    # Only generate daily decisions from completed sessions.
    if (
        not stock.target.complete
        or now.astimezone(berlin).date() != session.date()
    ):

        return

    with connection(db_path) as conn:

        # Avoid repeated analysis.
        existing = conn.execute("""

            SELECT 1 FROM trading_signals

            WHERE mode = ?
            AND ticker = ?
            AND session = ?

        """, (mode, stock.ticker, day)).fetchone()

        if existing:
            return

        p = active_trade(
            conn,
            mode,
            stock.ticker
        )

        cal = calendar()

        # Continue monitoring recent events.
        previous_session = cal.session_offset(
            session,
            -cfg.FOLLOW_UP_SESSIONS
        )

        since = utc_timestamp(
            cal.session_open(
                previous_session
            ).isoformat()
        )

        recent = conn.execute("""

            SELECT 1 FROM reports

            WHERE mode = ?
            AND ticker = ?
            AND as_of >= ?
            AND as_of <= ?

            LIMIT 1

        """, (
            mode,
            stock.ticker,
            since,
            utc_timestamp(now.isoformat())
        )).fetchone()

    report = None

    # Analyze all open positions and relevant opportunities.
    if (
        (p and p["state"] == "OPEN")
        or (
            not p and (
                event_id
                or market["triggered"]
                or recent
            )
        )
    ):

        cutoff = now.isoformat()

        if news_analyzer is not None:

            news = news_analyzer(
                stock.ticker,
                cutoff,
                event_id
            )

        elif mode == "mock":

            news = mock_news_assessment(
                stock.ticker,
                cutoff
            )

        else:

            news = None

        # Prevent invalid news from affecting decisions.
        if news is not None:

            try:

                if mode == "live":

                    validate_news(
                        news,
                        stock.ticker,
                        cutoff
                    )

                    if news.get("assessment_method") == "manual_demo_rubric":

                        raise ValueError(
                            "Manual scores are not live evidence"
                        )

            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError
            ):

                news = None

        if news is not None:

            report = build_report(
                market,
                news,
                as_of=cutoff,
                mode=mode
            )

    # Record actual decision generation time.
    generated = datetime.now(timezone.utc)

    if generated.astimezone(berlin).date() != session.date():

        return

    # Generate and persist BUY, HOLD or SELL.
    return review_session(
        mode,
        stock.ticker,
        session,
        utc_timestamp(generated.isoformat()),
        market,
        report,
        calendar(),
        db_path
    )