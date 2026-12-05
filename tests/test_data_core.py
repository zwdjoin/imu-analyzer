import csv
import json

import numpy as np
import pytest

from imu_analyzer.analysis import calculate_statistics
from imu_analyzer.csv_io import CsvFormatError, load_csv, save_csv
from imu_analyzer.models import ImuRecording, SensorAxis
from imu_analyzer.simulator import Scenario, simulate_recording


def test_sensor_axis_rejects_bad_time_axis_and_keeps_samples_immutable():
    with pytest.raises(ValueError, match="strictly increasing"):
        SensorAxis([0.0, 0.0], [1.0, 2.0], [0.0, 0.0], [0.0, 0.0], "m/s^2")

    samples = np.array([1.0, 2.0])
    axis = SensorAxis([0.0, 0.5], samples, samples, samples, "m/s^2")
    samples[0] = 9.0
    assert axis.x[0] == 1.0
    with pytest.raises(ValueError):
        axis.x[0] = 3.0


def test_simulator_is_seeded_and_preserves_independent_clocks():
    first = simulate_recording(seed=4, duration_s=1, acceleration_rate_hz=100, angular_rate_hz=80)
    second = simulate_recording(seed=4, duration_s=1, acceleration_rate_hz=100, angular_rate_hz=80)
    np.testing.assert_array_equal(first.acceleration.x, second.acceleration.x)
    assert first.acceleration.sample_count == 100
    assert first.angular_velocity.sample_count == 80
    assert first.acceleration.timestamps_s[-1] != first.angular_velocity.timestamps_s[-1]
    impact = simulate_recording(seed=4, duration_s=1, scenario=Scenario.IMPACT)
    assert impact.acceleration.x.max() > first.acceleration.x.max()


def test_simulator_rejects_duration_that_cannot_produce_samples():
    with pytest.raises(ValueError, match="at least one sample per sensor"):
        simulate_recording(
            duration_s=0.001,
            acceleration_rate_hz=100,
            angular_rate_hz=80,
            scenario=Scenario.IMPACT,
        )


def test_cli_reports_short_simulation_as_input_error(tmp_path, capsys):
    from imu_analyzer.cli import run

    destination = tmp_path / "empty.csv"
    status = run([
        "simulate", str(destination), "--duration", "0.001", "--acc-rate", "100",
        "--gyro-rate", "80", "--scenario", "impact",
    ])
    captured = capsys.readouterr()
    assert status == 2
    assert "at least one sample per sensor" in captured.err
    assert "Traceback" not in captured.err
    assert not destination.exists()


def test_statistics_use_exact_raw_samples_and_inclusive_bounds():
    sensor = SensorAxis([0, 0.5, 1], [-2, 3, -6], [0, 4, 0], [1, 1, 1], "m/s^2")
    result = calculate_statistics(sensor, 0.5, 1)
    assert result["x"].peak == 6
    assert result["x"].rms == pytest.approx(np.sqrt((9 + 36) / 2))
    assert result["x"].sample_count == 2
    assert result["x"].duration_s == 0.5
    assert result["x"].component == "raw"
    with pytest.raises(ValueError, match="no samples"):
        calculate_statistics(sensor, 0.1, 0.2)


def test_csv_round_trip_keeps_units_metadata_and_independent_timestamps(tmp_path):
    recording = simulate_recording(seed=11, duration_s=0.2, acceleration_rate_hz=20, angular_rate_hz=15)
    recording = ImuRecording(recording.acceleration, recording.angular_velocity, "test fixture", (("sensor", "generic"),))
    path = tmp_path / "recording.csv"
    save_csv(path, recording)
    restored = load_csv(path)
    np.testing.assert_array_equal(restored.acceleration.timestamps_s, recording.acceleration.timestamps_s)
    np.testing.assert_array_equal(restored.angular_velocity.timestamps_s, recording.angular_velocity.timestamps_s)
    np.testing.assert_array_equal(restored.acceleration.z, recording.acceleration.z)
    assert restored.source == recording.source
    assert restored.acceleration.unit == "m/s^2"
    assert restored.angular_velocity.unit == "deg/s"
    assert dict(restored.metadata) == {"sensor": "generic"}


@pytest.mark.parametrize(
    ("header", "rows", "message"),
    [
        ("acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y", "0,1,2,3,0,4,5", "missing required"),
        ("acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y,gyro_z", "0,1,,3,0,4,5,6", "blank fields"),
        ("acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y,gyro_z", "0,1,2,3,0,4,5,nan", "finite"),
        ("acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y,gyro_z", "0,1,2,3,0,4,5,6\n0,1,2,3,1,4,5,6", "strictly increasing"),
    ],
)
def test_csv_reports_invalid_inputs(tmp_path, header, rows, message):
    path = tmp_path / "invalid.csv"
    path.write_text(f"{header}\n{rows}\n", encoding="utf-8")
    with pytest.raises(CsvFormatError, match=message):
        load_csv(path)


def test_csv_reports_unsupported_text_layout_for_txt_path(tmp_path, capsys):
    path = tmp_path / "sensor-export.txt"
    path.write_text("time x y z\n0 1 2 3\n", encoding="utf-8")

    with pytest.raises(CsvFormatError, match=r"unsupported \.txt format.*no TXT layout is defined"):
        load_csv(path)

    csv_named_txt = tmp_path / "recording.TXT"
    csv_named_txt.write_text(
        "acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y,gyro_z\n"
        "0,1,2,3,0,4,5,6\n",
        encoding="utf-8",
    )
    with pytest.raises(CsvFormatError, match=r"unsupported \.txt format"):
        load_csv(csv_named_txt)

    from imu_analyzer.cli import run

    status = run(["analyze", str(path)])
    captured = capsys.readouterr()
    assert status == 2
    assert "only the documented CSV schema is supported" in captured.err
    assert "Traceback" not in captured.err


def test_csv_rejects_duplicate_header_and_bad_metadata_sidecar(tmp_path):
    path = tmp_path / "duplicate.csv"
    path.write_text("acc_time_s,acc_time_s\n", encoding="utf-8")
    with pytest.raises(CsvFormatError, match="duplicate"):
        load_csv(path)

    path.write_text(
        "acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y,gyro_z\n"
        "0,1,2,3,0,4,5,6\n",
        encoding="utf-8",
    )
    path.with_suffix(".csv.json").write_text(json.dumps({"acceleration_unit": ""}), encoding="utf-8")
    with pytest.raises(CsvFormatError, match="invalid metadata"):
        load_csv(path)


@pytest.mark.parametrize("sidecar", ["[]", "null", "{}", "{\"acceleration_unit\": 12}"])
def test_csv_rejects_non_object_metadata_sidecars(tmp_path, sidecar):
    path = tmp_path / "recording.csv"
    path.write_text(
        "acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y,gyro_z\n"
        "0,1,2,3,0,4,5,6\n",
        encoding="utf-8",
    )
    path.with_suffix(".csv.json").write_text(sidecar, encoding="utf-8")
    with pytest.raises(CsvFormatError, match="invalid metadata|units must"):
        load_csv(path)


def test_save_csv_rejects_non_json_metadata_and_preserves_existing_destination(tmp_path):
    path = tmp_path / "recording.csv"
    path.write_text("existing data\n", encoding="utf-8")
    recording = simulate_recording(seed=5, duration_s=0.1)
    invalid = ImuRecording(
        recording.acceleration,
        recording.angular_velocity,
        "fixture",
        (("duplicate", "first"), ("duplicate", "second")),
    )
    with pytest.raises(CsvFormatError, match="metadata"):
        save_csv(path, invalid)
    assert path.read_text(encoding="utf-8") == "existing data\n"


def test_csv_writer_uses_header_and_explicit_empty_unmatched_clock_fields(tmp_path):
    recording = simulate_recording(seed=2, duration_s=0.2, acceleration_rate_hz=10, angular_rate_hz=5)
    path = tmp_path / "recording.csv"
    save_csv(path, recording)
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[0] == ["acc_time_s", "acc_x", "acc_y", "acc_z", "gyro_time_s", "gyro_x", "gyro_y", "gyro_z"]
    assert len(rows) == 3
    assert rows[2][4:] == ["", "", "", ""]
    np.testing.assert_array_equal(
        np.asarray(rows[1][:4], dtype=float),
        [recording.acceleration.timestamps_s[0], recording.acceleration.x[0], recording.acceleration.y[0], recording.acceleration.z[0]],
    )


def test_main_window_plots_source_timestamps_and_updates_selection_statistics(qtbot):
    pytest.importorskip("pyqtgraph")
    from PySide6.QtTest import QTest

    from imu_analyzer.ui import MainWindow

    recording = simulate_recording(seed=5, duration_s=0.2, acceleration_rate_hz=20, angular_rate_hz=15)
    window = MainWindow(recording)
    qtbot.addWidget(window)
    window.show()
    QTest.qWait(10)
    np.testing.assert_array_equal(window.curves[0].getData()[0], recording.acceleration.timestamps_s)
    initial_text = window.x_statistic.text()

    window.sensor_selector.setCurrentIndex(1)
    QTest.qWait(10)
    np.testing.assert_array_equal(window.curves[0].getData()[0], recording.angular_velocity.timestamps_s)
    for region in window.range_regions:
        for line in region.lines:
            assert line.maxRange == pytest.approx(
                (recording.angular_velocity.timestamps_s[0], recording.angular_velocity.timestamps_s[-1])
            )
        assert region.getRegion() == pytest.approx(
            (recording.angular_velocity.timestamps_s[0], recording.angular_velocity.timestamps_s[-1])
        )
    assert window.x_statistic.text() != initial_text
    assert "deg/s" in window.status_label.text()

    window.range_regions[1].setRegion((0.0, 0.1))
    for region in window.range_regions:
        assert region.getRegion() == pytest.approx((0.0, 0.1))
    assert "2 samples" in window.x_statistic.text()

    window.range_regions[2].setRegion((0.01, 0.02))
    assert [label.text() for label in (window.x_statistic, window.y_statistic, window.z_statistic)] == [
        "No samples in selection"
    ] * 3
    window.range_regions[0].setRegion((0.0, 0.1))
    assert "2 samples" in window.x_statistic.text()

    window.playhead.setValue(75)
    assert [line.value() for line in window.playhead_lines] == pytest.approx([0.075] * 3)
    window.play_button.click()
    assert window.playback_timer.isActive()
    window.playhead.setValue(110)
    assert window._playback_start_time_s == pytest.approx(0.11)
    window.pause_button.click()
    assert not window.playback_timer.isActive()
    window._playback_started_at = 0.0
    window.playback_timer.start()
    window._advance_playback()
    assert window.playhead.value() == 150
    assert not window.playback_timer.isActive()

    window.close()


def test_main_window_playhead_maps_absolute_timestamps_to_relative_slider(qtbot):
    pytest.importorskip("pyqtgraph")

    from imu_analyzer.ui import MainWindow

    epoch_s = 1_700_000_000.0
    recording = simulate_recording(seed=8, duration_s=0.2, acceleration_rate_hz=20, angular_rate_hz=15)
    acceleration = recording.acceleration
    angular_velocity = recording.angular_velocity
    recording = ImuRecording(
        SensorAxis(
            epoch_s + acceleration.timestamps_s,
            acceleration.x,
            acceleration.y,
            acceleration.z,
            acceleration.unit,
        ),
        SensorAxis(
            epoch_s + angular_velocity.timestamps_s,
            angular_velocity.x,
            angular_velocity.y,
            angular_velocity.z,
            angular_velocity.unit,
        ),
        "epoch timestamp test",
    )

    window = MainWindow(recording)
    qtbot.addWidget(window)
    assert window.playhead.minimum() == 0
    assert window.playhead.maximum() == 150
    window.playhead.setValue(75)
    assert [line.value() for line in window.playhead_lines] == pytest.approx([epoch_s + 0.075] * 3)

    window.play_button.click()
    assert window._playback_start_time_s == pytest.approx(epoch_s + 0.075)
    window.pause_button.click()
    window.close()

    long_duration_s = 3_000_000.0
    long_recording = ImuRecording(
        SensorAxis([epoch_s, epoch_s + long_duration_s], [1.0, 2.0], [0.0, 0.0], [0.0, 0.0], "m/s^2"),
        SensorAxis([epoch_s, epoch_s + long_duration_s], [0.1, 0.2], [0.0, 0.0], [0.0, 0.0], "deg/s"),
        "long epoch timestamp test",
    )
    long_window = MainWindow(long_recording)
    qtbot.addWidget(long_window)
    assert long_window.playhead.maximum() == MainWindow._MAX_SLIDER_VALUE
    long_window.playhead.setValue(long_window.playhead.maximum() // 2)
    assert [line.value() for line in long_window.playhead_lines] == pytest.approx(
        [epoch_s + long_duration_s / 2] * 3
    )
    long_window.close()


def test_gui_open_save_and_reload_preserves_recording_data_and_metadata(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("pyqtgraph")
    from PySide6.QtWidgets import QFileDialog

    from imu_analyzer.ui import MainWindow

    generated = simulate_recording(seed=23, duration_s=0.2, acceleration_rate_hz=20, angular_rate_hz=15)
    recording = ImuRecording(
        generated.acceleration,
        generated.angular_velocity,
        "sensor calibration run",
        (("operator", "IMU bench"),),
    )
    source = tmp_path / "input.csv"
    destination = tmp_path / "round-trip.csv"
    save_csv(source, recording)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: (str(source), "CSV files (*.csv)"))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args: (str(destination), "CSV files (*.csv)"))

    window = MainWindow()
    qtbot.addWidget(window)
    window.load_button.click()
    assert window.recording is not None
    assert window.recording.source == recording.source
    window.save_button.click()
    restored = load_csv(destination)
    assert restored.source == recording.source
    assert dict(restored.metadata) == dict(recording.metadata)
    for sensor_name in ("acceleration", "angular_velocity"):
        original = getattr(recording, sensor_name)
        actual = getattr(restored, sensor_name)
        for field in ("timestamps_s", "x", "y", "z"):
            np.testing.assert_array_equal(getattr(actual, field), getattr(original, field))
    window.close()
