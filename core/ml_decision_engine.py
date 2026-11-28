
"""Research-only AI decision layer. Never executes trades."""

from math import isfinite

from configs import trading as cfg
from ml_engine.features import timestamp
from ml_engine.targets import HORIZONS


HIGH_SCORE = 70
MIN_MARGIN = 15
RECOVERY_MAX_DOWNSIDE = 60

PROFIT_EXIT = (
    "Profit protection: confirmed trailing stop breach"
)


def evaluate(signal, forecast_mode, *, pnl=None, held=0):

    baseline = signal["action"]

    if baseline not in {"BUY", "HOLD", "SELL"}:
        raise ValueError("Unknown baseline action")

    if forecast_mode not in {
        "market-only", "event-only", "combined"
    }:
        raise ValueError("Unknown forecast mode")

    result = {
        "baseline_action": baseline,
        "action": baseline,
        "changed": False,
        "forecast_mode": forecast_mode,
        "status": "unavailable",
        "reason": "Missing or invalid ML forecasts",
        "downside_horizons": [],
        "upside_horizons": [],
        "conflicting_horizons": []
    }

    # 1. Validate forecast availability and quality.
    try:
        cutoff = timestamp(signal["as_of"])
        scores = signal["ml_shadow"]

        for h in HORIZONS:

            s = scores[str(h)]

            if timestamp(s["trained_label_end"]) >= cutoff:
                return result

            if s["move_threshold_pct"] != HORIZONS[h]:
                return result

            if not all(
                type(s[k]) in (int, float)
                and isfinite(s[k])
                and 0 <= s[k] <= 100
                for k in ("upside_score", "downside_score")
            ):
                return result

    except (KeyError, ValueError, TypeError, AttributeError):
        return result

    # 2. Evaluate direction within each horizon.
    up, down, conflict = [], [], []

    for h in HORIZONS:

        u = scores[str(h)]["upside_score"]
        d = scores[str(h)]["downside_score"]

        if u >= HIGH_SCORE and d >= HIGH_SCORE:
            conflict.append(h)

        if u >= HIGH_SCORE and u - d >= MIN_MARGIN:
            up.append(h)

        if d >= HIGH_SCORE and d - u >= MIN_MARGIN:
            down.append(h)

    result.update(
        status="evaluated",
        reason="No strong reason to change baseline",
        upside_horizons=up,
        downside_horizons=down,
        conflicting_horizons=conflict
    )

    # 3. Identify downside and recovery conditions.
    short_risk = 3 in down and 10 in down

    persistent_risk = (
        short_risk
        and 20 in down
        and 60 in down
    )

    recovery = (
        len(set(up) & {10, 20, 60}) >= 2
        and all(
            scores[str(h)]["downside_score"]
            < RECOVERY_MAX_DOWNSIDE
            for h in (3, 10)
        )
    )

    # 4. Check independent news evidence.
    protection = signal.get("profit_protection") or {}
    news = signal.get("news_context") or {}

    adverse = bool(protection.get("fresh_negative_news"))

    if news:

        try:
            risk = news["risk_score"]
            impact = news["economic_impact_score"]

            valid = (
                timestamp(news["as_of"]) <= cutoff
                and type(risk) in (int, float)
                and 0 <= risk <= 100
                and type(impact) in (int, float)
                and -100 <= impact <= 100
                and news.get("assessment") in {
                    "INVESTIGATE", "MONITOR", "SKIP"
                }
            )

            adverse |= (
                not valid
                or risk >= 70
                or impact <= -30
            )

        except (KeyError, ValueError, TypeError, AttributeError):
            adverse = True

    result["news_context"] = (
        "adverse_or_invalid" if adverse
        else "non_adverse" if news
        else "unknown"
    )

    # 5. Review SELL decisions.
    # Never override emergency or fundamental exits.
    if baseline == "SELL":

        if (
            signal.get("reason") == PROFIT_EXIT
            and protection.get("triggered") is True
            and held >= cfg.MIN_HOLD_SESSIONS
            and recovery
            and not adverse
        ):

            result.update(
                action="HOLD",
                reason="Recovery candidate after trailing stop breach"
            )

        else:
            result["reason"] = (
                "Exit retained; no eligible recovery override"
            )

    # 6. Review BUY decisions.
    elif baseline == "BUY" and short_risk:

        result.update(
            action="HOLD",
            reason="Strong short-term downside; defer entry"
        )

    # 7. Review existing positions.
    elif (
        baseline == "HOLD"
        and pnl is not None
        and isfinite(pnl)
        and pnl <= cfg.TECHNICAL_LOSS_PCT
        and held >= cfg.MIN_HOLD_SESSIONS
        and persistent_risk
    ):

        result.update(
            action="SELL",
            reason="Loss with strong downside across all horizons"
        )

    result["changed"] = result["action"] != baseline

    return result


def annotate_decisions(replay):

    """Review historical decisions without changing executions."""

    import exchange_calendars as xc

    cal = xc.get_calendar("XETR")
    mode = replay["ml_shadow"]["forecast_mode"]

    counts = {
        "reviewed": 0,
        "evaluated": 0,
        "changed": 0,
        "transitions": {}
    }

    for group in ("trades", "top_trades"):

        for trade in replay[group]:

            for signal in trade["signals"]:

                held, pnl = 0, None

                # Never use the future execution price at BUY.
                if (
                    signal["action"] != "BUY"
                    and trade.get("entry_date")
                    and signal.get("date")
                    and signal["date"] >= trade["entry_date"]
                ):

                    held = len(
                        cal.sessions_in_range(
                            trade["entry_date"],
                            signal["date"]
                        )
                    ) - 1

                    pnl = (
                        signal["price"] / trade["entry_price"] - 1
                    ) * 100

                result = evaluate(
                    signal,
                    mode,
                    pnl=pnl,
                    held=held
                )

                signal["ai_decision"] = result

                # Top trades are copies; avoid double-counting.
                if group != "trades":
                    continue

                counts["reviewed"] += 1

                counts["evaluated"] += int(
                    result["status"] == "evaluated"
                )

                counts["changed"] += int(result["changed"])

                key = (
                    f"{result['baseline_action']} "
                    f"-> {result['action']}"
                )

                counts["transitions"][key] = (
                    counts["transitions"].get(key, 0) + 1
                )

    replay["ai_decision"] = {
        **counts,
        "research_only": True,
        "executions_changed": False
    }

    return replay
