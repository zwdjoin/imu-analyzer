#!/usr/bin/env python3
"""Print a copyable summary for an IMU Analyzer Collector CSV capture."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_field(metadata: dict[str, Any], key: str, fallback: Any = None) -> Any:
    value = metadata.get(key)
    if not isinstance(value, str):
        return fallback if value is None else value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def summarize(recording: Path) -> dict[str, Any]:
    recording = recording.resolve()
    sidecar = recording.with_suffix(recording.suffix + ".json")
    capture_log = recording.with_suffix(recording.suffix + ".capture.jsonl")
    document = json.loads(sidecar.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise TypeError("recording sidecar root must be a JSON object")
    metadata = document.get("metadata")
    if not isinstance(metadata, dict):
        raise TypeError("recording sidecar has no metadata object")

    raw_counts: dict[str, int] = {}
    temperature_count = 0
    batch_count = 0
    raw_sample_count = 0
    with capture_log.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                batch = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid capture log JSON at line {line_number}") from exc
            if not isinstance(batch, dict):
                raise TypeError(f"capture log record at line {line_number} must be a JSON object")
            batch_count += 1
            temperatures = batch.get("temperature_samples", [])
            temperature_count += len(temperatures) if isinstance(temperatures, list) else 0
            samples = batch.get("raw_samples", [])
            if isinstance(samples, list):
                raw_sample_count += len(samples)
                for sample in samples:
                    sensor = sample.get("sensor") if isinstance(sample, dict) else None
                    if isinstance(sensor, str):
                        raw_counts[sensor] = raw_counts.get(sensor, 0) + 1

    try:
        provider_diagnostics = _json_field(metadata, "provider_diagnostics", {})
        collector_metadata = _json_field(metadata, "collector_device_metadata", {})
        collector_streams = _json_field(metadata, "collector_streams", [])
        requested = _json_field(metadata, "collector_requested_configuration", [])
        effective = _json_field(metadata, "collector_effective_configuration", [])
        gaps = _json_field(metadata, "sample_gaps", [])
        source_clocks = _json_field(metadata, "source_clocks", {})
        capture_configuration = _json_field(metadata, "capture_configuration", [])
    except (AttributeError, TypeError):
        provider_diagnostics = {}
        collector_metadata = {}
        collector_streams = []
        requested = []
        effective = []
        gaps = []
        source_clocks = {}
        capture_configuration = []

    data_size = recording.stat().st_size
    log_info = document.get("capture_log", {})
    if not isinstance(log_info, dict):
        log_info = {}
    return {
        "recording": {
            "path": str(recording),
            "bytes": data_size,
            "sha256": _sha256(recording),
            "sidecar": str(sidecar),
            "capture_log": str(capture_log),
            "capture_log_sha256": _sha256(capture_log),
            "capture_log_records": batch_count,
            "sidecar_capture_log_records": log_info.get("records"),
        },
        "source": {
            "kind": document.get("recording_kind"),
            "declaration": document.get("source_declaration"),
            "verification_basis": document.get("source_verification_basis"),
            "classification_basis": document.get("source_classification_basis"),
            "collector_software_version": metadata.get("collector_software_version"),
            "collector_device_metadata": collector_metadata,
            "streams": collector_streams,
        },
        "configuration": {
            "requested": requested,
            "effective": effective,
            "capture": capture_configuration,
        },
        "counts": {
            "raw_sample_records_by_sensor": raw_counts,
            "raw_sample_records_total": raw_sample_count,
            "temperature_samples": temperature_count,
            "batches": batch_count,
            "gap_count": metadata.get("sample_gap_count"),
            "gap_history_truncated": metadata.get("sample_gap_history_truncated"),
            "gaps": gaps,
        },
        "source_clocks": source_clocks,
        "receiver_diagnostics": provider_diagnostics,
        "capture_status": metadata.get("capture_status"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path, help="Analyzer CSV capture path")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(summarize(args.recording), ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (OSError, UnicodeError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"capture summary: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
