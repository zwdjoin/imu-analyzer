from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import numpy as np
import pytest

from imu_analyzer.dataset import DatasetError, read_dataset_snapshot
from imu_analyzer.dataset_workspace import (
    append_annotation_to_workspace,
    append_sample_to_workspace,
    create_dataset_workspace,
    scan_dataset_workspace,
)
from imu_analyzer.json_io import save_json_recording
from imu_analyzer.models import ImuRecording, SensorAxis


def _recording() -> ImuRecording:
    times = np.arange(0.0, 3.01, 0.01)
    zeros = np.zeros_like(times)
    accel = SensorAxis(times, zeros, zeros, zeros, "m/s^2")
    gyro = SensorAxis(times, zeros, zeros, zeros, "deg/s")
    return ImuRecording(accel, gyro, "simulator:workspace-fixture", source_kind="simulated")


def _workspace_with_sample(root: Path) -> tuple[Path, Path, Path, str]:
    workspace = root / "dataset-workspace"
    workspace.mkdir()
    sources = root / "sources"
    sources.mkdir()
    source = sources / "quiet.json"
    save_json_recording(source, _recording())
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    v1 = create_dataset_workspace(workspace, "workspace-fixture")
    append_sample_to_workspace(
        workspace,
        v1["path"],
        expected_parent_sha256=v1["archive_sha256"],
        source_root=sources,
        recording_path="quiet.json",
        sample_id="SIM-001",
        quiet_baseline_seconds=0.5,
        reason="Add a deterministic simulated recording",
    )
    return workspace, sources, source, source_hash


def test_workspace_scans_chain_and_reads_annotation_history(tmp_path: Path):
    workspace, sources, source, source_hash = _workspace_with_sample(tmp_path)
    v2 = scan_dataset_workspace(workspace)["latest"]
    assert v2["dataset_version"] == 2
    v3 = append_annotation_to_workspace(
        workspace,
        v2["path"],
        expected_parent_sha256=v2["archive_sha256"],
        source_root=sources,
        sample_id="SIM-001",
        start_time_s=0,
        end_time_s=0.5,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Reviewed quiet baseline in a simulated recording",
        reason="Record initial reviewed baseline",
    )

    scan = scan_dataset_workspace(workspace)
    assert scan["status"] == "valid"
    assert scan["latest"]["dataset_version"] == 3
    snapshot = read_dataset_snapshot(v3["path"])
    assert len(snapshot["annotations"]) == 1
    assert snapshot["active_annotations"] == snapshot["annotations"]
    assert snapshot["manifest"]["samples"][0]["source_sha256"] == source_hash
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash


def test_workspace_refuses_stale_parent_and_existing_target(tmp_path: Path):
    workspace, sources, _source, _source_hash = _workspace_with_sample(tmp_path)
    old_tip = scan_dataset_workspace(workspace)["latest"]
    v3 = append_annotation_to_workspace(
        workspace,
        old_tip["path"],
        expected_parent_sha256=old_tip["archive_sha256"],
        source_root=sources,
        sample_id="SIM-001",
        start_time_s=0,
        end_time_s=0.5,
        label="no_event",
        status="reviewed",
        annotator_id="reviewer-01",
        basis="Reviewed quiet baseline",
        reason="Record baseline",
    )
    with pytest.raises(DatasetError, match="only be appended to the verified workspace tip"):
        append_annotation_to_workspace(
            workspace,
            old_tip["path"],
            expected_parent_sha256=old_tip["archive_sha256"],
            source_root=sources,
            sample_id="SIM-001",
            start_time_s=1,
            end_time_s=1.2,
            label="impact",
            status="reviewed",
            annotator_id="reviewer-01",
            basis="Independent fixture evidence",
            reason="Attempt stale parent write",
        )
    assert Path(v3["path"]).exists()


def test_workspace_detects_missing_parent_and_forks_without_choosing_a_tip(tmp_path: Path):
    workspace, _sources, _source, _source_hash = _workspace_with_sample(tmp_path)
    v1 = workspace / "dataset-v0001.zip"
    v2 = workspace / "dataset-v0002.zip"
    v1.unlink()
    incomplete = scan_dataset_workspace(workspace)
    assert incomplete["status"] == "incomplete_chain"
    assert incomplete["latest"] is None

    shutil.copy2(v2, workspace / "fork.zip")
    conflict = scan_dataset_workspace(workspace)
    assert conflict["status"] == "conflict"
    assert conflict["latest"] is None


def test_workspace_detects_parent_hash_change(tmp_path: Path):
    workspace, _sources, _source, _source_hash = _workspace_with_sample(tmp_path)
    v1 = workspace / "dataset-v0001.zip"
    v1.write_bytes(v1.read_bytes() + b"tampered")
    scan = scan_dataset_workspace(workspace)
    assert scan["status"] in {"invalid_archive", "broken_chain"}
    assert scan["latest"] is None


def test_workspace_rejects_version_symlink(tmp_path: Path):
    workspace, _sources, _source, _source_hash = _workspace_with_sample(tmp_path)
    source = workspace / "dataset-v0002.zip"
    linked = workspace / "linked.zip"
    linked.symlink_to(source)
    scan = scan_dataset_workspace(workspace)
    assert scan["status"] == "invalid_archive"
    assert any("non-symlink" in item["error"] for item in scan["issues"])
