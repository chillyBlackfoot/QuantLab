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
    "recall",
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
    "market share",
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
COMPANY_EXCLUSIONS = {
    "fresenius": r"\bFresenius\s+Medical\s+Care\b",
    "siemens": r"\bSiemens\s+(?:Energy|Healthineers)\b"
}


FINANCIAL_PATTERNS = {
    "profit_change": (
        r"\b(?:Gewinn|Verlust|Jahresüberschuss|EBIT|EBITDA)\b"
        r"(?:[ \t]+[\w-]+){0,8}[ \t]+"
        r"(?:steigt|sinkt|fällt|wächst|schrumpft|klettert|sackt)\b"
    ),

    "revenue_change": (
        r"\bUmsatz\b"
        r"(?:[ \t]+[\w-]+){0,8}[ \t]+"
        r"(?:steigt|sinkt|fällt|wächst|schrumpft|klettert)\b"
    )
}


LOCAL_NETWORK_PATTERN = r"\b(?:glasfaser\w*|mobilfunk\w*)\b"

LOCAL_ANNOUNCEMENT_PATTERNS = [
    r"\binfomobil\b",
    r"\bspatenstich\b",
    r"\b(?:verbessert|erweitert|startet)\b.*\b(?:in|im)\b",
    r"\bglasfaser für\b"
]