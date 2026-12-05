import json

import numpy as np
import pytest

from imu_analyzer.csv_io import save_csv
from imu_analyzer.models import ImuRecording, SensorAxis
from imu_analyzer.simulator import Scenario, simulate_recording


def _identity_calibration(reference="bench"):
    return {"bias": [0.0, 0.0, 0.0], "transform": np.eye(3).tolist(), "reference": reference}


def test_cli_exports_calibrated_filtered_time_and_spectral_results(tmp_path, capsys):
    from imu_analyzer.cli import run

    recording = simulate_recording(
        seed=5,
        duration_s=1,
        acceleration_rate_hz=100,
        angular_rate_hz=80,
        scenario=Scenario.PERIODIC,
    )
    source = tmp_path / "recording.csv"
    save_csv(source, recording)
    calibration_path = tmp_path / "calibration.json"
    calibration_path.write_text(
        json.dumps(
            {
                "acceleration": _identity_calibration("acc-bench"),
                "angular_velocity": _identity_calibration("gyro-bench"),
                "static_acceleration_reference": [0.0, 0.0, 9.80665],
            }
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "analysis.json"

    status = run(
        [
            "analyze", str(source), "--features", "--spectrum", "--filter", "lowpass",
            "--cutoff", "20", "--filter-order", "3", "--resample-rate", "50",
            "--window", "hann", "--nperseg", "16", "--noverlap", "8",
            "--bands", "low=0,5;vibration=5,20",
            "--calibration", str(calibration_path), "--report", str(report_path),
        ]
    )
    output = capsys.readouterr()

    assert status == 0
    assert output.err == ""
    stdout_report = json.loads(output.out)
    exported = json.loads(report_path.read_text(encoding="utf-8"))
    assert exported == stdout_report
    assert exported["analysis_parameters"]["calibration"]["acceleration_reference"] == "acc-bench"
    assert exported["analysis_parameters"]["resampling"]["acceleration"]["anti_alias_applied"]
    assert exported["analysis_parameters"]["resampling"]["acceleration"]["maximum_supported_frequency_hz"] == pytest.approx(25)
    assert exported["time_domain"]["acceleration_component"] == "explicit_dynamic"
    assert exported["filtered_time_domain"]["acceleration_component"] == "explicit_dynamic"
    assert exported["spectral"]["acceleration"]["sample_rate_hz"] == pytest.approx(50)
    assert exported["spectral"]["acceleration"]["psd_unit"] == "(m/s^2)^2/Hz"
    assert set(exported["spectral"]["acceleration"]["band_energy"]["x"]) == {"low", "vibration"}
    assert "filtered_spectral" in exported
    assert exported["acceleration"]["statistics"]["z"]["component"] == "raw"
    assert exported["waveforms"]["acceleration"]["raw"]["component"] == "raw"
    assert exported["waveforms"]["acceleration"]["analysis"]["component"] == "explicit_dynamic"
    assert len(exported["waveforms"]["acceleration"]["analysis"]["timestamps_s"]) < recording.acceleration.sample_count
    assert exported["report_metadata"]["software"] == {
        "name": "imu-analyzer",
        "version": "0.1.0",
    }
    assert set(exported["report_metadata"]["build"]) == {
        "package_version", "build_commit", "build_commit_basis", "source_revision", "source_tree_clean"
    }
    assert exported["report_metadata"]["report_schema_version"] == 1
    assert exported["report_metadata"]["analysis_contract_version"] == 1
    assert exported["analysis_parameters"]["calibration"]["acceleration"]["bias"] == [0, 0, 0]
    assert exported["analysis_parameters"]["calibration"]["acceleration"]["transform"] == np.eye(3).tolist()


def test_cli_requires_explicit_resampling_for_irregular_spectral_input(tmp_path, capsys):
    from imu_analyzer.cli import run

    times = np.arange(16, dtype=float) / 100
    times[8:] += 0.0005
    sensor = SensorAxis(times, np.sin(times), np.cos(times), np.sin(2 * times), "m/s^2")
    gyro = SensorAxis(times, np.sin(times), np.cos(times), np.sin(2 * times), "deg/s")
    source = tmp_path / "irregular.csv"
    save_csv(source, ImuRecording(sensor, gyro, "irregular fixture"))

    status = run(["analyze", str(source), "--spectrum"])
    output = capsys.readouterr()
    assert status == 2
    assert "explicitly resample" in output.err

    status = run(["analyze", str(source), "--spectrum", "--resample-rate", "100", "--nperseg", "8"])
    output = capsys.readouterr()
    assert status == 0
    assert "spectral" in json.loads(output.out)

    status = run(["analyze", str(source), "--spectrum", "--resample-rate", "200", "--nperseg", "8"])
    output = capsys.readouterr()
    assert status == 0
    upsampled = json.loads(output.out)
    assert upsampled["spectral"]["acceleration"]["nyquist_hz"] == pytest.approx(100)
    assert upsampled["spectral"]["acceleration"]["maximum_supported_frequency_hz"] == pytest.approx(50)
    assert max(upsampled["spectral"]["acceleration"]["fft"]["x"]["frequencies_hz"]) <= 50
    assert upsampled["spectral"]["acceleration"]["band_energy"]["x"]["50-100 Hz"] == 0
    assert upsampled["analysis_parameters"]["resampling"]["acceleration"][
        "maximum_supported_frequency_hz"
    ] == pytest.approx(50)


def test_cli_validates_filter_cutoff_arity(tmp_path, capsys):
    from imu_analyzer.cli import run

    recording = simulate_recording(duration_s=1, acceleration_rate_hz=20, angular_rate_hz=16)
    source = tmp_path / "recording.csv"
    save_csv(source, recording)
    status = run(["analyze", str(source), "--features", "--filter", "bandpass", "--cutoff", "5"])
    output = capsys.readouterr()
    assert status == 2
    assert "bandpass requires 2 cutoff" in output.err

    status = run(["analyze", str(source), "--spectrum", "--bands", "invalid"])
    output = capsys.readouterr()
    assert status == 2
    assert "name=low,high" in output.err


@pytest.mark.parametrize("collision", ["input", "output", "calibration"])
def test_cli_refuses_to_overwrite_csv_with_analysis_report(tmp_path, capsys, collision):
    from imu_analyzer.cli import run

    recording = simulate_recording(duration_s=1, acceleration_rate_hz=20, angular_rate_hz=16)
    source = tmp_path / "recording.csv"
    save_csv(source, recording)
    destination = source if collision == "input" else tmp_path / f"{collision}.json"
    if collision == "output":
        save_csv(destination, recording)
    elif collision == "calibration":
        destination.write_text(json.dumps({"acceleration": _identity_calibration()}), encoding="utf-8")
    original = destination.read_bytes()

    arguments = ["analyze", str(source), "--spectrum", "--report", str(destination)]
    if collision == "output":
        arguments.extend(["--output", str(destination)])
    elif collision == "calibration":
        arguments.extend(["--calibration", str(destination)])
    status = run(arguments)

    output = capsys.readouterr()
    assert status == 2
    assert "must not overwrite" in output.err
    assert destination.read_bytes() == original

    if collision == "calibration":
        status = run(
            ["analyze", str(source), "--output", str(destination), "--calibration", str(destination)]
        )
        output = capsys.readouterr()
        assert status == 2
        assert "--output must not overwrite" in output.err
        assert destination.read_bytes() == original


def test_cli_rejects_nonfinite_peak_prominence_without_emitting_invalid_json(tmp_path, capsys):
    from imu_analyzer.cli import run

    recording = simulate_recording(duration_s=1, acceleration_rate_hz=20, angular_rate_hz=16)
    source = tmp_path / "recording.csv"
    save_csv(source, recording)

    status = run(["analyze", str(source), "--spectrum", "--peak-prominence", "nan"])

    output = capsys.readouterr()
    assert status == 2
    assert "finite and non-negative" in output.err
    assert output.out == ""


def test_gui_analyzes_calibration_filter_and_exports_report(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("pyqtgraph")
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from imu_analyzer.calibration import load_calibration_bundle
    from imu_analyzer.ui import MainWindow

    recording = simulate_recording(
        duration_s=1,
        acceleration_rate_hz=100,
        angular_rate_hz=80,
        scenario=Scenario.PERIODIC,
    )
    acceleration_calibration = _identity_calibration("acc fixture")
    acceleration_calibration.update(
        temperature_coefficient=[0.01, -0.02, 0.005],
        reference_temperature_c=10.0,
    )
    calibration_path = tmp_path / "calibration.json"
    calibration_path.write_text(
        json.dumps(
            {
                "acceleration": acceleration_calibration,
                "static_acceleration_reference": [0.0, 0.0, 9.80665],
            }
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "gui-analysis.json"
    source = tmp_path / "gui-recording.csv"
    save_csv(source, recording)
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(calibration_path), "JSON files (*.json)"),
    )
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(report_path), "JSON files (*.json)"),
    )

    window = MainWindow(recording)
    qtbot.addWidget(window)
    window.segment_length.setValue(32)
    window.calibration_button.click()
    window.temperature_input.setText("20")
    window.resample_rate_input.setText("50")
    window.bands_input.setText("low=0,5;vibration=5,20")
    window.filter_selector.setCurrentIndex(1)
    window.analyze_button.click()

    from imu_analyzer.cli import run

    cli_status = run(
        [
            "analyze", str(source), "--features", "--spectrum", "--filter", "lowpass",
            "--cutoff", "20", "--resample-rate", "50", "--nperseg", "32",
            "--bands", "low=0,5;vibration=5,20",
            "--calibration", str(calibration_path), "--temperature-c", "20",
            "--report", str(tmp_path / "cli-analysis.json"),
        ]
    )
    assert cli_status == 0
    cli_report = json.loads((tmp_path / "cli-analysis.json").read_text(encoding="utf-8"))

    assert window._last_analysis_report is not None
    assert window._last_analysis_report["parameters"]["component"] == "explicit_dynamic"
    assert window._last_analysis_report["parameters"]["temperature_c"] == 20.0
    assert window._last_analysis_report["parameters"]["resampling"]["anti_alias_applied"]
    assert window._last_analysis_report["filtered"] is not None
    assert len(window.filtered_curves[0].getData()[0]) < recording.acceleration.sample_count
    assert len(window.spectrum_curves[0].getData()[0]) > 0
    assert window.spectrogram_item.image is not None
    assert window.spectrogram_item.axisOrder == "row-major"
    stft_x = window._last_analysis_report["analysis"]["spectral"].stft["x"]
    assert window.spectrogram_item.image.shape == (
        len(stft_x.frequencies_hz), len(stft_x.times_s)
    )
    np.testing.assert_array_equal(window.spectrogram_item.image, stft_x.power_per_hz)
    filtered_stft_x = window._last_analysis_report["filtered"]["spectral"].stft["x"]
    assert window.spectral_tabs.isTabVisible(window._filtered_stft_tab_index)
    assert window.filtered_spectrogram_item.image.shape == (
        len(filtered_stft_x.frequencies_hz), len(filtered_stft_x.times_s)
    )
    assert len(window.filtered_spectrum_curves[0].getData()[0]) > 0
    from imu_analyzer.serialization import to_json_data

    gui_analysis = to_json_data(window._last_analysis_report["analysis"])
    gui_filtered = to_json_data(window._last_analysis_report["filtered"])
    assert gui_analysis["time_domain"]["channels"]["x"]["rms"] == pytest.approx(
        cli_report["time_domain"]["acceleration"]["channels"]["x"]["rms"]
    )
    assert cli_report["analysis_parameters"]["temperature_c"] == 20.0
    assert cli_report["analysis_parameters"]["calibration"]["acceleration"][
        "reference_temperature_c"
    ] == 10.0
    assert gui_analysis["spectral"]["fft"]["x"]["dominant_frequency_hz"] == pytest.approx(
        cli_report["spectral"]["acceleration"]["fft"]["x"]["dominant_frequency_hz"]
    )
    assert gui_analysis["spectral"]["band_energy"]["x"] == pytest.approx(
        cli_report["spectral"]["acceleration"]["band_energy"]["x"]
    )
    assert gui_filtered["time_domain"]["channels"]["x"]["rms"] == pytest.approx(
        cli_report["filtered_time_domain"]["acceleration"]["channels"]["x"]["rms"]
    )
    assert "Analysis complete" in window.status_label.text()

    window.export_report_button.click()
    exported = json.loads(report_path.read_text(encoding="utf-8"))
    assert exported["analysis"]["time_domain"]["vector_magnitude"]["unit"] == "m/s^2"
    assert exported["parameters"]["calibration_reference"] == "acc fixture"
    assert exported["parameters"]["calibration"]["acceleration"]["reference"] == "acc fixture"
    assert exported["parameters"]["static_acceleration_reference"] == [0, 0, 9.80665]
    assert exported["filtered"]["spectral"]["fft"]["x"]["dominant_frequency_hz"] is not None
    assert exported["waveforms"]["raw"]["component"] == "raw"
    assert exported["waveforms"]["analysis"]["component"] == "explicit_dynamic"
    assert len(exported["waveforms"]["filtered"]["timestamps_s"]) == len(
        exported["waveforms"]["analysis"]["timestamps_s"]
    )
    assert exported["report_metadata"]["analysis_contract_version"] == 1
    assert exported["raw_statistics"]["x"]["component"] == "raw"

    calibration_bytes = calibration_path.read_bytes()
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(calibration_path), "JSON files (*.json)"),
    )
    monkeypatch.setattr(QMessageBox, "critical", lambda *_args: None)
    window.export_report_button.click()
    assert calibration_path.read_bytes() == calibration_bytes
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(calibration_path), "CSV files (*.csv)"),
    )
    window.save_button.click()
    assert calibration_path.read_bytes() == calibration_bytes
    calibration_csv = tmp_path / "calibration-copy.csv"
    calibration_csv.write_bytes(calibration_bytes)
    window.calibration_bundle = load_calibration_bundle(calibration_csv)
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(calibration_csv), "CSV files (*.csv)"),
    )
    window.save_button.click()
    assert calibration_csv.read_bytes() == calibration_bytes

    window.segment_length.setValue(16)
    assert not window.export_report_button.isEnabled()
    window.close()


def test_gui_aligns_explicit_temperature_series_and_reports_source(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from imu_analyzer.temperature import load_temperature_csv
    from imu_analyzer.ui import MainWindow

    times = np.arange(5, dtype=float) / 2
    sensor = SensorAxis(times, [1] * 5, [0] * 5, [0] * 5, "g")
    recording = ImuRecording(sensor, sensor, "temperature GUI fixture")
    calibration_path = tmp_path / "calibration.json"
    calibration_path.write_text(json.dumps({
        "acceleration": {
            **_identity_calibration("thermal"),
            "temperature_coefficient": [0.1, 0, 0],
            "reference_temperature_c": 20,
        }
    }), encoding="utf-8")
    temperature_path = tmp_path / "temperature.json"
    temperature_path.write_text(
        "time_s,temperature_c\n0,10\n0.75,20\n1.5,30\n2,40\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        lambda *_args: (str(temperature_path), "CSV files (*.csv)"),
    )
    window = MainWindow(recording)
    qtbot.addWidget(window)
    from imu_analyzer.calibration import load_calibration_bundle

    window.calibration_bundle = load_calibration_bundle(calibration_path)
    window.temperature_button.click()
    window.analyze_button.click()

    assert window._last_analysis_report is not None
    report = window._last_analysis_report
    assert report["parameters"]["temperature_series"]["source"] == str(temperature_path)
    assert report["parameters"]["temperature_series"]["sha256"] == load_temperature_csv(
        temperature_path
    ).sha256
    assert report["parameters"]["temperature_series"]["applied_to"] == ["acceleration"]
    from imu_analyzer.serialization import to_json_data

    waveform = to_json_data(report["analysis"])  # compute-report path retains the actual calibrated samples
    assert waveform["time_domain"]["channels"]["x"]["rms"] == pytest.approx(
        np.sqrt(np.mean(np.square([2, 4 / 3, 2 / 3, 0, -1])))
    )

    original_temperature_bytes = temperature_path.read_bytes()
    failures = []
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName",
        lambda *_args: (str(temperature_path), "JSON files (*.json)"),
    )
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "critical", lambda *args: failures.append(args[2]))
    window.export_report_button.click()
    assert temperature_path.read_bytes() == original_temperature_bytes
    assert failures

    monkeypatch.setattr(
        QFileDialog, "getSaveFileName",
        lambda *_args: (str(temperature_path), "CSV files (*.csv)"),
    )
    window.save_button.click()
    assert temperature_path.read_bytes() == original_temperature_bytes


def test_gui_rejects_temperature_series_without_selected_sensor_thermal_model(qtbot, tmp_path):
    from imu_analyzer.calibration import load_calibration_bundle
    from imu_analyzer.temperature import load_temperature_csv
    from imu_analyzer.ui import MainWindow

    sensor = SensorAxis([0, 0.5, 1], [1] * 3, [0] * 3, [0] * 3, "g")
    window = MainWindow(ImuRecording(sensor, sensor, "no thermal model"))
    qtbot.addWidget(window)
    calibration_path = tmp_path / "plain-calibration.json"
    calibration_path.write_text(json.dumps({"acceleration": _identity_calibration()}), encoding="utf-8")
    temperature_path = tmp_path / "temperature.csv"
    temperature_path.write_text("time_s,temperature_c\n0,10\n1,20\n", encoding="utf-8")
    window.calibration_bundle = load_calibration_bundle(calibration_path)
    window.temperature_series = load_temperature_csv(temperature_path)

    window.analyze_button.click()

    assert window._last_analysis_report is None
    assert "no temperature compensation model" in window.status_label.text()
