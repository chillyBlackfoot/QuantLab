import re

from collections import Counter

from sklearn.feature_extraction import DictVectorizer
from sklearn.feature_extraction.text import TfidfTransformer
from sklearn.pipeline import Pipeline
import unicodedata

from configs.news_text import STOPWORDS

def build_term_counts(articles):

    counts = Counter()

    for article in articles:

        parts = [
            article.get("title") or "",
            article.get("summary") or "",
            article.get("content") or ""
        ]

        text = "\n".join(
            dict.fromkeys(
                part.strip()
                for part in parts
                if part.strip()
            )
        )

        text = unicodedata.normalize(
            "NFC",
            text.casefold()
        )

        tokens = re.findall(
            r"\b[^\W\d_][^\W_]+\b",
            text
        )

        tokens = [
            token
            for token in tokens
            if token not in STOPWORDS
        ]

        counts.update(tokens)

    return dict(counts)


def create_tfidf_pipeline():

    return Pipeline([
        (
            "vectorizer",
            DictVectorizer(sparse=True)
        ),
        (
            "tfidf",
            TfidfTransformer(
                norm="l2",
                use_idf=True,
                smooth_idf=True,
                sublinear_tf=True
            )
        )
    ])


def fit_tfidf(documents):

    pipeline = create_tfidf_pipeline()

    matrix = pipeline.fit_transform(documents)

    return pipeline, matrix


def transform_tfidf(pipeline, documents):

    return pipeline.transform(documents)
def aggregate_term_counts(articles):

    counts = Counter()

    for article in articles:

        article_counts = article.get("term_counts")

        if article_counts is None:

            article_counts = build_term_counts([article])

        filtered_counts = {
            term: count
            for term, count in article_counts.items()
            if term not in STOPWORDS
        }

        counts.update(filtered_counts)

    return dict(counts)


def aggregate_text_features(articles_24h, articles_72h):

    return {
        "term_counts_24h": aggregate_term_counts(articles_24h),
        "term_counts_72h": aggregate_term_counts(articles_72h)
    }