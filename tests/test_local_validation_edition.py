import json
from dataclasses import replace

import numpy as np
import pytest

from imu_analyzer.diagnostics import build_input_diagnostic_report, format_diagnostic_report
from imu_analyzer.events import recording_fingerprint
from imu_analyzer.json_io import (
    JsonRecordingError,
    load_json_recording,
    recording_to_data,
    save_json_recording,
)
from imu_analyzer.recording_io import load_recording
from imu_analyzer.simulator import Scenario, simulate_recording
from imu_analyzer.temperature import TemperatureSeries


def test_expanded_simulator_scenes_are_seeded_and_explicitly_simulated():
    for scenario in Scenario:
        first = simulate_recording(seed=128, duration_s=2, scenario=scenario)
        second = simulate_recording(seed=128, duration_s=2, scenario=scenario)
        assert recording_fingerprint(first) == recording_fingerprint(second)
        assert first.source_kind == "simulated"
        assert dict(first.metadata)["scenario"] == scenario.value
        assert first.acceleration.sample_count > 0
        assert first.angular_velocity.sample_count > 0


def test_simulator_parameter_changes_are_recorded_and_effective():
    base = simulate_recording(seed=1, scenario=Scenario.STILL)
    noisier = simulate_recording(seed=1, scenario=Scenario.STILL, acceleration_noise_std=0.3)
    assert dict(base.metadata)["acceleration_noise_std"] == "0.003"
    assert not np.array_equal(base.acceleration.x, noisier.acceleration.x)
    assert not np.array_equal(
        base.acceleration.timestamps_s,
        simulate_recording(seed=1, duration_s=1, scenario=Scenario.STILL).acceleration.timestamps_s,
    )
    low = simulate_recording(seed=5, scenario=Scenario.TRANSIENT_IMPACT_LOW)
    medium = simulate_recording(seed=5, scenario=Scenario.TRANSIENT_IMPACT_MEDIUM)
    high = simulate_recording(seed=5, scenario=Scenario.TRANSIENT_IMPACT_HIGH)
    assert (
        max(abs(high.acceleration.x))
        > max(abs(medium.acceleration.x))
        > max(abs(low.acceleration.x))
    )


def test_json_roundtrip_preserves_clocks_provenance_and_raw_values(tmp_path):
    recording = simulate_recording(seed=10, duration_s=1.2, scenario=Scenario.SPACED_TAPS)
    destination = tmp_path / "recording.json"
    save_json_recording(destination, recording)
    loaded = load_json_recording(destination)
    assert loaded.source_kind == "simulated"
    assert np.array_equal(loaded.acceleration.timestamps_s, recording.acceleration.timestamps_s)
    assert np.array_equal(loaded.angular_velocity.y, recording.angular_velocity.y)
    assert loaded.metadata == recording.metadata
    with pytest.raises(JsonRecordingError, match="already exists"):
        save_json_recording(destination, recording)


def test_json_rejects_nonfinite_duplicate_keys_and_unverified_measured(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"a":1,"a":2}', encoding="utf-8")
    with pytest.raises(JsonRecordingError, match="duplicate JSON key"):
        load_json_recording(path)
    path.write_text('{"x":NaN}', encoding="utf-8")
    with pytest.raises(JsonRecordingError, match="non-finite"):
        load_json_recording(path)
    recording = simulate_recording(seed=2, duration_s=1)
    data = recording_to_data(recording)
    data["acceleration"]["x"][0] = True
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(JsonRecordingError, match="numbers only"):
        load_json_recording(path)
    data["acceleration"]["x"][0] = "1.0"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(JsonRecordingError, match="numbers only"):
        load_json_recording(path)
    data["acceleration"]["x"][0] = float(recording.acceleration.x[0])
    data["temperature"] = {
        "timestamps_s": [0.0, 1.0],
        "temperature_c": [20.0, 21.0],
        "source": "fixture",
        "sha256": "0" * 64,
    }
    data["temperature"]["temperature_c"][0] = True
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(JsonRecordingError, match="numbers only"):
        load_json_recording(path)
    data["temperature"]["temperature_c"][0] = 20.0
    data["source_kind"] = "measured"
    data["source_declaration"] = None
    data["source_verification_basis"] = None
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(JsonRecordingError, match="measured recordings require"):
        load_json_recording(path)


def test_diagnostic_reports_hash_sampling_source_and_no_accuracy_claim(tmp_path):
    path = tmp_path / "sim.json"
    recording = replace(
        simulate_recording(seed=42, duration_s=2, scenario=Scenario.GENTLE_TAP),
        temperature=TemperatureSeries(
            np.array([0.0, 2.0]), np.array([20.0, 21.0]), "fixture", "0" * 64
        ),
    )
    save_json_recording(path, recording)
    report = build_input_diagnostic_report(path)
    assert report["status"] == "valid"
    assert report["source_provenance"]["kind"] == "simulated"
    assert report["input"]["file"]["sha256"]
    assert report["quality"]["sampling_intervals"]["acceleration"][
        "nominal_rate_hz"
    ] == pytest.approx(100)
    assert report["analysis"]["accuracy_metrics"] == "not_assessed_without_independent_labels"
    counts = report["recording"]["sample_counts"]
    assert counts["six_axis_sample_values"] == (
        3 * counts["acceleration"] + 3 * counts["angular_velocity"]
    )
    assert counts["temperature"] == 2
    assert "Source kind: simulated" in format_diagnostic_report(report, "text")


def test_invalid_recording_diagnostic_does_not_claim_samples_or_repair(tmp_path):
    path = tmp_path / "invalid.json"
    path.write_text('{"schema":"wrong"}', encoding="utf-8")
    report = build_input_diagnostic_report(path)
    assert report["status"] == "invalid_input"
    assert report["recording"] is None
    assert report["source_provenance"]["kind"] == "unspecified"
    assert "No sample was repaired" in report["interpretation_boundary"]


def test_cli_simulate_diagnose_and_validate_flow(tmp_path, capsys):
    from imu_analyzer.cli import run

    recording_path = tmp_path / "sample.json"
    assert (
        run(
            [
                "simulate",
                str(recording_path),
                "--scenario",
                "gentle-tap",
                "--duration",
                "1",
                "--seed",
                "4",
            ]
        )
        == 0
    )
    assert load_recording(recording_path).source_kind == "simulated"
    analysis_path = tmp_path / "analysis.json"
    assert run(["analyze", str(recording_path), "--features", "--report", str(analysis_path)]) == 0
    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    assert analysis["source_provenance"]["kind"] == "simulated"
    assert analysis["metadata"]["scenario"] == "gentle_tap"
    report_path = tmp_path / "summary.md"
    assert (
        run(["diagnose", str(recording_path), "--format", "markdown", "--output", str(report_path)])
        == 0
    )
    assert "Diagnostic Summary" in report_path.read_text(encoding="utf-8")
    output_dir = tmp_path / "validation"
    assert (
        run(["validate", "--scenario", "all", "--duration", "1", "--output-dir", str(output_dir)])
        == 0
    )
    validation_output = capsys.readouterr().out
    assert '"status": "passed"' in validation_output
    files = list(output_dir.glob("*.json"))
    assert len(files) == 10
    assert all(load_json_recording(path).source_kind == "simulated" for path in files)


def test_gui_configures_simulation_imports_json_and_exports_diagnostics(
    qtbot, tmp_path, monkeypatch
):
    pytest.importorskip("pyqtgraph")
    from PySide6.QtWidgets import QFileDialog

    from imu_analyzer.ui import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.scenario_selector.setCurrentIndex(window.scenario_selector.findData("gentle_tap"))
    window.seed_selector.setCurrentText("42")
    window.duration_input.setValue(1.0)
    window.event_baseline_input.setValue(0.3)
    window.event_threshold_input.setValue(0.02)
    window.acc_rate_input.setValue(50)
    window.gyro_rate_input.setValue(40)
    window.event_amplitude_input.setValue(0.2)
    window._generate()
    assert window.recording.source_kind == "simulated"
    assert window.recording.acceleration.sample_count == 50
    assert "50 Hz" in window._sampling_status(window.recording.acceleration)

    recording_path = tmp_path / "input.json"
    save_json_recording(recording_path, window.recording)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: (str(recording_path), "")
    )
    window._load_dialog()
    assert window.recording_path == recording_path

    diagnostic_path = tmp_path / "diagnostic.json"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (str(diagnostic_path), "JSON (*.json)"),
    )
    window._export_diagnostic_dialog()
    qtbot.waitUntil(diagnostic_path.exists, timeout=10_000)
    qtbot.waitUntil(lambda: window._diagnostic_thread is None, timeout=10_000)
    result = json.loads(diagnostic_path.read_text(encoding="utf-8"))
    assert result["input"]["file"]["sha256"]
    assert result["source_provenance"]["kind"] == "simulated"
    event_config = result["analysis"]["parameters"]["event_detection"]
    assert event_config["baseline_duration_s"] == pytest.approx(0.3)
    assert event_config["minimum_trigger_threshold"] == pytest.approx(0.02)
    assert result["analysis"]["parameters"]["workflow"]["event_results_scope"] == (
        "full_recording_diagnostic"
    )


def test_gui_refuses_close_while_diagnostic_worker_is_running(qtbot):
    from time import sleep

    from PySide6.QtCore import QThread
    from PySide6.QtGui import QCloseEvent

    from imu_analyzer.ui import MainWindow

    class SlowThread(QThread):
        def run(self):
            sleep(0.2)

    window = MainWindow()
    qtbot.addWidget(window)
    thread = SlowThread(window)
    window._diagnostic_thread = thread
    thread.start()
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert "still running" in window.status_label.text()
    assert thread.wait(2000)
    window._diagnostic_thread = None
