"""Bounded newline-delimited JSON provider for remote IMU streams."""
from __future__ import annotations

import json
import math
import socket
import threading
from collections.abc import Callable

import numpy as np

from ..models import RecordingKind, SensorAxis
from .core import (
    CaptureConfiguration,
    ConfigurationSetting,
    ProviderBatch,
    ProviderGap,
    TemperatureBatch,
)


class _TcpTransportDisconnect(ConnectionError):
    """Transport failure that ends one connection but permits a reconnect."""


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def _object(value: object, name: str, allowed: set[str]) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) - allowed:
        raise ValueError(f"{name} must be an object with only supported fields")
    return value


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _finite_vector(value: object, name: str, max_samples: int) -> np.ndarray:
    try:
        result = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a numeric array") from exc
    if result.ndim != 1 or not result.size or result.size > max_samples:
        raise ValueError(f"{name} must contain between 1 and {max_samples} samples")
    if not np.isfinite(result).all():
        raise ValueError(f"{name} values must be finite")
    return result


def _sensor(value: object, name: str, max_samples: int) -> tuple[SensorAxis, str]:
    data = _object(value, name, {"timestamps_s", "x", "y", "z", "unit", "clock"})
    times = _finite_vector(data.get("timestamps_s"), f"{name}.timestamps_s", max_samples)
    channels = [
        _finite_vector(data.get(axis), f"{name}.{axis}", max_samples) for axis in "xyz"
    ]
    if any(channel.size != times.size for channel in channels):
        raise ValueError(f"{name} channel lengths must match timestamps_s")
    return SensorAxis(times, *channels, _text(data.get("unit"), f"{name}.unit")), _text(
        data.get("clock"), f"{name}.clock"
    )


class TcpJsonProvider:
    """Read validated IMU batches from a bounded newline-delimited JSON TCP stream.

    Each line has `sequence`, optional `acceleration`, `angular_velocity`,
    `temperature`, `gaps`, and `clock_metadata` fields. Sensor timestamps are
    seconds on the source clock. Network samples are never classified as measured
    without a separate provenance assertion.
    """

    def __init__(
        self,
        host: str,
        port: int,
        *,
        connect_timeout_s: float = 3.0,
        read_timeout_s: float = 1.0,
        reconnect_attempts: int = 3,
        retry_delay_s: float = 0.25,
        max_line_bytes: int = 1_048_576,
        connector: Callable[..., socket.socket] = socket.create_connection,
    ) -> None:
        if not isinstance(host, str) or not host.strip():
            raise ValueError("TCP host must not be empty")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise ValueError("TCP port must be between 1 and 65535")
        if not math.isfinite(connect_timeout_s) or connect_timeout_s <= 0:
            raise ValueError("connect timeout must be finite and positive")
        if not math.isfinite(read_timeout_s) or read_timeout_s <= 0:
            raise ValueError("read timeout must be finite and positive")
        if reconnect_attempts < 0:
            raise ValueError("reconnect attempts must be non-negative")
        if not math.isfinite(retry_delay_s) or retry_delay_s < 0:
            raise ValueError("retry delay must be finite and non-negative")
        if max_line_bytes < 128:
            raise ValueError("max line size must be at least 128 bytes")
        self.host = host
        self.port = port
        self.connect_timeout_s = connect_timeout_s
        self.read_timeout_s = read_timeout_s
        self.reconnect_attempts = reconnect_attempts
        self.retry_delay_s = retry_delay_s
        self.max_line_bytes = max_line_bytes
        self._connector = connector
        self._socket: socket.socket | None = None
        self._buffer = bytearray()
        self._running = False
        self._needs_reconnect = False
        self._sequence = 0
        self._last_remote_sequence: int | None = None
        self._connection_epoch = 0
        self._stop_event = threading.Event()

    @property
    def source(self) -> str:
        return f"tcp://{self.host}:{self.port}"

    @property
    def source_kind(self) -> RecordingKind:
        return "unspecified"

    def start(self, requested: CaptureConfiguration) -> CaptureConfiguration:
        if self._running:
            raise RuntimeError("provider is already running")
        self._running = True
        self._stop_event.clear()
        try:
            self._connect()
        except Exception:
            self._running = False
            raise
        # This provider does not send configuration commands to the remote peer.
        return CaptureConfiguration(tuple(
            ConfigurationSetting(
                item.name, item.requested, None, item.unit, "unknown"
            )
            for item in requested.settings
        ))

    def _connect(self) -> None:
        if not self._running:
            raise RuntimeError("provider has been stopped")
        peer = self._connector((self.host, self.port), self.connect_timeout_s)
        peer.settimeout(self.read_timeout_s)
        self._socket = peer
        self._buffer.clear()
        self._needs_reconnect = False
        self._connection_epoch += 1

    def _close_socket(self) -> None:
        peer, self._socket = self._socket, None
        if peer is not None:
            try:
                peer.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            peer.close()

    def _reconnect(self) -> None:
        if not self._needs_reconnect:
            return
        errors: list[str] = []
        for attempt in range(self.reconnect_attempts):
            if not self._running:
                raise RuntimeError("provider has been stopped")
            if attempt and self.retry_delay_s and self._stop_event.wait(self.retry_delay_s):
                raise RuntimeError("provider has been stopped")
            try:
                self._connect()
                return
            except OSError as exc:
                errors.append(str(exc))
        raise ConnectionError(
            f"TCP reconnect failed after {self.reconnect_attempts} attempts: "
            + ("; ".join(errors) if errors else "no attempts configured")
        )

    def _read_line(self) -> bytes | None:
        if self._socket is None:
            raise RuntimeError("TCP provider is not connected")
        while True:
            delimiter = self._buffer.find(b"\n")
            if delimiter >= 0:
                line = bytes(self._buffer[:delimiter]).rstrip(b"\r")
                del self._buffer[:delimiter + 1]
                if not line:
                    raise ValueError("TCP stream contains an empty JSON line")
                return line
            if len(self._buffer) >= self.max_line_bytes:
                raise ValueError(f"TCP JSON line exceeds {self.max_line_bytes} bytes")
            try:
                chunk = self._socket.recv(min(4096, self.max_line_bytes - len(self._buffer)))
            except TimeoutError as exc:
                raise TimeoutError("TCP stream read timed out") from exc
            except OSError as exc:
                incomplete = bool(self._buffer)
                self._buffer.clear()
                self._close_socket()
                self._needs_reconnect = True
                reason = (
                    "TCP transport interrupted an incomplete JSON batch; partial batch discarded"
                    if incomplete else f"TCP transport disconnected: {exc}"
                )
                raise _TcpTransportDisconnect(reason) from exc
            if not chunk:
                if self._buffer:
                    self._buffer.clear()
                    self._close_socket()
                    self._needs_reconnect = True
                    raise _TcpTransportDisconnect(
                        "TCP EOF interrupted an incomplete JSON batch; partial batch discarded"
                    )
                return None
            self._buffer.extend(chunk)

    def _parse_gaps(self, value: object) -> list[ProviderGap]:
        if not isinstance(value, list):
            raise TypeError("gaps must be an array")
        gaps = []
        for index, raw in enumerate(value):
            data = _object(
                raw, f"gaps[{index}]",
                {"sensor", "reason", "start_time_s", "end_time_s", "missing_samples", "missing_batches"},
            )
            gaps.append(ProviderGap(
                data.get("sensor"),
                _text(data.get("reason"), f"gaps[{index}].reason"),
                data.get("start_time_s"),
                data.get("end_time_s"),
                data.get("missing_samples"),
                data.get("missing_batches"),
            ))
        return gaps

    def _parse_batch(self, line: bytes, max_samples: int) -> ProviderBatch:
        try:
            raw = json.loads(line, object_pairs_hook=_unique_object)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"invalid TCP JSON batch: {exc}") from exc
        data = _object(
            raw, "batch",
            {"sequence", "acceleration", "angular_velocity", "temperature", "gaps", "clock_metadata"},
        )
        remote_sequence = data.get("sequence")
        if not isinstance(remote_sequence, int) or isinstance(remote_sequence, bool) or remote_sequence < 0:
            raise ValueError("batch.sequence must be a non-negative integer")
        if self._last_remote_sequence is not None and remote_sequence <= self._last_remote_sequence:
            raise ValueError("remote batch sequence must increase across connections")
        gaps = self._parse_gaps(data.get("gaps", []))
        acceleration = angular_velocity = temperature = None
        acceleration_clock = angular_velocity_clock = None
        if data.get("acceleration") is not None:
            acceleration, acceleration_clock = _sensor(
                data["acceleration"], "acceleration", max_samples
            )
        if data.get("angular_velocity") is not None:
            angular_velocity, angular_velocity_clock = _sensor(
                data["angular_velocity"], "angular_velocity", max_samples
            )
        if data.get("temperature") is not None:
            temp = _object(
                data["temperature"], "temperature", {"timestamps_s", "temperature_c", "clock"}
            )
            temperature = TemperatureBatch(
                _finite_vector(temp.get("timestamps_s"), "temperature.timestamps_s", max_samples),
                _finite_vector(temp.get("temperature_c"), "temperature.temperature_c", max_samples),
                _text(temp.get("clock"), "temperature.clock"),
            )
        clocks = data.get("clock_metadata", {})
        if not isinstance(clocks, dict) or any(
            not isinstance(key, str) or not key.strip() or not isinstance(value, str)
            for key, value in clocks.items()
        ):
            raise ValueError("clock_metadata must map non-empty strings to strings")
        if {"remote_sequence", "connection_epoch"}.intersection(clocks):
            raise ValueError("clock_metadata uses a reserved provider key")
        if self._last_remote_sequence is not None and remote_sequence > self._last_remote_sequence + 1:
            gaps.append(ProviderGap(
                "stream",
                "remote batch sequence discontinuity",
                missing_batches=remote_sequence - self._last_remote_sequence - 1,
            ))
        metadata = tuple(sorted(clocks.items())) + (
            ("remote_sequence", str(remote_sequence)),
            ("connection_epoch", str(self._connection_epoch)),
        )
        batch = ProviderBatch(
            sequence=self._sequence,
            acceleration=acceleration,
            angular_velocity=angular_velocity,
            temperature=temperature,
            gaps=tuple(gaps),
            acceleration_clock=acceleration_clock,
            angular_velocity_clock=angular_velocity_clock,
            clock_metadata=metadata,
        )
        self._sequence += 1
        self._last_remote_sequence = remote_sequence
        return batch

    def read_batch(self, max_samples: int = 256) -> ProviderBatch | None:
        if not self._running:
            raise RuntimeError("provider has not been started")
        if max_samples <= 0:
            raise ValueError("max_samples must be positive")
        if self._needs_reconnect:
            self._reconnect()
        try:
            line = self._read_line()
        except _TcpTransportDisconnect as exc:
            batch = ProviderBatch(
                sequence=self._sequence,
                gaps=(ProviderGap("stream", str(exc)),),
            )
            self._sequence += 1
            return batch
        if line is None:
            self._close_socket()
            self._needs_reconnect = True
            batch = ProviderBatch(
                sequence=self._sequence,
                gaps=(ProviderGap("stream", "TCP connection closed; reconnect pending"),),
            )
            self._sequence += 1
            return batch
        return self._parse_batch(line, max_samples)

    def stop(self) -> None:
        self._running = False
        self._stop_event.set()
        self._needs_reconnect = False
        self._close_socket()
