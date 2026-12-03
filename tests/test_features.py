import numpy as np
import pandas as pd

from mekong_mlops.features import FEATURE_COLUMNS, build_supervised_samples, make_temporal_folds


def regular_series(periods=300):
    times = pd.date_range("2024-01-01T00:00:00Z", periods=periods, freq="15min")
    return pd.DataFrame(
        {"station_id": "A", "timestamp": times, "water_level": 1.0 + np.arange(periods) / 1000, "unit": "m"}
    )


def test_out_of_order_rows_produce_sorted_samples():
    samples = build_supervised_samples(regular_series().sample(frac=1, random_state=12)).samples
    assert samples.origin_time.is_monotonic_increasing
    assert len(samples) > 0


def test_future_values_do_not_change_features_at_earlier_origin():
    frame = regular_series()
    before = build_supervised_samples(frame).samples
    cutoff = frame.timestamp.iloc[180]
    altered = frame.copy()
    altered.loc[altered.timestamp > cutoff, "water_level"] += 10000
    after = build_supervised_samples(altered).samples
    before_row = before.loc[before.origin_time.eq(cutoff)].iloc[0]
    after_row = after.loc[after.origin_time.eq(cutoff)].iloc[0]
    assert before_row.loc[list(FEATURE_COLUMNS)].to_list() == after_row.loc[list(FEATURE_COLUMNS)].to_list()
    assert before_row.target != after_row.target


def test_temporal_folds_purge_training_labels_and_have_disjoint_tests():
    samples = build_supervised_samples(regular_series()).samples
    folds = make_temporal_folds(samples, 3)
    assert len(folds) == 3
    previous_end = None
    for fold in folds:
        assert fold.train.target_time.max() < fold.test_start
        assert fold.test.origin_time.min() == fold.test_start
        assert fold.test.target_time.max() <= fold.test_end
        if previous_end is not None:
            assert fold.test_start > previous_end
        previous_end = fold.test_end
