import numpy as np
import pytest

from imu_analyzer.models import SensorAxis
from imu_analyzer.temperature import TemperatureSeries, load_temperature_csv


def test_temperature_csv_interpolates_onto_independent_sensor_clock(tmp_path):
    path = tmp_path / "temperature.csv"
    path.write_text("time_s,temperature_c\n0,10\n1,20\n2,30\n", encoding="utf-8")
    series = load_temperature_csv(path)
    sensor = SensorAxis([0.25, 0.75, 1.25, 1.75], [0] * 4, [0] * 4, [0] * 4, "g")

    np.testing.assert_allclose(series.interpolate(sensor), [12.5, 17.5, 22.5, 27.5])
    assert len(series.sha256) == 64
    assert not series.timestamps_s.flags.writeable


@pytest.mark.parametrize(
    "content, message",
    [
        ("time_s,temp_c\n0,10\n1,11\n", "header must be exactly"),
        ("time_s,temperature_c\n0,10\n0,11\n", "strictly increasing"),
        ("time_s,temperature_c\n0,10\n1,nan\n", "finite values"),
        ("time_s,temperature_c\n0,10\n", "at least two"),
    ],
)
def test_temperature_csv_rejects_invalid_shape_or_values(tmp_path, content, message):
    path = tmp_path / "bad-temperature.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_temperature_csv(path)


def test_temperature_interpolation_rejects_extrapolation():
    series = TemperatureSeries([1, 2], [10, 20], "fixture.csv", "a" * 64)
    sensor = SensorAxis([0.9, 1.5], [0, 0], [0, 0], [0, 0], "g")
    with pytest.raises(ValueError, match="extrapolation is not allowed"):
        series.interpolate(sensor)
