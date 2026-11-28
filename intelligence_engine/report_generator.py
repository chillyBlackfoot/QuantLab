"""Render an existing QuantLab decision as an auditable Markdown report.

No trading logic, network requests, LLM calls or database writes.
The caller must pass the trading signal for the SAME ticker and decision time.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite
from urllib.parse import urlsplit


def _timestamp(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.utcoffset() is None:
            return None
        return stamp.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _number(value):
    if type(value) in (int, float) and isfinite(value):
        return value
    return None


def _fmt(value, unit="", signed=False):
    value = _number(value)
    if value is None:
        return "nicht verfügbar"
    number = f"{value:+.2f}" if signed else f"{value:.2f}"
    return number.replace(".", ",") + unit


def _text(value):
    # Treat source titles and decision reasons as plain text, not Markdown/HTML.
    value = " ".join(str(value or "").split())
    for char in "\\`*_{}[]<>|!#~$":
        value = value.replace(char, "\\" + char)
    return value


def _url(value):
    if not isinstance(value, str) or any(c.isspace() or c in "<>" for c in value):
        return None
    try:
        parts = urlsplit(value)
        return value if parts.scheme in ("https", "http") and parts.hostname else None
    except ValueError:
        return None


def _at_cutoff(data, ticker, cutoff, key):
    if not isinstance(data, dict) or data.get("ticker") != ticker:
        return False
    stamp = _timestamp(data.get(key))
    return stamp is not None and stamp <= cutoff


def _source_line(source, published, available):
    title = source.get("title") or source.get("headline") or "Quellenmeldung"
    provider = source.get("provider") or source.get("source") or "Anbieter unbekannt"
    link = _url(source.get("url"))
    return (f"- {_text(title)} — {_text(provider)}; "
            f"veröffentlicht {published.isoformat()}, verfügbar {available.isoformat()}"
            + (f" — [Quelle](<{link}>)" if link else ""))


def generate_research_report(report, *, trading_signal=None, news_features=None,
                             articles=(), max_articles=5):
    """Return Markdown for an InvestmentReport and optional supplemental evidence.

    trading_signal: (action, reason) from worker.process_trading_snapshot call;
        caller must match ticker and cutoff. None means no supplied signal.
    news_features: dict from get_news_features(ticker, as_of), optional.
    articles: rows from load_news_history(as_of), optional; only observed rows
        with publication and observation timestamps <= cutoff are included.
    """
    ticker = report["ticker"]
    cutoff = _timestamp(report["as_of"])
    if cutoff is None:
        raise ValueError("Report as_of must contain a valid timezone")
    if type(max_articles) is not int or max_articles < 0:
        raise ValueError("max_articles must be a nonnegative integer")
    if trading_signal is not None:
        if (not isinstance(trading_signal, (tuple, list)) or len(trading_signal) != 2
                or trading_signal[0] not in ("BUY", "HOLD", "SELL")
                or not isinstance(trading_signal[1], str) or not trading_signal[1].strip()):
            raise ValueError("Expected a BUY/HOLD/SELL signal with its original reason")
    market = report.get("market", {})
    news = report.get("news", {})
    market_ok = (_at_cutoff(market, ticker, cutoff, "as_of")
                 and market.get("data_status") in ("ok", "partial"))
    news_ok = (_at_cutoff(news, ticker, cutoff, "as_of")
               and news.get("data_status") == "ok" and not news.get("is_mock")
               and news.get("assessment_method") != "mock")
    mode = report.get("mode", "unbekannt")
    # Mock data is allowed for explicit mock reports, never for live reports.
    if mode == "mock":
        market_ok = _at_cutoff(market, ticker, cutoff, "as_of")
        news_ok = _at_cutoff(news, ticker, cutoff, "as_of")
    else:
        market_ok = market_ok and bool(market.get("sources"))
        if mode == "live" and news.get("assessment_method") == "manual_demo_rubric":
            news_ok = False
        if news_ok:
            assessed = _timestamp(news["as_of"])
            evidence = news.get("sources") or []
            def eligible_source(source):
                published = _timestamp(source.get("published_at"))
                available = _timestamp(source.get("available_at", source.get("published_at")))
                return bool(source.get("provider") and _url(source.get("url"))
                            and published and available and published <= available <= assessed)
            news_ok = bool(evidence) and all(eligible_source(s) for s in evidence)
    assessment = report.get("assessment") or "nicht verfügbar"
    lines = [f"# Research Report: {_text(ticker)}", f"Stand: {cutoff.isoformat()} | Modus: {_text(mode)}", "",
             "## Executive Summary", "",
             f"**Opportunity Assessment:** {_text(assessment)}",
             f"**Opportunity Score:** {_fmt(report.get('opportunity_score'), ' / 100')}"]
    if mode == "mock":
        lines += ["", "**Simulationsdaten: keine reale Marktempfehlung.**"]
    if trading_signal is None:
        lines += ["**Trading-Signal:** nicht übergeben (kein HOLD ableitbar)."]
    else:
        action, reason = trading_signal
        lines += [f"**Simuliertes Trading-Signal: {action}**", f"Originalbegründung: {_text(reason)}"]
    if assessment == "INSUFFICIENT_EVIDENCE":
        lines += ["Die Opportunity-Bewertung konnte nicht ausreichend belegt werden. Ein separates Trading-Signal ist davon zu unterscheiden."]
    bull, bear, limits = [], [], []
    lines += ["", "## Market Analysis", ""]
    relative = momentum = None
    if market_ok:
        for label, key, unit, signed in (
            ("Kurs", "price", "", False),
            ("Tagesrendite", "daily_return_pct", " %", True),
            ("Benchmark-Rendite", "benchmark_return_pct", " %", True),
            ("Relative Performance", "relative_return_pp", " Prozentpunkte", True),
            ("Volumen relativ zum Referenzwert", "volume_ratio", "x", False),
            ("Anomaly Score", "anomaly_score", " / 100", False),
            ("Stabilization Score", "stabilization_score", " / 100", False),
            ("Momentum-Veränderung", "momentum_change_pp", " Prozentpunkte", True),
            ("Relative Momentum", "relative_momentum_pp", " Prozentpunkte", True),
            ("Drawdown", "drawdown_pct", " %", False),
        ):
            lines.append(f"- {label}: {_fmt(market.get(key), unit, signed)}")
        for days in (5, 10, 20, 60):
            lines.append(f"- Rendite über {days} Perioden: {_fmt(market.get(f'return_{days}d_pct'), ' %', True)}")
        relative = _number(market.get("relative_return_pp"))
        momentum = _number(market.get("relative_momentum_pp"))
        if relative is not None and relative != 0:
            (bull if relative > 0 else bear).append(
                f"Relative {'Outperformance' if relative > 0 else 'Underperformance'}: {_fmt(relative, ' Prozentpunkte', True)} gegenüber dem Benchmark.")
        if momentum is not None and momentum != 0:
            (bull if momentum > 0 else bear).append(
                f"{'Positives' if momentum > 0 else 'Negatives'} relatives Momentum: {_fmt(momentum, ' Prozentpunkte', True)}.")
        if market.get("triggered"):
            limits.append("Eine erkannte Kursanomalie beweist keine Fehlbewertung oder Überreaktion.")
        if market.get("data_status") == "partial":
            limits.append("Marktdaten sind nur teilweise verfügbar.")
    else:
        lines.append("Keine zeitlich zulässige Marktanalyse mit passendem Ticker verfügbar.")
        limits.append("Marktindikatoren fehlen oder konnten nicht validiert werden.")
    lines += ["", "## News Analysis", ""]
    if news_ok:
        lines.append(f"**News Assessment:** {_text(news.get('summary') or 'Keine Zusammenfassung verfügbar.')}")
        for label, key in (("Sentiment (-100 bis +100)", "sentiment_score"),
                           ("Economic Impact (-100 bis +100)", "economic_impact_score"),
                           ("Business Outlook", "business_outlook_score"),
                           ("Source Quality", "source_quality_score"),
                           ("News Risk (Decision Engine)", "risk_score"),
                           ("Uncertainty", "uncertainty_score")):
            lines.append(f"- {label}: {_fmt(news.get(key))}")
        # These are the assessment's existing arguments, not generated facts.
        bull.extend("News Assessment: " + _text(x) for x in news.get("opportunities", []) or [])
        bear.extend("News Assessment: " + _text(x) for x in news.get("risks", []) or [])
    else:
        lines.append("Keine zulässige NewsAssessment-Zusammenfassung verfügbar.")
        limits.append("Keine zeitlich und quellenbezogen zulässige NewsAssessment-Bewertung für diesen Report.")
    sentiment = None
    if _at_cutoff(news_features, ticker, cutoff, "snapshot_at"):
        stamp = _timestamp(news_features["snapshot_at"])
        age = (cutoff - stamp).total_seconds() / 3600
        lines += ["", f"**Ergänzende News-Features** — Snapshot {stamp.isoformat()} ({age:.1f} Stunden vor Report)."]
        if age >= 72:
            limits.append("News-Snapshot mindestens 72 Stunden alt; nicht als aktuelle Nachrichtenevidenz interpretiert.")
            lines.append("Snapshot zu alt für aktuelle 72h-Interpretation.")
        else:
            for h in ("24h", "72h"):
                count = news_features.get(f"article_count_{h}")
                if type(count) is not int or count < 0:
                    count = "nicht verfügbar"
                lines += [f"- {h}: {count} Artikel; gewichtetes Sentiment {_fmt(news_features.get(f'weighted_sentiment_{h}'), signed=True)}; Economic Impact {_fmt(news_features.get(f'economic_impact_{h}'), signed=True)}"]
            sentiment = _number(news_features.get("weighted_sentiment_72h"))
            impact = _number(news_features.get("economic_impact_72h"))
            if sentiment is not None and sentiment != 0:
                (bull if sentiment > 0 else bear).append(
                    f"{'Positives' if sentiment > 0 else 'Negatives'} gewichtetes News-Sentiment (72h zum Snapshot): {_fmt(sentiment, signed=True)}; Economic Impact {_fmt(impact, signed=True)}.")
            else:
                limits.append("Kein eindeutig gerichtetes gewichtetes News-Sentiment verfügbar.")
            coverage = _number(news_features.get("sentiment_coverage_72h"))
            if coverage is not None:
                lines.append(f"- Sentiment-Abdeckung 72h: {_fmt(coverage * 100, ' %')}")
                if coverage < 1:
                    limits.append("Nicht alle Artikel besitzen ein dem Unternehmen zugeordnetes Sentiment.")
    else:
        lines.append("Keine zeitlich zulässigen ergänzenden News-Features übergeben.")
    lines += ["", "## Market-News Relationship", ""]
    if relative is not None and sentiment is not None and relative != 0 and sentiment != 0:
        if relative * sentiment > 0:
            lines.append("Relative Kursbewegung und gewichtetes Nachrichtensentiment zeigen in dieselbe Richtung. Das ist mit einer gemeinsamen wirtschaftlichen Erklärung vereinbar, belegt aber keine Ursache.")
        else:
            lines.append("Relative Kursbewegung und gewichtetes Nachrichtensentiment zeigen in unterschiedliche Richtungen. Eine verzögerte Marktreaktion, andere Einflussfaktoren oder eine Überreaktion kommen als Hypothesen infrage; sie sind nicht nachgewiesen.")
    else:
        lines.append("Ein gerichteter Vergleich ist mit den vorliegenden Kennzahlen nicht möglich.")
    lines += ["", "## Bull & Bear Case", "", "**Unterstützende Signale**"]
    lines.extend(f"- {x}" for x in bull)
    if not bull:
        lines.append("- Keine konkreten positiven Signale aus den übergebenen Daten ableitbar.")
    lines += ["", "**Belastende Signale**"]
    lines.extend(f"- {x}" for x in bear)
    if not bear:
        lines.append("- Keine konkreten negativen Signale aus den übergebenen Daten ableitbar.")
    lines += ["", "## Decision Rationale", ""]
    breakdown = report.get("score_breakdown") or {}
    for name, factor in breakdown.items():
        lines.append(f"- {_text(name)}: Score {_fmt(factor.get('score'))}, Gewicht {_fmt(factor['weight'] * 100, ' %') if _number(factor.get('weight')) is not None else 'nicht verfügbar'}, Beitrag {_fmt(factor.get('contribution'))}.")
    for reason in report.get("reasons", []) or []:
        lines.append(f"- Opportunity Engine: {_text(reason)}")
    if trading_signal is not None:
        lines.append(f"- Trading Engine ({trading_signal[0]}): {_text(trading_signal[1])}")
    lines += ["", "Die Signale im Bull/Bear Case sind zusätzliche Kontextinformationen; die tatsächlich verwendeten Entscheidungsgründe stehen oben.",
              "", "## Uncertainty & Next Steps", "",
              "- Eine statistische ML-Prognose wurde diesem Report nicht übergeben; es wird keine Wahrscheinlichkeit erfunden."]
    lines.extend(f"- {x}" for x in limits)
    lines.extend(f"- {_text(x)}" for x in report.get("next_steps", []) or [])
    lines += ["", "## Sources", "", "**Marktdatenanbieter**"]
    market_sources = []
    if market_ok:
        for source in market.get("sources", []) or []:
            provider = source.get("provider") or source.get("source")
            if provider:
                link = _url(source.get("url"))
                market_sources.append(f"- {_text(provider)}" + (f" — [Quelle](<{link}>)" if link else ""))
    lines.extend(list(dict.fromkeys(market_sources)) or ["- Keine benannten Marktdatenanbieter übergeben."])
    lines += ["", "**Quellen der NewsAssessment**"]
    sources = []
    if news_ok:
        assessed = _timestamp(news["as_of"])
        for source in news.get("sources", []) or []:
            published = _timestamp(source.get("published_at"))
            available = _timestamp(source.get("available_at", source.get("published_at")))
            if published and available and published <= available <= assessed and _url(source.get("url")):
                sources.append(_source_line(source, published, available))
    lines.extend(sources or ["- Keine zeitlich zulässigen verlinkbaren NewsAssessment-Quellen."])
    lines += ["", "**Zusätzliche News-Engine-Artikel (72h vor Report, nach Priorität)**"]
    eligible = []
    for article in articles or ():
        if ticker not in (article.get("direct_tickers") or []):
            continue
        published = _timestamp(article.get("published_at"))
        observed = _timestamp(article.get("observed_at"))
        if (not published or not observed or not cutoff - timedelta(hours=72) <= published <= observed <= cutoff
                or not _url(article.get("url"))):
            continue
        eligible.append((article, published, observed))
    eligible.sort(key=lambda item: (_number(item[0].get("priority_score")) or 0, item[1]), reverse=True)
    seen = set()
    count = 0
    for article, published, observed in eligible:
        if count >= max_articles:
            break
        if article["url"] in seen:
            continue
        seen.add(article["url"])
        count += 1
        line = _source_line(article, published, observed)
        if len(article.get("direct_tickers") or []) > 1:
            line += " (Mehrere Unternehmen erwähnt; Zuordnung unsicher.)"
        if article.get("sentiment_status") == "analyzed" and article.get("sentiment_ticker") == ticker:
            line += f" Sentiment: {_fmt(article.get('sentiment_score'), signed=True)}."
        line += f" Wirtschaftliche Relevanz: {_fmt(article.get('economic_score'), ' / 100')}."
        lines.append(line)
    if not count:
        lines.append("- Keine passenden zeitlich zulässigen Artikel übergeben.")
    lines += ["", "Anbieter und Meldungen sind nicht automatisch unabhängige Bestätigungen. News- und Economic-Impact-Scores sind keine prognostizierten Renditen.", ""]
    return "\n".join(lines)
