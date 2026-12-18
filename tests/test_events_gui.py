from types import SimpleNamespace

import numpy as np


def test_gui_lists_marks_and_navigates_detected_events(qtbot):
    from imu_analyzer.models import ImuRecording, SensorAxis
    from imu_analyzer.ui import MainWindow

    times = np.arange(0, 2, 0.01)
    x = np.zeros(times.size)
    x[(times >= 1.0) & (times <= 1.12)] = 0.4
    sensor = SensorAxis(times, x, np.zeros_like(x), np.zeros_like(x), "g")
    recording = ImuRecording(sensor, sensor, "synthetic:event-gui-fixture")
    window = MainWindow(recording)
    qtbot.addWidget(window)
    window.detect_events_checkbox.setChecked(True)
    window.event_baseline_input.setValue(0.3)
    window.event_threshold_input.setValue(0.05)

    window.analyze_button.click()

    assert window._last_analysis_report is not None
    report = window._last_analysis_report
    events = report["events"]["events"]
    assert len(report["events"]["source_fingerprint"]["sha256"]) == 64
    assert report["events"]["recording_kind"] == "unspecified"
    assert report["source_provenance"]["kind"] == "unspecified"
    assert len(events) == window.events_table.rowCount() == 1
    assert events[0]["raw_waveform"]["component"] == "raw"
    assert events[0]["dynamic_intensity"]["grade"] == "unclassified"
    assert events[0]["behavior_inference"]["label"] == "unknown"
    assert events[0]["crest_factor"] is not None
    assert len(window._event_marker_lines) == 6
    assert "waveform labels are experimental rules" in window.analysis_results.toPlainText()

    window.events_table.cellClicked.emit(0, 0)
    selected = window.range_regions[0].getRegion()
    assert selected[0] == events[0]["start_time_s"]
    assert window._playhead_start_s <= events[0]["start_time_s"] <= window._playhead_end_s

    window.event_sigma_input.setValue(7)
    assert not window.export_report_button.isEnabled()
    assert window.events_table.rowCount() == 0


def test_gui_renders_live_provider_batches_with_independent_sensor_clocks(qtbot):
    from imu_analyzer.models import SensorAxis
    from imu_analyzer.providers import ProviderBatch
    from imu_analyzer.ui import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    acc_times = np.array([100.0, 100.01, 100.02])
    gyro_times = np.array([50.0, 50.02])
    batch = ProviderBatch(
        0,
        SensorAxis(acc_times, [1, 2, 3], [4, 5, 6], [7, 8, 9], "g"),
        SensorAxis(gyro_times, [10, 11], [12, 13], [14, 15], "deg/s"),
        acceleration_clock="acc-clock",
        angular_velocity_clock="gyro-clock",
    )
    window._update_live_capture(batch)
    x_values, y_values = window.curves[0].getData()
    np.testing.assert_allclose(x_values, acc_times)
    np.testing.assert_allclose(y_values, [1, 2, 3])
    window.sensor_selector.setCurrentIndex(1)
    window._update_live_capture(batch)
    x_values, y_values = window.curves[0].getData()
    np.testing.assert_allclose(x_values, gyro_times)
    np.testing.assert_allclose(y_values, [10, 11])


def test_live_capture_gui_forwards_optional_bounded_event_window(
    qtbot, monkeypatch, tmp_path
):
    from imu_analyzer import providers, streaming
    from imu_analyzer.ui import MainWindow, _LiveCaptureThread

    window = MainWindow()
    qtbot.addWidget(window)
    assert not window.live_event_checkbox.isChecked()
    assert not window.live_event_threshold_input.isEnabled()
    window.live_event_checkbox.setChecked(True)
    window.live_event_threshold_input.setValue(0.25)
    window.live_event_pre_input.setValue(1.5)
    window.live_event_post_input.setValue(2.5)
    assert window.live_event_threshold_input.isEnabled()
    window._set_live_capture_active(True)
    assert not window.live_event_checkbox.isEnabled()
    assert not window.live_event_threshold_input.isEnabled()
    window._set_live_capture_active(False)
    assert window.live_event_checkbox.isEnabled()
    assert window.live_event_threshold_input.isEnabled()

    monkeypatch.setattr(providers, "TcpJsonProvider", lambda *_args, **_kwargs: object())
    captured = {}

    def capture_stream(_provider, destination, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(output=destination)

    monkeypatch.setattr(streaming, "capture_stream", capture_stream)
    destination = tmp_path / "live.csv"
    worker = _LiveCaptureThread(
        "127.0.0.1", 9000, destination, 1.0,
        event_capture=("acceleration", 0.25, 1.5, 2.5),
    )
    finished = []
    worker.capture_finished.connect(lambda path, event_paths: finished.append((path, event_paths)))
    worker.run()

    recorder = captured["event_recorder"]
    assert recorder.trigger.sensor == "acceleration"
    assert recorder.trigger.threshold == 0.25
    assert recorder.buffer.pre_seconds == 1.5
    assert recorder.buffer.post_seconds == 2.5
    assert recorder.buffer.max_batches == 4096
    assert recorder.buffer.max_samples == 1_000_000
    assert recorder.buffer.max_bytes == 64 * 1024 * 1024
    assert finished == [(str(destination), ())]

    plain_worker = _LiveCaptureThread("127.0.0.1", 9000, destination, 1.0)
    plain_finished = []
    plain_worker.capture_finished.connect(
        lambda path, event_paths: plain_finished.append((path, event_paths))
    )
    plain_worker.run()
    assert captured["event_recorder"] is None
    assert plain_finished == [(str(destination), None)]


def test_gui_collector_listener_reuses_live_capture_pipeline(qtbot, monkeypatch, tmp_path):
    from imu_analyzer import providers, streaming
    from imu_analyzer.ui import MainWindow, _LiveCaptureThread

    created = {}

    class FakeCollectorProvider:
        def __init__(self, host, port, *, stop_event):
            created["provider_arguments"] = (host, port, stop_event)

    captured = {}
    monkeypatch.setattr(providers, "CollectorFramedProvider", FakeCollectorProvider)

    def capture_stream(provider, destination, **kwargs):
        captured.update({"provider": provider, "destination": destination, **kwargs})
        return SimpleNamespace(output=destination)

    monkeypatch.setattr(streaming, "capture_stream", capture_stream)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.collector_capture_button.text() == "Listen for Collector"
    worker = _LiveCaptureThread(
        "0.0.0.0", 9101, tmp_path / "collector.csv", 2.0, collector_listener=True
    )
    finished = []
    worker.capture_finished.connect(lambda path, event_paths: finished.append((path, event_paths)))

    worker.run()

    assert created["provider_arguments"][:2] == ("0.0.0.0", 9101)
    assert created["provider_arguments"][2] is worker.stop_event
    assert isinstance(captured["provider"], FakeCollectorProvider)
    assert captured["on_batch"] is not None
    assert captured["stop_event"] is worker.stop_event
    assert finished == [(str(tmp_path / "collector.csv"), None)]
