NEWS_SOURCES = {
    "ECB":
        "https://www.ecb.europa.eu/rss/press.html",

    "Bundesbank":
        "https://www.bundesbank.de/service/rss/de/633286/feed.rss",

    "Destatis":
        "https://www.destatis.de/SiteGlobals/Functions/RSSFeed/DE/RSSNewsfeed/Aktuell.xml",

    "Börse Frankfurt":
        "https://api.boerse-frankfurt.de/v1/feeds/news.rss",

    "Handelsblatt Unternehmen":
        "https://feeds.cms.handelsblatt.com/unternehmen",

    "Handelsblatt Marktberichte":
        "https://feeds.cms.handelsblatt.com/marktberichte",

    "Tagesschau Wirtschaft":
        "https://www.tagesschau.de/wirtschaft/index~rss2.xml"
}

EXTERNAL_SOURCES = {
    "FAZ": "https://www.faz.net/aktuell/finanzen/",
    "EQS": "https://www.eqs-news.com/de/"
}
COMPANY_NEWS_SOURCES = {
    "Presseportal Wirtschaft":
        "https://www.presseportal.de/rss/wirtschaft.rss2",

    "Presseportal Finanzen":
        "https://www.presseportal.de/rss/finanzen.rss2",

    "wallstreetONLINE Unternehmen":
        "https://www.wallstreet-online.de/rss/nachrichten-unternehmen.xml",

    "wallstreetONLINE Aktien":
        "https://www.wallstreet-online.de/rss/nachrichten-aktien-indizes.xml",

    "wallstreetONLINE Ad-hoc":
        "https://www.wallstreet-online.de/rss/nachrichten-ad-hocs.xml",
    "FinanzNachrichten DAX":
        "https://www.finanznachrichten.de/rss-germany-40-nachrichten-1",
    "FinanzNachrichten Ad-hoc":
        "https://www.finanznachrichten.de/rss-aktien-adhoc",
}
NEWSROOM_IDS = {
    "Beiersdorf": 8057,
    "Brenntag": 108645,
    "Daimler Truck": 141448,
    "Deutsche Börse": 31512,
    "DHL Group": 30097,
    "Fresenius": 9276,
    "Fresenius Medical Care": 9281,
    "GEA Group": 33230,
    "Hannover Rück": 18276,
    "Heidelberg Materials": 8044,
    "Hochtief": 17053,
    "Symrise": 179145
}
TARGETED_NEWS_SOURCES = {
    "MRK.DE": {
        "Handelsblatt Google News Merck":
            "https://news.google.com/rss/search?q=Merck+site:handelsblatt.com+when:30d&hl=de&gl=DE&ceid=DE:de"
    },

    "DTG.DE": {
        "Handelsblatt Google News Daimler Truck":
            "https://news.google.com/rss/search?q=%22Daimler+Truck%22+site:handelsblatt.com+when:30d&hl=de&gl=DE&ceid=DE:de"
    }
}
GENERAL_MAX_PER_SOURCE = 20
COMPANY_MAX_PER_SOURCE = 30
TARGETED_MAX_PER_SOURCE = 50

TARGETED_LOOKBACK_DAYS = 30

INSTITUTIONAL_SOURCES = [
    "ECB",
    "Bundesbank",
    "Destatis"
]