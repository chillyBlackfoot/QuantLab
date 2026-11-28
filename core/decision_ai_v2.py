"""Research-only, independent multi-source decisions for QuantLab V2."""
import argparse
import csv
import json
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path

SOURCES = ("market", "news", "combined")
HORIZONS = (3, 10, 20, 60)
HORIZON_WEIGHTS = {3: .10, 10: .20, 20: .30, 60: .40}
DIRECTION_WEIGHTS = {"future_return_pct": .55,
                     "future_relative_return_pp": .25,
                     "profitable_event": .20}
COLUMNS = {"future_return_pct": "expected_return_pct",
           "future_relative_return_pp": "expected_relative_return_pp",
           "profitable_event": "profit_probability",
           "future_max_loss_pct": "expected_max_loss_pct",
           "future_recovery_pct": "expected_recovery_pct",
           "upside_event": "upside_probability",
           "downside_event": "downside_probability"}
# Fixed research-policy parameters, not fitted to the historical test set.
MIN_SKILL = .02
MIN_EVIDENCE = .08
ACTION_THRESHOLD = .35
CONFLICT_RATIO = .65
SHORT_LOSS_LIMITS = {3: 5, 10: 8}
# Absolute + relative uplift guards prevent tiny rare-event changes from
# being mistaken for strong actionable signals. Research settings, not tuned.
MIN_EVENT_UPLIFT = .05
MIN_EVENT_RELATIVE_UPLIFT = .50
EVENT_SCALE_FLOOR = .10
EVENT_HORIZON_SCALE = {3: .70, 10: .85, 20: 1.0, 60: 1.0}


def event_base_rate(row, target):
    rate = number(row.get(COLUMNS[target] + "_base_rate"))
    return rate if rate is not None and 0 < rate < 1 else None


def event_evidence(h, target, item, row):
    """Only elevated event probabilities provide directional evidence.

    Lower upside probability is NOT a SELL; lower downside is NOT a BUY.
    Upside and downside are distinct, non-exclusive path events, not terminal returns.
    """
    base = event_base_rate(row, target)
    if item is None or base is None:
        return None
    value, skill, error = item
    uplift = value - base
    if uplift < MIN_EVENT_UPLIFT or uplift / base < MIN_EVENT_RELATIVE_UPLIFT:
        return None
    strength = (clip(uplift / max(EVENT_SCALE_FLOOR, base), 0, 1)
                * min(1.0, skill / .10) * EVENT_HORIZON_SCALE[h])
    return {"horizon": h, "target": target, "value": value,
            "base_rate": base, "uplift_pp": 100 * uplift,
            "validation_skill": skill, "validation_error": error,
            "strength": strength,
            "contribution": strength if target == "upside_event" else -strength}


def event_candidate(items):
    # Overlapping horizons are correlated. Never add probabilities or
    # strengths. A single short horizon is a watch/risk flag, not a trade.
    if not items:
        return None
    eligible = [x for x in items if x["horizon"] >= 20]
    short = [x for x in items if x["horizon"] < 20]
    if len(short) >= 2 and all(x["strength"] >= ACTION_THRESHOLD for x in short):
        eligible += short
    return max(eligible, key=lambda x: x["strength"], default=None)



def stamp(value):
    result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Timezone-aware timestamp required")
    return result.astimezone(timezone.utc)


def number(value):
    try:
        if isinstance(value, bool):
            return None
        value = float(value)
        return value if isfinite(value) else None
    except (ValueError, TypeError):
        return None


def clip(value, lo=-1, hi=1):
    return min(hi, max(lo, value))


def load_quality(path):
    result = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            source = row["model_group"]
            if source not in SOURCES:
                continue
            if row["selected"].lower() != "true":
                continue
            key = (source, int(row["horizon"]), row["target"])
            if key in result:
                raise ValueError(f"Duplicate selected model: {key}")
            result[key] = (number(row["validation_skill"]),
                           number(row["validation_error"]), row["algorithm"])
    return result


def load_forecasts(path, *, require_base_rates=False):
    result = {}
    bases = set()
    event_rates = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            source = row["model_group"]
            if source not in SOURCES:
                continue  # market_control is never decision-eligible.
            if row["decision_eligible"].lower() != "true":
                continue
            at = stamp(row["as_of"])
            horizon = int(row["horizon"])
            if horizon not in HORIZONS or stamp(row["trained_label_end"]) >= at:
                raise ValueError("Invalid or future-trained forecast")
            bases.add(row["price_basis"])
            if not bases <= {"raw", "adjusted"} or len(bases) > 1:
                raise ValueError("Mixed or invalid price basis")
            for target in ("upside_event", "downside_event", "profitable_event"):
                base = event_base_rate(row, target)
                if base is None:
                    if require_base_rates:
                        raise ValueError(f"Missing or invalid {COLUMNS[target]}_base_rate for {source}/{horizon}d; export base rates during training")
                    continue
                rate_key = (source, horizon, target)
                previous = event_rates.setdefault(rate_key, base)
                if abs(previous - base) > 1e-9:
                    raise ValueError(f"Inconsistent training base rate: {rate_key}")
            key = (row["ticker"], at)
            source_rows = result.setdefault(key, {}).setdefault(source, {})
            if horizon in source_rows:
                raise ValueError(f"Duplicate forecast: {key}/{source}/{horizon}")
            source_rows[horizon] = row
    return result


def qualified(source, horizon, target, row, quality):
    column = COLUMNS[target]
    value = number(row.get(column))
    skill, error, algorithm = quality.get((source, horizon, target), (None, None, None))
    if value is None or skill is None or skill <= 0 or error is None or error <= 0:
        return None
    # Prevent accidentally pairing forecasts with another training run.
    observed_skill = number(row.get(column + "_skill"))
    if (observed_skill is None or abs(observed_skill - skill) > 1e-8
            or row.get(column + "_algorithm") != algorithm):
        return None
    if target.endswith("_event") and not 0 <= value <= 1:
        return None
    if target == "future_max_loss_pct" and not 0 <= value <= 100:
        return None
    if target == "future_recovery_pct" and value < 0:
        return None
    return value, skill, error


def assess_source(source, rows, quality):
    if not rows:
        return {"signal": "UNAVAILABLE", "status": "unavailable", "strength": 0.0,
                "forecasts": {},
                "reason": "No forecast at this cutoff", "evidence": [],
                "long_direction": 0.0, "long_evidence_weight": 0.0,
                "evidence_weight": 0.0, "opportunity_flags": [],
                "risk_flags": [], "recovery_flags": [], "direction_label": "UNAVAILABLE",
                "decision_channel": None, "event_evidence": [], "event_conflict": False,
                "event_status": "unavailable"}
    score = evidence_weight = long_score = long_weight = 0.0
    evidence, risk, recovery, opportunity = [], [], [], []
    event_items = {"upside_event": [], "downside_event": []}
    absolute_score = absolute_weight = 0.0
    eligible_event_models = 0
    snapshots = {}
    for h in HORIZONS:
        row = rows.get(h, {})
        q = {target: qualified(source, h, target, row, quality)
             for target in COLUMNS}
        if row:
            snapshots[str(h)] = {COLUMNS[t]: {"value": number(row.get(COLUMNS[t])),
                "validation_skill": number(row.get(COLUMNS[t] + "_skill")),
                "eligible": q[t] is not None,
                **({"base_rate": event_base_rate(row, t),
                    "uplift_pp": (100 * (number(row.get(COLUMNS[t])) - event_base_rate(row, t))
                                  if event_base_rate(row, t) is not None and number(row.get(COLUMNS[t])) is not None
                                  else None)} if t.endswith("_event") else {})} for t in COLUMNS}
        for target, tw in DIRECTION_WEIGHTS.items():
            item = q[target]
            if item is None:
                continue
            value, skill, error = item
            if target == "profitable_event":
                # Absolute chance of profit and deviation from prevalence must
                # agree; a high probability alone can be ordinary in a bull market.
                base = event_base_rate(row, target)
                base = .5 if base is None else base  # legacy CSV compatibility
                absolute = clip((value - .5) / .15)
                relative = clip((value - base) / .15)
                direction = (min(absolute, relative) if absolute > 0 and relative > 0
                             else max(absolute, relative) if absolute < 0 and relative < 0
                             else 0.0)
            else:
                direction = clip(value / error)
            w = HORIZON_WEIGHTS[h] * tw * min(1.0, skill / .10)
            score += w * direction
            evidence_weight += w
            if target != "future_relative_return_pp":
                absolute_score += w * direction
                absolute_weight += w
            if h >= 20:
                long_score += w * direction
                long_weight += w
            evidence.append({"horizon": h, "target": target, "value": value,
                             "validation_skill": skill, "validation_error": error,
                             "contribution": w * direction})
        # Independent event channel: keep only well-qualified uplift.
        down = q["downside_event"]
        for target in event_items:
            item = q[target]
            eligible_item = item if item and item[1] >= MIN_SKILL else None
            if eligible_item and event_base_rate(row, target) is not None:
                eligible_event_models += 1
            ev = event_evidence(h, target, eligible_item, row)
            if ev is not None:
                event_items[target].append(ev)
                if target == "upside_event":
                    opportunity.append(f"{h}d upside {ev['value']:.0%} vs base {ev['base_rate']:.0%}")
                elif h in SHORT_LOSS_LIMITS and ev["strength"] >= ACTION_THRESHOLD:
                    risk.append(f"{h}d downside {ev['value']:.0%} vs base {ev['base_rate']:.0%}")
        loss = q["future_max_loss_pct"]
        if h in SHORT_LOSS_LIMITS:
            if down and down[1] >= MIN_SKILL and down[0] >= .65:
                risk.append(f"{h}d downside model probability {down[0]:.0%}")
            if loss and loss[1] >= MIN_SKILL and loss[0] >= SHORT_LOSS_LIMITS[h]:
                risk.append(f"{h}d expected maximum entry loss {loss[0]:.1f}%")
        ret, rec = q["future_return_pct"], q["future_recovery_pct"]
        if h >= 20 and ret and rec and loss and min(ret[1], rec[1], loss[1]) >= MIN_SKILL and ret[0] > 0 and 0 < loss[0] < 100:
            if rec[0] >= 100 * loss[0] / (100 - loss[0]):
                recovery.append(f"{h}d positive end return with recovery potential")

    # Core direction channel: small positive skills contribute softly.
    # Skill is an error reduction, NOT a probability of correctness.
    direction = score / evidence_weight if evidence_weight else 0.0
    strength = direction * min(1.0, evidence_weight / .25)
    long_direction = long_score / long_weight if long_weight else 0.0
    candidates = []
    if evidence_weight >= MIN_EVIDENCE and absolute_weight and absolute_score * strength > 0:
        if abs(strength) >= ACTION_THRESHOLD:
            candidates.append(("direction", strength, long_direction, long_weight))

    # A separate path-event route can act even without qualified return models.
    # Strong short events need another short horizon; a single 20/60d event
    # may be actionable. Do not sum correlated channels or overlapping horizons.
    for target, sign in (("upside_event", 1), ("downside_event", -1)):
        candidate = event_candidate(event_items[target])
        if candidate and candidate["strength"] >= ACTION_THRESHOLD:
            h = candidate["horizon"]
            long_support = h >= 20
            candidates.append((target, sign * candidate["strength"],
                               sign * candidate["strength"] if long_support else 0.0,
                               HORIZON_WEIGHTS[h] * min(1, candidate["validation_skill"] / .10)
                               if long_support else 0.0))

    event_conflict = False
    channel = None
    status = "evaluated" if evidence_weight >= MIN_EVIDENCE else "insufficient_quality"
    signal = "HOLD"
    reason = ("Weak or conflicting directional forecasts" if status == "evaluated"
              else "Insufficient validation-qualified directional evidence")
    if candidates:
        channel, strongest, ld, lw = max(candidates, key=lambda x: abs(x[1]))
        opposing = [c for c in candidates if c[1] * strongest < 0]
        if any(abs(c[1]) >= CONFLICT_RATIO * abs(strongest) for c in opposing):
            event_conflict = True
            status = "conflict"
            reason = "Material disagreement between direction and/or path-event signals"
            strength = 0.0
            channel = None
        else:
            strength = strongest
            if channel != "direction":
                # Retain long-term protection independently of a short event.
                if lw > long_weight or long_weight < MIN_EVIDENCE:
                    long_direction, long_weight = ld, lw
            signal = "BUY" if strength > 0 else "SELL"
            status = "evaluated"
            reason = ("Strong relative upside-event signal (not a terminal-return prediction)"
                      if channel == "upside_event" else
                      "Strong relative downside-event signal (not a terminal-return prediction)"
                      if channel == "downside_event" else
                      "Positive validation-qualified forecasts" if signal == "BUY" else
                      "Negative validation-qualified forecasts")

    # Report weak event direction as context, not as an actionable vote.
    context_strength = strength
    if signal == "HOLD" and not event_conflict:
        up_strength = max((e["strength"] for e in event_items["upside_event"]), default=0.0)
        down_strength = max((e["strength"] for e in event_items["downside_event"]), default=0.0)
        event_context = up_strength - down_strength
        if abs(event_context) > abs(context_strength):
            context_strength = event_context
    label = ("CONFLICT" if event_conflict else
             "STRONGLY_POSITIVE" if signal == "BUY" else
             "STRONGLY_NEGATIVE" if signal == "SELL" else
             "WEAK_POSITIVE" if context_strength > 1e-8 else
             "WEAK_NEGATIVE" if context_strength < -1e-8 else
             "NEUTRAL" if status == "evaluated" else "INSUFFICIENT_EVIDENCE")
    return {"signal": signal, "status": status, "direction_label": label,
            "decision_channel": channel, "event_conflict": event_conflict,
            "event_evidence": event_items["upside_event"] + event_items["downside_event"],
            "event_status": ("elevated" if any(event_items.values()) else
                             "no_elevated_event" if eligible_event_models else "insufficient_quality_or_base_rate"),
            "forecasts": snapshots, "strength": round(strength, 6),
            "long_direction": round(long_direction, 6),
            "long_evidence_weight": round(long_weight, 6),
            "evidence_weight": round(evidence_weight, 6), "reason": reason,
            "evidence": evidence, "risk_flags": risk, "recovery_flags": recovery,
            "opportunity_flags": opportunity}


def decide(ticker, as_of, forecasts, quality, *, in_position=None, enabled_sources=SOURCES):
    at = stamp(as_of)
    if not set(enabled_sources) <= set(SOURCES):
        raise ValueError("Unknown decision source")
    rows = forecasts.get((ticker, at), {})
    signals = {s: assess_source(s, rows.get(s, {}) if s in enabled_sources else {}, quality)
               for s in SOURCES}
    active = [s for s in SOURCES if signals[s]["signal"] in ("BUY", "SELL")]
    result = {"ticker": ticker, "as_of": at.isoformat(), "action": "HOLD",
              "decision_source": None, "primary_sources": [], "supporting_sources": [], "opposing_sources": [],
              "signals": signals, "research_only": True, "decision_channel": None,
              "context_supporting_sources": [], "context_opposing_sources": []}
    if not active:
        if any(signals[s].get("event_conflict") for s in SOURCES):
            return {**result, "decision_source": "conflict", "reason": "Conflicting qualified signals within a source"}
        return {**result, "reason": "No sufficiently strong validation-qualified signal"}
    winner = max(active, key=lambda s: abs(signals[s]["strength"]))
    proposed = signals[winner]["signal"]
    supporters = [s for s in active if s != winner and signals[s]["signal"] == proposed]
    opponents = [s for s in active if signals[s]["signal"] != proposed]
    primary = [s for s in active if signals[s]["signal"] == proposed
               and abs(signals[s]["strength"] - signals[winner]["strength"]) < 1e-6]
    result.update(decision_source="+".join(primary), primary_sources=primary,
                  supporting_sources=[s for s in supporters if s not in primary],
                  opposing_sources=opponents,
                  decision_channel=signals[winner]["decision_channel"],
                  context_supporting_sources=[s for s in SOURCES if s not in active and signals[s]["direction_label"] == ("WEAK_POSITIVE" if proposed == "BUY" else "WEAK_NEGATIVE")],
                  context_opposing_sources=[s for s in SOURCES if s not in active and signals[s]["direction_label"] == ("WEAK_NEGATIVE" if proposed == "BUY" else "WEAK_POSITIVE")])
    # Do not add correlated Market, News and Combined scores together.
    if any(abs(signals[s]["strength"]) >= CONFLICT_RATIO * abs(signals[winner]["strength"])
           for s in opponents) or any(signals[s].get("event_conflict") for s in SOURCES):
        return {**result, "decision_source": "conflict",
                "reason": "Material disagreement between model sources"}
    if proposed == "BUY":
        risk_sources = [s for s in SOURCES if signals[s]["risk_flags"]]
        if in_position is True:
            return {**result, "reason": "Positive thesis; retain existing position"}
        if risk_sources:
            return {**result, "risk_sources": risk_sources,
                    "reason": "Positive thesis but material short-term risk; defer entry"}
    if proposed == "SELL" and in_position is True:
        if (signals[winner]["long_evidence_weight"] < MIN_EVIDENCE
                and not signals[winner]["risk_flags"]):
            return {**result, "reason": "Short-term weakness without qualified long-term deterioration or material risk"}
        # A temporary decline alone must not force a sale when the long thesis is positive.
        recovery_sources = [s for s in SOURCES
                            if signals[s]["long_evidence_weight"] >= MIN_EVIDENCE
                            and signals[s]["long_direction"] >= ACTION_THRESHOLD
                            and signals[s]["recovery_flags"]]
        if recovery_sources and signals[winner]["long_direction"] > -ACTION_THRESHOLD:
            return {**result, "recovery_sources": recovery_sources,
                    "reason": "Short-term weakness; validated long-term recovery evidence"}
    return {**result, "action": proposed,
            "reason": f"{result['decision_source']} provides strongest qualified {proposed} signal"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", default="data/ml/v2-temporal", help="Training output directory")
    parser.add_argument("--forecasts")
    parser.add_argument("--models")
    parser.add_argument("--ticker")
    parser.add_argument("--as-of", help="Exact timezone-aware daily forecast cutoff")
    parser.add_argument("--output")
    parser.add_argument("--legacy-no-base-rates", action="store_true",
                        help="Allow old CSV exports without base rates; disables relative event signals for those rows")
    args = parser.parse_args()
    root = Path(args.run_dir)
    forecasts = load_forecasts(args.forecasts or root / "forecasts.csv",
                               require_base_rates=not args.legacy_no_base_rates)
    quality = load_quality(args.models or root / "selected_models.csv")
    if not forecasts or not quality:
        raise ValueError("No usable forecasts or selected models")
    at = stamp(args.as_of) if args.as_of else max(key[1] for key in forecasts)
    from configs.market import WATCHLIST
    tickers = [args.ticker] if args.ticker else list(WATCHLIST)
    results = [decide(t, at, forecasts, quality) for t in tickers]
    output = Path(args.output or root / "decisions.latest.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2, allow_nan=False), encoding="utf-8")
    for r in results:
        labels = " | ".join(f"{s}: {r['signals'][s]['signal']} ({r['signals'][s]['direction_label']}/{r['signals'][s]['status']})" for s in SOURCES)
        print(f"{r['ticker']:10} | {labels} | {r['action']} | {r['decision_source'] or '-'}")
    from collections import Counter
    print("Actions:", dict(Counter(r["action"] for r in results)))
    for source in SOURCES:
        print(f"{source} status:", dict(Counter(r["signals"][source]["status"] for r in results)))
    print(f"Saved {output}")


if __name__ == "__main__":
    main()
