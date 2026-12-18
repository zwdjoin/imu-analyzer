"""Bounded-memory continuous capture writing for provider batches."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Self

import numpy as np

from .csv_io import REQUIRED_COLUMNS, _number
from .models import RecordingKind
from .providers.core import CaptureConfiguration, Provider, ProviderBatch, ProviderGap
from .serialization import report_metadata

if TYPE_CHECKING:
    from .event_capture import EventTriggeredRecorder


def _gap_dict(gap: ProviderGap) -> dict[str, object]:
    return {
        "sensor": gap.sensor,
        "reason": gap.reason,
        "start_time_s": gap.start_time_s,
        "end_time_s": gap.end_time_s,
        "missing_samples": gap.missing_samples,
        "missing_batches": gap.missing_batches,
    }


def _sha256_file(path: Path, *, chunk_bytes: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_bytes):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class CaptureRunResult:
    output: Path
    batch_count: int
    acceleration_samples: int
    angular_velocity_samples: int
    temperature_samples: int
    gap_count: int
    elapsed_s: float


class CaptureInterruptedError(RuntimeError):
    """A stream failed after a usable partial capture was durably finalized."""

    def __init__(self, message: str, output: Path) -> None:
        super().__init__(f"{message}; partial capture saved to {output}")
        self.output = output


class StreamingCsvWriter:
    """Write independent sensor clocks incrementally with bounded memory.

    The output keeps the existing CSV and JSON sidecar format. A sibling JSONL
    capture log preserves per-batch clock and gap metadata without retaining an
    unbounded in-memory manifest.
    """

    def __init__(
        self,
        destination: str | Path,
        *,
        source: str,
        source_kind: RecordingKind,
        configuration: CaptureConfiguration,
        source_declaration: str | None = None,
        source_verification_basis: str | None = None,
        source_classification_basis: str | None = None,
        metadata: tuple[tuple[str, str], ...] = (),
        provenance_metadata: dict[str, object] | None = None,
        max_gap_entries: int = 512,
    ) -> None:
        self.destination = Path(destination)
        self.sidecar = self.destination.with_suffix(self.destination.suffix + ".json")
        self.capture_log = self.destination.with_suffix(self.destination.suffix + ".capture.jsonl")
        self.temperature_spool_path: Path | None = None
        self.lock_path = self.destination.with_suffix(self.destination.suffix + ".capture.lock")
        if not self.destination.parent.is_dir():
            raise FileNotFoundError(f"output directory does not exist: {self.destination.parent}")
        if self.destination.suffix.lower() != ".csv":
            raise ValueError("stream capture output must use a .csv suffix")
        if not source.strip():
            raise ValueError("capture source must not be empty")
        if source_kind not in {"simulated", "measured", "unspecified"}:
            raise ValueError("capture source kind is invalid")
        for name, value in (
            ("source_declaration", source_declaration),
            ("source_verification_basis", source_verification_basis),
            ("source_classification_basis", source_classification_basis),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"capture {name} must be a non-empty string when provided")
        if source_kind == "measured" and not (
            isinstance(source_declaration, str)
            and source_declaration.strip()
            and isinstance(source_verification_basis, str)
            and source_verification_basis.strip()
        ):
            raise ValueError("measured capture requires a declaration and verification basis")
        if max_gap_entries < 0:
            raise ValueError("max_gap_entries must be non-negative")
        if len(dict(metadata)) != len(metadata):
            raise ValueError("capture metadata keys must be unique")
        if any(not key.strip() for key, _ in metadata):
            raise ValueError("capture metadata keys must be non-empty")
        self.source = source
        self.source_kind = source_kind
        self.configuration = configuration
        self.source_declaration = source_declaration
        self.source_verification_basis = source_verification_basis
        self.source_classification_basis = source_classification_basis or (
            "software-generated source; not measured"
            if source_kind == "simulated"
            else "TCP provider does not independently verify physical source"
            if source.startswith("tcp://")
            else "source classification supplied by capture operator"
        )
        self.metadata = dict(metadata)
        self.provenance_metadata = dict(provenance_metadata or report_metadata())
        self.max_gap_entries = max_gap_entries
        self._sequence = -1
        self._last_times: dict[str, float] = {}
        self._source_clocks: dict[str, str] = {}
        self._units: dict[str, str] = {}
        self._gap_count = 0
        self._gap_entries: list[dict[str, object]] = []
        self._gap_history_truncated = False
        self._batch_count = 0
        self._acceleration_samples = 0
        self._angular_velocity_samples = 0
        self._temperature_samples = 0
        self._closed = False
        self._finalized = False
        self._renamed: list[Path] = []
        self._capture_status = "complete"
        self._capture_error: str | None = None
        try:
            self._lock_fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            raise FileExistsError(f"another capture owns output: {self.destination}") from None
        try:
            if any(path.exists() for path in (self.destination, self.sidecar, self.capture_log)):
                raise FileExistsError(f"capture output already exists: {self.destination}")
            self._csv_file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - retained for incremental writes
                "w",
                encoding="utf-8",
                newline="",
                dir=self.destination.parent,
                prefix=f".{self.destination.name}.",
                suffix=".partial",
                delete=False,
            )
            self._csv_temp_path = Path(self._csv_file.name)
            self._log_file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - retained for incremental writes
                "w",
                encoding="utf-8",
                newline="",
                dir=self.destination.parent,
                prefix=f".{self.capture_log.name}.",
                suffix=".partial",
                delete=False,
            )
            self._log_temp_path = Path(self._log_file.name)
            self._temperature_file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - retained for incremental writes
                "w",
                encoding="utf-8",
                newline="",
                dir=self.destination.parent,
                prefix=f".{self.destination.name}.temperature.",
                suffix=".partial",
                delete=False,
            )
            self.temperature_spool_path = Path(self._temperature_file.name)
            self._csv_file.write(",".join(REQUIRED_COLUMNS) + "\n")
            self._csv_writer = csv.writer(self._temperature_file, lineterminator="\n")
        except Exception:
            self.abort()
            raise

    @property
    def has_sensor_samples(self) -> bool:
        return bool(self._acceleration_samples and self._angular_velocity_samples)

    def append(self, batch: ProviderBatch) -> None:
        if self._closed:
            raise RuntimeError("capture writer is closed")
        if batch.sequence <= self._sequence:
            raise ValueError("provider batch sequence must increase")
        current_times: dict[str, float] = {}
        current_clocks: dict[str, str] = {}
        for name, samples, clock in (
            ("acceleration", batch.acceleration, batch.acceleration_clock),
            ("angular_velocity", batch.angular_velocity, batch.angular_velocity_clock),
            ("temperature", batch.temperature, None),
        ):
            if samples is None:
                continue
            timestamps = samples.timestamps_s
            if name in self._last_times and timestamps[0] <= self._last_times[name]:
                raise ValueError(f"{name} timestamps must increase across batches")
            current_times[name] = float(timestamps[-1])
            if name == "temperature":
                current_clocks[name] = samples.source_clock
            else:
                current_clocks[name] = clock or "provider_timestamp_seconds"
                previous_unit = self._units.get(name)
                if previous_unit is not None and samples.unit != previous_unit:
                    raise ValueError(f"{name} unit cannot change within a recording")
                self._units[name] = samples.unit
        for name, clock in current_clocks.items():
            previous_clock = self._source_clocks.get(name)
            if previous_clock is not None and clock != previous_clock:
                raise ValueError(f"{name} source clock cannot change within a recording")
        gaps = list(batch.gaps)
        if self._sequence >= 0 and batch.sequence > self._sequence + 1:
            gaps.insert(
                0,
                ProviderGap(
                    "stream",
                    "provider batch sequence discontinuity",
                    missing_batches=batch.sequence - self._sequence - 1,
                ),
            )
        gap_documents = [_gap_dict(gap) for gap in gaps]
        self._gap_count += len(gap_documents)
        for document in gap_documents:
            if len(self._gap_entries) < self.max_gap_entries:
                self._gap_entries.append(document)
            else:
                self._gap_history_truncated = True
        acceleration = batch.acceleration
        angular_velocity = batch.angular_velocity
        row_count = max(
            acceleration.sample_count if acceleration is not None else 0,
            angular_velocity.sample_count if angular_velocity is not None else 0,
        )
        for index in range(row_count):
            row: list[str] = []
            for samples in (acceleration, angular_velocity):
                if samples is None or index >= samples.sample_count:
                    row.extend(("", "", "", ""))
                else:
                    row.append(_number(float(samples.timestamps_s[index])))
                    row.extend(_number(float(getattr(samples, axis)[index])) for axis in "xyz")
            self._csv_file.write(",".join(row) + "\n")
        if batch.temperature is not None:
            self._csv_writer.writerows(
                zip(
                    batch.temperature.timestamps_s,
                    batch.temperature.temperature_c,
                    strict=True,
                )
            )
            self._temperature_samples += batch.temperature.timestamps_s.size
        log_record = {
            "sequence": batch.sequence,
            "acceleration_clock": batch.acceleration_clock,
            "angular_velocity_clock": batch.angular_velocity_clock,
            "temperature_clock": batch.temperature.source_clock if batch.temperature else None,
            "clock_metadata": dict(batch.clock_metadata),
            "gap_count": len(gap_documents),
            "gaps": gap_documents,
            "temperature_samples": (
                [
                    {"time_s": float(timestamp), "temperature_c": float(value)}
                    for timestamp, value in zip(
                        batch.temperature.timestamps_s,
                        batch.temperature.temperature_c,
                        strict=True,
                    )
                ]
                if batch.temperature is not None
                else []
            ),
        }
        if batch.raw_samples:
            log_record["raw_samples"] = [
                {
                    "sensor": sample.sensor,
                    "sequence": sample.sequence,
                    "timestamp_ns": sample.timestamp_ns,
                    "clock": sample.source_clock,
                    "raw": dict(sample.raw_values),
                }
                for sample in batch.raw_samples
            ]
        self._log_file.write(
            json.dumps(
                log_record,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        )
        self._last_times.update(current_times)
        self._source_clocks.update(current_clocks)
        self._sequence = batch.sequence
        self._batch_count += 1
        self._acceleration_samples += acceleration.sample_count if acceleration is not None else 0
        self._angular_velocity_samples += (
            angular_velocity.sample_count if angular_velocity is not None else 0
        )

    def _sync_close(self) -> None:
        if self._closed:
            return
        for stream in (self._csv_file, self._log_file, self._temperature_file):
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
        self._closed = True

    def flush(self) -> None:
        """Push the current CSV, temperature and trace-log buffers to the OS."""
        if self._closed:
            raise RuntimeError("capture writer is closed")
        for stream in (self._csv_file, self._log_file, self._temperature_file):
            stream.flush()

    def _temperature_digest(self) -> str | None:
        if self._temperature_samples < 2:
            return None
        digest = hashlib.sha256()
        assert self.temperature_spool_path is not None
        for column in (0, 1):
            with self.temperature_spool_path.open("r", encoding="utf-8", newline="") as stream:
                for row in csv.reader(stream):
                    digest.update(np.asarray([float(row[column])], dtype="<f8").tobytes())
        return digest.hexdigest()

    def _write_json_value(self, stream, key: str, value: object, *, comma: bool = True) -> None:
        stream.write(json.dumps(key, ensure_ascii=False) + ":")
        stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
        stream.write(",\n" if comma else "\n")

    def _write_temperature(self, stream, digest: str | None) -> None:
        if digest is None:
            stream.write("null")
            return
        assert self.temperature_spool_path is not None
        stream.write('{"timestamps_s":[')
        self._write_temperature_column(stream, 0)
        stream.write('],"temperature_c":[')
        self._write_temperature_column(stream, 1)
        stream.write('],"source":')
        stream.write(json.dumps(f"{self.source}:temperature", ensure_ascii=False))
        stream.write(',"sha256":')
        stream.write(json.dumps(digest))
        stream.write("}")

    def _write_temperature_column(self, stream, column: int) -> None:
        assert self.temperature_spool_path is not None
        first = True
        with self.temperature_spool_path.open("r", encoding="utf-8", newline="") as source:
            for row in csv.reader(source):
                if not first:
                    stream.write(",")
                stream.write(_number(float(row[column])))
                first = False

    def _write_sidecar(self, log_digest: str, temperature_digest: str | None) -> Path:
        metadata = dict(self.metadata)
        configuration = [
            {
                "name": setting.name,
                "requested": setting.requested,
                "effective": setting.effective,
                "effective_status": setting.effective_status,
                "unit": setting.unit,
            }
            for setting in self.configuration.settings
        ]
        metadata.update(
            {
                "capture_configuration": json.dumps(
                    configuration, sort_keys=True, separators=(",", ":")
                ),
                "sample_gaps": json.dumps(self._gap_entries, sort_keys=True, separators=(",", ":")),
                "sample_gap_count": str(self._gap_count),
                "sample_gap_history_truncated": str(self._gap_history_truncated).lower(),
                "source_clocks": json.dumps(
                    self._source_clocks, sort_keys=True, separators=(",", ":")
                ),
                "capture_status": self._capture_status,
                "report_metadata": json.dumps(
                    self.provenance_metadata, sort_keys=True, separators=(",", ":")
                ),
            }
        )
        if self._capture_error is not None:
            metadata["capture_error"] = self._capture_error
        metadata_path: Path | None = None
        fields = [
            ("schema_version", 2),
            ("source", self.source),
            ("recording_kind", self.source_kind),
            ("source_declaration", self.source_declaration),
            ("source_verification_basis", self.source_verification_basis),
            ("source_classification_basis", self.source_classification_basis),
            ("acceleration_unit", self._units["acceleration"]),
            ("angular_velocity_unit", self._units["angular_velocity"]),
            ("metadata", metadata),
            (
                "capture_log",
                {
                    "path": self.capture_log.name,
                    "sha256": log_digest,
                    "records": self._batch_count,
                },
            ),
        ]
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=self.destination.parent,
                prefix=f".{self.sidecar.name}.",
                suffix=".partial",
                delete=False,
            ) as stream:
                metadata_path = Path(stream.name)
                stream.write("{\n")
                for key, value in fields:
                    self._write_json_value(stream, key, value)
                stream.write('"temperature":')
                self._write_temperature(stream, temperature_digest)
                stream.write("\n}\n")
                stream.flush()
                os.fsync(stream.fileno())
            return metadata_path
        except Exception:
            if metadata_path is not None:
                metadata_path.unlink(missing_ok=True)
            raise

    def finalize(self) -> Path:
        if self._finalized:
            return self.destination
        if not self.has_sensor_samples:
            self.abort()
            raise ValueError("capture requires at least one ACC and one GYRO sample")
        self._sync_close()
        metadata_temp: Path | None = None
        renamed: list[Path] = []
        try:
            log_digest = _sha256_file(self._log_temp_path)
            temperature_digest = self._temperature_digest()
            metadata_temp = self._write_sidecar(log_digest, temperature_digest)
            output_pairs = (
                (self._log_temp_path, self.capture_log),
                (self._csv_temp_path, self.destination),
                (metadata_temp, self.sidecar),
            )
            for temporary, target in output_pairs:
                # Same-directory hard links provide atomic create-if-absent; a
                # concurrent writer cannot win a check/replace race and lose data.
                os.link(temporary, target)
                renamed.append(target)
            for temporary, _target in output_pairs:
                temporary.unlink()
            self._finalized = True
            return self.destination
        except Exception:
            for path in renamed:
                path.unlink(missing_ok=True)
            if metadata_temp is not None:
                metadata_temp.unlink(missing_ok=True)
            self._csv_temp_path.unlink(missing_ok=True)
            self._log_temp_path.unlink(missing_ok=True)
            raise
        finally:
            self.temperature_spool_path.unlink(missing_ok=True)
            self._release_lock()
            self.lock_path.unlink(missing_ok=True)

    def mark_interrupted(self, reason: str) -> None:
        if self._closed:
            raise RuntimeError("capture writer is closed")
        self._capture_status = "interrupted"
        self._capture_error = reason[:2048] or "capture interrupted"

    def _release_lock(self) -> None:
        fd = getattr(self, "_lock_fd", None)
        if fd is not None:
            os.close(fd)
            self._lock_fd = None

    def abort(self) -> None:
        if getattr(self, "_finalized", False):
            return
        for stream_name in ("_csv_file", "_log_file", "_temperature_file"):
            stream = getattr(self, stream_name, None)
            if stream is not None and not stream.closed:
                stream.close()
        for path_name in ("_csv_temp_path", "_log_temp_path", "temperature_spool_path"):
            path = getattr(self, path_name, None)
            if path is not None:
                path.unlink(missing_ok=True)
        if getattr(self, "_lock_fd", None) is not None:
            self._release_lock()
            self.lock_path.unlink(missing_ok=True)
        self._closed = True

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if exc_type is None:
            self.finalize()
        else:
            self.abort()


def capture_stream(
    provider: Provider,
    destination: str | Path,
    *,
    requested: CaptureConfiguration | None = None,
    duration_s: float | None = None,
    max_batches: int | None = None,
    stop_event=None,
    on_batch: Callable[[ProviderBatch], None] | None = None,
    event_recorder: EventTriggeredRecorder | None = None,
    receiver_clock: Callable[[], float] = time.monotonic,
    metadata: tuple[tuple[str, str], ...] = (),
    source_declaration: str | None = None,
    source_verification_basis: str | None = None,
) -> CaptureRunResult:
    """Pull until a limit, cancellation, end of stream, or provider error."""
    if duration_s is not None and (not np.isfinite(duration_s) or duration_s <= 0):
        raise ValueError("capture duration must be finite and positive")
    if max_batches is not None and max_batches <= 0:
        raise ValueError("max_batches must be positive")
    started_provider = False
    writer: StreamingCsvWriter | None = None
    event_recorder_finished = False
    started = time.monotonic()
    batch_count = 0
    try:
        effective = provider.start(requested or CaptureConfiguration())
        started_provider = True
        # Network listeners may wait for a peer during start(); capture duration
        # measures the recording interval after the provider is ready.
        started = time.monotonic()
        provider_metadata = tuple(getattr(provider, "recording_metadata", ()))
        combined_metadata = tuple(metadata) + provider_metadata
        provider_declaration = source_declaration or getattr(provider, "source_declaration", None)
        provider_verification_basis = source_verification_basis or getattr(
            provider, "source_verification_basis", None
        )
        provider_classification_basis = getattr(provider, "source_classification_basis", None)
        writer = StreamingCsvWriter(
            destination,
            source=provider.source,
            source_kind=provider.source_kind,
            configuration=effective,
            source_classification_basis=provider_classification_basis
            or (
                "software-generated provider stream; not measured"
                if provider.source_kind == "simulated"
                else "TCP provider source is not independently verified"
                if provider.source_kind == "unspecified" and provider.source.startswith("tcp://")
                else "IIO device path does not independently verify physical source"
                if provider.source_kind == "unspecified" and provider.source.startswith("iio:")
                else "sysfs raw paths do not independently verify physical source"
                if provider.source_kind == "unspecified"
                and provider.source.startswith("sysfs-iio:")
                else None
            ),
            source_declaration=provider_declaration,
            source_verification_basis=provider_verification_basis,
            provenance_metadata=(capture_provenance := report_metadata()),
            metadata=combined_metadata,
        )
        if event_recorder is not None:
            event_recorder.start(
                provider.source,
                provider.source_kind,
                effective,
                source_declaration=provider_declaration,
                source_verification_basis=provider_verification_basis,
                source_classification_basis=writer.source_classification_basis,
                provenance_metadata=capture_provenance,
                metadata=combined_metadata,
            )
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            if duration_s is not None and time.monotonic() - started >= duration_s:
                break
            if max_batches is not None and batch_count >= max_batches:
                break
            try:
                batch = provider.read_batch()
            except TimeoutError:
                continue
            if batch is None:
                break
            received_monotonic_s = receiver_clock()
            writer.append(batch)
            batch_count += 1
            if event_recorder is not None:
                event_recorder.on_batch(batch, received_monotonic_s=received_monotonic_s)
            if on_batch is not None:
                on_batch(batch)
            writer.flush()
            acknowledge = getattr(provider, "acknowledge", None)
            if callable(acknowledge):
                acknowledge(batch)

        def record_provider_diagnostics() -> None:
            diagnostics = getattr(provider, "diagnostics", None)
            if isinstance(diagnostics, dict):
                writer.metadata["provider_diagnostics"] = json.dumps(
                    diagnostics, sort_keys=True, separators=(",", ":")
                )

        if event_recorder is not None:
            event_recorder.finish()
            event_recorder_finished = True
        if not writer.has_sensor_samples:
            writer.abort()
            raise ValueError("capture ended before both ACC and GYRO samples were received")
        record_provider_diagnostics()
        output = writer.finalize()
        return CaptureRunResult(
            output,
            batch_count,
            writer._acceleration_samples,
            writer._angular_velocity_samples,
            writer._temperature_samples,
            writer._gap_count,
            time.monotonic() - started,
        )
    except Exception as exc:
        if event_recorder is not None and not event_recorder_finished:
            event_recorder_finished = True
            try:
                event_recorder.finish()
            except (OSError, RuntimeError, ValueError) as finalize_exc:
                # Keep the provider/stream failure as the primary error while
                # retaining any event-window write failure for diagnosis.
                if hasattr(exc, "add_note"):
                    exc.add_note(f"event-window finalization also failed: {finalize_exc!r}")
        if writer is not None:
            if writer.has_sensor_samples and not writer._closed:
                diagnostics = getattr(provider, "diagnostics", None)
                if isinstance(diagnostics, dict):
                    writer.metadata["provider_diagnostics"] = json.dumps(
                        diagnostics, sort_keys=True, separators=(",", ":")
                    )
                writer.mark_interrupted(str(exc))
                output = writer.finalize()
                raise CaptureInterruptedError(str(exc), output) from exc
            writer.abort()
        raise
    finally:
        if started_provider:
            provider.stop()
