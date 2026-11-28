
import argparse
import json
import re

from collections import Counter
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

INPUT = ROOT / "data/ml/articles.archive.full.2022-2026.jsonl"
OUTPUT = ROOT / "data/ml/articles.enriched.jsonl"


RISK_PATTERNS = {
    95: r"\b(?:insolvenz|bankruptcy|insolvency)\b",
    85: r"\b(?:gewinnwarnung|profit warning|betrug|fraud)\b",
    75: r"\b(?:produktionsstopp|gewinn(?:einbruch|rückgang)|"
        r"profit decline|production halt)\b",
    65: r"\b(?:klage|lawsuit|rückruf|recall|stellenabbau|layoffs)\b",
}


def valid_number(value, minimum, maximum):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
        and minimum <= value <= maximum
    )


def calculate_risk(title, economic_relevance, probabilities):

    negative = probabilities["negative"]
    neutral = probabilities["neutral"]

    # Risk arising from negative economic news.
    sentiment_risk = economic_relevance * negative

    # Additional risk arising from explicit adverse events.
    event_severity = max(
        (
            severity
            for severity, pattern in RISK_PATTERNS.items()
            if re.search(pattern, title, re.IGNORECASE)
        ),
        default=0
    )

    event_risk = event_severity * (
        negative + 0.5 * neutral
    )

    return round(
        min(100, max(sentiment_risk, event_risk)),
        2
    )


def enrich_article(
    article,
    *,
    analyzer,
    economic_analyzer,
    research_reconstructed=False,
    enriched_at
):

    from ml_engine.features import timestamp

    available = timestamp(article["available_at"])
    published = timestamp(article["published_at"])

    if available < published:
        raise ValueError("Article available before publication")

    title = article["title"]

    # Historical archive contains headlines.
    # Do not retrieve newer article versions.
    analyzer_input = {
        "title": title,
        "summary": "",
        "content": "",
        "source": article.get("provider", "")
    }

    analyzed = analyzer(analyzer_input)

    result = {
        **article,
        "sentiment": None,
        "sentiment_score": None,
        "sentiment_confidence": None,
        "economic_impact_score": None,
        "risk_score": None,
        "sentiment_status": analyzed.get(
            "sentiment_status"
        ),
        "enriched_at": enriched_at,
        "enrichment_model": "finbert-multilingual-v2",
        "enrichment_basis": (
            "reconstructed_research"
            if research_reconstructed
            else "observed"
        ),
        "enrichment_scores_available_at": (
            available.isoformat()
            if research_reconstructed
            else enriched_at
        )
    }

    # Avoid assigning general or ambiguous sentiment
    # to an individual company.
    if (
        analyzed.get("sentiment_status") != "analyzed"
        or analyzed.get("sentiment_ticker") != article["ticker"]
    ):
        result["sentiment_status"] = "ambiguous"
        return result

    raw_sentiment = analyzed.get("sentiment_score")

    if not valid_number(raw_sentiment, -1, 1):
        return result

    economic_relevance = article.get(
        "economic_relevance_score"
    )

    if not valid_number(economic_relevance, 0, 100):

        economic_result = economic_analyzer(
            analyzer_input
        )

        economic_relevance = economic_result.get(
            "economic_score"
        )

    sentiment = raw_sentiment * 100

    result.update({
        "sentiment": analyzed.get("sentiment"),
        "sentiment_score": round(sentiment, 2),
        "sentiment_confidence": analyzed.get(
            "sentiment_confidence"
        )
    })

    if valid_number(economic_relevance, 0, 100):

        result["economic_impact_score"] = round(
            raw_sentiment * economic_relevance,
            2
        )

        probabilities = analyzed.get(
            "sentiment_probabilities"
        ) or {}

        if all(
            valid_number(probabilities.get(key), 0, 1)
            for key in ("positive", "negative", "neutral")
        ):
            result["risk_score"] = calculate_risk(
                title,
                economic_relevance,
                probabilities
            )

    return result


def enrich_archive(
    input_path,
    output_path,
    *,
    research_reconstructed=False
):

    from ml_engine.dataset import read_articles

    from intelligence_engine.sentiment_analyzer import (
        analyze_article_sentiment
    )

    from intelligence_engine.financial_analyzer import (
        evaluate_economic_relevance
    )

    input_path = Path(input_path)
    output_path = Path(output_path)

    if input_path.resolve() == output_path.resolve():
        raise ValueError("Original archive must be preserved")

    articles = read_articles(input_path)

    if not articles:
        raise ValueError("Historical archive is empty")

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary = output_path.with_suffix(".jsonl.tmp")

    counters = Counter()
    enriched_at = datetime.now(timezone.utc).isoformat()

    print(f"Articles loaded: {len(articles)}")
    print("Starting historical news enrichment...")

    try:

        with temporary.open(
            "w",
            encoding="utf-8"
        ) as file:

            for index, article in enumerate(
                articles,
                start=1
            ):

                result = enrich_article(
                    article,
                    analyzer=analyze_article_sentiment,
                    economic_analyzer=evaluate_economic_relevance,
                    research_reconstructed=research_reconstructed,
                    enriched_at=enriched_at
                )

                file.write(
                    json.dumps(
                        result,
                        ensure_ascii=False,
                        allow_nan=False
                    ) + "\n"
                )

                counters["total"] += 1

                for field in (
                    "sentiment_score",
                    "economic_impact_score",
                    "risk_score"
                ):
                    if result[field] is not None:
                        counters[field] += 1

                counters[result["sentiment_status"]] += 1

                if index % 100 == 0 or index == len(articles):

                    print(
                        f"[{index}/{len(articles)}] "
                        f"Sentiment: {counters['sentiment_score']} | "
                        f"Impact: {counters['economic_impact_score']} | "
                        f"Risk: {counters['risk_score']}",
                        flush=True
                    )

        temporary.replace(output_path)

    except Exception:

        temporary.unlink(missing_ok=True)
        raise

    print("\nEnrichment complete.")

    for name, count in counters.items():
        print(f"{name}: {count}")

    print(f"\nSaved to: {output_path}")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        type=Path,
        default=INPUT
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT
    )

    parser.add_argument(
        "--research-reconstructed",
        action="store_true",
        help="Enable retrospective text scoring for research."
    )

    args = parser.parse_args()

    enrich_archive(
        args.input,
        args.output,
        research_reconstructed=args.research_reconstructed
    )


if __name__ == "__main__":
    main()
