import re
from configs.market import WATCHLIST

DAX_KEYWORDS = [
    "DAX",
    "DAX 40",
    "German stock market",
    "deutscher Aktienmarkt",
    "Frankfurter Börse"
]

MACRO_KEYWORDS = [
    "Inflation",
    "Leitzins",
    "Zinssenkung",
    "Zinserhöhung",
    "Geldpolitik",
    "Konjunktur",
    "Rezession",
    "Bruttoinlandsprodukt",
    "Wirtschaftswachstum",
    "Arbeitslosigkeit",
    "Verbraucherpreise",
    "Handelszölle",
    "Exporte",
    "Finanzstabilität",
    "interest rate",
    "monetary policy",
    "economic growth",
    "recession",
    "GDP",
    "unemployment",
    "financial stability",
    "tariffs",
    "Industrieproduktion",
    "Industrieaufträge",
    "Auftragseingänge",
    "Auftragseingang",
    "Industriekonjunktur",
    "Produktionsindex",
    "Einkaufsmanagerindex",
    "Geschäftsklimaindex",
    "Verbrauchervertrauen",
    "Konsumklima",
    "Einzelhandelsumsatz",
    "industrial production",
    "factory orders",
    "manufacturing",
    "consumer confidence",
    "retail sales",
    "Ölpreise",
    "Ölpreis",
    "Gaspreise",
    "Energiepreise",
    "Rohstoffpreise",
    "Wechselkurse",
    "oil prices",
    "energy prices",
    "exchange rates",
]

HIGH_IMPACT_MACRO_KEYWORDS = [
    "Zinsentscheidung",
    "Leitzinssenkung",
    "Leitzinserhöhung",
    "Zinssenkung",
    "Zinserhöhung",
    "Inflationsrate",
    "Verbraucherpreisindex",
    "Rezession",
    "Bruttoinlandsprodukt",
    "Handelszölle",
    "Konjunkturprognose",
    "rate cut",
    "rate hike",
    "monetary policy decisions",
    "inflation rate",
    "consumer price index",
    "gross domestic product",
    "GDP",
    "recession",
    "tariffs",
    "economic forecast"
]

SECTORS = {
    "automotive": {
        "tickers": [
            "BMW.DE",
            "MBG.DE",
            "VOW3.DE",
            "P911.DE",
            "PAH3.DE"
        ],
        "keywords": [
            "Autoindustrie",
            "Automobilindustrie",
            "Autohersteller",
            "Autozölle",
            "Elektromobilität",
            "automotive industry",
            "automakers",
            "car tariffs",
            "electric vehicles"
        ]
    },

    "banking": {
        "tickers": [
            "DBK.DE",
            "CBK.DE"
        ],
        "keywords": [
            "Bankensektor",
            "Bankenkrise",
            "Leitzins",
            "Leitzinsen",
            "Zinssenkung",
            "Zinserhöhung",
            "banking sector",
            "banking crisis",
            "interest rate cut",
            "interest rate hike"
        ]
    },

    "technology": {
        "tickers": [
            "SAP.DE",
            "IFX.DE"
        ],
        "keywords": [
            "Halbleiter",
            "Chipindustrie",
            "Softwarebranche",
            "semiconductor",
            "semiconductors",
            "software industry"
        ]
    },

    "defense": {
        "tickers": [
            "RHM.DE",
            "AIR.DE",
            "HAG.DE",
            "MTX.DE"
        ],
        "keywords": [
            "Rüstungsausgaben",
            "Verteidigungsausgaben",
            "Rüstungsindustrie",
            "Verteidigungsbudget",
            "defense spending",
            "military spending",
            "defence spending"
        ]
    },

    "energy": {
        "tickers": [
            "RWE.DE",
            "EOAN.DE",
            "ENR.DE"
        ],
        "keywords": [
            "Energiemarkt",
            "Energiepreise",
            "Strompreise",
            "Gaspreise",
            "Energieversorgung",
            "energy prices",
            "electricity prices",
            "gas prices"
        ]
    }
}

COMPANY_ALIASES = {
    "SAP.DE": ["SAP"],
    "VOW3.DE": ["VW", "Volkswagen"],
    "MBG.DE": ["Mercedes", "Mercedes-Benz"],
    "DTE.DE": ["Telekom", "Deutsche Telekom"],
    "DBK.DE": ["Deutsche Bank"],
    "SIE.DE": ["Siemens"],
    "RHM.DE": ["Rheinmetall"],
    "BMW.DE": ["BMW"],
    "ALV.DE": ["Allianz"],
    "IFX.DE": ["Infineon"],
    "HEN3.DE": ["Henkel"]
}


def find_keywords(text, keywords):
    matches = []

    for keyword in keywords:

        pattern = r"\b" + re.escape(keyword) + r"\b"

        if re.search(pattern, text, re.IGNORECASE):
            matches.append(keyword)

    return matches
def find_company_keywords(text, keywords):

    exclusions = {
        "fresenius": r"\bFresenius\s+Medical\s+Care\b",
        "siemens": r"\bSiemens\s+(?:Energy|Healthineers)\b"
    }

    matches = []

    for keyword in keywords:

        search_text = text

        pattern = exclusions.get(keyword.lower())

        if pattern:
            search_text = re.sub(
                pattern,
                " ",
                search_text,
                flags=re.IGNORECASE
            )

        matches.extend(
            find_keywords(search_text, [keyword])
        )

    return matches


def detect_sectors(text):
    matched_sectors = []
    matched_keywords = []
    affected_tickers = set()

    for sector, config in SECTORS.items():

        matches = find_keywords(
            text,
            config["keywords"]
        )

        if matches:

            matched_sectors.append(sector)
            matched_keywords.extend(matches)

            for ticker in config["tickers"]:

                if ticker in WATCHLIST:
                    affected_tickers.add(ticker)

    return {
        "sectors": matched_sectors,
        "keywords": matched_keywords,
        "tickers": sorted(affected_tickers)
    }


def calculate_macro_score(article):
    title = article.get("title") or ""
    summary = article.get("summary") or ""
    content = article.get("content") or ""

    all_keywords = (
            MACRO_KEYWORDS
            + HIGH_IMPACT_MACRO_KEYWORDS
    )

    if find_keywords(title, HIGH_IMPACT_MACRO_KEYWORDS):
        return 85

    if find_keywords(summary, HIGH_IMPACT_MACRO_KEYWORDS):
        return 75

    if find_keywords(title, all_keywords):
        return 70

    if find_keywords(summary, all_keywords):
        return 55

    if find_keywords(content, all_keywords):
        return 50

    return 0


def classify_article(article, companies=None):
    if companies is None:
        companies = {
            company: COMPANY_ALIASES.get(ticker, [])
            for ticker, company in WATCHLIST.items()
        }

    headline_text = " ".join([
        article.get("title") or "",
        article.get("summary") or ""
    ])

    text = " ".join([
        headline_text,
        article.get("content") or ""
    ])

    dax_matches = find_keywords(text, DAX_KEYWORDS)

    macro_matches = find_keywords(
        text,
        MACRO_KEYWORDS + HIGH_IMPACT_MACRO_KEYWORDS
    )

    company_matches = []
    company_keywords = []

    company_matches = []
    company_keywords = []

    for company, aliases in companies.items():

        keywords = [company] + aliases

        matches = find_company_keywords(text, keywords)

        if matches:
            company_matches.append(company)
            company_keywords.extend(matches)

    direct_tickers = [
        ticker
        for ticker, company in WATCHLIST.items()
        if company in company_matches
    ]

    sector_result = detect_sectors(headline_text)
    sector_tickers = sector_result["tickers"]

    affected_tickers = sorted(
        set(direct_tickers + sector_tickers)
    )

    affected_companies = [
        WATCHLIST[ticker]
        for ticker in affected_tickers
    ]

    # Relevance classification

    macro_score = calculate_macro_score(article)

    if dax_matches:
        category = "direct"
        score = 100

    elif company_matches:
        category = "company"
        score = 90

    elif macro_score > 80:
        category = "macro"
        score = macro_score

    elif sector_result["sectors"]:
        category = "sector"
        score = 80

    elif macro_score > 0:
        category = "macro"
        score = macro_score

    else:
        category = "irrelevant"
        score = 0

    return {
        **article,
        "relevance_category": category,
        "relevance_score": score,
        "matched_keywords": list(dict.fromkeys(
            dax_matches
            + macro_matches
            + company_keywords
            + sector_result["keywords"]
        )),
        "affected_sectors": sector_result["sectors"],
        "affected_companies": affected_companies,
        "affected_tickers": affected_tickers,
        "direct_tickers": direct_tickers,
        "sector_tickers": sector_tickers
    }


def filter_news(articles, companies=None, min_score=70):
    relevant_articles = []

    for article in articles:

        classified = classify_article(article, companies)

        if classified["relevance_score"] >= min_score:
            relevant_articles.append(classified)

    relevant_articles.sort(
        key=lambda article: article["relevance_score"],
        reverse=True
    )

    return relevant_articles


if __name__ == "__main__":

    from intelligence_engine.news_fetcher import fetch_news

    news = fetch_news()

    companies = {
        company: COMPANY_ALIASES.get(ticker, [])
        for ticker, company in WATCHLIST.items()
    }

    print(f"\nMonitoring {len(companies)} companies")

    # Institutional sources for automated analysis
    analysis_sources = ["ECB", "Bundesbank", "Destatis"]

    analysis_news = [
        article for article in news
        if article["source"] in analysis_sources
    ]

    relevant_news = filter_news(analysis_news, companies)

    print(f"\nTotal articles: {len(news)}")
    print(f"Articles evaluated: {len(analysis_news)}")
    print(f"Relevant articles: {len(relevant_news)}")

    for article in relevant_news:
        print("\nTitle:", article["title"])
        print("Source:", article["source"])
        print("Category:", article["relevance_category"])
        print("Score:", article["relevance_score"])
        print("Keywords:", article["matched_keywords"])
        print("Companies:", article["affected_companies"])
        print("Tickers:", article["affected_tickers"])
        print("Sectors:", article["affected_sectors"])
        print("Direct tickers:", article["direct_tickers"])
        print("Sector tickers:", article["sector_tickers"])
        print("-" * 70)
    test_article = {
        "title": "SAP erhöht Gewinnprognose",
        "summary": "Das Unternehmen erwartet steigende Umsätze.",
        "content": ""
    }

    print("\nCOMPANY FILTER TEST:")
    print(classify_article(test_article, companies))
    sector_test = {
        "title": "USA kündigen neue Autozölle an",
        "summary": "Die Autoindustrie steht unter Druck.",
        "content": ""
    }

    print("\nSECTOR FILTER TEST:")
    print(classify_article(sector_test, companies))

    macro_tests = [
        {
            "title": "EZB kündigt Zinssenkung an",
            "summary": "",
            "content": ""
        },
        {
            "title": "Inflation steigt erneut",
            "summary": "",
            "content": ""
        },
        {
            "title": "Spielekonsolen werden teurer",
            "summary": "Die Verbraucherpreise steigen.",
            "content": ""
        }
    ]

    print("\nMACRO SCORE TEST:")

    for article in macro_tests:
        result = classify_article(article, companies)

        print(
            result["title"],
            "| Score:",
            result["relevance_score"]
        )
