from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_synthetic_req030_demo_runs_cli_and_matches_independent_oracle(tmp_path: Path):
    output = tmp_path / "req-imu-030-demo"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "demo_req_imu_030.py"),
            "--output-dir",
            str(output),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Independent oracle: PASS" in result.stdout
    expected = json.loads((output / "expected-results.json").read_text(encoding="utf-8"))
    summary = json.loads((output / "demo-summary.json").read_text(encoding="utf-8"))
    report = json.loads((output / "evaluation.json").read_text(encoding="utf-8"))
    metrics = expected["metrics_independently_recomputed_from_public_detector_and_fixture_truth"]

    assert expected["source_kind"] == "simulated"
    assert metrics["tp"] == 2
    assert metrics["fp"] == 2
    assert metrics["fn"] == 1
    assert metrics["duplicate_trigger_fp"] == 1
    assert metrics["precision"] == pytest.approx(0.5)
    assert metrics["recall"] == pytest.approx(2 / 3)
    assert metrics["f1"] == pytest.approx(4 / 7)
    assert metrics["effective_reviewed_seconds"] == pytest.approx(18.69)
    assert metrics["false_positives_per_hour"] == pytest.approx(2 / (18.69 / 3600))
    assert metrics["out_of_scored_scope_detections"] == 1
    assert expected["unreviewed_window_seconds_excluded"] == pytest.approx(0.8)
    assert summary["source_bytes_unchanged"] is True
    assert summary["seeded_simulator_base_unchanged"] is True
    assert summary["dataset_versions_preserved"] is True
    assert summary["verification_status"] == "valid"
    assert report["source_strata"]["simulated"]["sample_count"] == 1
    assert report["source_strata"]["measured"]["sample_count"] == 0
    assert report["samples"][0]["excluded_seconds_by_reason"]["unlabeled"] == pytest.approx(0.8)
    assert report["samples"][0]["out_of_scored_scope_detections"] == 1

    archives = sorted(output.glob("dataset-v*.zip"))
    assert len(archives) == 14
    before = {path.name: path.read_bytes() for path in archives}
    with zipfile.ZipFile(archives[-1]) as dataset:
        assert set(dataset.namelist()) == {"manifest.json", "annotations.jsonl"}
    after = {path.name: path.read_bytes() for path in archives}
    assert before == after


def test_synthetic_req030_demo_refuses_to_overwrite_output(tmp_path: Path):
    output = tmp_path / "existing"
    output.mkdir()
    marker = output / "keep.txt"
    marker.write_text("preserve", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "demo_req_imu_030.py"),
            "--output-dir",
            str(output),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 2
    assert marker.read_text(encoding="utf-8") == "preserve"
    assert list(output.iterdir()) == [marker]
