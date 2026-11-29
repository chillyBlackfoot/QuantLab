"""Render an existing QuantLab decision as an auditable Markdown report.

No trading logic, network requests, LLM calls or database writes.
The caller must pass the trading signal for the SAME ticker and decision time.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite
import re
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
    if report.get("report_layout") == REPORT_LAYOUT:
        return generate_company_report(report, trading_signal=trading_signal, news_features=news_features, articles=articles, max_articles=max_articles)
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


# Unified company research: the view receives actual structured evidence. The
# legacy stored-signal Markdown contract above remains available to CLI callers.
REPORT_LAYOUT = 'unified_v1'
REPORT_MARKER = '<!-- quantlab:unified_v1 -->'
CURRENT_NEWS_START = '<!-- quantlab:current_news_start -->'
CURRENT_NEWS_END = '<!-- quantlab:current_news_end -->'
_CURRENT_NEWS_PATTERN = re.compile(re.escape(CURRENT_NEWS_START)+r'.*?'+re.escape(CURRENT_NEWS_END), re.S)


def without_current_news(report):
    """Stable decision evidence and cache key, independent of a later update."""
    return _CURRENT_NEWS_PATTERN.sub('',report)


def refresh_current_news(enriched, raw):
    """Preserve cached decision interpretation, refresh only the current news."""
    new = _CURRENT_NEWS_PATTERN.search(raw)
    old = _CURRENT_NEWS_PATTERN.search(enriched)
    if old:
        return enriched[:old.start()]+(new.group(0) if new else '')+enriched[old.end():]
    if new:
        anchor='\n## AI Forecast'
        if anchor in enriched:
            return enriched.replace(anchor,'\n'+new.group(0)+'\n\n## AI Forecast',1)
    return enriched

_GROUPS = {'market': 'Markt', 'news': 'Nachrichten', 'combined': 'Kombiniert'}
_HORIZONS = {3: 5, 10: 8, 20: 10, 60: 20}
_MARKET_FIELDS = (
    ('Kurs', 'price', '', False),
    ('Tagesrendite', 'daily_return_pct', ' %', True),
    ('Benchmark-Rendite', 'benchmark_return_pct', ' %', True),
    ('Relative Performance', 'relative_return_pp', ' Prozentpunkte', True),
    ('Volumen relativ zum Referenzwert', 'volume_ratio', 'x', False),
    ('Anomaly Score', 'anomaly_score', ' / 100', False),
    ('Stabilization Score', 'stabilization_score', ' / 100', False),
    ('Momentum-Veränderung', 'momentum_change_pp', ' Prozentpunkte', True),
    ('Relative Momentum', 'relative_momentum_pp', ' Prozentpunkte', True),
    ('Drawdown', 'drawdown_pct', ' %', False),
) + tuple((f'Rendite über {d} Perioden', f'return_{d}d_pct', ' %', True) for d in (5, 10, 20, 60))
_REASONS = {
    'No sufficiently strong validation-qualified signal': 'Kein hinreichend starkes, validierungsqualifiziertes Richtungssignal.',
    'Conflicting qualified signals within a source': 'Die qualifizierten Signale innerhalb einer Modellgruppe widersprechen sich.',
    'Material disagreement between model sources': 'Die Modellgruppen liefern wesentlich unterschiedliche Signale.',
    'Positive thesis but material short-term risk; defer entry': 'Die positive Einschätzung wird durch ein wesentliches kurzfristiges Risiko begrenzt; Einstieg zurückstellen.',
    'Positive thesis; retain existing position': 'Die positive Modellthese unterstützt das Beibehalten einer bestehenden Position.',
    'No eligible entry': 'Die Voraussetzungen für einen Einstieg wurden nicht erfüllt.',
    'No confirmed exit': 'Die Strategie hat keinen bestätigten Ausstieg festgestellt.',
    'Market or news evidence unavailable or unverified.': 'Die ältere Bewertungslogik hat ihre Anforderungen an Markt- oder Nachrichtenevidenz nicht erfüllt.',
}


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _bounded(value, lo, hi):
    v = _number(value)
    return v if v is not None and lo <= v <= hi else None


def _qualified(cell, key):
    cell = _mapping(cell)
    v, skill = _number(cell.get('value')), _number(cell.get('validation_skill'))
    if cell.get('eligible') is not True or skill is None or skill <= 0 or v is None:
        return None
    if key.endswith('probability') and not 0 <= v <= 1:
        return None
    if key == 'expected_max_loss_pct' and not 0 <= v <= 100:
        return None
    if key == 'expected_recovery_pct' and v < 0 or key == 'expected_return_pct' and v < -100:
        return None
    return v


def _matched_v2(report, cutoff):
    s = _mapping(report.get('v2_forecast'))
    if (report.get('mode') not in ('live', 'replay') or s.get('research_only') is not True
            or s.get('ticker') != report['ticker'] or _timestamp(s.get('as_of')) != cutoff
            or s.get('market_status') != 'evaluated' or s.get('action') not in ('BUY', 'HOLD', 'SELL')
            or not isinstance(s.get('reason'), str) or not s['reason'].strip()):
        return {}
    return s


def _forecast_content(s):
    groups = _mapping(s.get('signals'))
    blocks, qualified, returns = [], 0, {}
    for key, label in _GROUPS.items():
        g = _mapping(groups.get(key))
        rows = _mapping(g.get('forecasts')) if g.get('status') != 'unavailable' else {}
        parts = []
        for h, threshold in _HORIZONS.items():
            row = _mapping(rows.get(str(h)))
            values = []
            for k, title, unit, scale in (
                ('expected_return_pct', 'Rendite am Ende', ' %', 1),
                ('expected_relative_return_pp', 'vs. DAX', ' pp', 1),
                ('expected_max_loss_pct', 'max. Verlust ab Einstieg', ' %', 1),
                ('expected_recovery_pct', 'Erholungspotenzial', ' %', 1),
                ('profit_probability', 'Gewinn-Score', '/100', 100),
                ('upside_probability', f'Anstieg ≥ {threshold} %', '/100', 100),
                ('downside_probability', f'Rückgang ≥ {threshold} %', '/100', 100),
            ):
                v = _qualified(row.get(k), k)
                if v is None:
                    continue
                qualified += 1
                cell = row[k]
                suffix = ''
                if k.endswith('probability'):
                    base = _bounded(cell.get('base_rate'), 0, 1)
                    if base is not None:
                        suffix = f' (Basisrate {_fmt(base*100, " %")})'
                values.append(f'{title}: {_fmt(v*scale, unit, signed=k in ("expected_return_pct", "expected_relative_return_pp"))}{suffix}')
                if k == 'expected_return_pct':
                    returns.setdefault(key, {})[h] = v
            if values:
                parts.append(f'- {label}, {h} Handelstage: ' + '; '.join(values) + '.')
        if not g or g.get('status') == 'unavailable':
            blocks.append(f'**{label}:** Kein Modellstand zu diesem Stichtag.')
        else:
            action = g.get('signal')
            heading = f'**{label}:** {action}' if action in ('BUY','HOLD','SELL') else f'**{label}:** Kein Richtungssignal'
            reason = g.get('reason')
            if reason:
                heading += ' – ' + _text(_REASONS.get(reason, reason))
            blocks.append(heading + ('\n\n' + '\n'.join(parts) if parts else '\n\nKeine numerisch qualifizierten Schätzungen.'))
    return blocks, qualified, returns


def _article_records(report, articles, cutoff):
    """Normalize observed DB rows and reconstructed V2 rows without mixing score scales."""
    if report.get('mode') == 'mock':
        return []
    ticker = report['ticker']
    selected = {}
    for raw, enriched in [(a, False) for a in articles or ()] + [(a, True) for a in report.get('research_articles', []) or []]:
        a = _mapping(raw)
        tickers = a.get('direct_tickers') or [a.get('ticker')]
        if not isinstance(tickers, list) or ticker not in tickers:
            continue
        pub = _timestamp(a.get('published_at'))
        seen = _timestamp(a.get('available_at') if enriched else a.get('observed_at'))
        if pub is None or seen is None or not cutoff-timedelta(days=90) < pub <= seen <= cutoff:
            continue
        key = a.get('article_key') or a.get('article_id') or _url(a.get('url'))
        if not isinstance(key, str) or not key:
            continue
        # Prefer converted article evidence at identical observation time; do not
        # fall back to an old version if the newest version lacks an eligible score.
        rank = (seen, enriched)
        if key in selected and selected[key][0] >= rank:
            continue
        scored = (_timestamp(a.get('enrichment_scores_available_at') or a.get('scores_available_at')) if enriched else seen)
        attributable = (a.get('sentiment_status') == 'analyzed' and
                        (a.get('sentiment_ticker') == ticker or
                         (enriched and a.get('sentiment_ticker') is None and a.get('ticker') == ticker))
                        and scored is not None and seen <= scored <= cutoff)
        sentiment = impact = risk = None
        if attributable:
            if enriched:
                sentiment = _bounded(a.get('sentiment_score'), -100, 100)
                impact = _bounded(a.get('economic_impact_score'), -100, 100)
                risk = _bounded(a.get('risk_score'), 0, 100)
            else:
                v = _bounded(a.get('sentiment_score'), -1, 1)
                econ = _bounded(a.get('economic_score'), 0, 100)
                sentiment = v*100 if v is not None else None
                impact = v*econ if v is not None and econ is not None else None
        selected[key] = (rank, dict(article=a, published=pub, seen=seen,
                                    sentiment=sentiment, impact=impact, risk=risk))
    # Also deduplicate same URL across archive/raw records, without claiming that
    # different URLs represent independent events.
    rows = sorted((v for _, v in selected.values()), key=lambda r: (r['seen'], r['published']), reverse=True)
    result, urls = [], set()
    for r in rows:
        url = _url(r['article'].get('url'))
        if url and url in urls:
            continue
        if url:
            urls.add(url)
        result.append(r)
    return sorted(result, key=lambda r: r['published'], reverse=True)


def _news_context(report, cutoff, articles):
    ticker, mode = report['ticker'], report.get('mode')
    news = _mapping(report.get('news'))
    assessed = _timestamp(news.get('as_of'))
    source_rows = []
    sources_ok = True
    for raw in news.get('sources', []) or []:
        src = _mapping(raw)
        p = _timestamp(src.get('published_at'))
        a = _timestamp(src.get('available_at', src.get('published_at')))
        if not (p and a and assessed and p <= a <= assessed <= cutoff and src.get('provider') and _url(src.get('url'))):
            sources_ok = False
            break
        if news.get('assessment_method') == 'news_evidence_v1' and (not src.get('available_at') or ticker not in (src.get('direct_tickers') or [])):
            sources_ok = False
            break
        source_rows.append((src,p,a))
    allowed = (_at_cutoff(news,ticker,cutoff,'as_of') and sources_ok and bool(source_rows)
               and (mode == 'mock' or (not news.get('is_mock') and news.get('assessment_method') != 'mock'))
               and not (mode == 'live' and news.get('assessment_method') == 'manual_demo_rubric'))
    complete = allowed and news.get('data_status') in ('ok', 'mock' if mode == 'mock' else 'ok')
    partial = allowed and mode == 'live' and assessed == cutoff and news.get('assessment_method') == 'news_evidence_v1' and news.get('data_status') == 'partial'
    if not (complete or partial):
        source_rows = []
    rows = _article_records(report, articles, cutoff)
    recent = [r for r in rows if r['published'] >= cutoff-timedelta(hours=72)]
    scored = [r['sentiment'] for r in recent if r['sentiment'] is not None]
    impacts = [r['impact'] for r in recent if r['impact'] is not None]
    risks = [r for r in recent if r['risk'] is not None]
    sentiment = _bounded(news.get('sentiment_score'), -100,100) if complete or partial else None
    impact = _bounded(news.get('economic_impact_score'), -100,100) if complete or partial else None
    # Do not label an unweighted article average as the existing weighted score.
    label = 'Gewichtetes 72h-Sentiment' if partial else 'NewsAssessment-Sentiment' if complete else 'Mittleres Artikelsentiment (72h)'
    if sentiment is None and scored:
        sentiment = sum(scored)/len(scored)
        label = 'Mittleres Artikelsentiment (72h)'
    impact_label = 'Economic Impact (72h)' if partial else 'NewsAssessment-Economic Impact' if complete else 'Mittlerer Artikel-Impact (72h)'
    if impact is None and impacts:
        impact = sum(impacts)/len(impacts)
        impact_label = 'Mittlerer Artikel-Impact (72h)'
    count = len(recent)
    if source_rows:
        recent_urls = {_url(r['article'].get('url')) for r in recent}
        extra_urls = {_url(src.get('url')) for src,p,_ in source_rows if p >= cutoff-timedelta(hours=72)}
        count += len(extra_urls-recent_urls-{None})
    summary = ((f'{count} zugeordnete Meldung' if count==1 else f'{count} zugeordnete Meldungen')+' in den letzten 72 Stunden' if count else 'Keine zugeordnete 72h-Meldung in der übergebenen Evidenz')
    if sentiment is not None:
        summary += f'; {label}: {_fmt(sentiment,signed=True)}/100 ({"positiv" if sentiment>0 else "negativ" if sentiment<0 else "neutral"})'
    summary += '.'
    if impact is not None:
        summary += f' Wirtschaftlicher Richtungsscore: {_fmt(impact,signed=True)}/100.'
    if risks:
        summary += f' Höchster Artikel-Risikowert: {_fmt(max(r["risk"] for r in risks))}/100 (kein Unternehmensrisiko).'
    if mode == 'replay':
        summary += ' Historische Meldungen sind rekonstruiert, nicht als damalige Originalversionen verifiziert.'
    text = [summary]
    if len(rows) > len(recent):
        text.append(f'Im 90-Tage-Kontext liegen {len(rows)} Meldungen vor; ältere Ereignisse sind keine aktuellen Nachrichten.')
    if complete and news.get('summary'):
        text.append(_text(news['summary']))
    if complete and news.get('assessment_method') == 'manual_demo_rubric':
        text.append('Die historische NewsAssessment wurde manuell bewertet; sie ist keine live ermittelte Modellprognose.')
    if scored:
        text.append(f'Für {len(scored)} von {len(recent)} Artikelmeldungen im 72h-Fenster liegt zugeordnetes Sentiment vor.')
    metrics = []
    if sentiment is not None:
        metrics.append(f'| {label} | {_fmt(sentiment, signed=True)} |')
    if impact is not None:
        metrics.append(f'| {impact_label} | {_fmt(impact, signed=True)} |')
    if metrics:
        text.append('Die Nachrichtenscores beschreiben Tonalität und wirtschaftliche Richtung, nicht die erwartete Aktienrendite.')
        text.append('\n'.join(['| Kennzahl | Wert |','|---|---|']+metrics))
    if risks:
        peak = max(risks,key=lambda r:r['risk'])
        text.append(f'Höchster vorliegender Artikel-Risikowert: {_fmt(peak["risk"])}/100 ({len(risks)} von {len(recent)} Meldungen bewertet), „{_text(peak["article"].get("title"))}“. Das ist eine artikelbezogene Einschätzung, kein Unternehmensrisiko und keine Verlustwahrscheinlichkeit.')
    legacy_risk = _bounded(news.get('risk_score'),0,100) if complete else None
    if legacy_risk is not None:
        text.append(f'Gespeicherter News-Risk der älteren Bewertungslogik: {_fmt(legacy_risk)}/100.')
    elif not risks:
        text.append('Kein zulässiger Nachrichten-Risikowert vorhanden; fehlende Bewertung bedeutet nicht geringes Risiko.')
    if not complete and (partial or rows):
        text.append('Die vorhandene Nachrichtenevidenz ist Kontext, keine vollständige Bewertung der älteren Opportunity Engine.')
    if recent or rows:
        shown = (recent or rows)[:3]
        text.append(('Wichtige aktuelle Meldungen: ' if recent else 'Ältere Kontextmeldungen: ') + '; '.join('„'+_text(r['article'].get('title') or r['article'].get('headline') or 'Quellenmeldung')+'“' for r in shown)+'.')
    elif partial and source_rows:
        text.append('Meldungen: '+ '; '.join('„'+_text(src.get('title') or 'Quellenmeldung')+'“' for src,_,_ in source_rows[:3])+'.')
    return dict(text=text, summary=summary, sentiment=sentiment, impact=impact,
                complete=complete, opportunities=news.get('opportunities',[]) if complete else [],
                risks=news.get('risks',[]) if complete else [], rows=rows, source_rows=source_rows)



def _current_news_content(report, market_cutoff, max_articles):
    """Render a separately dated live update. Never feed into the decision."""
    context = _mapping(report.get('current_news_context'))
    at = _timestamp(context.get('as_of'))
    if (report.get('mode') != 'live' or report.get('origin') != 'daily_research'
            or context.get('assessment_method') != 'news_context_v1'
            or context.get('ticker') != report['ticker'] or at is None or at <= market_cutoff
            or _timestamp(context.get('market_cutoff')) != market_cutoff):
        return ''
    rows = context.get('sources') or []
    if not isinstance(rows,list):
        return ''
    for a in rows:
        a = _mapping(a)
        pub,seen = _timestamp(a.get('published_at')), _timestamp(a.get('available_at'))
        if (pub is None or seen is None or not at-timedelta(days=90) <= pub <= seen <= at
                or report['ticker'] not in (a.get('direct_tickers') or []) or not _url(a.get('url'))):
            return ''
    out = [CURRENT_NEWS_START,'### Aktuelle Nachrichtenlage (nach dem Marktstichtag)',
           f'Nachrichtenstand: {at.isoformat()}. Diese Analyse ist ein separates Update. Sie ändert weder die Entscheidung zum Handelsschluss noch deren ML-Prognosen.']
    status = context.get('evidence_status')
    if status == 'database_missing':
        out.append('Die lokale News-Datenbank fehlt; keine aktuelle Auswertung möglich.')
    elif status == 'read_error':
        out.append('Die lokale News-Datenbank konnte nicht gelesen werden; keine aktuelle Auswertung möglich.')
    elif status == 'no_eligible_articles':
        out.append('Keine geeigneten Meldungen in den letzten 90 Tagen gefunden. Das bedeutet nicht, dass das Unternehmen risikofrei ist.')
    elif status == 'available':
        windows = _mapping(context.get('windows'))
        for key,label in [('72h','Letzte 72 Stunden'),('3_30d','Älter als 72 Stunden bis 30 Tage'),('30_90d','Älter als 30 bis 90 Tage')]:
            m = _mapping(windows.get(key));count=m.get('article_count');new=m.get('newly_observed')
            if type(count) is not int or count < 0: continue
            sentence=f'**{label}:** {count} Meldungen.'
            if type(new) is int and 0 <= new <= count and new:
                sentence+=f' Davon {new} Meldungsversionen nach dem Marktstichtag erfasst.'
            sentiment=_bounded(m.get('weighted_sentiment'),-1,1);impact=_bounded(m.get('economic_impact'),-100,100);quality=_bounded(m.get('mean_source_score'),0,100)
            if sentiment is not None:
                sentence+=f' Die gewichtete Nachrichtentonalität ist {"positiv" if sentiment>0 else "negativ" if sentiment<0 else "neutral"} ({_fmt(sentiment*100,signed=True)}/100).'
            if impact is not None: sentence+=f' Wirtschaftlicher Richtungsscore: {_fmt(impact,signed=True)}/100.'
            if quality is not None: sentence+=f' Mittlerer Quellen-Score: {_fmt(quality)}/100.'
            coverage=_bounded(m.get('sentiment_coverage'),0,1)
            if coverage is not None: sentence+=f' Sentiment-Abdeckung: {_fmt(coverage*100," %") }.'
            if count and sentiment is None: sentence+=' Kein eindeutig zugeordnetes gewichtetes Sentiment.'
            peak=_bounded(m.get('max_article_risk'),0,100)
            if peak is not None: sentence+=f' Höchster Artikel-Risikowert: {_fmt(peak)}/100 ("{_text(m.get("risk_headline"))}", {m.get("risk_count",0)} Meldungen bewertet).'
            out.append(sentence)
        # Prioritize recent sources, then economic relevance; do not call the
        # 3-90 day articles new events. Cite each shown source with timestamps.
        ordered=sorted(rows,key=lambda a:(_timestamp(a['published_at']) >= at-timedelta(hours=72),_number(a.get('economic_score')) or 0,_timestamp(a['published_at'])),reverse=True)
        if ordered and max_articles:
            out.append('**Quellen zum aktuellen Nachrichtenstand**')
            for a in ordered[:max_articles]:
                line=_source_line(a,_timestamp(a['published_at']),_timestamp(a['available_at']))
                v=_bounded(a.get('sentiment_score'),-1,1);econ=_bounded(a.get('economic_score'),0,100)
                if v is not None: line+=f' Sentiment: {_fmt(v*100,signed=True)}/100.'
                if econ is not None: line+=f' Wirtschaftliche Relevanz: {_fmt(econ)}/100.'
                out.append(line)
        out.append('Die Scores sind keine Rendite- oder Verlustwahrscheinlichkeiten. Der Artikel-Risikowert ist kein Unternehmensrisiko. Mehrere Quellen können dasselbe Ereignis beschreiben.')
    else:
        return ''
    out.append(CURRENT_NEWS_END)
    return '\n\n'.join(out)

def _market_content(m):
    price,daily,benchmark,relative = (_number(m.get(k)) for k in ('price','daily_return_pct','benchmark_return_pct','relative_return_pp'))
    now = []
    if price is not None:
        now.append(f'Der erfasste Kurs beträgt {_fmt(price)}.')
    if daily is not None:
        now.append(f'Die letzte Handelssitzung endete mit {_fmt(daily," %",True)}.')
    if benchmark is not None:
        now.append(f'Der DAX veränderte sich um {_fmt(benchmark," %",True)}.')
    if relative is not None:
        now.append('Die Aktie entwickelte sich gleichauf mit dem DAX.' if relative == 0 else f'Damit entwickelte sie sich um {_fmt(abs(relative))} Prozentpunkte {"besser" if relative > 0 else "schlechter"} als der DAX.')
    history = {h: _number(m.get(f'return_{h}d_pct')) for h in (5,10,20,60)}
    history = {h:v for h,v in history.items() if v is not None}
    trend = ''
    if history:
        trend = 'Kumulierte Kursentwicklung: '+ '; '.join(f'{h} Handelstage {_fmt(v," %",True)}' for h,v in history.items())+'.'
        if len(history) > 1:
            first,last = history[min(history)],history[max(history)]
            if first<0<last: trend += ' Kurzfristige Schwäche trifft auf eine positive längere Kursentwicklung; eine Trendwende ist damit nicht nachgewiesen.'
            elif last<0<first: trend += ' Kurzfristige Gewinne stehen einem längerfristigen Verlust gegenüber; eine nachhaltige Erholung ist offen.'
            elif all(v>0 for v in history.values()): trend += ' Alle verfügbaren Zeiträume zeigen Gewinne; deren Fortsetzung ist offen.'
            elif all(v<0 for v in history.values()): trend += ' Alle verfügbaren Zeiträume zeigen Verluste; ein Ende der Schwäche ist nicht belegt.'
            else: trend += ' Die Zeiträume ergeben ein gemischtes Bild.'
    volume,momentum,dd,stabil,anomaly = (_number(m.get(k)) for k in ('volume_ratio','momentum_change_pp','drawdown_pct','stabilization_score','anomaly_score'))
    dyn = []
    if volume is not None and volume >= 0:
        dyn.append(f'Das Handelsvolumen beträgt {_fmt(volume*100," %")} des Referenzwerts und zeigt {"erhöhte" if volume>1 else "geringere" if volume<1 else "vergleichbare"} Aktivität, keine eindeutige Kauf- oder Verkaufsdominanz.')
    if momentum is not None:
        dyn.append(f'Die Kursdynamik hat sich um {_fmt(momentum," Prozentpunkte",True)} verändert.')
    if dd is not None:
        dyn.append(f'Der gemessene Rückgang vom Hoch (Drawdown) beträgt {_fmt(dd," %")}.')
    if anomaly is not None and m.get('triggered'):
        dyn.append(f'Die Engine hat eine Kursauffälligkeit erkannt (Score {_fmt(anomaly)}/100); daraus folgt keine Fehlbewertung.')
    if stabil is not None:
        dyn.append(f'Der Stabilisierungsscore liegt bei {_fmt(stabil)}/100; er ist keine Kurswahrscheinlichkeit.')
    q = _mapping(m.get('quantitative_risk'))
    vol = _number(q.get('volatility_annual_pct'))
    maxdd = _number(q.get('max_drawdown_60d_pct'))
    if vol is not None: dyn.append(f'Die historische annualisierte Volatilität beträgt {_fmt(vol," %")} (Schwankungsmaß).')
    if maxdd is not None: dyn.append(f'Der maximale Rückgang über 60 Sitzungen beträgt {_fmt(maxdd," %")}.')
    # Detailed values are one audit table, not duplicated in a list of placeholders.
    fields = [(label,_fmt(m[key],unit,signed)) for label,key,unit,signed in _MARKET_FIELDS if _number(m.get(key)) is not None]
    table = '\n'.join(['| Kennzahl | Wert |','|---|---|']+[f'| {k} | {v} |' for k,v in fields]) if fields else ''
    return (' '.join(now) or 'Aktuelle Kursdaten fehlen für diesen Stichtag.',trend,' '.join(dyn),table,history)


def _recommendation(action, held=None):
    if action == 'BUY': return 'Einstieg vertieft prüfen, bevor eine Anlageentscheidung getroffen wird.'
    if held == 'SELL' or action == 'SELL': return 'Abwärtsrisiken und gegebenenfalls die bestehende Position prüfen.'
    if action == 'HOLD': return 'Beobachten und auf stärkeres validiertes Signal oder neue relevante Evidenz warten.'
    return 'Daten aktualisieren oder einen Stichtag mit gespeicherter Modellbewertung wählen.'


def generate_company_report(report, *, trading_signal=None, news_features=None, articles=(), max_articles=5):
    """One coherent report; no new decision, inference, fetch or database write.

    Inputs are the existing assessment, same-cutoff V2 snapshot and dated news.
    The older news_features snapshot is not used to backfill current 72h windows.
    """
    ticker,mode = report['ticker'],report.get('mode')
    cutoff = _timestamp(report.get('as_of'))
    if cutoff is None or mode not in ('live','replay','mock'):
        raise ValueError('Invalid report mode or timezone')
    if type(max_articles) is not int or max_articles < 0:
        raise ValueError('max_articles must be a nonnegative integer')
    if trading_signal is not None and (not isinstance(trading_signal,(tuple,list)) or len(trading_signal)!=2 or trading_signal[0] not in ('BUY','HOLD','SELL') or not isinstance(trading_signal[1],str) or not trading_signal[1].strip()):
        raise ValueError('Expected original trading signal and reason')
    m = _mapping(report.get('market'))
    if not (_at_cutoff(m,ticker,cutoff,'as_of') and (mode=='mock' or (m.get('data_status') in ('ok','partial') and m.get('sources')))):
        m={}
    current,trend,dynamics,table,history = _market_content(m)
    n = _news_context(report,cutoff,articles)
    news_update = _current_news_content(report,cutoff,max_articles)
    s = _matched_v2(report,cutoff)
    blocks, count, returns = _forecast_content(s) if s else ([],0,{})
    held = s.get('if_held_action') if s.get('if_held_action') in ('BUY','HOLD','SELL') else None
    action = s.get('action') if s else trading_signal[0] if trading_signal else None
    reason = s.get('reason') if s else trading_signal[1] if trading_signal else None
    reason_text = _text(_REASONS.get(reason,reason)) if reason else ''
    decision = f'**V2-Einstiegssignal (Research): {action}**' if s else f'**Simuliertes Trading-Signal: {action}**' if trading_signal else '**Kein Handelssignal verfügbar.**'
    if reason: decision += '\n\n'+reason_text+'\n\nOriginalbegründung: '+_text(reason)
    if held: decision += f'\n\n**Bestehende Position: {held}.** '+_text(_REASONS.get(s.get('if_held_reason'),s.get('if_held_reason')) or '')
    if s and trading_signal: decision += f'\n\nSeparates gespeichertes Strategie-Signal: {trading_signal[0]} – {_text(trading_signal[1])}.'
    if s: decision += '\n\nV2 ist eine Research-Bewertung, keine ausgeführte Order.'
    if s and s.get('decision_source'): decision += '\n\nPrimäre Modellquelle: '+_text(s['decision_source'])+'.'
    rec = _recommendation(action,held)
    relative = _number(m.get('relative_return_pp'))
    market_value = relative if relative is not None else _number(m.get('daily_return_pct'))
    comparisons=[]
    for label,value in [('Nachrichtensentiment',n['sentiment']),('wirtschaftlicher Richtungsscore',n['impact'])]:
        if market_value is not None and value is not None and market_value != 0 and value != 0:
            comparisons.append(label+(': gegenläufig' if market_value*value<0 else ': gleichgerichtet'))
    relationship = (('Relativ zum DAX' if relative is not None else 'Zur absoluten Tagesbewegung')+' sind die Signale wie folgt einzuordnen: '+ '; '.join(comparisons)+'. Das ist ein Vorzeichenvergleich, keine nachgewiesene Ursache oder Überreaktion.') if comparisons else ''
    bull,bear=[],[]
    if relative is not None and relative:
        (bull if relative>0 else bear).append(f'Relative Tagesperformance: {_fmt(relative," Prozentpunkte",True)} zum DAX.')
    if history:
        for h in sorted({min(history),max(history)}):
            v=history[h]
            if v: (bull if v>0 else bear).append(f'Kumulierte {h}-Tage-Rendite: {_fmt(v," %",True)}.')
    if n['sentiment'] is not None and n['sentiment']:
        (bull if n['sentiment']>0 else bear).append(f'Nachrichtenton: {_fmt(n["sentiment"],signed=True)}/100; keine Renditeprognose.')
    bull.extend(_text(x) for x in n['opportunities'] or [])
    bear.extend(_text(x) for x in n['risks'] or [])
    for group, vals in returns.items():
        h=max(vals);v=vals[h]
        if v: (bull if v>0 else bear).append(f'{_GROUPS[group]}-Modell: erwartete {h}-Tage-Rendite {_fmt(v," %",True)} (Schätzung).')
    legacy=report.get('assessment') or 'nicht verfügbar'
    legacy_reason=' '.join(_text(_REASONS.get(r,r)) for r in report.get('reasons',[]) or [])
    legacy_label = f'`{legacy}`' if legacy in ('INVESTIGATE','MONITOR','SKIP','HIGH_RISK','INSUFFICIENT_EVIDENCE') else _text(legacy)
    legacy_info=f'Ältere Opportunity Engine: {legacy_label}.'
    score=_bounded(report.get('opportunity_score'),0,100)
    if score is not None: legacy_info+=f' Score {_fmt(score)}/100.'
    if legacy=='INSUFFICIENT_EVIDENCE': legacy_info+=' Die separate V2-Bewertung wird dadurch nicht ersetzt oder verworfen.'
    if legacy_reason: legacy_info+=' '+legacy_reason
    forecast_summary = ('Es liegen qualifizierte V2-Modellschätzungen vor.' if count else 'Keine numerisch qualifizierten V2-Prognosen liegen vor.')
    # Explicitly state model source context, not a synthetic confidence score.
    for group in ('combined','market','news'):
        if group in returns:
            h=max(returns[group]); model_name={'combined':'kombinierte Modell','market':'Marktmodell','news':'Nachrichtenmodell'}[group];forecast_summary+=f' Das {model_name} schätzt für {h} Handelstage {_fmt(returns[group][h]," %",True)} Rendite.';break
    summary_market=current
    if history:
        first,last=min(history),max(history)
        summary_market += f' Über {first} Handelstage: {_fmt(history[first], " %",True)}'
        if last!=first: summary_market += f'; über {last} Handelstage: {_fmt(history[last], " %",True)}'
        summary_market += '.'
    sections=[('Executive Summary',[decision,summary_market,n['summary'],forecast_summary,relationship,rec]),
              ('Market Analysis',[current,trend or 'Keine historischen Renditen verfügbar.',dynamics,table]),
              ('News Analysis',['**Nachrichtenevidenz zum Entscheidungsstichtag**'] + n['text'] + [news_update] if news_update else n['text']),
              ('AI Forecast',(['Die folgenden Modellschätzungen stammen vom gleichen Ticker und Stichtag. Nur Werte mit positivem Validierungsskill und bestehender V2-Qualifikation werden gezeigt. Event-Scores sind unkalibrierte Modellwahrscheinlichkeiten, keine Sicherheit oder erwartete Rendite. pp = Prozentpunkte.']+blocks if s else ['Keine passende V2-Prognose für diesen Ticker und Stichtag; spätere oder fremde Prognosen werden nicht zugeordnet.'])),
              ('Bull & Bear Case',[relationship,'**Chancen:** '+(' '.join(bull) if bull else 'Keine konkreten positiven Hinweise in der verfügbaren Evidenz.'),'**Risiken:** '+(' '.join(bear) if bear else 'Keine konkreten negativen Hinweise in der verfügbaren Evidenz; das bedeutet nicht Risikofreiheit.')]),
              ('Final Assessment',[f'Dokumentiertes Signal: {action}.' if action else 'Keine dokumentierte Handelsentscheidung.',legacy_info,rec,('Ursprüngliche nächste Schritte der älteren Engine: '+ ' '.join(_text(x) for x in report.get('next_steps',[]) or [])) if report.get('next_steps') and not s else '', 'Die Modellschätzungen sind keine garantierten Renditen. Nachrichten und Marktbewegungen belegen allein keine Kausalität. Die tatsächliche Entscheidung wird nicht neu berechnet.'])]
    sources=[]; seen=set()
    for src in m.get('sources',[]) or []:
        if not isinstance(src,dict) or not src.get('provider'): continue
        url=_url(src.get('url')); line=f'- {_text(src["provider"])}'+(f' — [Quelle](<{url}>)' if url else '')
        if line not in seen: sources.append(line);seen.add(line)
    for src,p,a in n['source_rows'][:max_articles]:
        url=_url(src.get('url'))
        if url and url in seen: continue
        sources.append(_source_line(src,p,a));seen.add(url)
    added=0
    for row in n['rows']:
        if added>=max_articles: break
        src=row['article'];url=_url(src.get('url'))
        if url and url in seen: continue
        sources.append(_source_line(src,row['published'],row['seen']));seen.add(url);added+=1
    if s: sources.append(f'- Gespeicherte Decision AI V2, Stichtag {cutoff.isoformat()}; {"historischer Replay" if mode=="replay" else "Live-Tagesmodell"}.')
    sections.append(('Sources',['\n'.join(sources) or 'Keine benannten Quellen übergeben.','Mehrere Meldungen können dasselbe Ereignis betreffen; historische Archivdaten sind rekonstruiert.']))
    prefix=[f'# Research Report: {_text(ticker)}',f'Stand: {cutoff.isoformat()} | Modus: {_text(mode)}',REPORT_MARKER]
    if mode=='mock': prefix.append('**Simulationsdaten: keine reale Marktempfehlung.**')
    for title,body in sections:
        prefix.extend(['## '+title]+[x for x in body if x])
    return '\n\n'.join(prefix)+'\n'
