import torch

from functools import lru_cache

from transformers import (
    AutoTokenizer,
    AutoModelForSequenceClassification
)

from configs.news_sentiment import (
    SENTIMENT_MODEL,
    SENTIMENT_MAX_TOKENS,
    SENTIMENT_DEVICE
)
import re

from intelligence_engine.relevance_filter import classify_article

from configs.news_sentiment import (
    SENTIMENT_CONTRAST_PATTERN,
    SENTIMENT_EXPECTATION_PATTERN
)

@lru_cache(maxsize=1)
def load_sentiment_model():

    tokenizer = AutoTokenizer.from_pretrained(
        SENTIMENT_MODEL
    )

    model = AutoModelForSequenceClassification.from_pretrained(
        SENTIMENT_MODEL,
        use_safetensors=True
    )

    model.to(SENTIMENT_DEVICE)
    model.eval()

    return tokenizer, model


def analyze_sentiment(text):

    if not text or not text.strip():

        return {
            "sentiment": None,
            "sentiment_score": None,
            "sentiment_confidence": None,
            "sentiment_probabilities": None
        }

    tokenizer, model = load_sentiment_model()

    inputs = tokenizer(
        text,
        return_tensors="pt",
        truncation=True,
        max_length=SENTIMENT_MAX_TOKENS
    )

    inputs = inputs.to(SENTIMENT_DEVICE)

    with torch.inference_mode():

        outputs = model(**inputs)

        probabilities = torch.softmax(
            outputs.logits,
            dim=-1
        )[0]

    scores = {
        model.config.id2label[i].lower(): float(value)
        for i, value in enumerate(probabilities)
    }

    sentiment = max(scores, key=scores.get)

    sentiment_score = (
        scores["positive"] - scores["negative"]
    )

    return {
        "sentiment": sentiment,
        "sentiment_score": round(sentiment_score, 4),
        "sentiment_confidence": round(
            scores[sentiment] * 100, 2
        ),
        "sentiment_probabilities": scores
    }
def has_expectation_conflict(text):

    contrast = re.search(
        SENTIMENT_CONTRAST_PATTERN,
        text,
        re.IGNORECASE
    )

    expectation = re.search(
        SENTIMENT_EXPECTATION_PATTERN,
        text,
        re.IGNORECASE
    )

    return bool(contrast and expectation)
def analyze_article_sentiment(article):

    result = {
        **article,
        "sentiment": None,
        "sentiment_score": None,
        "sentiment_confidence": None,
        "sentiment_probabilities": None,
        "sentiment_ticker": None,
        "sentiment_status": "not_analyzed"
    }

    title = article.get("title") or ""
    summary = article.get("summary") or ""
    content = article.get("content") or ""

    text = "\n".join(
        dict.fromkeys(
            part.strip()
            for part in [title, summary, content]
            if part.strip()
        )
    )

    if not text:
        result["sentiment_status"] = "no_text"
        return result

    classified = classify_article(article)
    tickers = classified["direct_tickers"]

    result.update(analyze_sentiment(text))

    if has_expectation_conflict(title):
        result["sentiment_status"] = "expectation_conflict"
        return result

    if len(tickers) == 1:
        result["sentiment_ticker"] = tickers[0]

    result["sentiment_status"] = "analyzed"

    return result