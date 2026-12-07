"""Bounded JSON/CSV recording with integrity metadata."""

import csv
import hashlib
import json
import os
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import CaptureError
from .models import GapRecord, SensorSample


def _json_default(value: Any) -> Any:
    if hasattr(value, "__dict__"):
        return value.__dict__
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def write_recording(
    output: Path,
    output_format: str,
    metadata: dict[str, Any],
    samples: Iterable[SensorSample],
    gaps: Iterable[GapRecord],
    diagnostics: dict[str, Any],
) -> dict[str, str]:
    """Create a new output and sidecar; never overwrite a prior capture."""
    output = Path(output)
    sidecar = output.with_suffix(output.suffix + ".metadata.json")
    created_output = False
    created_sidecar = False
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists() or sidecar.exists():
            raise CaptureError("output or metadata already exists; refusing to overwrite")
        if output_format == "json":
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                created_output = True
                json.dump(
                    {
                        "schema_version": 1,
                        "metadata": metadata,
                        "samples": list(samples),
                        "gaps": list(gaps),
                        "diagnostics": diagnostics,
                    },
                    stream,
                    ensure_ascii=False,
                    indent=2,
                    default=_json_default,
                    allow_nan=False,
                )
                stream.write("\n")
        elif output_format == "csv":
            with output.open("x", encoding="utf-8", newline="") as stream:
                created_output = True
                writer = csv.writer(stream)
                writer.writerow(
                    (
                        "record_type",
                        "sensor",
                        "sequence",
                        "sensor_timestamp_ns",
                        "host_read_start_monotonic_ns",
                        "host_read_end_monotonic_ns",
                        "host_observed_monotonic_ns",
                        "raw_json",
                        "physical_json",
                        "unit",
                        "gap_reason",
                    )
                )
                for sample in samples:
                    writer.writerow(
                        (
                            "sample",
                            sample.sensor,
                            sample.sequence,
                            "",
                            sample.host_read_start_monotonic_ns,
                            sample.host_read_end_monotonic_ns,
                            sample.host_observed_monotonic_ns,
                            json.dumps(sample.raw, sort_keys=True),
                            json.dumps(sample.physical, sort_keys=True, allow_nan=False),
                            sample.unit or "",
                            "",
                        )
                    )
                for gap in gaps:
                    writer.writerow(
                        (
                            "gap",
                            gap.sensor,
                            gap.sequence,
                            "",
                            "",
                            "",
                            gap.host_observed_monotonic_ns,
                            "",
                            "",
                            "",
                            gap.reason,
                        )
                    )
        else:
            raise CaptureError("format must be json or csv")
        _fsync_file(output)
        digest = _sha256(output)
        sidecar_data = {
            "schema_version": 1,
            "created_utc": datetime.now(timezone.utc).isoformat(),  # noqa: UP017 - Python 3.10
            "data_file": output.name,
            "data_file_sha256": digest,
            "format": output_format,
            "metadata": metadata,
            "diagnostics": diagnostics,
            "integrity_note": "SHA-256 covers data_file bytes; sidecar is not self-hashed",
        }
        with sidecar.open("x", encoding="utf-8", newline="\n") as stream:
            created_sidecar = True
            json.dump(sidecar_data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        _fsync_file(sidecar)
        return {"data": str(output), "sidecar": str(sidecar), "sha256": digest}
    except CaptureError:
        raise
    except (OSError, UnicodeError, ValueError, TypeError, csv.Error) as exc:
        for path, owned in ((output, created_output), (sidecar, created_sidecar)):
            if not owned:
                continue
            try:
                path.unlink()
            except OSError:
                pass
        raise CaptureError(f"recording write failed: {exc}") from exc


def _fsync_file(path: Path) -> None:
    with path.open("rb") as stream:
        os.fsync(stream.fileno())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
