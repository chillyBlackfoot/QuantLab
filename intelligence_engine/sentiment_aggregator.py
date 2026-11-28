from statistics import mean


def calculate_sentiment_metrics(articles, ticker):

    analyzed = [
        article
        for article in articles
        if article.get("sentiment_status") == "analyzed"
        and article.get("sentiment_ticker") == ticker
        and article.get("sentiment_score") is not None
    ]

    total_count = len(articles)
    sentiment_count = len(analyzed)

    result = {
        "sentiment": None,
        "weighted_sentiment": None,
        "sentiment_confidence": None,
        "sentiment_count": sentiment_count,
        "positive_count": 0,
        "negative_count": 0,
        "neutral_count": 0,
        "sentiment_coverage": None
    }

    if total_count > 0:

        result["sentiment_coverage"] = round(
            sentiment_count / total_count,
            4
        )

    if not analyzed:
        return result

    result["sentiment"] = round(
        mean(
            article["sentiment_score"]
            for article in analyzed
        ),
        4
    )

    weighted_sum = 0
    total_weight = 0

    for article in analyzed:

        economic_weight = (
            article.get("economic_score", 0) or 0
        ) / 100

        source_weight = (
            article.get("source_score", 0) or 0
        ) / 100

        weight = economic_weight * source_weight

        weighted_sum += (
            article["sentiment_score"] * weight
        )

        total_weight += weight

    if total_weight > 0:

        result["weighted_sentiment"] = round(
            weighted_sum / total_weight,
            4
        )

    confidences = [
        article["sentiment_confidence"]
        for article in analyzed
        if article.get("sentiment_confidence") is not None
    ]

    if confidences:

        result["sentiment_confidence"] = round(
            mean(confidences),
            2
        )

    for category in ["positive", "negative", "neutral"]:

        result[f"{category}_count"] = sum(
            article.get("sentiment") == category
            for article in analyzed
        )

    return result

def calculate_impact_metrics(articles, ticker):

    impacts = []

    for article in articles:

        if article.get("sentiment_status") != "analyzed":
            continue

        if article.get("sentiment_ticker") != ticker:
            continue

        sentiment = article.get("sentiment_score")
        economic = article.get("economic_score")

        if sentiment is None or economic is None:
            continue

        impacts.append(sentiment * economic)

    return {
        "economic_impact": round(mean(impacts), 4) if impacts else None
    }
def aggregate_sentiment(ticker, articles_24h, articles_72h):

    results = {}

    windows = {
        "24h": articles_24h,
        "72h": articles_72h
    }

    for window, articles in windows.items():

        metrics = calculate_sentiment_metrics(
            articles,
            ticker
        )

        metrics.update(
            calculate_impact_metrics(
                articles,
                ticker
            )
        )

        for name, value in metrics.items():

            results[f"{name}_{window}"] = value

    return results