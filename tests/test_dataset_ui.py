from __future__ import annotations

import numpy as np


def _wait(qtbot, predicate, timeout=5000):
    qtbot.waitUntil(predicate, timeout=timeout)


def _recording_csv(path):
    times = np.arange(0, 4, 0.01)
    with path.open("w", encoding="utf-8") as stream:
        stream.write("acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y,gyro_z\n")
        for value in times:
            stream.write(f"{value},0,0,1,{value},0,0,0\n")


def test_dataset_panel_new_version_annotation_and_mode_separation(qtbot, tmp_path):
    from imu_analyzer.dataset import read_dataset_snapshot
    from imu_analyzer.dataset_ui import DatasetWorkflowPanel

    panel = DatasetWorkflowPanel()
    qtbot.addWidget(panel)
    panel.set_active(True)
    panel.set_source_root(tmp_path)
    panel.workspace = tmp_path / "dataset"
    panel.workspace.mkdir()
    from imu_analyzer.dataset_workspace import create_dataset_workspace

    create_dataset_workspace(panel.workspace, "ui-demo", reason="test")
    panel.open_workspace(panel.workspace)
    _wait(qtbot, lambda: panel.scan is not None)
    panel.selected_version = panel.scan["latest"]
    panel._populate_samples()
    source = tmp_path / "source.csv"
    _recording_csv(source)
    from imu_analyzer.dataset import add_sample

    add_sample(
        panel.selected_version["path"],
        panel.workspace / "dataset-v0002.zip",
        source_root=tmp_path,
        recording_path=source,
        sample_id="sample-1",
        reason="import test sample",
    )
    panel.open_workspace(panel.workspace)
    _wait(
        qtbot,
        lambda: panel.scan is not None and panel.scan["latest"]["dataset_version"] == 2,
    )
    panel.selected_version = panel.scan["latest"]
    panel._populate_samples()
    panel._select_sample_by_id("sample-1")
    panel._load_selected_sample()
    _wait(qtbot, lambda: not panel.has_running_tasks)
    assert "验证通过" in panel.integrity_label.text()
    assert panel._verified_source_context is not None
    assert panel.selected_sample["sample_id"] == "sample-1"
    panel.basis_input.setText("independent synthetic fixture")
    panel.revision_reason_input.setText("initial review")
    panel.label_selector.setCurrentIndex(panel.label_selector.findData("impact"))
    panel.status_selector.setCurrentIndex(panel.status_selector.findData("reviewed"))
    panel.start_input.setValue(1.0)
    panel.end_input.setValue(1.2)
    panel.save_annotation()
    _wait(
        qtbot,
        lambda: (
            panel.selected_version is not None
            and panel.selected_version["manifest"]["dataset_version"] == 3
        ),
    )
    snapshot = read_dataset_snapshot(panel.selected_version["path"])
    assert snapshot["active_annotations"][0]["label"] == "impact"
    original_id = snapshot["active_annotations"][0]["annotation_id"]
    panel._load_selected_sample()
    _wait(qtbot, lambda: not panel.has_running_tasks)
    panel.verify_selected_sample()
    _wait(qtbot, lambda: not panel.has_running_tasks)
    panel._select_annotation_row(0, 0)
    assert panel.supersedes_selector.currentData() == original_id
    panel.basis_input.setText("rechecked independent synthetic fixture")
    panel.revision_reason_input.setText("correct annotation wording")
    panel.save_annotation()
    _wait(
        qtbot,
        lambda: (
            panel.selected_version is not None
            and panel.selected_version["manifest"]["dataset_version"] == 4
            and not panel.has_running_tasks
        ),
    )
    revised = read_dataset_snapshot(panel.selected_version["path"])
    assert revised["superseded_annotation_ids"] == [original_id]
    assert revised["annotations"][-1]["supersedes"] == original_id
    assert panel.annotation_mode
    modes = []
    panel.mode_changed.connect(modes.append)
    panel.tabs.setCurrentIndex(1)
    assert modes[-1] == "evaluation"
    assert not panel.annotation_mode


def test_dataset_panel_unreviewed_gaps_and_gyro_save_guard(qtbot, tmp_path):
    from imu_analyzer.dataset_ui import DatasetWorkflowPanel

    panel = DatasetWorkflowPanel()
    qtbot.addWidget(panel)
    panel.set_active(True)
    panel.selected_sample = {
        "sample_id": "s",
        "source_sha256": "a" * 64,
        "analysis_window": {"start_s": 0.5, "end_s": 2.0},
    }
    panel.selected_version = {
        "path": "/tmp/dataset-v1.zip",
        "archive_sha256": "b" * 64,
        "active_annotations": [
            {"sample_id": "s", "start_time_s": 1.0, "end_time_s": 1.2, "status": "reviewed"}
        ],
    }
    panel._loaded_sample_context = (
        panel.selected_version["path"],
        panel.selected_version["archive_sha256"],
        "s",
        panel.selected_sample["source_sha256"],
    )
    overlays = []
    panel.overlay_changed.connect(overlays.append)
    panel._emit_overlay()
    assert overlays[-1]["unreviewed_gaps"] == [(0.5, 1.0), (1.2, 2.0)]
    panel.set_acceleration_view(False)
    assert not panel.save_annotation_button.isEnabled()


def test_main_window_integrates_annotation_dock_without_detector_leak(qtbot):
    from imu_analyzer.models import ImuRecording, SensorAxis
    from imu_analyzer.ui import MainWindow

    times = np.arange(0, 1, 0.01)
    zeros = np.zeros_like(times)
    axis = SensorAxis(times, zeros, zeros, zeros, "m/s^2")
    window = MainWindow(ImuRecording(axis, axis, "simulated:dataset-ui-test"))
    qtbot.addWidget(window)
    window.show()
    assert not window.dataset_dock.isVisible()
    window.dataset_workflow_button.click()
    assert window.dataset_dock.isVisible()
    assert window._dataset_annotation_mode
    assert not window.events_table.isVisible()
    assert not window.detect_events_checkbox.isEnabled()
    window.sensor_selector.setCurrentIndex(window.sensor_selector.findData("angular_velocity"))
    assert not window.dataset_panel.save_annotation_button.isEnabled()
    window.sensor_selector.setCurrentIndex(window.sensor_selector.findData("acceleration"))
    assert window.dataset_panel._is_acceleration_view


def test_switching_dataset_sample_clears_old_waveform_and_disables_save(qtbot):
    from imu_analyzer.models import ImuRecording, SensorAxis
    from imu_analyzer.ui import MainWindow

    times = np.arange(0, 1, 0.01)
    zeros = np.zeros_like(times)
    axis = SensorAxis(times, zeros, zeros, zeros, "m/s^2")
    window = MainWindow(ImuRecording(axis, axis, "simulated:sample-a"))
    qtbot.addWidget(window)
    panel = window.dataset_panel
    panel.workspace = __import__("pathlib").Path("/tmp/dataset-ui")
    panel.selected_version = {
        "path": "/tmp/dataset-ui/dataset-v0001.zip",
        "archive_sha256": "a" * 64,
        "manifest": {
            "samples": [
                {
                    "sample_id": "a",
                    "source_sha256": "b" * 64,
                    "source_kind": "simulated",
                    "recording_fingerprint": "d" * 64,
                    "analysis_window": {"start_s": 0.0, "end_s": 0.5},
                },
                {
                    "sample_id": "b",
                    "source_sha256": "c" * 64,
                    "source_kind": "simulated",
                    "recording_fingerprint": "e" * 64,
                    "analysis_window": {"start_s": 0.0, "end_s": 0.5},
                },
            ]
        },
        "annotations": [],
        "active_annotations": [],
    }
    panel._populate_samples()
    panel._select_sample_by_id("a")
    panel._loaded_sample_context = (
        panel.selected_version["path"],
        panel.selected_version["archive_sha256"],
        "a",
        "b" * 64,
    )
    panel._verified_source_context = panel._loaded_sample_context
    window.recording = ImuRecording(axis, axis, "simulated:sample-a")
    window.curves[0].setData(times, np.ones_like(times))
    panel._select_sample_by_id("b")

    assert window.recording is None
    assert panel._loaded_sample_context is None
    assert not panel.save_annotation_button.isEnabled()
    assert window.curves[0].getData()[0] is None
