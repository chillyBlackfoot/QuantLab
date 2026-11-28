"""Compare market, news and fused classifiers on identical future observations."""
import argparse
import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_score, recall_score, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml_engine.features import MARKET_FEATURES, NEWS_FEATURES, timestamp, feature_row

TARGETS = ('upside_event', 'downside_event')
VARIANTS = ('market', 'news', 'combined')


def chronological_split(data, fraction=0.8, *, test_start=None):
    # Split ALL tickers by the same date; purge overlapping training labels.
    if not 0 < fraction < 1:
        raise ValueError('Invalid train fraction')
    data = data.copy()
    data['as_of'] = data['as_of'].map(timestamp)
    data['label_end'] = data['label_end'].map(timestamp)
    if data.duplicated(['ticker', 'as_of']).any() or (data.label_end <= data.as_of).any():
        raise ValueError('Duplicate observation or invalid label window')
    dates = sorted(data.as_of.unique())
    index = int(len(dates) * fraction)
    if not 0 < index < len(dates):
        raise ValueError('Not enough distinct observation dates')
    boundary = timestamp(test_start) if test_start is not None else dates[index]
    train = data.loc[(data.as_of < boundary) & (data.label_end < boundary)].copy()
    test = data.loc[data.as_of >= boundary].copy()
    if train.empty or test.empty:
        raise ValueError('Insufficient data after purging overlapping labels')
    return train, test


def make_model(variant):
    # All vocabulary, missing-value imputation and scaling fit on training data only.
    transforms = []
    def numeric():
        return Pipeline([('impute', SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True)),
                         ('scale', StandardScaler())])
    if variant in ('market', 'combined'):
        transforms.append(('market', numeric(), MARKET_FEATURES))
    if variant in ('news', 'combined'):
        transforms.extend([('news_numeric', numeric(), NEWS_FEATURES),
                           ('news_text', TfidfVectorizer(ngram_range=(1, 2), max_features=10000,
                                                        sublinear_tf=True), 'news_text')])
    if not transforms:
        raise ValueError('Invalid model variant')
    return Pipeline([('features', ColumnTransformer(transforms, remainder='drop')),
                     ('classifier', LogisticRegression(max_iter=1000, class_weight='balanced', random_state=42))])


def train_models(data, min_class=20, *, variants=VARIANTS, test_start=None):
    if min_class < 1:
        raise ValueError('min_class must be positive')
    if data[['horizon', 'move_pct']].drop_duplicates().shape[0] != 1:
        raise ValueError('Mixed prediction targets')
    data = data.copy()
    if not variants or not set(variants) <= set(VARIANTS):
        raise ValueError('Invalid model variants')
    if any(v in ('news', 'combined') for v in variants):
        data['news_text'] = data['news_text'].fillna('no_news_articles').astype(str)
    train, test = chronological_split(data, test_start=test_start)
    metrics = {'train_rows': len(train), 'test_rows': len(test),
               'train_end': str(train.as_of.max()), 'test_start': str(test.as_of.min()),
               'models': {}}
    models = {}
    for target in TARGETS:
        if not set(data[target].unique()) <= {0, 1}:
            raise ValueError(f'Invalid labels: {target}')
        counts = train[target].value_counts()
        if any(counts.get(c, 0) < min_class for c in (0, 1)):
            raise ValueError(f'Not enough training examples for {target}: {counts.to_dict()}')
        metrics['models'][target] = {}
        models[target] = {}
        for variant in variants:
            model = make_model(variant)
            model.fit(train, train[target])
            scores = model.predict_proba(test)[:, 1]
            labels = test[target]
            decisions = scores >= 0.5  # Experimental, not optimized on the test set.
            both_classes = labels.nunique() == 2
            metrics['models'][target][variant] = {
                'test_positive_count': int(labels.sum()),
                'test_event_rate': float(labels.mean()),
                'average_precision': float(average_precision_score(labels, scores)) if both_classes else None,
                'roc_auc': float(roc_auc_score(labels, scores)) if both_classes else None,
                'precision_at_0_5': float(precision_score(labels, decisions, zero_division=0)),
                'recall_at_0_5': float(recall_score(labels, decisions, zero_division=0)),
            }
            models[target][variant] = model
    bundle = {'models': models, 'horizon': int(data.horizon.iloc[0]), 'move_pct': float(data.move_pct.iloc[0]),
              'trained_label_end': train.label_end.max().isoformat(), 'model_type': 'daily_logistic_regression_v2',
              'variants': tuple(variants)}
    return bundle, metrics


def predict_movement(bundle, market, articles, cutoff, *, coverage_verified=False):
    # Same feature extraction as training. No intraday or unverified news inputs.
    if not coverage_verified:
        raise ValueError('News coverage must be verified for the complete lookback')
    if bundle.get('mode') == 'event-only':
        raise ValueError('Event-only archive model is research-only; live inference is disabled')
    if bundle.get('mode') == 'market-only':
        raise ValueError('Market-only benchmark is not a combined prediction model')
    if bundle.get('mode') == 'combined':
        if market.get('price_basis') != bundle.get('price_basis'):
            raise ValueError('Inference price basis must match training')
        if (market.get('quantitative_risk') or {}).get('tail_samples', 0) < 252:
            raise ValueError('Inference requires the full 252-return risk window')
    cutoff = timestamp(cutoff)
    if timestamp(bundle['trained_label_end']) >= cutoff:
        raise ValueError('Model was trained using labels unavailable at this cutoff')
    local = cutoff.tz_convert('Europe/Berlin')
    if (local.hour, local.minute, local.second, local.microsecond) != (18, 0, 0, 0):
        raise ValueError('Daily model requires 18:00 Europe/Berlin cutoff')
    if timestamp(market['as_of']) != cutoff or market.get('trading_date') != local.date().isoformat():
        raise ValueError('Daily market snapshot does not match prediction cutoff')
    frame = pd.DataFrame([feature_row(market, articles, cutoff)])
    result = {target: round(float(bundle['models'][target]['combined'].predict_proba(frame)[0, 1]) * 100, 2)
              for target in TARGETS}
    return {'as_of': cutoff.isoformat(), 'horizon_trading_days': bundle['horizon'],
            'move_threshold_pct': bundle['move_pct'], 'upside_score': result['upside_event'],
            'downside_score': result['downside_event'], 'score_type': 'uncalibrated_model_score',
            'model_type': bundle['model_type']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset', default='data/ml/dataset.csv')
    parser.add_argument('--output', default='data/ml/model.joblib')
    args = parser.parse_args()
    bundle, metrics = train_models(pd.read_csv(args.dataset))
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, path)
    path.with_suffix('.metrics.json').write_text(json.dumps(metrics, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps(metrics, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
