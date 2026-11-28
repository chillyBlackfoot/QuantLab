
import re

from datetime import datetime, timezone
from intelligence_engine.date_parser import extract_date_references
from configs.news_temporal import RECENT_DAYS

def classify_time(article, as_of=None, recent_days=RECENT_DAYS):

    as_of = as_of or datetime.now(timezone.utc)

    if as_of.tzinfo is None:
        raise ValueError("as_of must include a timezone")

    as_of = as_of.astimezone(timezone.utc)

    raw_date = article.get("published_at") or ""

    date_source = "published" if raw_date else "unknown"

    if not raw_date and article.get("updated_at"):
        raw_date = article["updated_at"]
        date_source = "updated"

    age_days = None

    # Publication date analysis

    try:
        published = datetime.fromisoformat(
            raw_date.replace("Z", "+00:00")
        )

        if published.tzinfo is None:
            raise ValueError("Missing timezone")

        age_days = (
            as_of - published
        ).total_seconds() / 86400

        if age_days < 0:
            publication_status = "not_yet_published"

        elif age_days <= recent_days:
            publication_status = "recent"

        else:
            publication_status = "historical"

    except (ValueError, TypeError, AttributeError):
        publication_status = "unknown_date"

    # Extract mentioned years

    text = " ".join([
        article.get("title") or "",
        article.get("summary") or "",
        article.get("content") or ""
    ])

    years = sorted({
        int(year)
        for year in re.findall(
            r"\b(?:19\d{2}|20\d{2}|2100)\b",
            text
        )
    })

    past_years = [
        year for year in years
        if year < as_of.year
    ]

    future_years = [
        year for year in years
        if year > as_of.year
    ]
    date_references = extract_date_references(
        text,
        raw_date if date_source == "published" else None
    )

    future_dates = [
        reference
        for reference in date_references
        if reference["end"] > as_of.date().isoformat()
    ]

    has_future_reference = bool(
        future_years or future_dates
    )

    if publication_status == "not_yet_published":
        temporal_context = "not_available"

    elif publication_status == "unknown_date":
        temporal_context = "unknown"


    elif publication_status == "recent" and has_future_reference:
        temporal_context = "future_outlook"


    elif publication_status == "historical" and has_future_reference:
        temporal_context = "historical_future_outlook"

    elif publication_status == "recent":
        temporal_context = "current_event"

    else:
        temporal_context = "historical_context"

    verification_status = (
        "unverified" if has_future_reference
        else "not_applicable"
    )

    return {
        **article,
        "date_used": raw_date or None,
        "date_source": date_source,
        "publication_status": publication_status,
        "age_days": (
            round(age_days, 1)
            if age_days is not None
            else None
        ),
        "mentioned_years": years,
        "past_years": past_years,
        "future_years": future_years,
        "date_references": date_references,
        "future_dates": future_dates,
        "has_future_reference": has_future_reference,
        "temporal_context": temporal_context,
        "verification_status": verification_status
    }

if __name__ == "__main__":

    tests = [
        {
            "title": "BMW meldet Gewinnwarnung",
            "published_at": "2026-11-26T12:00:00+00:00"
        },
        {
            "title": "BMW plant Investitionen bis 2028",
            "published_at": "2023-07-05T12:00:00+00:00"
        },
        {
            "title": "BMW berichtet über ein Urteil aus 2023",
            "published_at": "2026-11-26T12:00:00+00:00"
        },
        {
            "title": "SAP plant Ausbau bis 2030",
            "published_at": "2026-11-26T12:00:00+00:00"
        }
    ]

    reference_date = datetime(
        2026, 11, 27,
        tzinfo=timezone.utc
    )

    for article in tests:

        result = classify_time(
            article,
            as_of=reference_date
        )

        print("\nTitle:", result["title"])
        print("Status:", result["publication_status"])
        print("Age:", result["age_days"])
        print("Past years:", result["past_years"])
        print("Future years:", result["future_years"])
        print("Context:", result["temporal_context"])
        print("Verification:", result["verification_status"])
        print("-" * 60)