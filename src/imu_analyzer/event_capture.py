"""Bounded event pre/post capture over immutable provider batches."""
from __future__ import annotations

import json
import math
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .models import RecordingKind
from .providers.core import CaptureConfiguration, ProviderBatch
from .serialization import report_metadata


def _batch_sample_count(batch: ProviderBatch) -> int:
    structured_count = sum(
        sensor.sample_count
        for sensor in (batch.acceleration, batch.angular_velocity)
        if sensor is not None
    ) + (batch.temperature.timestamps_s.size if batch.temperature is not None else 0)
    return max(structured_count, len(batch.raw_samples))


def _batch_payload_bytes(batch: ProviderBatch) -> int:
    size = 2048
    for sensor in (batch.acceleration, batch.angular_velocity):
        if sensor is not None:
            size += sensor.timestamps_s.nbytes + sensor.x.nbytes + sensor.y.nbytes + sensor.z.nbytes
            size += len(sensor.unit.encode("utf-8"))
    if batch.temperature is not None:
        size += batch.temperature.timestamps_s.nbytes + batch.temperature.temperature_c.nbytes
        size += len(batch.temperature.source_clock.encode("utf-8"))
    size += sum(len(key.encode("utf-8")) + len(value.encode("utf-8")) for key, value in batch.clock_metadata)
    size += sum(len(gap.reason.encode("utf-8")) + 128 for gap in batch.gaps)
    for sample in batch.raw_samples:
        size += 128 + len(sample.sensor.encode("utf-8")) + len(sample.source_clock.encode("utf-8"))
        size += sum(len(axis.encode("utf-8")) + len(str(value)) + 32 for axis, value in sample.raw_values)
    return size


@dataclass(frozen=True, slots=True)
class EventCapture:
    event_id: str
    requested_pre_seconds: float
    requested_post_seconds: float
    actual_pre_seconds: float
    actual_post_seconds: float
    pre_window_truncated: bool
    post_window_truncated: bool
    resource_limit_reached: bool
    batches: tuple[ProviderBatch, ...]


@dataclass(frozen=True, slots=True)
class _BufferedBatch:
    received_monotonic_s: float
    batch: ProviderBatch
    sample_count: int
    payload_bytes: int


class EventCaptureBuffer:
    """Keep a bounded receiver-time window and collect whole batches after a trigger.

    Sensor timestamps and units are never changed. Window edges are measured using
    local monotonic batch-arrival time because ACC/GYRO/temperature clocks may be
    independent or have unrelated epochs. Boundary batches are retained whole.
    """

    def __init__(
        self,
        *,
        pre_seconds: float,
        post_seconds: float,
        max_batches: int = 4096,
        max_samples: int = 1_000_000,
        max_bytes: int = 64 * 1024 * 1024,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        for name, value in (("pre_seconds", pre_seconds), ("post_seconds", post_seconds)):
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if max_batches < 1 or max_samples < 1 or max_bytes < 1:
            raise ValueError("event buffer batch, sample and byte limits must be positive")
        self.pre_seconds = float(pre_seconds)
        self.post_seconds = float(post_seconds)
        self.max_batches = max_batches
        self.max_samples = max_samples
        self.max_bytes = max_bytes
        self._clock = clock
        self._history: deque[_BufferedBatch] = deque()
        self._history_samples = 0
        self._history_bytes = 0
        self._last_received: float | None = None
        self._last_sequence = -1
        self._active_id: str | None = None
        self._trigger_time: float | None = None
        self._deadline: float | None = None
        self._capture: list[_BufferedBatch] = []
        self._capture_samples = 0
        self._capture_bytes = 0
        self._pre_truncated = False
        self._resource_limit_reached = False

    @property
    def is_capturing(self) -> bool:
        return self._active_id is not None

    def _trim_history(self, now: float) -> None:
        cutoff = now - self.pre_seconds
        while self._history and self._history[0].received_monotonic_s < cutoff:
            removed = self._history.popleft()
            self._history_samples -= removed.sample_count
            self._history_bytes -= removed.payload_bytes
        while self._history and (
            len(self._history) > self.max_batches
            or self._history_samples > self.max_samples
            or self._history_bytes > self.max_bytes
        ):
            removed = self._history.popleft()
            self._history_samples -= removed.sample_count
            self._history_bytes -= removed.payload_bytes

    def append(
        self,
        batch: ProviderBatch,
        *,
        received_monotonic_s: float | None = None,
    ) -> EventCapture | None:
        received = self._clock() if received_monotonic_s is None else received_monotonic_s
        if not math.isfinite(received):
            raise ValueError("batch arrival time must be finite")
        if self._last_received is not None and received <= self._last_received:
            raise ValueError("batch arrival time must increase")
        if batch.sequence <= self._last_sequence:
            raise ValueError("provider batch sequence must increase")
        entry = _BufferedBatch(
            received, batch, _batch_sample_count(batch), _batch_payload_bytes(batch)
        )
        if entry.sample_count > self.max_samples or entry.payload_bytes > self.max_bytes:
            raise ValueError("one provider batch exceeds the event buffer resource limit")
        self._last_received = received
        self._last_sequence = batch.sequence
        self._history.append(entry)
        self._history_samples += entry.sample_count
        self._history_bytes += entry.payload_bytes
        self._trim_history(received)

        if not self.is_capturing:
            return None
        assert self._trigger_time is not None and self._deadline is not None
        projected_count = len(self._capture) + 1
        projected_samples = self._capture_samples + entry.sample_count
        projected_bytes = self._capture_bytes + entry.payload_bytes
        if (
            projected_count > self.max_batches
            or projected_samples > self.max_samples
            or projected_bytes > self.max_bytes
        ):
            self._resource_limit_reached = True
            return self._complete(post_truncated=True)
        self._capture.append(entry)
        self._capture_samples = projected_samples
        self._capture_bytes = projected_bytes
        if received >= self._deadline:
            return self._complete(post_truncated=False)
        return None

    def trigger(self, event_id: str) -> EventCapture | None:
        if self.is_capturing:
            raise RuntimeError("an event capture is already active")
        if self._last_received is None:
            raise RuntimeError("a batch must be buffered before triggering")
        if not isinstance(event_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", event_id):
            raise ValueError("event_id must contain 1-80 letters, digits, underscores or hyphens")
        self._active_id = event_id
        self._trigger_time = self._last_received
        self._deadline = self._trigger_time + self.post_seconds
        window_start = self._trigger_time - self.pre_seconds
        selected = [item for item in self._history if item.received_monotonic_s >= window_start]
        self._capture = selected
        self._capture_samples = sum(item.sample_count for item in selected)
        self._capture_bytes = sum(item.payload_bytes for item in selected)
        self._pre_truncated = (
            not selected or selected[0].received_monotonic_s > window_start
        )
        self._resource_limit_reached = False
        if (
            self._capture_samples > self.max_samples
            or len(self._capture) > self.max_batches
            or self._capture_bytes > self.max_bytes
        ):
            self._resource_limit_reached = True
            return self._complete(post_truncated=True)
        if self.post_seconds == 0:
            return self._complete(post_truncated=False)
        return None

    def finish(self) -> EventCapture | None:
        """Finish an active event without inventing samples after stream end."""
        if not self.is_capturing:
            return None
        return self._complete(post_truncated=True)

    def _complete(self, *, post_truncated: bool) -> EventCapture:
        assert self._active_id is not None and self._trigger_time is not None
        first = self._capture[0].received_monotonic_s if self._capture else self._trigger_time
        last = self._capture[-1].received_monotonic_s if self._capture else self._trigger_time
        result = EventCapture(
            event_id=self._active_id,
            requested_pre_seconds=self.pre_seconds,
            requested_post_seconds=self.post_seconds,
            actual_pre_seconds=max(0.0, self._trigger_time - first),
            actual_post_seconds=max(0.0, last - self._trigger_time),
            pre_window_truncated=self._pre_truncated,
            post_window_truncated=post_truncated,
            resource_limit_reached=self._resource_limit_reached,
            batches=tuple(item.batch for item in self._capture),
        )
        self._active_id = None
        self._trigger_time = None
        self._deadline = None
        self._capture = []
        self._capture_samples = 0
        self._capture_bytes = 0
        self._pre_truncated = False
        self._resource_limit_reached = False
        return result


class PeakThresholdTrigger:
    """Caller-configured raw-axis threshold with hysteresis; makes no behavior claim."""

    def __init__(
        self,
        *,
        sensor: str,
        threshold: float,
        release_ratio: float = 0.5,
    ) -> None:
        if sensor not in {"acceleration", "angular_velocity"}:
            raise ValueError("trigger sensor must be acceleration or angular_velocity")
        if not math.isfinite(threshold) or threshold <= 0:
            raise ValueError("trigger threshold must be finite and positive")
        if not math.isfinite(release_ratio) or not 0 < release_ratio < 1:
            raise ValueError("trigger release ratio must be between 0 and 1")
        self.sensor = sensor
        self.threshold = float(threshold)
        self.release_ratio = float(release_ratio)
        self._armed = True
        self._event_number = 0
        self.unit: str | None = None

    def __call__(self, batch: ProviderBatch) -> str | None:
        samples = batch.acceleration if self.sensor == "acceleration" else batch.angular_velocity
        if samples is None:
            return None
        self.unit = samples.unit
        peak = max(float(abs(values).max()) for values in (samples.x, samples.y, samples.z))
        if not self._armed:
            if peak <= self.threshold * self.release_ratio:
                self._armed = True
            return None
        if peak < self.threshold:
            return None
        self._armed = False
        self._event_number += 1
        return f"threshold-{self._event_number:05d}"


class EventTriggeredRecorder:
    """Save completed pre/post captures using the existing CSV/sidecar contract."""

    def __init__(
        self,
        buffer: EventCaptureBuffer,
        trigger: PeakThresholdTrigger,
        destination_for_event: Callable[[str], str | Path],
        *,
        metadata: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.buffer = buffer
        self.trigger = trigger
        self.destination_for_event = destination_for_event
        if len(dict(metadata)) != len(metadata):
            raise ValueError("event capture metadata keys must be unique")
        self.metadata = dict(metadata)
        self.source: str | None = None
        self.source_kind: RecordingKind | None = None
        self.source_declaration: str | None = None
        self.source_verification_basis: str | None = None
        self.source_classification_basis: str | None = None
        self.provenance_metadata: dict[str, object] | None = None
        self.configuration = CaptureConfiguration()
        self.saved: list[Path] = []

    def start(
        self, source: str, source_kind: RecordingKind, configuration: CaptureConfiguration,
        *, source_declaration: str | None = None,
        source_verification_basis: str | None = None,
        source_classification_basis: str | None = None,
        provenance_metadata: dict[str, object] | None = None,
        metadata: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.source = source
        self.source_kind = source_kind
        self.configuration = configuration
        self.source_declaration = source_declaration
        self.source_verification_basis = source_verification_basis
        self.source_classification_basis = source_classification_basis
        self.provenance_metadata = dict(provenance_metadata or report_metadata())
        self.metadata = {**self.metadata, **dict(metadata)}

    def _save(self, capture: EventCapture) -> Path:
        from .streaming import StreamingCsvWriter

        if self.source is None or self.source_kind is None:
            raise RuntimeError("event recorder has not been started")
        destination = Path(self.destination_for_event(capture.event_id))
        metadata = {
            **self.metadata,
            "capture_type": "triggered_event_window",
            "report_metadata": json.dumps(self.provenance_metadata, sort_keys=True, separators=(",", ":")),
            "event_capture": json.dumps({
                "event_id": capture.event_id,
                "window_basis": "receiver_monotonic_batch_arrival",
                "boundary_policy": "whole_provider_batches_preserved",
                "requested_pre_seconds": capture.requested_pre_seconds,
                "requested_post_seconds": capture.requested_post_seconds,
                "actual_pre_seconds": capture.actual_pre_seconds,
                "actual_post_seconds": capture.actual_post_seconds,
                "pre_window_truncated": capture.pre_window_truncated,
                "post_window_truncated": capture.post_window_truncated,
                "resource_limit_reached": capture.resource_limit_reached,
                "trigger_rule": "absolute_axis_peak_threshold_with_hysteresis_v1",
                "trigger_sensor": self.trigger.sensor,
                "trigger_threshold": self.trigger.threshold,
                "trigger_unit": self.trigger.unit,
                "behavior_inference": "unknown/not_inferred",
                "batch_sequences": [batch.sequence for batch in capture.batches],
            }, sort_keys=True, separators=(",", ":")),
        }
        writer = StreamingCsvWriter(
            destination,
            source=self.source,
            source_kind=self.source_kind,
            configuration=self.configuration,
            source_declaration=self.source_declaration,
            source_verification_basis=self.source_verification_basis,
            provenance_metadata=self.provenance_metadata,
            source_classification_basis=self.source_classification_basis or (
                "software-generated provider stream; not measured"
                if self.source_kind == "simulated"
                else "TCP provider source is not independently verified"
                if self.source_kind == "unspecified" and self.source.startswith("tcp://")
                else "IIO device path does not independently verify physical source"
                if self.source_kind == "unspecified" and self.source.startswith("iio:")
                else None
            ),
            metadata=tuple(metadata.items()),
        )
        try:
            for batch in capture.batches:
                writer.append(batch)
            path = writer.finalize()
        except Exception:
            writer.abort()
            raise
        self.saved.append(path)
        return path

    def on_batch(
        self,
        batch: ProviderBatch,
        *,
        received_monotonic_s: float | None = None,
    ) -> Path | None:
        completed = self.buffer.append(batch, received_monotonic_s=received_monotonic_s)
        saved_path = self._save(completed) if completed is not None else None
        if not self.buffer.is_capturing:
            event_id = self.trigger(batch)
            if event_id is not None:
                completed = self.buffer.trigger(event_id)
                if completed is not None:
                    saved_path = self._save(completed)
        return saved_path

    def finish(self) -> Path | None:
        capture = self.buffer.finish()
        return self._save(capture) if capture is not None else None
