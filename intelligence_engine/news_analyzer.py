
import requests
import feedparser


NEWS_SOURCES = {
    "ECB":
        "https://www.ecb.europa.eu/rss/press.html",

    "Bundesbank":
        "https://www.bundesbank.de/service/rss/de/633286/feed.rss",

    "Destatis":
        "https://www.destatis.de/SiteGlobals/Functions/RSSFeed/DE/RSSNewsfeed/Aktuell.xml",

    "Eurostat":
        "https://ec.europa.eu/eurostat/api/dissemination/catalogue/rss/en/statistics-update.rss",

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

def test_sources():

    for name, url in NEWS_SOURCES.items():

        print(f"\nTesting: {name}")

        try:
            response = requests.get(url, timeout=15)
            response.raise_for_status()

            feed = feedparser.parse(response.content)

            if not feed.version:
                print("Invalid RSS feed")
                continue

            print(f"Found {len(feed.entries)} articles")

            for article in feed.entries[:3]:
                print("-", article.get("title", "No title"))

        except requests.RequestException as error:
            print(f"Error: {error}")


if __name__ == "__main__":
    test_sources()