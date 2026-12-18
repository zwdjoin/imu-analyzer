"""Bounded JSON/CSV recording with integrity metadata."""

import csv
import ctypes
import errno
import hashlib
import json
import os
import sys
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

        # Publish each fully written file atomically without replacing an existing
        # destination. The sidecar is the completion marker and must remain last.
        data_identity = _file_identity(temporary_data)
        _rename_no_replace(temporary_data, output)
        published.append((output, data_identity))
        temporary_paths.remove(temporary_data)
        _fsync_directory(output.parent)

        sidecar_identity = _file_identity(temporary_sidecar)
        _rename_no_replace(temporary_sidecar, sidecar)
        published.append((sidecar, sidecar_identity))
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


class StreamingCsvRecording:
    """Incrementally write a bounded capture and publish its sidecar last.

    This is used by continuous IIO capture so memory use does not grow with the
    recording duration. The data file and metadata sidecar retain the same
    no-replace, fsync, SHA-256 and completion-marker semantics as
    :func:`write_recording`.
    """

    _HEADER = (
        "record_type",
        "sensor",
        "sequence",
        "sensor_timestamp_ns",
        "sensor_clock",
        "host_read_start_monotonic_ns",
        "host_read_end_monotonic_ns",
        "host_observed_monotonic_ns",
        "raw_json",
        "physical_json",
        "unit",
        "gap_reason",
    )

    def __init__(
        self,
        output: Path,
        metadata: dict[str, Any],
        *,
        max_data_bytes: int,
    ) -> None:
        if (
            isinstance(max_data_bytes, bool)
            or not isinstance(max_data_bytes, int)
            or max_data_bytes < 1
        ):
            raise ValueError("max_data_bytes must be a positive integer")
        self.output = Path(output)
        self.sidecar = self.output.with_suffix(self.output.suffix + ".metadata.json")
        self.metadata = metadata
        self.max_data_bytes = max_data_bytes
        self._temporary_paths: list[Path] = []
        self._published: list[tuple[Path, tuple[int, int]]] = []
        self._stream = None
        self._writer = None
        self._closed = False
        self._finalized = False
        self.sample_count = 0
        self.gap_count = 0
        if self.sidecar.exists():
            raise CaptureError(f"metadata already exists; refusing to overwrite: {self.sidecar}")
        self._data_fd, data_name = self._create_temp(self.output, ".partial")
        self._temporary_data = Path(data_name)
        self._temporary_paths.append(self._temporary_data)
        self._stream = os.fdopen(self._data_fd, "w", encoding="utf-8", newline="")
        self._writer = csv.writer(self._stream)
        try:
            self._writer.writerow(self._HEADER)
            self._check_size()
        except BaseException:
            self.abort()
            raise

    @staticmethod
    def _create_temp(destination: Path, suffix: str) -> tuple[int, str]:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise CaptureError(f"output already exists; refusing to overwrite: {destination}")
        return tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=suffix, dir=destination.parent
        )

    def _check_size(self) -> None:
        if self._stream is None:
            raise CaptureError("recording stream is not open")
        if self._stream.tell() > self.max_data_bytes:
            raise CaptureError("capture reached configured maximum recording size")

    @staticmethod
    def _optional_int(value: object) -> int | str:
        return "" if value is None else int(value)

    def write_sample(self, sample: object) -> None:
        if self._closed or self._writer is None:
            raise CaptureError("recording stream is closed")
        self._writer.writerow(
            (
                "sample",
                sample.sensor,
                sample.sequence,
                self._optional_int(getattr(sample, "sensor_timestamp_ns", None)),
                getattr(sample, "sensor_clock", "") or "",
                self._optional_int(getattr(sample, "host_read_start_monotonic_ns", None)),
                self._optional_int(getattr(sample, "host_read_end_monotonic_ns", None)),
                self._optional_int(getattr(sample, "host_observed_monotonic_ns", None)),
                json.dumps(sample.raw, sort_keys=True, allow_nan=False),
                json.dumps(sample.physical, sort_keys=True, allow_nan=False),
                getattr(sample, "unit", "") or "",
                "",
            )
        )
        self.sample_count += 1
        self._check_size()

    def write_gap(self, gap: object) -> None:
        if self._closed or self._writer is None:
            raise CaptureError("recording stream is closed")
        self._writer.writerow(
            (
                "gap",
                gap.sensor,
                gap.sequence,
                self._optional_int(getattr(gap, "sensor_timestamp_ns", None)),
                getattr(gap, "sensor_clock", "") or "",
                "",
                "",
                self._optional_int(getattr(gap, "host_observed_monotonic_ns", None)),
                "",
                "",
                "",
                getattr(gap, "reason", ""),
            )
        )
        self.gap_count += 1
        self._check_size()

    def finalize(self, diagnostics: dict[str, Any]) -> dict[str, str]:
        if self._finalized or self._closed:
            raise CaptureError("recording has already been finalized or aborted")
        if self.sidecar.exists():
            raise CaptureError(f"metadata already exists; refusing to overwrite: {self.sidecar}")
        metadata_fd = -1
        try:
            assert self._stream is not None
            self._stream.flush()
            os.fsync(self._stream.fileno())
            self._stream.close()
            self._stream = None
            self._writer = None
            digest = _sha256(self._temporary_data)
            sidecar_data = {
                "schema_version": 1,
                "created_utc": datetime.now(timezone.utc).isoformat(),  # noqa: UP017 - Python 3.10
                "data_file": self.output.name,
                "data_file_sha256": digest,
                "format": "csv",
                "metadata": self.metadata,
                "diagnostics": diagnostics,
                "integrity_note": "SHA-256 covers data_file bytes; sidecar is not self-hashed",
            }
            metadata_fd, metadata_name = self._create_temp(self.sidecar, ".partial")
            temporary_sidecar = Path(metadata_name)
            self._temporary_paths.append(temporary_sidecar)
            with os.fdopen(metadata_fd, "w", encoding="utf-8", newline="\n") as stream:
                metadata_fd = -1
                json.dump(sidecar_data, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())

            output_identity = _file_identity(self._temporary_data)
            _rename_no_replace(self._temporary_data, self.output)
            self._published.append((self.output, output_identity))
            self._temporary_paths.remove(self._temporary_data)
            _fsync_directory(self.output.parent)

            sidecar_identity = _file_identity(temporary_sidecar)
            _rename_no_replace(temporary_sidecar, self.sidecar)
            self._published.append((self.sidecar, sidecar_identity))
            self._temporary_paths.remove(temporary_sidecar)
            _fsync_directory(self.output.parent)
            self._finalized = True
            self._closed = True
            return {"data": str(self.output), "sidecar": str(self.sidecar), "sha256": digest}
        except BaseException as exc:
            if metadata_fd >= 0:
                try:
                    os.close(metadata_fd)
                except OSError:
                    pass
            self.abort()
            if isinstance(exc, (KeyboardInterrupt, SystemExit, CaptureError)):
                raise
            if isinstance(exc, (OSError, UnicodeError, ValueError, TypeError, csv.Error)):
                raise CaptureError(f"recording finalization failed: {exc}") from exc
            raise

    def abort(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._stream is not None:
            try:
                self._stream.close()
            except OSError:
                pass
            self._stream = None
        for path in self._temporary_paths:
            try:
                path.unlink()
            except OSError:
                pass
        self._temporary_paths.clear()
        for path, identity in self._published:
            try:
                if _file_identity(path) == identity:
                    path.unlink()
            except OSError:
                pass
        self._published.clear()

    def __enter__(self) -> "StreamingCsvRecording":  # noqa: PYI034 - Self is Python 3.11-only
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if not self._finalized:
            self.abort()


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


def _rename_no_replace(source: Path, destination: Path) -> None:
    """Atomically move a file into place, failing if the name already exists.

    Linux renameat2(RENAME_NOREPLACE) works on OverlayFS and avoids both hard
    links and the check-then-replace race in os.replace(). Other supported
    platforms use their equivalent exclusive rename primitive. Unknown
    platforms fail closed rather than risk replacing a prior capture.
    """
    if sys.platform.startswith("linux"):
        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = getattr(libc, "renameat2", None)
        if renameat2 is None:
            raise OSError(errno.ENOTSUP, "renameat2(RENAME_NOREPLACE) is unavailable")
        renameat2.argtypes = (
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        )
        renameat2.restype = ctypes.c_int
        result = renameat2(
            -100,
            os.fsencode(source),
            -100,
            os.fsencode(destination),
            1,  # AT_FDCWD, RENAME_NOREPLACE
        )
        if result == 0:
            return
        error_number = ctypes.get_errno()
        if error_number == errno.EEXIST:
            raise FileExistsError(error_number, os.strerror(error_number), str(destination))
        raise OSError(error_number, os.strerror(error_number), str(destination))

    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        renamex_np = getattr(libc, "renamex_np", None)
        if renamex_np is None:
            raise OSError(errno.ENOTSUP, "renamex_np(RENAME_EXCL) is unavailable")
        renamex_np.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        renamex_np.restype = ctypes.c_int
        result = renamex_np(os.fsencode(source), os.fsencode(destination), 0x00000004)
        if result == 0:
            return
        error_number = ctypes.get_errno()
        if error_number == errno.EEXIST:
            raise FileExistsError(error_number, os.strerror(error_number), str(destination))
        raise OSError(error_number, os.strerror(error_number), str(destination))

    if os.name == "nt":
        # Windows os.rename fails if the destination already exists.
        os.rename(source, destination)
        return

    raise OSError(errno.ENOTSUP, f"exclusive atomic rename is unsupported on {sys.platform}")


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
