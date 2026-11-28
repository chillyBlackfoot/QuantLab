from datetime import datetime, timezone
from bs4 import BeautifulSoup
import requests
import feedparser
from pypdf import PdfReader
from io import BytesIO
from urllib.parse import urlparse, urljoin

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

def clean_text(text):

    return BeautifulSoup(
        text or "",
        "html.parser"
    ).get_text(" ", strip=True)


def format_date(entry, field="published_parsed"):

    date = entry.get(field)

    if date:
        return datetime(
            *date[:6],
            tzinfo=timezone.utc
        ).isoformat()

    return None
def get_summary(entry):

    summary = clean_text(entry.get("summary", ""))

    if summary:
        return summary

    for content in entry.get("content", []):

        text = clean_text(content.get("value", ""))

        if text:
            return text

    return ""
def extract_pdf_text(content):

    try:
        reader = PdfReader(BytesIO(content))

        pages = []

        for page in reader.pages:
            text = page.extract_text()

            if text:
                pages.append(text)

        return "\n".join(pages)

    except Exception as error:
        print(f"PDF extraction error: {error}")
        return ""


def fetch_article_content(url):

    url = url.replace(
        "ecb.europa.eu//",
        "ecb.europa.eu/"
    )

    allowed_domains = [
        "www.ecb.europa.eu",
        "www.bundesbank.de"
    ]

    if urlparse(url).hostname not in allowed_domains:
        return ""

    try:
        response = requests.get(url, timeout=15)
        response.raise_for_status()

        if urlparse(response.url).hostname not in allowed_domains:
            return ""

        content_type = response.headers.get(
            "Content-Type", ""
        ).lower()

        # PDF extraction
        if (
            "application/pdf" in content_type
            or response.content.startswith(b"%PDF-")
        ):
            print("PDF detected:", url)
            return extract_pdf_text(response.content)

        # HTML extraction
        soup = BeautifulSoup(
            response.content,
            "html.parser"
        )

        # Find linked PDF documents on Bundesbank pages
        if urlparse(response.url).hostname == "www.bundesbank.de":

            for link in soup.find_all("a", href=True):

                pdf_url = urljoin(
                    response.url,
                    link["href"]
                )

                if not urlparse(pdf_url).path.lower().endswith(".pdf"):
                    continue

                if urlparse(pdf_url).hostname not in allowed_domains:
                    continue

                try:
                    pdf_response = requests.get(
                        pdf_url,
                        timeout=15
                    )

                    pdf_response.raise_for_status()

                    if urlparse(pdf_response.url).hostname not in allowed_domains:
                        continue

                    if not pdf_response.content.startswith(b"%PDF-"):
                        continue

                    text = extract_pdf_text(
                        pdf_response.content
                    )

                    if text.strip():
                        print("Linked PDF extracted successfully")
                        return text

                except requests.RequestException:
                    continue

        selectors = [
            "main .section",
            ".ecb-pressContent",
            "main article",
            "article",
            "main",
            "#content",
            "#main-wrapper"
        ]

        for selector in selectors:

            sections = soup.select(selector)

            text = "\n".join(
                section.get_text(" ", strip=True)
                for section in sections
            )

            if len(text) > 200:
                print("Successful selector:", selector)
                return text

        print("No content found:", url)
        return ""

    except requests.RequestException as error:

        print(f"Error fetching content: {error}")
        return ""



def fetch_news(max_per_source=20, sources=None):

    if sources is None:
        sources = NEWS_SOURCES

    articles = []

    for name, url in sources.items():

        try:
            response = requests.get(url, timeout=15)
            response.raise_for_status()

            feed = feedparser.parse(response.content)

            if not feed.version:
                print(f"Invalid feed: {name}")
                continue

            for entry in feed.entries[:max_per_source]:
                if name.startswith("wallstreetONLINE"):

                    path = urlparse(
                        entry.get("link", "")
                    ).path

                    if not path.startswith("/nachricht/"):
                        continue
                article = {
                    "title": clean_text(entry.get("title", "")),
                    "source": name,
                    "published_at": format_date(entry),
                    "updated_at": format_date(entry, "updated_parsed"),
                    "url": entry.get("link", ""),
                    "summary": get_summary(entry),
                    "content": ""
                }

                if name in ["ECB", "Bundesbank"]:
                    if not article["summary"]:
                        article["content"] = fetch_article_content(
                            article["url"]
                        )

                articles.append(article)

            print(f"Successfully fetched: {name}")

        except requests.RequestException as error:
            print(f"Error fetching {name}: {error}")

    return articles




if __name__ == "__main__":

    news = fetch_news()

    print(f"\nTotal articles: {len(news)}")

    for source in NEWS_SOURCES:

        source_articles = [
            article for article in news
            if article["source"] == source
        ]

        with_summary = sum(
            1 for article in source_articles
            if article["summary"]
        )

        with_content = sum(
            1 for article in source_articles
            if article["content"]
        )

        print(
            f"{source}: "
            f"{with_summary}/{len(source_articles)} with summary | "
            f"{with_content}/{len(source_articles)} with content"
        )

    usable_articles = sum(
        1 for article in news
        if article["summary"] or article["content"]
    )

    print(
        f"\nArticles with text: "
        f"{usable_articles}/{len(news)}"
    )


