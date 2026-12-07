"""Bounded JSON/CSV recording with integrity metadata."""

import csv
import hashlib
import json
import os
import tempfile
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
    temporary_paths: list[Path] = []
    published: list[tuple[Path, tuple[int, int]]] = []
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists() or sidecar.exists():
            raise CaptureError("output or metadata already exists; refusing to overwrite")
        data_fd, data_name = tempfile.mkstemp(
            prefix=f".{output.name}.", suffix=".partial", dir=output.parent
        )
        temporary_data = Path(data_name)
        temporary_paths.append(temporary_data)
        if output_format == "json":
            with os.fdopen(data_fd, "w", encoding="utf-8", newline="\n") as stream:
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
            with os.fdopen(data_fd, "w", encoding="utf-8", newline="") as stream:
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
            os.close(data_fd)
            raise CaptureError("format must be json or csv")
        _fsync_file(temporary_data)
        digest = _sha256(temporary_data)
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
        metadata_fd, metadata_name = tempfile.mkstemp(
            prefix=f".{sidecar.name}.", suffix=".partial", dir=sidecar.parent
        )
        temporary_sidecar = Path(metadata_name)
        temporary_paths.append(temporary_sidecar)
        with os.fdopen(metadata_fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(sidecar_data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        _fsync_file(temporary_sidecar)

        # The sidecar is the completion marker and is published only after the data.
        # link() creates each final name atomically and fails if it already exists.
        data_identity = _file_identity(temporary_data)
        os.link(temporary_data, output)
        published.append((output, data_identity))
        temporary_data.unlink()
        temporary_paths.remove(temporary_data)
        sidecar_identity = _file_identity(temporary_sidecar)
        os.link(temporary_sidecar, sidecar)
        published.append((sidecar, sidecar_identity))
        temporary_sidecar.unlink()
        temporary_paths.remove(temporary_sidecar)
        _fsync_directory(output.parent)
        return {"data": str(output), "sidecar": str(sidecar), "sha256": digest}
    except BaseException as exc:
        for path in temporary_paths:
            try:
                path.unlink()
            except OSError:
                pass
        for path, identity in published:
            try:
                if _file_identity(path) == identity:
                    path.unlink()
            except OSError:
                pass
        if isinstance(exc, (KeyboardInterrupt, SystemExit, CaptureError)):
            raise
        if isinstance(exc, (OSError, UnicodeError, ValueError, TypeError, csv.Error)):
            raise CaptureError(f"recording write failed: {exc}") from exc
        raise


def _fsync_file(path: Path) -> None:
    with path.open("rb") as stream:
        os.fsync(stream.fileno())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _file_identity(path: Path) -> tuple[int, int]:
    info = path.stat(follow_symlinks=False)
    return info.st_dev, info.st_ino


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
