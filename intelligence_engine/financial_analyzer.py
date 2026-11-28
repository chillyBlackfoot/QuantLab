from intelligence_engine.relevance_filter import find_keywords
import re

HIGH_IMPACT_KEYWORDS = [
    "Gewinnwarnung",
    "Umsatzwarnung",
    "Gewinnprognose",
    "Umsatzprognose",
    "Quartalszahlen",
    "Geschäftszahlen",
    "Jahresergebnis",
    "Großauftrag",
    "Übernahme",
    "Fusion",
    "Insolvenz",
    "Stellenabbau",
    "Rückruf",
    "Rückrufe",
    "Klage",
    "Klimaklage",
    "Gerichtsverfahren",
    "Schadensersatz",
    "Handelszölle",
    "profit warning",
    "earnings",
    "acquisition",
    "merger",
    "lawsuit",
    "bankruptcy",
    "recall"
    # Monetary policy
    "Leitzinsentscheidung",
    "Zinsentscheidung",
    "Zinssenkung",
    "Zinserhöhung",
    "Leitzinssenkung",
    "Leitzinserhöhung",
    "geldpolitische Beschlüsse",
    "monetary policy decisions",
    "interest rate decision",
    "rate cut",
    "rate hike",
    "quantitative easing",

    # Macroeconomic risks
    "Rezession",
    "Stagflation",
    "Finanzkrise",
    "Bankenkrise",
    "Schuldenkrise",
    "Wirtschaftskrise",
    "Handelskrieg",
    "Strafzölle",
    "recession",
    "financial crisis",
    "banking crisis",
    "trade war",
    "tariffs",
    "Zinssenkungen",
    "Zinserhöhungen",
    "Zinsentscheidungen",
    "Leitzinsentscheidungen",
    "Gewinnwarnungen",
    "Großaufträge",
    "Übernahmen",
    "Fusionen",
    "Insolvenzen",
    "Ergebnisprognose",
    "Ergebnisausblick",
    "Rekordergebnis",
    "Jahresüberschuss",
    "Gewinneinbruch",
    "Akquisition",
    "übernimmt",
    "Dividendenkürzung",
    "Kapitalerhöhung",
    "Gewinnsteigerung",
    "Gewinnwachstum",
    "Gewinnrückgang",
    "Gewinn steigt",
    "Gewinn sinkt",
    "Gewinn fällt",
    "Umsatzziel",
    "Gewinnziel",
    "Prognose angehoben",
    "Prognose gesenkt",
    "Prognose erneut angehoben",
    "Prognose erneut gesenkt",
    "Prognose erhöht",
    "Prognose gekürzt",
    "profit growth",
    "profit decline",
    "raises guidance",
    "cuts guidance",
    "revenue target",
]


MEDIUM_IMPACT_KEYWORDS = [
    "Investition",
    "Investitionen",
    "Produktionsausbau",
    "Produktionsstopp",
    "Batterietausch",
    "Partnerschaft",
    "Expansion",
    "Restrukturierung",
    "Marktanteil",
    "Produktionskosten",
    "Strategie",
    "Auftrag",
    "Aufträge",
    "investment",
    "expansion",
    "partnership",
    "restructuring",
    "market share"
    # Inflation
    "Inflation",
    "Inflationsrate",
    "Teuerungsrate",
    "Deflation",
    "Verbraucherpreise",
    "Erzeugerpreise",
    "Kerninflation",
    "inflation rate",
    "consumer prices",
    "producer prices",

    # Economic growth
    "Bruttoinlandsprodukt",
    "BIP",
    "Wirtschaftswachstum",
    "Konjunktur",
    "Konjunkturprognose",
    "Wachstumsprognose",
    "Industrieproduktion",
    "Auftragseingänge",
    "GDP",
    "economic growth",
    "economic outlook",
    "industrial production",

    # Labour market
    "Arbeitslosenquote",
    "Arbeitslosigkeit",
    "Beschäftigung",
    "Lohnentwicklung",
    "unemployment",
    "employment",
    "wage growth",

    # Economic indicators
    "Geschäftsklimaindex",
    "Einkaufsmanagerindex",
    "Verbrauchervertrauen",
    "Konsumklima",
    "PMI",
    "consumer confidence",

    # Financial markets
    "Wechselkurs",
    "Anleiherenditen",
    "Ölpreis",
    "Gaspreis",
    "Rohstoffpreise",
    "exchange rate",
    "bond yields",
    "oil prices",
    "Ölpreise",
    "Gaspreise",
    "Wechselkurse",
    "Anleiherendite",
    "Rohstoffpreis",
    "Energiepreise",
    "Energiepreis",
    "Kooperation",
    "kooperieren",
    "strategische Zusammenarbeit",
    "Schutzplattform",
    "Dividende",
    "Rekordmonat",
    "Produktionskapazität",
    "Kapazitätserweiterung",
]


LOW_IMPACT_KEYWORDS = [
    "Golf",
    "Golfturnier",
    "PGA",
    "Championship",
    "Sportveranstaltung",
    "Spendenaktion",
    "Charity",
    "Auszeichnung",
    "Partnerauszeichnung",
    "Zertifizierung",
    "Premium-Zertifizierung",
    "Jubiläum",
    "award",
    "tournament"

]
def is_local_announcement(article):

    title = article.get("title") or ""
    source = article.get("source") or ""

    if not (
        "telekom" in title.lower()
        or "presseportal deutsche telekom" in source.lower()
    ):
        return False

    network = re.search(
        r"\b(?:glasfaser\w*|mobilfunk\w*)\b",
        title,
        re.IGNORECASE
    )

    if not network:
        return False

    local_patterns = [
        r"\binfomobil\b",
        r"\bspatenstich\b",
        r"\b(?:verbessert|erweitert|startet)\b.*\b(?:in|im)\b",
        r"\bglasfaser für\b"
    ]

    return any(
        re.search(pattern, title, re.IGNORECASE)
        for pattern in local_patterns
    )
def find_financial_patterns(text):

    patterns = {
        "profit_change":
            r"\b(?:Gewinn|Verlust|Jahresüberschuss|EBIT|EBITDA)\b"
            r"(?:[ \t]+[\w-]+){0,8}[ \t]+"
            r"(?:steigt|sinkt|fällt|wächst|schrumpft|klettert|sackt)\b",

        "revenue_change":
            r"\bUmsatz\b"
            r"(?:[ \t]+[\w-]+){0,8}[ \t]+"
            r"(?:steigt|sinkt|fällt|wächst|schrumpft|klettert)\b"
    }

    matches = []

    for name, pattern in patterns.items():

        if re.search(pattern, text, re.IGNORECASE):
            matches.append(name)

    return matches
def evaluate_economic_relevance(article):

    title = article.get("title") or ""
    summary = article.get("summary") or ""
    content = article.get("content") or ""

    text = " ".join([title, summary, content])

    high_title = (
            find_keywords(title, HIGH_IMPACT_KEYWORDS)
            + find_financial_patterns(title)
    )

    high_text = (
            find_keywords(text, HIGH_IMPACT_KEYWORDS)
            + find_financial_patterns(text)
    )

    medium_title = find_keywords(
        title, MEDIUM_IMPACT_KEYWORDS
    )

    medium_text = find_keywords(
        text, MEDIUM_IMPACT_KEYWORDS
    )

    low_title = find_keywords(
        title, LOW_IMPACT_KEYWORDS
    )

    low_text = find_keywords(
        text, LOW_IMPACT_KEYWORDS
    )

    if high_title:
        score = 95
        category = "high"

    elif is_local_announcement(article):
        score = 20
        category = "low"

    elif medium_title:
        score = 75
        category = "medium"

    elif low_title:
        score = 20
        category = "low"

    elif high_text:
        score = 80
        category = "high"

    elif medium_text:
        score = 60
        category = "medium"

    elif low_text:
        score = 20
        category = "low"

    else:
        score = 40
        category = "unclear"

    return {
        **article,
        "economic_score": score,
        "economic_category": category,
        "economic_keywords": list(dict.fromkeys(
            high_text + medium_text + low_text
        ))
    }
if __name__ == "__main__":

    tests = [
        {
            "title": "BMW meldet Gewinnwarnung"
        },
        {
            "title": "Golf live bei BMW PGA Championship"
        },
        {
            "title": "Adidas startet Spendenaktion"
        },
        {
            "title": "SAP erhält Premium-Zertifizierung"
        },
        {
            "title": "Mercedes plant Batterietausch bis 2028"
        },
        {
            "title": "Deutsche Umwelthilfe gewinnt Klimaklage gegen Adidas"
        },
        {
            "title": "Rheinmetall erhält Großauftrag"
        },
        {
            "title": "EZB beschließt weitere Zinssenkung"
        },
        {
            "title": "ECB monetary policy decisions"
        },
        {
            "title": "Inflationsrate in Deutschland steigt"
        },
        {
            "title": "Deutschland droht eine Rezession"
        },
        {
            "title": "Industrieproduktion geht deutlich zurück"
        },
        {
            "title": "US unemployment rate increases"
        },
        {
            "title": "DAX unter Druck wegen steigender Ölpreise"
        },
        {
            "title": "BMW veranstaltet internationales Golfturnier"
        },
    ]

    for article in tests:

        result = evaluate_economic_relevance(article)

        print("\nTitle:", result["title"])
        print("Economic score:", result["economic_score"])
        print("Category:", result["economic_category"])
        print("Keywords:", result["economic_keywords"])
        print("-" * 60)