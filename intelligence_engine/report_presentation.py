"""Human-readable display of QuantLab's canonical Markdown report.

Call AFTER any LLM enrichment. Never feed this presentation back into the
analyst: its evidence IDs refer to the unmodified canonical report.
No network, decisions, database writes, or additional dependencies.
"""
import re
from intelligence_engine.report_generator import REPORT_MARKER
from math import isfinite

_MARKET = '## Market Analysis'
_SUMMARY = '## Executive Summary'


def _section(report, title):
    match = re.search(r'^' + re.escape(title) + r'\s*\n(.*?)(?=^## |\Z)', report, re.M | re.S)
    return match.group(1).strip() if match else None


def _replace_section(report, title, body):
    pattern = r'^' + re.escape(title) + r'\s*\n.*?(?=^## |\Z)'
    return re.sub(pattern, lambda _: title + '\n\n' + body.rstrip() + '\n\n', report, count=1, flags=re.M | re.S)


def _fields(report):
    section = _section(report, _MARKET) or ''
    fields = {}
    for line in section.splitlines():
        if REPORT_MARKER in report and line.startswith('|') and line.endswith('|'):
            cells=[x.strip() for x in line.strip('|').split('|')]
            if len(cells)==2 and cells[0] not in ('Kennzahl','---'):
                fields[cells[0]]=cells[1]
        elif line.startswith('- ') and ': ' in line:
            label, value = line[2:].split(': ', 1)
            fields[label] = value
    return fields


def _num(fields, label, unit=''):
    text = fields.get(label, '')
    m = re.fullmatch(r'([+-]?\d+(?:,\d+)?)' + re.escape(unit), text)
    if not m:
        return None
    value = float(m[1].replace(',', '.'))
    return value if isfinite(value) else None


def _fmt(x, signed=False):
    return (f'{x:+.2f}' if signed else f'{x:.2f}').replace('.', ',')


def _movement(x):
    return ('stieg um ' + _fmt(x) + ' %' if x > 0 else
            'fiel um ' + _fmt(abs(x)) + ' %' if x < 0 else 'blieb unverändert')


def _market_paragraphs(fields):
    price = _num(fields, 'Kurs')
    daily = _num(fields, 'Tagesrendite', ' %')
    benchmark = _num(fields, 'Benchmark-Rendite', ' %')
    relative = _num(fields, 'Relative Performance', ' Prozentpunkte')
    current = []
    if price is not None:
        current.append('Der erfasste Aktienkurs beträgt ' + _fmt(price) + '.')
    if daily is not None:
        current.append('Die Aktie ' + _movement(daily) + ' gegenüber der vorherigen Handelssitzung.')
    if benchmark is not None:
        current.append('Der Vergleichsindex ' + _movement(benchmark) + '.')
    if relative is not None:
        if relative == 0:
            current.append('Die Tagesperformance entsprach der des Vergleichsindex.')
        else:
            current.append('Damit entwickelte sich die Aktie um ' + _fmt(abs(relative)) +
                           ' Prozentpunkte ' + ('besser' if relative > 0 else 'schlechter') + ' als der Vergleichsindex.')
    periods = {p: _num(fields, f'Rendite über {p} Perioden', ' %') for p in (5, 10, 20, 60)}
    periods = {p: n for p, n in periods.items() if n is not None}
    hist = []
    if periods:
        short, long = min(periods), max(periods)
        hist.append('Über ' + str(long) + ' Handelsperioden beträgt die kumulierte Rendite ' + _fmt(periods[long], True) + ' %.')
        if short != long:
            hist.append('Über ' + str(short) + ' Perioden liegt sie bei ' + _fmt(periods[short], True) + ' %.')
            middle = [f'{p} Perioden: {_fmt(n, True)} %' for p, n in periods.items() if p not in (short, long)]
            if middle:
                hist.append('Weitere Zeiträume: ' + '; '.join(middle) + '.')
            if any(n < 0 for n in periods.values()) and any(n > 0 for n in periods.values()):
                hist.append('Die unterschiedlichen Zeiträume zeigen ein gemischtes Bild; eine Trendwende ist daraus allein nicht ableitbar.')
            elif all(n > 0 for n in periods.values()):
                hist.append('Alle verfügbaren Zeiträume weisen Kursgewinne aus; das garantiert keine Fortsetzung.')
            elif all(n < 0 for n in periods.values()):
                hist.append('Alle verfügbaren Zeiträume weisen Kursverluste aus; daraus folgt keine sichere Prognose.')
    else:
        hist.append('Historische Renditen sind nicht verfügbar; ein längerfristiger Trend lässt sich hier nicht beurteilen.')
    dynamics = []
    volume = _num(fields, 'Volumen relativ zum Referenzwert', 'x')
    momentum = _num(fields, 'Momentum-Veränderung', ' Prozentpunkte')
    relative_momentum = _num(fields, 'Relative Momentum', ' Prozentpunkte')
    drawdown = _num(fields, 'Drawdown', ' %')
    anomaly = _num(fields, 'Anomaly Score', ' / 100')
    stabilization = _num(fields, 'Stabilization Score', ' / 100')
    if volume is not None and volume >= 0:
        dynamics.append('Das Handelsvolumen beträgt ' + f'{volume * 100:.0f}' + ' % des Referenzwerts' +
                        (', also unter dem Referenzwert.' if volume < 1 else ', also mehr als der Referenzwert.' if volume > 1 else '.'))
    if momentum is not None:
        dynamics.append('Die Veränderung der Kursdynamik beträgt ' + _fmt(momentum, True) + ' Prozentpunkte' +
                        ('; sie hat sich verbessert.' if momentum > 0 else '; sie hat sich abgeschwächt.' if momentum < 0 else '.'))
    if relative_momentum is not None:
        dynamics.append('Die relative Kursdynamik ist ' + ('schwächer' if relative_momentum < 0 else 'stärker' if relative_momentum > 0 else 'unverändert') + ' gegenüber dem Vergleichsindex (' + _fmt(relative_momentum, True) + ' Prozentpunkte).')
    if drawdown is not None:
        dynamics.append('Der gemessene Drawdown beträgt ' + _fmt(drawdown) + ' % (Rückgang gegenüber einem vorherigen Hoch im Messzeitraum).')
    if anomaly is not None or stabilization is not None:
        dynamics.append('Die Scores zur Kursauffälligkeit und Stabilisierung ergänzen diese Einordnung, sind aber keine Wahrscheinlichkeiten für steigende Kurse.')
    return (' '.join(current) or 'Keine verwendbaren aktuellen Kurskennzahlen verfügbar.',
            ' '.join(hist), ' '.join(dynamics) or 'Keine weiteren Marktindikatoren verfügbar.')


def market_metrics_markdown(report):
    """Return the original market metrics table without duplicate headers."""

    section = _section(report, _MARKET) or ""

    table = [
        line.strip()
        for line in section.splitlines()
        if line.strip().startswith("|")
    ]

    if table:
        return "\n".join(table)

    fields = _fields(report)

    if not fields:
        return "No market metrics available."

    return "\n".join(
        ["| Metric | Value |", "|---|---|"]
        + [f"| {key} | {value} |" for key, value in fields.items()]
    )

def _executive_summary(report, fields, original):
    daily = _num(fields, 'Tagesrendite', ' %')
    relative = _num(fields, 'Relative Performance', ' Prozentpunkte')
    market = []
    if daily is not None:
        market.append('Die Aktie ' + _movement(daily) + ' in der letzten erfassten Handelssitzung.')
    if relative is not None:
        market.append('Gegenüber dem Vergleichsindex liegt die Tagesperformance bei ' + _fmt(relative, True) + ' Prozentpunkten.')
    short = _num(fields, 'Rendite über 5 Perioden', ' %')
    long = _num(fields, 'Rendite über 60 Perioden', ' %')
    if short is not None and long is not None:
        market.append('Über 5 bzw. 60 Perioden beträgt die Rendite ' + _fmt(short, True) + ' % bzw. ' + _fmt(long, True) + ' %.')
    news = _section(report, '## News Analysis') or ''
    assessment_news = re.search(r'^\*\*News Assessment:\*\* (.+)$', news, re.M)
    if assessment_news:
        news_text = 'Nachrichtenlage: ' + assessment_news[1]
    else:
        news_text = 'Eine vollständige, zulässige Nachrichtenbewertung liegt nicht vor.'
    source_section = _section(report, '## Sources') or ''
    supplemental = source_section.partition('**Zusätzliche News-Engine-Artikel (72h vor Report, nach Priorität)**')[2]
    article_lines = [line for line in supplemental.splitlines() if line.startswith('- ') and 'veröffentlicht ' in line]
    if not assessment_news and article_lines:
        news_text += f' Der Report enthält dennoch {len(article_lines)} zusätzliche zeitlich zulässige Quellenmeldungen; diese ersetzen keine vollständige Bewertung.'
    relationship = _section(report, '## Market-News Relationship') or ''
    if 'zeigen in dieselbe Richtung' in relationship:
        news_text += ' Relative Kursbewegung und gewichtetes Nachrichtensentiment weisen in dieselbe Richtung; eine Ursache ist damit nicht nachgewiesen.'
    elif 'zeigen in unterschiedliche Richtungen' in relationship:
        news_text += ' Relative Kursbewegung und gewichtetes Nachrichtensentiment sind gegenläufig; die Ursache bleibt offen.'
    else:
        comparison = _section(report, '## Quantitativer Vergleich (Python)') or ''
        if '— gegenläufig.' in comparison:
            news_text += ' Der ergänzende Vorzeichenvergleich zeigt gegenläufige Markt- und Nachrichtensignale; dies belegt keine Überreaktion.'
        elif '— gleichgerichtet.' in comparison:
            news_text += ' Der ergänzende Vorzeichenvergleich zeigt gleichgerichtete Markt- und Nachrichtensignale; eine Ursache ist damit nicht nachgewiesen.'
    assessment = re.search(r'^\*\*Opportunity Assessment:\*\* (.+)$', original, re.M)
    signal = re.search(r'^\*\*Simuliertes Trading-Signal: (BUY|HOLD|SELL)\*\*', original, re.M)
    decision = []
    if assessment and assessment[1] == 'INSUFFICIENT_EVIDENCE':
        decision.append('Die Opportunity Engine kann mangels ausreichender Evidenz keine abschließende Bewertung abgeben.')
    elif assessment:
        label = {'INVESTIGATE': 'eine vertiefte Prüfung', 'MONITOR': 'eine weitere Beobachtung', 'SKIP': 'keine weitere Prüfung nach ihrer Bewertung', 'HIGH_RISK': 'ein erhöhtes Risiko'}.get(assessment[1])
        if label:
            decision.append('Die Opportunity Engine meldet ' + label + '.')
    if signal:
        decision.append('Das gespeicherte simulierte Trading-Signal lautet ' + signal[1] + '; die Originalbegründung steht unten.')
    else:
        decision.append('Ein Trading-Signal wurde nicht übergeben; daraus folgt keine HOLD-Empfehlung.')
    limits = _section(report, '## Uncertainty & Next Steps') or ''
    if 'ML-Prognose wurde diesem Report nicht übergeben' in limits:
        decision.append('Eine statistische Prognose liegt dem Report nicht vor.')
    return '\n\n'.join([' '.join(market) or 'Aktuelle Kurskennzahlen sind nicht ausreichend verfügbar.', news_text, ' '.join(decision)])


def format_research_report(report):
    """Display only: replace market list with prose and add a true summary.

    All other sections, original decision and LLM citations remain intact.
    Use market_metrics_markdown(raw_report) separately for all numeric fields.
    """
    if not isinstance(report, str):
        raise TypeError('Expected canonical Markdown report')
    if REPORT_MARKER in report:
        # The full downloadable Markdown retains the market table; the UI has an expander.
        market = _section(report, _MARKET)
        if market is None: return report
        return _replace_section(report,_MARKET,'\n'.join(line for line in market.splitlines() if not line.startswith('|')))
    original = _section(report, _SUMMARY)
    market = _section(report, _MARKET)
    if original is None or market is None or '**Originale Engine-Bewertung**' in original:
        return report
    fields = _fields(report)
    summary = _executive_summary(report, fields, original)
    # Separate lines so Markdown does not collapse the decision/status into one paragraph.
    original = '\n\n'.join(line.strip() for line in original.splitlines() if line.strip())
    result = _replace_section(report, _SUMMARY, summary + '\n\n**Originale Engine-Bewertung**\n\n' + original)
    if fields:
        paragraphs = _market_paragraphs(fields)
        body = '\n\n'.join(f'**{label}**\n\n{paragraph}' for label, paragraph in zip(
            ('Aktuelle Kursentwicklung', 'Historische Entwicklung', 'Marktdynamik und Stabilität'), paragraphs))
        result = _replace_section(result, _MARKET, body)
    return result
