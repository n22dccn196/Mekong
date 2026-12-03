import pandas as pd
import pytest

from mekong_mlops.schema import DataContractError, normalize_frame


def test_sorting_unit_conversion_and_order_independent_data_version():
    frame = pd.DataFrame(
        [
            {"station_id": " B ", "timestamp": "2024-01-01T00:15:00Z", "water_level": 125, "unit": "cm"},
            {"station_id": "A", "timestamp": "2024-01-01T00:00:00Z", "water_level": 1.2, "unit": "m"},
        ]
    )
    first = normalize_frame(frame)
    shuffled = normalize_frame(frame.sample(frac=1, random_state=4))
    assert first.frame.station_id.tolist() == ["A", "B"]
    assert first.frame.water_level.tolist() == [1.2, 1.25]
    assert first.audit["data_version"] == shuffled.audit["data_version"]


def test_missing_level_is_counted_and_omitted_without_imputation():
    frame = pd.DataFrame(
        [
            {"station_id": "A", "timestamp": "2024-01-01T00:00:00Z", "water_level": 1.0, "unit": "m"},
            {"station_id": "A", "timestamp": "2024-01-01T00:15:00Z", "water_level": None, "unit": "m"},
        ]
    )
    result = normalize_frame(frame)
    assert result.audit["missing_water_level_records"] == 1
    assert len(result.frame) == 1


def test_duplicate_station_timestamp_is_rejected():
    frame = pd.DataFrame(
        [
            {"station_id": "A", "timestamp": "2024-01-01T00:00:00Z", "water_level": 1.0, "unit": "m"},
            {"station_id": "A", "timestamp": "2024-01-01T00:00:00Z", "water_level": 1.1, "unit": "m"},
        ]
    )
    with pytest.raises(DataContractError, match="Duplicate"):
        normalize_frame(frame)


@pytest.mark.parametrize(
    "row, message",
    [
        ({"station_id": "", "timestamp": "2024-01-01T00:00:00Z", "water_level": 1, "unit": "m"}, "station_id"),
        ({"station_id": "A", "timestamp": "bad-time", "water_level": 1, "unit": "m"}, "timestamp"),
        ({"station_id": "A", "timestamp": "2024-01-01T00:00:00", "water_level": 1, "unit": "m"}, "timezone-naive"),
        ({"station_id": "A", "timestamp": "2024-01-01T00:00:00Z", "water_level": 1, "unit": "ft"}, "Unsupported unit"),
        ({"station_id": "A", "timestamp": "2024-01-01T00:00:00Z", "water_level": "not numeric", "unit": "m"}, "not numeric"),
    ],
)
def test_bad_required_values_fail_explicitly(row, message):
    with pytest.raises(DataContractError, match=message):
        normalize_frame(pd.DataFrame([row]))
