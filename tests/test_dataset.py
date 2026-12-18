from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from imu_analyzer.cli import run as run_cli
from imu_analyzer.csv_io import save_csv
from imu_analyzer.dataset import (
    DatasetError,
    _maximum_cardinality_quality_match,
    add_annotation,
    add_sample,
    create_dataset,
    evaluate_dataset,
    verify_dataset,
    write_evaluation_report,
)
from imu_analyzer.json_io import save_json_recording
from imu_analyzer.models import ImuRecording, SensorAxis


def make_recording() -> ImuRecording:
    times = np.arange(0, 2.01, 0.01)
    zeros = np.zeros_like(times)
    accel = SensorAxis(times, zeros, zeros, zeros, "m/s^2")
    gyro = SensorAxis(times, zeros, zeros, zeros, "deg/s")
    return ImuRecording(accel, gyro, "simulator:dataset-test")


def create_labeled_dataset(tmp_path: Path) -> tuple[Path, Path, Path]:
    source_root = tmp_path / "sources"
    source_root.mkdir()
    recording_path = source_root / "quiet.json"
    save_json_recording(recording_path, make_recording())
    before = hashlib.sha256(recording_path.read_bytes()).hexdigest()
    v1 = tmp_path / "dataset-v1.zip"
    v2 = tmp_path / "dataset-v2.zip"
    v3 = tmp_path / "dataset-v3.zip"
    create_dataset(v1, "demo-dataset")
    add_sample(
        v1,
        v2,
        source_root=source_root,
        recording_path="quiet.json",
        sample_id="S-001",
        quiet_baseline_seconds=0.5,
        sensor_context={"mount_location": "bench"},
        reason="Add a deterministic simulated recording",
    )
    add_annotation(
        v2,
        v3,
        sample_id="S-001",
        start_time_s=0,
        end_time_s=2,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Complete review of this simulated interval",
        reason="Record reviewed coverage",
    )
    assert hashlib.sha256(recording_path.read_bytes()).hexdigest() == before
    return source_root, recording_path, v3


def test_dataset_versioning_and_evaluation_preserve_source_and_report_provenance(tmp_path: Path):
    source_root, recording_path, version = create_labeled_dataset(tmp_path)
    source_before = hashlib.sha256(recording_path.read_bytes()).hexdigest()
    verified = verify_dataset(version, source_root)
    report = evaluate_dataset(version, source_root)

    assert verified["status"] == "valid"
    assert verified["dataset_version"] == 3
    assert report["status"] == "evaluated"
    assert report["samples"][0]["effective_reviewed_seconds"] == pytest.approx(1.5)
    assert report["samples"][0]["source_kind"] == "simulated"
    assert (
        report["samples"][0]["tp"] == report["samples"][0]["fp"] == report["samples"][0]["fn"] == 0
    )
    assert report["samples"][0]["precision"] is None
    assert report["samples"][0]["false_positives_per_hour"] == pytest.approx(0)
    assert set(report["source_strata"]) == {"simulated", "measured", "unspecified"}
    assert len(report["samples"][0]["recording_fingerprint"]["sha256"]) == 64
    assert hashlib.sha256(recording_path.read_bytes()).hexdigest() == source_before
    assert version.exists()


def test_event_detection_evaluation_uses_manual_label_and_never_classifies_behavior(tmp_path: Path):
    source_root = tmp_path / "sources"
    source_root.mkdir()
    source = source_root / "pulse.json"
    times = np.arange(0, 4.01, 0.01)
    x = np.zeros_like(times)
    x[(times >= 1.0) & (times <= 1.6)] = 0.5
    zeros = np.zeros_like(times)
    recording = ImuRecording(
        SensorAxis(times, x, zeros, zeros, "m/s^2"),
        SensorAxis(times, zeros, zeros, zeros, "deg/s"),
        "simulator:impact-shaped-waveform",
    )
    save_json_recording(source, recording)
    v1, v2 = tmp_path / "v1.zip", tmp_path / "v2.zip"
    v3, v4, v5, v6 = [tmp_path / f"v{i}.zip" for i in range(3, 7)]
    create_dataset(v1, "pulse-evaluation")
    add_sample(
        v1,
        v2,
        source_root=source_root,
        recording_path=source,
        sample_id="PULSE-1",
        quiet_baseline_seconds=0.5,
        reason="Add simulated pulse",
    )
    add_annotation(
        v2,
        v3,
        sample_id="PULSE-1",
        start_time_s=0,
        end_time_s=1,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Reviewed quiet interval",
        reason="Record pre-event coverage",
    )
    add_annotation(
        v3,
        v4,
        sample_id="PULSE-1",
        start_time_s=1,
        end_time_s=1.6,
        label="impact",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Synthetic pulse interval assigned by fixture",
        reason="Add manual event label",
    )
    add_annotation(
        v4,
        v5,
        sample_id="PULSE-1",
        start_time_s=1.6,
        end_time_s=2.5,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Reviewed following interval",
        reason="Continue reviewed coverage",
    )
    add_annotation(
        v5,
        v6,
        sample_id="PULSE-1",
        start_time_s=2.5,
        end_time_s=4,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Reviewed final interval",
        reason="Complete reviewed coverage",
    )
    report = evaluate_dataset(v6, source_root)
    sample = report["samples"][0]
    assert sample["tp"] == 1
    assert sample["fp"] == 0
    assert sample["fn"] == 0
    assert sample["per_label_detection_recall"]["impact"]["recall"] == 1
    assert sample["detected_events"][0]["status"] == "matched_tp"
    assert sample["detected_events"][0]["annotation_id"] == sample["matches"][0]["annotation_id"]
    assert sample["claim_boundary"].startswith("event detection only")
    assert report["performance_claim"].startswith("not a behavior-classification result")


def test_new_version_publication_never_overwrites_existing_target(tmp_path: Path):
    target = tmp_path / "dataset.zip"
    target.write_bytes(b"preexisting")
    with pytest.raises(DatasetError, match="already exists"):
        create_dataset(target, "dataset-1")
    assert target.read_bytes() == b"preexisting"


def test_evaluation_report_export_never_overwrites_existing_target(tmp_path: Path):
    target = tmp_path / "evaluation.json"
    report = {"schema": "imu_analyzer_event_evaluation", "schema_version": 1}
    write_evaluation_report(target, report)
    previous = target.read_bytes()
    with pytest.raises(DatasetError, match="already exists"):
        write_evaluation_report(target, {**report, "status": "changed"})
    assert target.read_bytes() == previous


def test_unknown_disputed_and_unlabeled_are_not_negative_coverage(tmp_path: Path):
    source_root, _, version3 = create_labeled_dataset(tmp_path)
    with zipfile.ZipFile(version3) as archive:
        previous = json.loads(archive.read("annotations.jsonl").decode("utf-8").splitlines()[0])[
            "annotation_id"
        ]
    versions = [tmp_path / f"coverage-v{i}.zip" for i in (4, 5, 6, 7, 8)]
    add_annotation(
        version3,
        versions[0],
        sample_id="S-001",
        start_time_s=0,
        end_time_s=0.5,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Reviewed quiet baseline",
        reason="Split reviewed coverage",
        supersedes=previous,
    )
    add_annotation(
        versions[0],
        versions[1],
        sample_id="S-001",
        start_time_s=0.5,
        end_time_s=0.75,
        label="unknown",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Cannot determine this interval",
        reason="Record unknown segment",
    )
    add_annotation(
        versions[1],
        versions[2],
        sample_id="S-001",
        start_time_s=0.75,
        end_time_s=1,
        label="impact",
        status="disputed",
        annotator_id="reviewer-02",
        basis="Reviewers disagree",
        reason="Record disputed segment",
    )
    add_annotation(
        versions[2],
        versions[3],
        sample_id="S-001",
        start_time_s=1,
        end_time_s=1.25,
        label=None,
        status="unlabeled",
        annotator_id=None,
        basis="Not reviewed yet",
        reason="Record unlabelled segment",
    )
    add_annotation(
        versions[3],
        versions[4],
        sample_id="S-001",
        start_time_s=1.25,
        end_time_s=2,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Reviewed quiet interval",
        reason="Complete reviewed coverage",
    )
    report = evaluate_dataset(versions[4], source_root)
    assert report["samples"][0]["effective_reviewed_seconds"] == pytest.approx(0.75)
    assert report["samples"][0]["excluded_seconds_by_reason"]["unknown_label"] == pytest.approx(
        0.25
    )
    assert report["samples"][0]["excluded_seconds_by_reason"]["disputed"] == pytest.approx(0.25)
    assert report["samples"][0]["excluded_seconds_by_reason"]["unlabeled"] == pytest.approx(0.25)


def test_annotation_revision_keeps_parent_archive_immutable(tmp_path: Path):
    source_root, _, version3 = create_labeled_dataset(tmp_path)
    before = version3.read_bytes()
    version4 = tmp_path / "dataset-v4.zip"
    with zipfile.ZipFile(version3) as archive:
        annotation = json.loads(archive.read("annotations.jsonl").decode("utf-8"))
    add_annotation(
        version3,
        version4,
        sample_id="S-001",
        start_time_s=0,
        end_time_s=2,
        label="unknown",
        status="reviewed",
        annotator_id="reviewer-02",
        basis="The prior review was withdrawn",
        reason="Withdraw prior annotation",
        supersedes=annotation["annotation_id"],
    )
    assert version3.read_bytes() == before
    verified = verify_dataset(version4, source_root)
    assert verified["samples"][0]["quiet_baseline_covered_by_reviewed_no_event"] is False
    with pytest.raises(DatasetError, match="quiet baseline"):
        evaluate_dataset(version4, source_root)


def test_recording_path_escape_and_sidecar_mutation_are_refused(tmp_path: Path):
    source_root, recording_path, version = create_labeled_dataset(tmp_path)
    outside = tmp_path / "outside.json"
    save_json_recording(outside, make_recording())
    (source_root / "escape.json").symlink_to(outside)
    with pytest.raises(DatasetError, match="symbolic links"):
        add_sample(
            version,
            tmp_path / "escape-v5.zip",
            source_root=source_root,
            recording_path="escape.json",
            sample_id="S-002",
            reason="Reject escaped source",
        )
    recording_path.write_bytes(recording_path.read_bytes() + b" ")
    with pytest.raises(DatasetError, match="bytes have changed"):
        verify_dataset(version, source_root)


def test_csv_sidecar_changes_are_detected_and_sensitive_metadata_is_not_copied(tmp_path: Path):
    source_root = tmp_path / "sources"
    source_root.mkdir()
    source = source_root / "recording.csv"
    raw = make_recording()
    raw = ImuRecording(
        raw.acceleration,
        raw.angular_velocity,
        raw.source,
        metadata=(("plate", "SENSITIVE-PLATE-TOKEN"),),
    )
    save_csv(source, raw)
    v1, v2 = tmp_path / "v1.zip", tmp_path / "v2.zip"
    create_dataset(v1, "csv-sidecar")
    add_sample(
        v1,
        v2,
        source_root=source_root,
        recording_path="recording.csv",
        sample_id="CSV-1",
        reason="Add CSV with sidecar",
    )
    with zipfile.ZipFile(v2) as archive:
        package = archive.read("manifest.json") + archive.read("annotations.jsonl")
    assert b"SENSITIVE-PLATE-TOKEN" not in package
    sidecar = source.with_suffix(source.suffix + ".json")
    sidecar.write_text(sidecar.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(DatasetError, match="sidecar bytes have changed"):
        verify_dataset(v2, source_root)


def test_context_privacy_and_cli_workflow(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    source_root, _, _ = create_labeled_dataset(tmp_path)
    v1, v2 = tmp_path / "cli-v1.zip", tmp_path / "cli-v2.zip"
    assert run_cli(["dataset", "init", str(v1), "--dataset-id", "cli-demo"]) == 0
    assert json.loads(capsys.readouterr().out)["dataset_version"] == 1
    with pytest.raises(DatasetError, match="unsupported field"):
        add_sample(
            v1,
            v2,
            source_root=source_root,
            recording_path="quiet.json",
            sample_id="S-CLI",
            sensor_context={"vin": "12345678901234567"},
            reason="Must reject personal identifier",
        )
    assert (
        run_cli(
            [
                "dataset",
                "add-sample",
                str(v1),
                str(v2),
                "--source-root",
                str(source_root),
                "--recording",
                "quiet.json",
                "--sample-id",
                "S-CLI",
                "--reason",
                "CLI sample import",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["dataset_version"] == 2
    report_path = tmp_path / "cli-report.json"
    assert (
        run_cli(
            [
                "dataset",
                "evaluate",
                str(v2),
                "--source-root",
                str(source_root),
                "--report",
                str(report_path),
            ]
        )
        == 2
    )  # no reviewed quiet baseline yet
    capsys.readouterr()
    v3 = tmp_path / "cli-v3.zip"
    assert (
        run_cli(
            [
                "dataset",
                "annotate",
                str(v2),
                str(v3),
                "--sample-id",
                "S-CLI",
                "--start",
                "0",
                "--end",
                "2",
                "--label",
                "no_event",
                "--status",
                "reviewed",
                "--annotator-id",
                "reviewer-01",
                "--basis",
                "Reviewed synthetic sample",
                "--reason",
                "Complete CLI walkthrough",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (
        run_cli(
            [
                "dataset",
                "evaluate",
                str(v3),
                "--source-root",
                str(source_root),
                "--report",
                str(report_path),
            ]
        )
        == 0
    )
    assert "event detection only" in capsys.readouterr().out
    assert json.loads(report_path.read_text(encoding="utf-8"))["dataset_version"] == 3


def test_manifest_unknown_fields_are_rejected(tmp_path: Path):
    archive = tmp_path / "invalid.zip"
    manifest = {
        "schema": "imu_analyzer_annotation_dataset",
        "schema_version": 1,
        "dataset_id": "test",
        "dataset_version": 1,
        "parent": None,
        "created_at_utc": "2026-01-01T00:00:00Z",
        "change_reason": "test",
        "taxonomy": {"id": "wrong", "version": 1, "definitions": {}},
        "samples": [],
        "annotations_sha256": hashlib.sha256(b"").hexdigest(),
    }
    with zipfile.ZipFile(archive, "w") as result:
        result.writestr("manifest.json", json.dumps(manifest))
        result.writestr("annotations.jsonl", b"")
    with pytest.raises(DatasetError, match="taxonomy"):
        verify_dataset(archive, tmp_path)


def test_global_match_maximizes_cardinality_before_iou():
    labels = [
        {"annotation_id": "A", "start_time_s": 0.0, "end_time_s": 2.0},
        {"annotation_id": "B", "start_time_s": 0.0, "end_time_s": 1.5},
    ]
    detections = [
        {"event_id": "D1", "start_time_s": 0.0, "end_time_s": 2.0},
        {"event_id": "D2", "start_time_s": 1.2, "end_time_s": 2.0},
    ]
    matches, edges = _maximum_cardinality_quality_match(labels, detections, [(0.0, 3.0)])

    assert edges[0][0] is True and edges[1][0] is True
    assert edges[0][1] is True and edges[1][1] is False
    assert {(labels[i]["annotation_id"], detections[j]["event_id"]) for i, j, _ in matches} == {
        ("A", "D2"),
        ("B", "D1"),
    }


def test_equal_quality_matching_uses_stable_id_order():
    labels = [
        {"annotation_id": "C", "start_time_s": 0.0, "end_time_s": 1.0},
        {"annotation_id": "A", "start_time_s": 0.0, "end_time_s": 1.0},
        {"annotation_id": "B", "start_time_s": 0.0, "end_time_s": 1.0},
    ]
    detections = [
        {"event_id": "Y", "start_time_s": 0.0, "end_time_s": 1.0},
        {"event_id": "X", "start_time_s": 0.0, "end_time_s": 1.0},
        {"event_id": "Z", "start_time_s": 0.0, "end_time_s": 1.0},
    ]

    matches, _ = _maximum_cardinality_quality_match(labels, detections, [(0.0, 1.0)])

    assert {(labels[i]["annotation_id"], detections[j]["event_id"]) for i, j, _ in matches} == {
        ("A", "X"),
        ("B", "Y"),
        ("C", "Z"),
    }

    reordered_labels = [labels[0], labels[2], labels[1]]
    reordered_detections = [detections[1], detections[2], detections[0]]
    reordered_matches, _ = _maximum_cardinality_quality_match(
        reordered_labels, reordered_detections, [(0.0, 1.0)]
    )
    assert {
        (reordered_labels[i]["annotation_id"], reordered_detections[j]["event_id"])
        for i, j, _ in reordered_matches
    } == {("A", "X"), ("B", "Y"), ("C", "Z")}


def test_matching_rejects_sample_exceeding_bounded_event_count():
    labels = [
        {"annotation_id": f"A-{index}", "start_time_s": 0.0, "end_time_s": 1.0}
        for index in range(257)
    ]

    with pytest.raises(DatasetError, match="split the recording into samples"):
        _maximum_cardinality_quality_match(labels, [], [(0.0, 1.0)])


def test_match_rule_includes_exact_iou_boundary_and_zero_duration_windows():
    label = [{"annotation_id": "A", "start_time_s": 10.0, "end_time_s": 11.0}]
    boundary = [{"event_id": "D1", "start_time_s": 10.0, "end_time_s": 14.3}]
    matches, edges = _maximum_cardinality_quality_match(label, boundary, [(0.0, 20.0)])
    assert edges[0][0] is True
    assert matches[0][2] == pytest.approx(0.25)

    point = [{"annotation_id": "P", "start_time_s": 1.0, "end_time_s": 1.0}]
    point_detection = [{"event_id": "D2", "start_time_s": 1.0, "end_time_s": 1.0}]
    point_matches, point_edges = _maximum_cardinality_quality_match(
        point, point_detection, [(0.0, 2.0)]
    )
    assert point_edges[0][0] is True
    assert len(point_matches) == 1


def test_one_to_many_detection_is_one_match_plus_duplicate_fp_and_many_to_one_is_fn():
    labels = [{"annotation_id": "A", "start_time_s": 0.0, "end_time_s": 2.0}]
    detections = [
        {"event_id": "D1", "start_time_s": 0.0, "end_time_s": 1.0},
        {"event_id": "D2", "start_time_s": 0.8, "end_time_s": 2.0},
    ]
    matches, edges = _maximum_cardinality_quality_match(labels, detections, [(0.0, 2.0)])
    matched_gt = {i for i, _, _ in matches}
    matched_detections = {j for _, j, _ in matches}
    duplicate_fp = {
        j
        for j in range(len(detections))
        if j not in matched_detections
        and any(edges[i][j] and i in matched_gt for i in range(len(labels)))
    }
    assert len(matches) == 1
    assert len(duplicate_fp) == 1
    assert len(detections) - len(matches) == 1

    two_labels = [
        {"annotation_id": "A", "start_time_s": 0.0, "end_time_s": 1.0},
        {"annotation_id": "B", "start_time_s": 0.9, "end_time_s": 2.0},
    ]
    one_detection = [{"event_id": "D1", "start_time_s": 0.0, "end_time_s": 2.0}]
    two_matches, _ = _maximum_cardinality_quality_match(two_labels, one_detection, [(0.0, 2.0)])
    assert len(two_matches) == 1
    assert len(two_labels) - len(two_matches) == 1


def test_reviewed_event_labels_cannot_overlap_confirmed_no_event(tmp_path: Path):
    _, _, version3 = create_labeled_dataset(tmp_path)
    with pytest.raises(DatasetError, match="overlap no_event"):
        add_annotation(
            version3,
            tmp_path / "dataset-v4.zip",
            sample_id="S-001",
            start_time_s=1.0,
            end_time_s=1.5,
            label="impact",
            status="reviewed",
            annotator_id="reviewer-01",
            basis="Manual event",
            reason="Add event label",
        )
