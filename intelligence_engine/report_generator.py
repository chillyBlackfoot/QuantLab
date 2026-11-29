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

def _fmt_en(value, unit="", signed=False):
    value = _number(value)
    if value is None:
        return "unavailable"
    return (f"{value:+.2f}" if signed else f"{value:.2f}") + unit


def _source_line_en(source, published, available):
    title = source.get("title") or source.get("headline") or "Source article"
    provider = source.get("provider") or source.get("source") or "Unknown provider"
    link = _url(source.get("url"))
    return (f"- {_text(title)} — {_text(provider)}; "
            f"published {published.isoformat()}, available {available.isoformat()}"
            + (f" — [Source](<{link}>)" if link else ""))


_GROUPS = {'market': 'Market', 'news': 'News', 'combined': 'Combined'}
_HORIZONS = {3: 5, 10: 8, 20: 10, 60: 20}
_MARKET_FIELDS = (
    ('Price', 'price', '', False),
    ('Daily return', 'daily_return_pct', ' %', True),
    ('Benchmark return', 'benchmark_return_pct', ' %', True),
    ('Relative Performance', 'relative_return_pp', ' percentage points', True),
    ('Volume relative to reference', 'volume_ratio', 'x', False),
    ('Anomaly Score', 'anomaly_score', ' / 100', False),
    ('Stabilization Score', 'stabilization_score', ' / 100', False),
    ('Momentum change', 'momentum_change_pp', ' percentage points', True),
    ('Relative Momentum', 'relative_momentum_pp', ' percentage points', True),
    ('Drawdown', 'drawdown_pct', ' %', False),
) + tuple((f'Return over {d} sessions', f'return_{d}d_pct', ' %', True) for d in (5, 10, 20, 60))
_REASONS = {
    'No sufficiently strong validation-qualified signal': 'No sufficiently strong validation-qualified directional signal.',
    'Conflicting qualified signals within a source': 'Qualified signals within a model group conflict.',
    'Material disagreement between model sources': 'The model groups produce materially different signals.',
    'Positive thesis but material short-term risk; defer entry': 'Material short-term risk limits the positive outlook; defer entry.',
    'Positive thesis; retain existing position': 'The positive model thesis supports retaining an existing position.',
    'No eligible entry': 'The entry conditions were not met.',
    'No confirmed exit': 'The strategy found no confirmed exit.',
    'Market or news evidence unavailable or unverified.': 'The legacy assessment did not meet its market or news evidence requirements.',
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
                ('expected_return_pct', 'Expected terminal return', ' %', 1),
                ('expected_relative_return_pp', 'vs. DAX', ' pp', 1),
                ('expected_max_loss_pct', 'Expected maximum loss from entry', ' %', 1),
                ('expected_recovery_pct', 'Expected recovery potential', ' %', 1),
                ('profit_probability', 'Profit score', '/100', 100),
                ('upside_probability', f'Upside ≥ {threshold} %', '/100', 100),
                ('downside_probability', f'Downside ≥ {threshold} %', '/100', 100),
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
                        suffix = f' (Base rate {_fmt_en(base*100, " %")})'
                values.append(f'{title}: {_fmt_en(v*scale, unit, signed=k in ("expected_return_pct", "expected_relative_return_pp"))}{suffix}')
                if k == 'expected_return_pct':
                    returns.setdefault(key, {})[h] = v
            if values:
                parts.append(f'- {label}, {h} trading days: ' + '; '.join(values) + '.')
        if not g or g.get('status') == 'unavailable':
            blocks.append(f'**{label}:** No model snapshot at this cutoff.')
        else:
            action = g.get('signal')
            heading = f'**{label}:** {action}' if action in ('BUY','HOLD','SELL') else f'**{label}:** No directional signal'
            reason = g.get('reason')
            if reason:
                heading += ' – ' + _text(_REASONS.get(reason, reason))
            blocks.append(heading + ('\n\n' + '\n'.join(parts) if parts else '\n\nNo validation-qualified numerical estimates.'))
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
    label = 'Weighted 72h sentiment' if partial else 'NewsAssessment sentiment' if complete else 'Mean article sentiment (72h)'
    if sentiment is None and scored:
        sentiment = sum(scored)/len(scored)
        label = 'Mean article sentiment (72h)'
    impact_label = 'Economic Impact (72h)' if partial else 'NewsAssessment economic impact' if complete else 'Mean article impact (72h)'
    if impact is None and impacts:
        impact = sum(impacts)/len(impacts)
        impact_label = 'Mean article impact (72h)'
    count = len(recent)
    if source_rows:
        recent_urls = {_url(r['article'].get('url')) for r in recent}
        extra_urls = {_url(src.get('url')) for src,p,_ in source_rows if p >= cutoff-timedelta(hours=72)}
        count += len(extra_urls-recent_urls-{None})
    summary = ((f'{count} matched article' if count==1 else f'{count} matched articles')+' in the last 72 hours' if count else 'No matched 72h articles in the supplied evidence')
    if sentiment is not None:
        summary += f'; {label}: {_fmt_en(sentiment,signed=True)}/100 ({"positive" if sentiment>0 else "negative" if sentiment<0 else "neutral"})'
    summary += '.'
    if impact is not None:
        summary += f' Economic impact score: {_fmt_en(impact,signed=True)}/100.'
    if risks:
        summary += f' Highest article risk score: {_fmt_en(max(r["risk"] for r in risks))}/100 (not company-wide risk).'
    if mode == 'replay':
        summary += ' Historical news records are reconstructed, not verified original versions.'
    text = [summary]
    if len(rows) > len(recent):
        text.append(f'The 90-day context contains {len(rows)} articles; older events are not current news.')
    if complete and news.get('summary'):
        text.append(_text(news['summary']))
    if complete and news.get('assessment_method') == 'manual_demo_rubric':
        text.append('The historical NewsAssessment was scored manually; it is not a live model forecast.')
    if scored:
        text.append(f'Company-attributed sentiment is available for {len(scored)} of {len(recent)} articles in the 72h window.')
    metrics = []
    if sentiment is not None:
        metrics.append(f'| {label} | {_fmt_en(sentiment, signed=True)} |')
    if impact is not None:
        metrics.append(f'| {impact_label} | {_fmt_en(impact, signed=True)} |')
    if metrics:
        text.append('News scores describe tone and economic direction, not expected stock returns.')
        text.append('\n'.join(['| Metric | Value |','|---|---|']+metrics))
    if risks:
        peak = max(risks,key=lambda r:r['risk'])
        text.append(f'Highest available article risk score: {_fmt_en(peak["risk"])}/100 ({len(risks)} of {len(recent)} articles scored), “{_text(peak["article"].get("title"))}”. This is an article-level assessment, not company-wide risk or a probability of loss.')
    legacy_risk = _bounded(news.get('risk_score'),0,100) if complete else None
    if legacy_risk is not None:
        text.append(f'Stored legacy news risk: {_fmt_en(legacy_risk)}/100.')
    elif not risks:
        text.append('No eligible news risk score is available; missing evidence does not imply low risk.')
    if not complete and (partial or rows):
        text.append('The available news evidence provides context, not a complete legacy Opportunity Engine assessment.')
    if recent or rows:
        shown = (recent or rows)[:3]
        text.append(('Key recent headlines: ' if recent else 'Older context headlines: ') + '; '.join('“'+_text(r['article'].get('title') or r['article'].get('headline') or 'Source article')+'”' for r in shown)+'.')
    elif partial and source_rows:
        text.append('Headlines: '+ '; '.join('“'+_text(src.get('title') or 'Source article')+'”' for src,_,_ in source_rows[:3])+'.')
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
    out = [CURRENT_NEWS_START,'### Current news update (after market cutoff)',
           f'News as of: {at.isoformat()}. This is a separate update. It does not change the decision at market close or its ML forecasts.']
    status = context.get('evidence_status')
    if status == 'database_missing':
        out.append('The local news database is missing; no current assessment is available.')
    elif status == 'read_error':
        out.append('The local news database could not be read; no current assessment is available.')
    elif status == 'no_eligible_articles':
        out.append('No eligible articles were found in the last 90 days. This does not mean the company is risk-free.')
    elif status == 'available':
        windows = _mapping(context.get('windows'))
        for key,label in [('72h','Last 72 hours'),('3_30d','Over 72 hours to 30 days'),('30_90d','Over 30 to 90 days')]:
            m = _mapping(windows.get(key));count=m.get('article_count');new=m.get('newly_observed')
            if type(count) is not int or count < 0: continue
            sentence=f'**{label}:** {count} articles.'
            if type(new) is int and 0 <= new <= count and new:
                sentence+=f' Of these, {new} article versions were recorded after the market cutoff.'
            sentiment=_bounded(m.get('weighted_sentiment'),-1,1);impact=_bounded(m.get('economic_impact'),-100,100);quality=_bounded(m.get('mean_source_score'),0,100)
            if sentiment is not None:
                sentence+=f' Weighted news sentiment is {"positive" if sentiment>0 else "negative" if sentiment<0 else "neutral"} ({_fmt_en(sentiment*100,signed=True)}/100).'
            if impact is not None: sentence+=f' Economic impact score: {_fmt_en(impact,signed=True)}/100.'
            if quality is not None: sentence+=f' Mean source quality score: {_fmt_en(quality)}/100.'
            coverage=_bounded(m.get('sentiment_coverage'),0,1)
            if coverage is not None: sentence+=f' Sentiment coverage: {_fmt_en(coverage*100," %") }.'
            if count and sentiment is None: sentence+=' No unambiguous weighted company sentiment is available.'
            peak=_bounded(m.get('max_article_risk'),0,100)
            if peak is not None: sentence+=f' Highest article risk score: {_fmt_en(peak)}/100 ("{_text(m.get("risk_headline"))}", {m.get("risk_count",0)} articles scored).'
            out.append(sentence)
        # Prioritize recent sources, then economic relevance; do not call the
        # 3-90 day articles new events. Cite each shown source with timestamps.
        ordered=sorted(rows,key=lambda a:(_timestamp(a['published_at']) >= at-timedelta(hours=72),_number(a.get('economic_score')) or 0,_timestamp(a['published_at'])),reverse=True)
        if ordered and max_articles:
            out.append('**Sources for the current news update**')
            for a in ordered[:max_articles]:
                line=_source_line_en(a,_timestamp(a['published_at']),_timestamp(a['available_at']))
                v=_bounded(a.get('sentiment_score'),-1,1);econ=_bounded(a.get('economic_score'),0,100)
                if v is not None: line+=f' Sentiment: {_fmt_en(v*100,signed=True)}/100.'
                if econ is not None: line+=f' Economic relevance: {_fmt_en(econ)}/100.'
                out.append(line)
        out.append('These scores are not returns or loss probabilities. Article risk is not company-wide risk. Multiple sources may describe the same event.')
    else:
        return ''
    out.append(CURRENT_NEWS_END)
    return '\n\n'.join(out)

def _market_content(m):
    price,daily,benchmark,relative = (_number(m.get(k)) for k in ('price','daily_return_pct','benchmark_return_pct','relative_return_pp'))
    now = []
    if price is not None:
        now.append(f'The recorded share price is {_fmt_en(price)}.')
    if daily is not None:
        now.append(f'The last trading session ended with a return of {_fmt_en(daily," %",True)}.')
    if benchmark is not None:
        now.append(f'The DAX moved by {_fmt_en(benchmark," %",True)}.')
    if relative is not None:
        now.append('The stock matched the DAX return.' if relative == 0 else f'The stock therefore {"outperformed" if relative > 0 else "underperformed"} the DAX by {_fmt_en(abs(relative))} percentage points.')
    history = {h: _number(m.get(f'return_{h}d_pct')) for h in (5,10,20,60)}
    history = {h:v for h,v in history.items() if v is not None}
    trend = ''
    if history:
        trend = 'Cumulative returns: '+ '; '.join(f'{h} trading days {_fmt_en(v," %",True)}' for h,v in history.items())+'.'
        if len(history) > 1:
            first,last = history[min(history)],history[max(history)]
            if first<0<last: trend += ' Short-term weakness contrasts with a positive longer-term return; this does not establish a reversal.'
            elif last<0<first: trend += ' Short-term gains contrast with a longer-term loss; a sustained recovery remains uncertain.'
            elif all(v>0 for v in history.values()): trend += ' All available horizons show gains; their continuation is uncertain.'
            elif all(v<0 for v in history.values()): trend += ' All available horizons show losses; an end to the weakness is not established.'
            else: trend += ' The horizons present a mixed picture.'
    volume,momentum,dd,stabil,anomaly = (_number(m.get(k)) for k in ('volume_ratio','momentum_change_pp','drawdown_pct','stabilization_score','anomaly_score'))
    dyn = []
    if volume is not None and volume >= 0:
        dyn.append(f'Trading volume is {_fmt_en(volume*100," %")} of its reference level, indicating {"higher" if volume>1 else "lower" if volume<1 else "similar"} activity, not clear buying or selling dominance.')
    if momentum is not None:
        dyn.append(f'Momentum changed by {_fmt_en(momentum," percentage points",True)}.')
    if dd is not None:
        dyn.append(f'The measured drawdown from a previous high is {_fmt_en(dd," %")}.')
    if anomaly is not None and m.get('triggered'):
        dyn.append(f'The engine detected an unusual price movement (score {_fmt_en(anomaly)}/100); this does not establish mispricing.')
    if stabil is not None:
        dyn.append(f'The stabilization score is {_fmt_en(stabil)}/100; it is not a price probability.')
    q = _mapping(m.get('quantitative_risk'))
    vol = _number(q.get('volatility_annual_pct'))
    maxdd = _number(q.get('max_drawdown_60d_pct'))
    if vol is not None: dyn.append(f'Historical annualized volatility is {_fmt_en(vol," %")} (a measure of fluctuation).')
    if maxdd is not None: dyn.append(f'The maximum drawdown over 60 sessions is {_fmt_en(maxdd," %")}.')
    # Detailed values are one audit table, not duplicated in a list of placeholders.
    fields = [(label,_fmt_en(m[key],unit,signed)) for label,key,unit,signed in _MARKET_FIELDS if _number(m.get(key)) is not None]
    table = '\n'.join(['| Metric | Value |','|---|---|']+[f'| {k} | {v} |' for k,v in fields]) if fields else ''
    return (' '.join(now) or 'Current price data is unavailable at this cutoff.',trend,' '.join(dyn),table,history)


def _recommendation(action, held=None):
    if action == 'BUY': return 'Investigate the entry opportunity before making an investment decision.'
    if held == 'SELL' or action == 'SELL': return 'Review downside risks and any existing position.'
    if action == 'HOLD': return 'Monitor and wait for stronger validated signals or new relevant evidence.'
    return 'Update the data or select a cutoff with a saved model assessment.'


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
    decision = f'**V2 entry signal (research): {action}**' if s else f'**Simulated trading signal: {action}**' if trading_signal else '**No trading signal available.**'
    if reason: decision += '\n\n'+reason_text+'\n\nOriginal reason: '+_text(reason)
    if held: decision += f'\n\n**Existing position: {held}.** '+_text(_REASONS.get(s.get('if_held_reason'),s.get('if_held_reason')) or '')
    if s and trading_signal: decision += f'\n\nSeparate stored strategy signal: {trading_signal[0]} – {_text(trading_signal[1])}.'
    if s: decision += '\n\nV2 is a research assessment, not an executed order.'
    if s and s.get('decision_source'): decision += '\n\nPrimary model source: '+_text(s['decision_source'])+'.'
    rec = _recommendation(action,held)
    relative = _number(m.get('relative_return_pp'))
    market_value = relative if relative is not None else _number(m.get('daily_return_pct'))
    comparisons=[]
    for label,value in [('News sentiment',n['sentiment']),('economic impact score',n['impact'])]:
        if market_value is not None and value is not None and market_value != 0 and value != 0:
            comparisons.append(label+(': opposing directions' if market_value*value<0 else ': aligned directions'))
    relationship = (('Relative to the DAX' if relative is not None else 'Relative to the absolute daily move')+' the signals compare as follows: '+ '; '.join(comparisons)+'. This compares directions only; it does not demonstrate causality or overreaction.') if comparisons else ''
    bull,bear=[],[]
    if relative is not None and relative:
        (bull if relative>0 else bear).append(f'Relative daily performance: {_fmt_en(relative," percentage points",True)} versus the DAX.')
    if history:
        for h in sorted({min(history),max(history)}):
            v=history[h]
            if v: (bull if v>0 else bear).append(f'Cumulative {h}-day return: {_fmt_en(v," %",True)}.')
    if n['sentiment'] is not None and n['sentiment']:
        (bull if n['sentiment']>0 else bear).append(f'News sentiment: {_fmt_en(n["sentiment"],signed=True)}/100; not a return forecast.')
    bull.extend(_text(x) for x in n['opportunities'] or [])
    bear.extend(_text(x) for x in n['risks'] or [])
    for group, vals in returns.items():
        h=max(vals);v=vals[h]
        if v: (bull if v>0 else bear).append(f'{_GROUPS[group]} model: expected {h}-day return {_fmt_en(v," %",True)} (estimate).')
    legacy=report.get('assessment') or 'unavailable'
    legacy_reason=' '.join(_text(_REASONS.get(r,r)) for r in report.get('reasons',[]) or [])
    legacy_label = f'`{legacy}`' if legacy in ('INVESTIGATE','MONITOR','SKIP','HIGH_RISK','INSUFFICIENT_EVIDENCE') else _text(legacy)
    legacy_info=f'Legacy Opportunity Engine: {legacy_label}.'
    score=_bounded(report.get('opportunity_score'),0,100)
    if score is not None: legacy_info+=f' Score {_fmt_en(score)}/100.'
    if legacy=='INSUFFICIENT_EVIDENCE': legacy_info+=' This does not replace or invalidate the separate V2 assessment.'
    if legacy_reason: legacy_info+=' '+legacy_reason
    forecast_summary = ('Validation-qualified V2 model estimates are available.' if count else 'No validation-qualified numerical V2 forecasts are available.')
    # Explicitly state model source context, not a synthetic confidence score.
    for group in ('combined','market','news'):
        if group in returns:
            h=max(returns[group]); model_name={'combined':'combined model','market':'market model','news':'news model'}[group];forecast_summary+=f' The {model_name} estimates a {_fmt_en(returns[group][h]," %",True)} return over {h} trading days.';break
    summary_market=current
    if history:
        first,last=min(history),max(history)
        summary_market += f' Over {first} trading days: {_fmt_en(history[first], " %",True)}'
        if last!=first: summary_market += f'; over {last} trading days: {_fmt_en(history[last], " %",True)}'
        summary_market += '.'
    sections=[('Executive Summary',[decision,summary_market,n['summary'],forecast_summary,relationship,rec]),
              ('Market Analysis',[current,trend or 'No historical returns available.',dynamics,table]),
              ('News Analysis',['**News evidence at the decision cutoff**'] + n['text'] + [news_update] if news_update else n['text']),
              ('AI Forecast',(['These model estimates refer to the same ticker and cutoff. Only estimates with positive validation skill and existing V2 qualification are shown. Event scores are uncalibrated model probabilities, not confidence or expected returns. pp = percentage points.']+blocks if s else ['No matching V2 forecast for this ticker and cutoff; forecasts from other dates or companies are not attached.'])),
              ('Bull & Bear Case',[relationship,'**Bull case:** '+(' '.join(bull) if bull else 'No concrete positive signals in the available evidence.'),'**Bear case:** '+(' '.join(bear) if bear else 'No concrete negative signals in the available evidence; this does not imply an absence of risk.')]),
              ('Final Assessment',[f'Documented signal: {action}.' if action else 'No documented trading decision.',legacy_info,rec,('Original next steps from the legacy engine: '+ ' '.join(_text(x) for x in report.get('next_steps',[]) or [])) if report.get('next_steps') and not s else '', 'Model estimates are not guaranteed returns. News and market movements alone do not establish causality. The documented decision is not recalculated.'])]
    sources=[]; seen=set()
    for src in m.get('sources',[]) or []:
        if not isinstance(src,dict) or not src.get('provider'): continue
        url=_url(src.get('url')); line=f'- {_text(src["provider"])}'+(f' — [Source](<{url}>)' if url else '')
        if line not in seen: sources.append(line);seen.add(line)
    for src,p,a in n['source_rows'][:max_articles]:
        url=_url(src.get('url'))
        if url and url in seen: continue
        sources.append(_source_line_en(src,p,a));seen.add(url)
    added=0
    for row in n['rows']:
        if added>=max_articles: break
        src=row['article'];url=_url(src.get('url'))
        if url and url in seen: continue
        sources.append(_source_line_en(src,row['published'],row['seen']));seen.add(url);added+=1
    if s: sources.append(f'- Saved Decision AI V2, cutoff {cutoff.isoformat()}; {"historical replay" if mode=="replay" else "live daily model"}.')
    sections.append(('Sources',['\n'.join(sources) or 'No named sources supplied.','Multiple articles may cover the same event; historical archive data is reconstructed.']))
    prefix=[f'# Research Report: {_text(ticker)}',f'As of: {cutoff.isoformat()} | Mode: {_text(mode)}',REPORT_MARKER]
    if mode=='mock': prefix.append('**Simulation data: not a real market recommendation.**')
    for title,body in sections:
        prefix.extend(['## '+title]+[x for x in body if x])
    return '\n\n'.join(prefix)+'\n'
