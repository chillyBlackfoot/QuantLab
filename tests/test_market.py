
import pytest

from market_engine.anomaly_detector import aggregate_scores


# Test different distributions of anomaly scores.
@pytest.mark.parametrize("scores, expected", [

    # One extreme indicator.
    (
        {"daily": 100, "relative": 0, "volume": 0, "z": 0},
        {"max": 100, "mean": 25, "hybrid": 70}
    ),

    # All indicators equally unusual.
    (
        {"daily": 70, "relative": 70, "volume": 70, "z": 70},
        {"max": 70, "mean": 70, "hybrid": 70}
    ),

    # Multiple strong indicators.
    (
        {"daily": 100, "relative": 90, "volume": 80, "z": 95},
        {"max": 100, "mean": 91.25, "hybrid": 96.5}
    ),

    # Missing volume indicator.
    (
        {"daily": 60, "relative": 30, "z": 0},
        {"max": 60, "mean": 30, "hybrid": 48}
    ),

    # No unusual movements.
    (
        {"daily": 0, "relative": 0, "volume": 0, "z": 0},
        {"max": 0, "mean": 0, "hybrid": 0}
    ),

])
def test_aggregate_scores(scores, expected):

    assert aggregate_scores(scores) == expected


# Ensure empty input raises an error.
def test_empty_scores():

    with pytest.raises(ValueError):
        aggregate_scores({})
