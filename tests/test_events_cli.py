import json

import numpy as np

from imu_analyzer.cli import run
from imu_analyzer.csv_io import save_csv
from imu_analyzer.models import ImuRecording, SensorAxis


def test_cli_exports_traceable_events_and_keeps_semantic_outputs_separate(tmp_path, capsys):
    times = np.arange(0, 2, 0.01)
    acceleration_x = np.zeros(times.size)
    acceleration_x[(times >= 1.0) & (times <= 1.1)] = 0.4
    recording = ImuRecording(
        SensorAxis(times, acceleration_x, np.zeros_like(times), np.full_like(times, 9.8), "m/s^2"),
        SensorAxis(times, np.zeros_like(times), np.zeros_like(times), np.zeros_like(times), "deg/s"),
        "bench:synthetic-fixture",
    )
    source = tmp_path / "fixture.csv"
    report = tmp_path / "events.json"
    save_csv(source, recording)
    original = source.read_bytes()

    status = run([
        "analyze", str(source), "--events",
        "--event-baseline-seconds", "0.4",
        "--event-minimum-threshold", "0.05",
        "--event-release-seconds", "0.03",
        "--report", str(report),
    ])
    output = capsys.readouterr()
    assert status == 0
    result = json.loads(output.out)
    assert json.loads(report.read_text(encoding="utf-8")) == result
    assert source.read_bytes() == original
    assert result["source_provenance"]["kind"] == "unspecified"
    assert result["source_provenance"]["verification_status"] == "not_applicable"

    events = result["events"]["acceleration"]
    assert len(events["source_fingerprint"]["sha256"]) == 64
    assert events["algorithm_version"] == "robust_noise_gate_v1"
    assert events["recording_kind"] == "unspecified"
    assert events["source_provenance"]["kind"] == "unspecified"
    assert events["thresholds_calibrated_for_hardware"] is False
    assert len(events["events"]) == 1
    event = events["events"][0]
    assert event["detection"]["detected"] is True
    assert event["dynamic_intensity"]["peak_value"] == 0.4
    assert event["dynamic_intensity"]["grade"] == "unclassified"
    assert event["waveform_type"]["label"] == "unknown"
    assert event["waveform_type"]["status"] == "ambiguous_or_insufficient"
    assert event["behavior_inference"] == {
        "label": "unknown", "confidence": None, "status": "not_inferred"
    }
    assert event["raw_waveform"]["component"] == "raw"
    assert event["crest_factor"] is not None
    assert event["raw_waveform"]["timestamps_s"][0] == event["start_time_s"]
    assert "event_detection" in result["analysis_parameters"]


def test_cli_applies_only_explicit_intensity_bins(tmp_path, capsys):
    times = np.arange(0, 2, 0.01)
    x = np.zeros(times.size)
    x[(times >= 1.0) & (times <= 1.1)] = 0.4
    source = tmp_path / "graded.csv"
    save_csv(
        source,
        ImuRecording(
            SensorAxis(times, x, np.zeros_like(x), np.zeros_like(x), "g"),
            SensorAxis(times, x, np.zeros_like(x), np.zeros_like(x), "deg/s"),
            "synthetic:intensity-fixture",
        ),
    )

    status = run([
        "analyze", str(source), "--events", "--event-baseline-seconds", "0.4",
        "--event-minimum-threshold", "0.05", "--event-intensity-bins", "low=0,0.2;high=0.2,*",
    ])
    assert status == 0
    result = json.loads(capsys.readouterr().out)
    event = result["events"]["acceleration"]["events"][0]
    assert event["dynamic_intensity"]["grade"] == "high"
    assert event["dynamic_intensity"]["grade_range"] == [0.2, None]
    assert "not_estimated" in event["dynamic_intensity"]["grade_uncertainty"]
    assert event["behavior_inference"]["label"] == "unknown"


def test_cli_rejects_noncontiguous_or_malformed_intensity_bins(tmp_path, capsys):
    times = np.arange(0, 2, 0.01)
    zeros = np.zeros(times.size)
    source = tmp_path / "bins.csv"
    save_csv(source, ImuRecording(SensorAxis(times, zeros, zeros, zeros, "g"), SensorAxis(times, zeros, zeros, zeros, "deg/s"), "synthetic:bins-fixture"))

    status = run(["analyze", str(source), "--events", "--event-intensity-bins", "low=0,1;high=2,*"])
    output = capsys.readouterr()
    assert status == 2
    assert "contiguous" in output.err


def test_cli_rejects_invalid_event_thresholds(tmp_path, capsys):
    times = np.arange(0, 1, 0.01)
    zeros = np.zeros(times.size)
    source = tmp_path / "short.csv"
    save_csv(
        source,
        ImuRecording(
            SensorAxis(times, zeros, zeros, zeros, "m/s^2"),
            SensorAxis(times, zeros, zeros, zeros, "deg/s"),
            "test-fixture",
        ),
    )

    status = run(["analyze", str(source), "--events", "--event-release-ratio", "1"])

    output = capsys.readouterr()
    assert status == 2
    assert "release_ratio" in output.err
    assert output.out == ""
