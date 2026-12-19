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
    window.status_label.setText("Analysis complete: sample a")
    window.recording = ImuRecording(axis, axis, "simulated:sample-a")
    window.curves[0].setData(times, np.ones_like(times))
    panel._select_sample_by_id("b")

    assert window.recording is None
    assert window.status_label.text() == "No recording loaded."
    assert panel._loaded_sample_context is None
    assert not panel.save_annotation_button.isEnabled()
    assert window.curves[0].getData()[0] is None


def test_background_evaluation_matches_cli_and_exports_version_report(
    qtbot, tmp_path, monkeypatch, capsys
):
    import json
    from types import SimpleNamespace

    from imu_analyzer.dataset import add_annotation, add_sample
    from imu_analyzer.dataset_cli import run_dataset
    from imu_analyzer.dataset_ui import DatasetWorkflowPanel
    from imu_analyzer.dataset_workspace import create_dataset_workspace

    source_root = tmp_path / "sources"
    source_root.mkdir()
    source = source_root / "quiet.csv"
    _recording_csv(source)
    workspace = tmp_path / "workspace"
    create_dataset_workspace(workspace, "evaluation-ui", reason="GUI evaluation test")
    version1 = workspace / "dataset-v0001.zip"
    version2 = workspace / "dataset-v0002.zip"
    version3 = workspace / "dataset-v0003.zip"
    add_sample(
        version1,
        version2,
        source_root=source_root,
        recording_path=source,
        sample_id="sample-quiet",
        reason="add simulated source",
    )
    add_annotation(
        version2,
        version3,
        sample_id="sample-quiet",
        start_time_s=0.0,
        end_time_s=3.99,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer",
        basis="complete independent review of simulated quiet data",
        reason="review initial baseline and sample",
    )

    panel = DatasetWorkflowPanel()
    qtbot.addWidget(panel)
    panel.set_active(True)
    panel.set_source_root(source_root)
    panel.open_workspace(workspace)
    _wait(qtbot, lambda: panel.scan is not None and not panel.has_running_tasks)
    _wait(qtbot, lambda: panel.selected_version is not None)
    panel._select_sample_by_id("sample-quiet")
    panel.tabs.setCurrentIndex(1)
    panel.run_evaluation()
    _wait(qtbot, lambda: not panel.has_running_tasks)

    report = panel._evaluation_report
    assert report is not None
    assert report["verification"]["status"] == "valid"
    assert panel.evaluation_summary.text().find("N/A") >= 0
    assert report["samples"][0]["tp"] == 0
    assert report["samples"][0]["effective_reviewed_seconds"] > 0

    cli_args = SimpleNamespace(
        dataset_command="evaluate",
        archive=panel.selected_version["path"],
        source_root=source_root,
        report=None,
        format="json",
    )
    assert run_dataset(cli_args) == 0
    cli_report = json.loads(capsys.readouterr().out)
    for key in (
        "tp",
        "fp",
        "fn",
        "precision",
        "recall",
        "f1",
        "false_positives_per_hour",
        "matches",
        "detected_events",
    ):
        assert report["samples"][0][key] == cli_report["samples"][0][key]

    export_path = tmp_path / "exports" / "evaluation.json"
    from imu_analyzer import dataset_ui

    monkeypatch.setattr(
        dataset_ui.QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (str(export_path), "JSON (*.json)"),
    )
    panel._export_evaluation_report()
    assert json.loads(export_path.read_text(encoding="utf-8")) == report


def test_evaluation_view_lists_scoring_states_and_locates_waveform(qtbot, tmp_path):
    from imu_analyzer.dataset_ui import DatasetWorkflowPanel

    panel = DatasetWorkflowPanel()
    qtbot.addWidget(panel)
    panel.set_active(True)
    panel.tabs.setCurrentIndex(1)
    panel.workspace = tmp_path
    panel.selected_version = {
        "path": str(tmp_path / "dataset-v0002.zip"),
        "archive_sha256": "a" * 64,
        "dataset_version": 2,
        "active_annotations": [
            {
                "annotation_id": "matched",
                "sample_id": "s",
                "start_time_s": 1.0,
                "end_time_s": 1.1,
                "label": "impact",
                "status": "reviewed",
            },
            {
                "annotation_id": "missed",
                "sample_id": "s",
                "start_time_s": 2.0,
                "end_time_s": 2.1,
                "label": "impact",
                "status": "reviewed",
            },
            {
                "annotation_id": "unknown",
                "sample_id": "s",
                "start_time_s": 3.0,
                "end_time_s": 3.1,
                "label": "unknown",
                "status": "reviewed",
            },
        ],
    }
    panel.selected_sample = {
        "sample_id": "s",
        "source_sha256": "b" * 64,
        "analysis_window": {"start_s": 0.0, "end_s": 4.0},
    }
    panel._loaded_sample_context = (
        panel.selected_version["path"],
        panel.selected_version["archive_sha256"],
        "s",
        "b" * 64,
    )
    zero = {"signed": {"median": 0.0, "p95": 0.0}, "absolute": {"median": 0.0, "p95": 0.0}}
    sample_report = {
        "sample_id": "s",
        "source_kind": "simulated",
        "algorithm_id": "robust_noise_gate",
        "algorithm_version": "1",
        "detector_configuration": {},
        "recording_sha256": "c" * 64,
        "sidecar_sha256": None,
        "recording_fingerprint": {"sha256": "d" * 64},
        "tp": 1,
        "fp": 3,
        "fn": 1,
        "duplicate_trigger_fp": 1,
        "precision": 0.25,
        "recall": 0.5,
        "f1": 1 / 3,
        "false_positives_per_hour": 10800.0,
        "effective_reviewed_seconds": 1.0,
        "unmatched_ambiguous_detections": 1,
        "out_of_scored_scope_detections": 1,
        "excluded_seconds_by_reason": {},
        "start_offset_s": zero,
        "end_offset_s": zero,
        "quiet_baseline_window": {"start_s": 0.0, "end_s": 0.5},
        "matches": [{"annotation_id": "matched", "event_id": "tp"}],
        "detected_events": [
            {
                "event_id": "tp",
                "start_time_s": 1.0,
                "end_time_s": 1.1,
                "status": "matched_tp",
                "annotation_id": "matched",
                "candidate_annotation_ids": [],
            },
            {
                "event_id": "dup",
                "start_time_s": 1.2,
                "end_time_s": 1.3,
                "status": "duplicate_trigger_fp",
                "annotation_id": None,
                "candidate_annotation_ids": ["matched"],
            },
            {
                "event_id": "fp",
                "start_time_s": 2.5,
                "end_time_s": 2.6,
                "status": "false_positive",
                "annotation_id": None,
                "candidate_annotation_ids": [],
            },
            {
                "event_id": "outside",
                "start_time_s": 3.5,
                "end_time_s": 3.6,
                "status": "out_of_scored_scope",
                "annotation_id": None,
                "candidate_annotation_ids": [],
            },
        ],
    }
    panel._evaluation_report = {
        "dataset_id": "fixture",
        "dataset_version": 2,
        "dataset_archive_sha256": "a" * 64,
        "source_strata": {
            kind: {
                "sample_count": 1,
                "tp": 1,
                "fp": 3,
                "fn": 1,
                "precision": 0.25,
                "recall": 0.5,
                "f1": 1 / 3,
                "false_positives_per_hour": 10800.0,
            }
            for kind in ("simulated", "measured", "unspecified")
        },
        "verification": {"status": "valid"},
        "samples": [sample_report],
    }
    panel._evaluation_context = (panel.selected_version["path"], "a" * 64, "")
    overlays = []
    panel.overlay_changed.connect(overlays.append)
    panel._render_evaluation()

    statuses = [
        panel.evaluation_events.item(row, 0).text()
        for row in range(panel.evaluation_events.rowCount())
    ]
    assert statuses[:2] == ["FN 漏检", "未评分 · reviewed"]
    assert statuses[2:] == [
        "matched_tp",
        "duplicate_trigger_fp",
        "false_positive",
        "out_of_scored_scope",
    ]
    assert len(overlays[-1]["evaluation_events"]) == 4
    selected = []
    panel.selection_requested.connect(lambda start, end: selected.append((start, end)))
    panel._select_evaluation_row(4, 0)
    assert selected[-1] == (2.5, 2.6)


def test_changing_source_root_invalidates_cached_evaluation(qtbot, tmp_path):
    from imu_analyzer.dataset_ui import DatasetWorkflowPanel

    first_root = tmp_path / "sources-one"
    second_root = tmp_path / "sources-two"
    first_root.mkdir()
    second_root.mkdir()
    panel = DatasetWorkflowPanel()
    qtbot.addWidget(panel)
    panel.set_active(True)
    panel.workspace = tmp_path / "workspace"
    panel.selected_version = {
        "path": str(tmp_path / "dataset-v0002.zip"),
        "archive_sha256": "a" * 64,
        "dataset_version": 2,
    }
    panel.selected_sample = {"sample_id": "s", "source_sha256": "b" * 64}
    panel.set_source_root(first_root)
    panel._evaluation_report = {"samples": [{"sample_id": "s"}]}
    panel._evaluation_context = (
        panel.selected_version["path"],
        panel.selected_version["archive_sha256"],
        str(first_root.resolve()),
    )
    assert panel._current_evaluation() is not None
    panel.set_source_root(second_root)

    assert panel._evaluation_report is None
    assert panel._current_evaluation() is None
    assert not panel.export_evaluation_button.isEnabled()
