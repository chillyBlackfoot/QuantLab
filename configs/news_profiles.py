SOURCE_PROFILES = {
    "ECB": {
        "score": 95,
        "type": "institutional"
    },
    "Bundesbank": {
        "score": 95,
        "type": "institutional"
    },
    "Destatis": {
        "score": 95,
        "type": "official_statistics"
    },
    "Handelsblatt": {
        "score": 85,
        "type": "journalism"
    },
    "Tagesschau": {
        "score": 85,
        "type": "journalism"
    },
    "Börse Frankfurt": {
        "score": 80,
        "type": "market_reporting"
    },
    "Presseportal": {
        "score": 65,
        "type": "press_release"
    },
    "wallstreetONLINE": {
        "score": 65,
        "type": "financial_platform"
    }
}
SOURCE_PROFILES["FinanzNachrichten"] = SOURCE_PROFILES["wallstreetONLINE"].copy()
SOURCE_PROVIDERS = [
    "Presseportal",
    "wallstreetONLINE",
    "FinanzNachrichten",
    "Handelsblatt",
    "Tagesschau",
    "Börse Frankfurt",
    "Bundesbank",
    "Destatis",
    "ECB"
]
PUBLISHER_SEARCH_LENGTH = 250
PUBLISHER_MAX_LENGTH = 120

