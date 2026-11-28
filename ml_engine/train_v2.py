
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from catboost import CatBoostClassifier, CatBoostRegressor

from sklearn.linear_model import Ridge, LogisticRegression

from sklearn.metrics import (
    mean_absolute_error,
    mean_squared_error,
    r2_score,
    roc_auc_score,
    average_precision_score,
    brier_score_loss,
    accuracy_score,
)

from ml_engine.dataset import read_articles
from ml_engine.features import timestamp
from ml_engine.market_frame import market_frame
from ml_engine.multihorizon import attach_news

from ml_engine.train import (
    chronological_split,
    make_model
)

from ml_engine.targets import (
    build_targets,
    HORIZONS,
    REGRESSION_TARGETS,
    CLASSIFICATION_TARGETS,
    ALL_TARGETS,
)
from ml_engine.features import (
    NEWS_FEATURES_V2,
    V2_NEWS_LOOKBACK_HOURS,
    news_features_v2
)

SEED = 42

ALGORITHMS = (
    "linear",
    "catboost"
)

MODEL_GROUPS = {
    "market": ("market", "all"),
    "news": ("news", "events"),
    "combined": ("combined", "events"),
    "market_control": ("market", "events"),
}

PREDICTION_COLUMNS = {
    "future_return_pct":
        "expected_return_pct",

    "future_max_loss_pct":
        "expected_max_loss_pct",

    "future_relative_return_pp":
        "expected_relative_return_pp",

    "future_recovery_pct":
        "expected_recovery_pct",

    "profitable_event":
        "profit_probability",

    "upside_event":
        "upside_probability",

    "downside_event":
        "downside_probability",
}


def is_classification(target):

    return target in CLASSIFICATION_TARGETS


def make_preprocessor(variant):

    processor = make_model(
        variant
    ).named_steps["features"]

    if variant in ("news", "combined"):

        processor.transformers = [
            (
                name,
                transformer,
                NEWS_FEATURES_V2
                if name == "news_numeric"
                else columns
            )
            for name, transformer, columns
            in processor.transformers
        ]

        processor.set_params(
            news_text__max_features=2000
        )

    return processor


def make_estimator(
    target,
    algorithm,
    iterations,
    threads
):

    if algorithm == "linear":

        if is_classification(target):

            return LogisticRegression(
                max_iter=1000,
                random_state=SEED
            )

        return Ridge(
            alpha=10.0,
            solver="lsqr"
        )

    common = {
        "iterations": iterations,
        "depth": 5,
        "learning_rate": 0.05,
        "l2_leaf_reg": 5,
        "random_seed": SEED,
        "thread_count": threads,
        "verbose": False,
        "allow_writing_files": False,
    }

    if is_classification(target):

        return CatBoostClassifier(
            loss_function="Logloss",
            **common
        )

    return CatBoostRegressor(
        loss_function="RMSE",
        allow_const_label=True,
        **common
    )


def predict(model, matrix, target):

    if is_classification(target):

        return model.predict_proba(
            matrix
        )[:, 1]

    predictions = model.predict(matrix)

    if target == "future_max_loss_pct":

        predictions = np.clip(
            predictions, 0, 100
        )

    elif target == "future_recovery_pct":

        predictions = np.maximum(
            predictions, 0
        )

    elif target == "future_return_pct":

        predictions = np.maximum(
            predictions, -100
        )

    return predictions


def skill_score(error, baseline_error):

    if baseline_error <= 1e-12:

        return None

    return float(
        1 - error / baseline_error
    )


def evaluate(target, actual, predicted, reference):

    actual = np.asarray(actual)
    predicted = np.asarray(predicted)
    reference = np.asarray(reference)

    if is_classification(target):

        prevalence = float(
            reference.mean()
        )

        baseline = np.full(
            len(actual),
            prevalence
        )

        error = brier_score_loss(
            actual, predicted
        )

        baseline_error = brier_score_loss(
            actual, baseline
        )

        both_classes = (
            len(np.unique(actual)) == 2
        )

        return {
            "error": float(error),

            "baseline_error":
                float(baseline_error),

            "skill": skill_score(
                error, baseline_error
            ),

            "brier": float(error),

            "roc_auc": float(
                roc_auc_score(actual, predicted)
            ) if both_classes else None,

            "average_precision": float(
                average_precision_score(
                    actual, predicted
                )
            ) if both_classes else None,

            "accuracy": float(
                accuracy_score(
                    actual,
                    predicted >= 0.5
                )
            ),

            "event_rate": float(
                actual.mean()
            ),
        }

    baseline = np.full(
        len(actual),
        np.median(reference)
    )

    error = mean_absolute_error(
        actual, predicted
    )

    baseline_error = mean_absolute_error(
        actual, baseline
    )

    return {
        "error": float(error),

        "baseline_error":
            float(baseline_error),

        "skill": skill_score(
            error, baseline_error
        ),

        "mae": float(error),

        "rmse": float(
            np.sqrt(
                mean_squared_error(
                    actual, predicted
                )
            )
        ),

        "r2": float(
            r2_score(actual, predicted)
        ) if np.var(actual) > 1e-12 else None,

        "direction_accuracy": float(
            np.mean(
                (actual > 0) == (predicted > 0)
            )
        ) if target in (
            "future_return_pct",
            "future_relative_return_pp"
        ) else None,
    }


def prepare_splits(
    features,
    targets,
    horizon,
    test_start,
    scope
):

    labels = targets.loc[
        targets.horizon == horizon,
        [
            "ticker",
            "as_of",
            "label_end",
            "horizon",
            "move_pct",
            *ALL_TARGETS,
        ]
    ]

    data = features.merge(
        labels,
        on=["ticker", "as_of"],
        validate="one_to_one"
    )

    train, test = chronological_split(
        data,
        test_start=test_start
    )

    fit, validation = chronological_split(
        train,
        fraction=0.8
    )

    # Ensure adequate chronological coverage.
    if (
        fit.as_of.nunique() < 30
        or validation.as_of.nunique() < 15
        or test.as_of.nunique() < 30
    ):

        raise ValueError(
            f"{scope}/{horizon}d: "
            "Insufficient historical coverage"
        )

    for target in CLASSIFICATION_TARGETS:

        counts = fit[target].value_counts()

        if min(
            counts.get(0, 0),
            counts.get(1, 0)
        ) < 10:

            raise ValueError(
                f"{scope}/{horizon}d/{target}: "
                "Insufficient training examples"
            )

    for target in ALL_TARGETS:

        if not np.isfinite(
            data[target].to_numpy(dtype=float)
        ).all():

            raise ValueError(
                f"Invalid labels: {target}"
            )

    print(
        f"{scope:>6} | {horizon:>2}d | "
        f"Fit: {len(fit):>6} | "
        f"Validation: {len(validation):>6} | "
        f"Test: {len(test):>6}",
        flush=True
    )

    return fit, validation, train, test


def prepare_data(prices, articles, test_start):

    print("Building Market ML features...")

    market = market_frame(prices)

    print("Building News and Combined ML features...")

    events = attach_news(
        market,
        articles,
        event_only=True,
        lookback_hours=V2_NEWS_LOOKBACK_HOURS,
        feature_builder=news_features_v2,
        event_count_column="article_count_90d"
    )

    events["news_text"] = (
        events["news_text"]
        .fillna("no_news_articles")
        .astype(str)
    )

    for column in (
        "sentiment_score_count",
        "economic_impact_score_count",
        "risk_score_count"
    ):

        count = int(events[column].sum())

        print(f"{column}: {count}")

        if count == 0:

            raise ValueError(
                f"No values found for {column}. "
                "Check historical enrichment."
            )

    print(
        f"\nMarket observations: {len(market)}"
    )

    print(
        f"News observations: {len(events)}"
    )

    print(
        f"Market companies: "
        f"{market.ticker.nunique()}"
    )

    print(
        f"News companies: "
        f"{events.ticker.nunique()}"
    )

    targets = build_targets(prices)

    frames = {
        "all": market,
        "events": events,
    }

    splits = {}

    print("\nCHRONOLOGICAL PREFLIGHT\n")

    for scope, frame in frames.items():

        for horizon in HORIZONS:

            splits[(scope, horizon)] = (
                prepare_splits(
                    frame,
                    targets,
                    horizon,
                    test_start,
                    scope
                )
            )

    return frames, splits


def train_group(
    name,
    variant,
    horizon,
    splits,
    shadow,
    iterations,
    threads,
    price_basis
):

    fit, validation, train, test = splits

    # Preprocessing fitted only on selection data.
    selection_processor = make_preprocessor(
        variant
    )

    x_fit = selection_processor.fit_transform(
        fit
    ).astype(np.float32)

    x_validation = selection_processor.transform(
        validation
    ).astype(np.float32)

    # Final preprocessing uses pre-test data only.
    processor = make_preprocessor(variant)

    x_train = processor.fit_transform(
        train
    ).astype(np.float32)

    x_test = processor.transform(
        test
    ).astype(np.float32)

    x_shadow = processor.transform(
        shadow
    ).astype(np.float32)

    trained_until = (
        train.label_end.max().isoformat()
    )

    bundle = {
        "preprocessor": processor,
        "models": {},
        "quality": {},
        "trained_label_end": trained_until,
        "horizon": horizon,
        "price_basis": price_basis,
        "model_group": name,
    }

    forecasts = shadow[
        ["ticker", "as_of"]
    ].copy()

    forecasts["model_group"] = name
    forecasts["horizon"] = horizon
    forecasts["price_basis"] = price_basis
    forecasts["trained_label_end"] = trained_until

    forecasts["decision_eligible"] = (
        name != "market_control"
    )

    metrics = []

    for target in ALL_TARGETS:
        base_rate = (
            float(train[target].mean())
            if is_classification(target)
            else None
        )

        if base_rate is not None:

            column = PREDICTION_COLUMNS[target]

            forecasts[
                f"{column}_base_rate"
            ] = base_rate

            bundle.setdefault(
                "event_base_rates", {}
            )[target] = base_rate

        candidates = {}

        # Compare algorithms on validation data.
        for algorithm in ALGORITHMS:

            model = make_estimator(
                target,
                algorithm,
                iterations,
                threads
            )

            model.fit(
                x_fit,
                fit[target]
            )

            predictions = predict(
                model,
                x_validation,
                target
            )

            candidates[algorithm] = evaluate(
                target,
                validation[target],
                predictions,
                fit[target]
            )

        # No test metrics used for model selection.
        selected = min(
            ALGORITHMS,
            key=lambda a:
                candidates[a]["error"]
        )

        for algorithm in ALGORITHMS:

            model = make_estimator(
                target,
                algorithm,
                iterations,
                threads
            )

            model.fit(
                x_train,
                train[target]
            )

            test_predictions = predict(
                model,
                x_test,
                target
            )

            result = evaluate(
                target,
                test[target],
                test_predictions,
                train[target]
            )

            quality = candidates[algorithm]["skill"]

            metrics.append({

                "model_group": name,
                "horizon": horizon,
                "target": target,
                "algorithm": algorithm,

                "selected":
                    algorithm == selected,

                "fit_rows": len(fit),
                "validation_rows": len(validation),
                "train_rows": len(train),
                "test_rows": len(test),

                "validation_error":
                    candidates[algorithm]["error"],

                "validation_skill": quality,

                **{
                    f"test_{key}": value
                    for key, value in result.items()
                },
            })

            if algorithm == selected:

                bundle["models"][target] = {
                    "algorithm": algorithm,
                    "estimator": model,
                }

                bundle["quality"][target] = quality

                column = PREDICTION_COLUMNS[target]

                forecasts[column] = predict(
                    model,
                    x_shadow,
                    target
                )

                forecasts[
                    f"{column}_skill"
                ] = quality

                forecasts[
                    f"{column}_algorithm"
                ] = algorithm

            print(
                f"{name:>14} | "
                f"{horizon:>2}d | "
                f"{target} | {algorithm} | "
                f"Test error: {result['error']:.4f}"
                + (
                    " | SELECTED"
                    if algorithm == selected
                    else ""
                ),
                flush=True
            )

    return bundle, forecasts, metrics


def run(
    prices,
    articles,
    *,
    test_start,
    output,
    iterations=150,
    threads=4,
    price_basis="raw",
    check_only=False
):

    frames, splits = prepare_data(
        prices,
        articles,
        test_start
    )

    if check_only:

        print("\nPreflight successful.")
        return

    metrics = []
    forecasts = []
    bundles = {}

    boundary = timestamp(test_start)

    for name, (variant, scope) in MODEL_GROUPS.items():

        print(f"\nTRAINING {name.upper()}\n")

        frame = frames[scope]

        shadow = frame.loc[
            frame.as_of.map(timestamp) >= boundary
        ].copy()

        bundles[name] = {}

        for horizon in HORIZONS:

            bundle, predicted, results = train_group(
                name,
                variant,
                horizon,
                splits[(scope, horizon)],
                shadow,
                iterations,
                threads,
                price_basis
            )

            bundles[name][horizon] = bundle

            forecasts.append(predicted)
            metrics.extend(results)

    output = Path(output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    report = pd.DataFrame(metrics)

    forecast_frame = pd.concat(
        forecasts,
        ignore_index=True
    )

    forecast_frame = forecast_frame.sort_values(
        ["as_of", "ticker", "model_group", "horizon"]
    )

    report.to_csv(
        output / "metrics.csv",
        index=False
    )

    forecast_frame.to_csv(
        output / "forecasts.csv",
        index=False
    )

    joblib.dump(
        bundles,
        output / "models.joblib",
        compress=3
    )

    selected = report.loc[
        report["selected"]
    ].copy()

    selected.to_csv(
        output / "selected_models.csv",
        index=False
    )

    metadata = {

        "version": 2,

        "test_start":
            boundary.isoformat(),

        "price_basis": price_basis,

        "model_groups":
            list(MODEL_GROUPS),

        "decision_sources": [
            "market",
            "news",
            "combined"
        ],

        "comparison_only": [
            "market_control"
        ],

        "model_configurations":
            len(metrics),

        "selected_models":
            len(selected),

        "selection":
            "purged_chronological_validation",

        "news_scope":
            "observed_news_windows_only",

        "deployment_status":
            "research_only",

        "probability_type":
            "uncalibrated_model_probability",

        "quality_source":
            "validation_not_test",

        "random_seed": SEED,
    }

    (output / "metadata.json").write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8"
    )

    print("\nSELECTED MODELS\n")

    print(
        selected.groupby(
            ["model_group", "algorithm"]
        ).size().to_string()
    )

    print("\nMODELS BEATING NAIVE BASELINE\n")

    selected["beats_baseline"] = (
        selected["test_skill"] > 0
    )

    print(
        selected.groupby("model_group")[
            "beats_baseline"
        ].agg(["sum", "count"]).to_string()
    )

    print(f"\nTraining complete: {output}")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--prices",
        default="data/ml/prices.csv"
    )

    parser.add_argument(
        "--news",
        default="data/ml/articles.enriched.jsonl"
    )

    parser.add_argument(
        "--output",
        default="data/ml/v2"
    )

    parser.add_argument(
        "--test-start",
        default="2025-11-26T17:00:00Z"
    )

    parser.add_argument(
        "--iterations",
        type=int,
        default=150
    )

    parser.add_argument(
        "--threads",
        type=int,
        default=4
    )

    parser.add_argument(
        "--price-basis",
        choices=["raw", "adjusted"],
        default="raw"
    )

    parser.add_argument(
        "--check-only",
        action="store_true"
    )

    args = parser.parse_args()

    metadata = Path(
        args.prices
    ).with_suffix(".metadata.json")

    if metadata.is_file():

        info = json.loads(
            metadata.read_text(
                encoding="utf-8"
            )
        )

        if info.get("price_basis") != args.price_basis:

            parser.error("Price basis mismatch")

    run(
        pd.read_csv(args.prices),
        read_articles(args.news),
        test_start=args.test_start,
        output=args.output,
        iterations=args.iterations,
        threads=args.threads,
        price_basis=args.price_basis,
        check_only=args.check_only
    )


if __name__ == "__main__":
    main()
