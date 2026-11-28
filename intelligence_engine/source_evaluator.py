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

def identify_publisher(article):

    source = article.get("source") or ""
    summary = article.get("summary") or ""
    title = article.get("title") or ""

    if source.startswith("Presseportal"):

        if "(ots)" in summary[:250] and ":" in summary:

            publisher = summary.split(":", 1)[0].strip()

            if 0 < len(publisher) <= 120:
                return publisher

        return "Unknown publisher"

    if source.startswith("wallstreetONLINE"):

        if title.lower().startswith("eqs-adhoc"):
            return "EQS distribution"

        return "Unknown publisher"

    for name in SOURCE_PROFILES:

        if source.startswith(name):
            return name

    return "Unknown publisher"
def evaluate_source(article):

    source = article.get("source") or ""
    title = article.get("title") or ""
    summary = article.get("summary") or ""
    content = article.get("content") or ""

    publisher = identify_publisher(article)

    score = 40
    source_type = "unknown"

    for name, profile in SOURCE_PROFILES.items():

        if source.startswith(name):

            score = profile["score"]
            source_type = profile["type"]

            break

    if (
        source.startswith("wallstreetONLINE")
        and title.lower().startswith("eqs-adhoc")
    ):
        score = 90
        source_type = "regulatory_disclosure"

    if content.strip():
        information_level = "full_content"

    elif summary.strip():
        information_level = "summary"

    else:
        information_level = "headline_only"

    return {
        **article,
        "publisher": publisher,
        "source_score": score,
        "source_type": source_type,
        "information_level": information_level,
        "independently_verified": False,
        "ai_usage_status": "review_required"
    }
if __name__ == "__main__":

    tests = [
        {
            "title": "ECB monetary policy decisions",
            "source": "ECB",
            "content": "Official monetary policy statement."
        },
        {
            "title": "Klage gegen Mercedes",
            "source": "Presseportal Mercedes-Benz",
            "summary": "Deutsche Umwelthilfe e.V.: Berlin (ots) - Gericht entscheidet."
        },
        {
            "title": "EQS-Adhoc: Deutsche Börse AG: Acquisition",
            "source": "wallstreetONLINE Ad-hoc",
            "summary": "Official company announcement."
        },
        {
            "title": "DAX steigt deutlich",
            "source": "Handelsblatt Marktberichte",
            "summary": "Der deutsche Aktienmarkt legt zu."
        }
    ]

    for article in tests:

        result = evaluate_source(article)

        print("\nTitle:", result["title"])
        print("Publisher:", result["publisher"])
        print("Source score:", result["source_score"])
        print("Source type:", result["source_type"])
        print("Information:", result["information_level"])
        print("Verified:", result["independently_verified"])
        print("AI usage:", result["ai_usage_status"])
        print("-" * 60)