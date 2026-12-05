"""Deterministic software-only source used by tests and virtual device workflows."""
from __future__ import annotations

from collections.abc import Iterable

from ..models import RecordingKind
from .core import CaptureConfiguration, ConfigurationSetting, ProviderBatch


class FakeProvider:
    def __init__(self, batches: Iterable[ProviderBatch], *, source: str = "fake:fixture") -> None:
        if not source.startswith("fake:"):
            raise ValueError("fake provider sources must use the fake: prefix")
        self._batches = iter(batches)
        self._source = source
        self._running = False
        self._last_sequence = -1

    @property
    def source(self) -> str:
        return self._source

    @property
    def source_kind(self) -> RecordingKind:
        return "simulated"

    def start(self, requested: CaptureConfiguration) -> CaptureConfiguration:
        if self._running:
            raise RuntimeError("provider is already running")
        self._running = True
        return CaptureConfiguration(tuple(
            ConfigurationSetting(
                setting.name,
                setting.requested,
                setting.requested,
                setting.unit,
                "simulated" if setting.requested is not None else "unknown",
            )
            for setting in requested.settings
        ))

    def read_batch(self, max_samples: int = 256) -> ProviderBatch | None:
        if not self._running:
            raise RuntimeError("provider has not been started")
        if max_samples <= 0:
            raise ValueError("max_samples must be positive")
        try:
            batch = next(self._batches)
        except StopIteration:
            return None
        if batch.sequence <= self._last_sequence:
            raise ValueError("fake provider batches must have increasing sequence numbers")
        self._last_sequence = batch.sequence
        return batch

    def stop(self) -> None:
        self._running = False
