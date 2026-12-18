"""Tests for the copyable, standard-library Analyzer capture summary."""

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scripts.summarize_analyzer_capture import main


class AnalyzerCaptureSummaryTests(unittest.TestCase):
    def test_summary_keeps_provenance_diagnostics_counts_and_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            recording = root / "fixture.csv"
            recording.write_text("time_s,accel_x\n0,1\n", encoding="utf-8")
            log = recording.with_suffix(".csv.capture.jsonl")
            log.write_text(
                json.dumps(
                    {
                        "sequence": 0,
                        "gaps": [{"sensor": "acceleration", "reason": "simulated gap"}],
                        "temperature_samples": [{"time_s": 0.0, "temperature_c": 24.0}],
                        "raw_samples": [
                            {"sensor": "acceleration", "sequence": 1},
                            {"sensor": "angular_velocity", "sequence": 1},
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            sidecar = recording.with_suffix(".csv.json")
            sidecar.write_text(
                json.dumps(
                    {
                        "recording_kind": "simulated",
                        "source_declaration": "test fixture only",
                        "source_verification_basis": "synthetic unit test",
                        "metadata": {
                            "collector_software_version": "0.1.0",
                            "collector_device_metadata": json.dumps(
                                {"collector_build_commit": "test-sha"}
                            ),
                            "collector_streams": "[]",
                            "collector_requested_configuration": "[]",
                            "collector_effective_configuration": "[]",
                            "capture_configuration": "[]",
                            "sample_gaps": json.dumps(
                                [{"sensor": "acceleration", "reason": "simulated gap"}]
                            ),
                            "sample_gap_count": "1",
                            "sample_gap_history_truncated": "false",
                            "source_clocks": "{}",
                            "provider_diagnostics": json.dumps({"missing_samples": 0}),
                            "capture_status": "complete",
                        },
                        "capture_log": {"path": log.name, "records": 1},
                    }
                ),
                encoding="utf-8",
            )

            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(main([str(recording)]), 0)
            summary = json.loads(output.getvalue())
            self.assertEqual(summary["source"]["kind"], "simulated")
            self.assertEqual(
                summary["source"]["collector_device_metadata"]["collector_build_commit"],
                "test-sha",
            )
            self.assertEqual(summary["counts"]["raw_sample_records_by_sensor"]["acceleration"], 1)
            self.assertEqual(summary["counts"]["temperature_samples"], 1)
            self.assertEqual(summary["receiver_diagnostics"]["missing_samples"], 0)
            self.assertEqual(summary["recording"]["sha256"], hashlib.sha256(recording.read_bytes()).hexdigest())

    def test_non_object_sidecar_root_returns_concise_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            recording = Path(temporary) / "fixture.csv"
            recording.write_text("sample\n", encoding="utf-8")
            recording.with_suffix(".csv.json").write_text("[]", encoding="utf-8")
            error = io.StringIO()
            with redirect_stderr(error):
                self.assertEqual(main([str(recording)]), 2)
            self.assertIn("sidecar root must be a JSON object", error.getvalue())

    def test_non_object_capture_record_returns_concise_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            recording = Path(temporary) / "fixture.csv"
            recording.write_text("sample\n", encoding="utf-8")
            recording.with_suffix(".csv.json").write_text(
                json.dumps({"metadata": {}, "capture_log": {}}), encoding="utf-8"
            )
            recording.with_suffix(".csv.capture.jsonl").write_text("null\n", encoding="utf-8")
            error = io.StringIO()
            with redirect_stderr(error):
                self.assertEqual(main([str(recording)]), 2)
            self.assertIn("capture log record at line 1 must be a JSON object", error.getvalue())


if __name__ == "__main__":
    unittest.main()
