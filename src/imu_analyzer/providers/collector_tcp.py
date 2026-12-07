"""Ubuntu-side receiver for the versioned standalone Collector protocol."""

from __future__ import annotations

import json
import math
import socket
import threading
import time
import uuid
from collections.abc import Callable

import numpy as np

from imu_wire.protocol import (
    FrameReader,
    FrameType,
    ProtocolError,
    StreamSpec,
    decode_control,
    decode_samples,
    encode_control,
    send_frame,
)

from ..models import RecordingKind, SensorAxis
from .core import (
    CaptureConfiguration,
    ConfigurationSetting,
    ProviderBatch,
    ProviderGap,
    ProviderRawSample,
    TemperatureBatch,
)

_WELCOME_MAX_SAMPLES = 256
_SECRET_MARKERS = ("password", "passwd", "secret", "token", "credential", "private_key")


def _text(value: object, name: str, maximum: int = 512) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ProtocolError(f"{name} must be a non-empty string of at most {maximum} characters")
    return value


def _reject_sensitive_names(value: str, name: str) -> None:
    folded = value.casefold()
    if any(marker in folded for marker in _SECRET_MARKERS):
        raise ProtocolError(f"{name} may not contain credential-like field names")


def _reject_sensitive_tree(value: object, name: str) -> None:
    pending = [(value, 0)]
    while pending:
        current, depth = pending.pop()
        if depth > 32:
            raise ProtocolError(f"{name} nesting exceeds 32 levels")
        if isinstance(current, dict):
            for key, child in current.items():
                _reject_sensitive_names(_text(key, f"{name} key", 128), name)
                pending.append((child, depth + 1))
        elif isinstance(current, list):
            pending.extend((child, depth + 1) for child in current)


def _json_size(value: object, name: str, maximum: int = 32_768) -> str:
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError) as exc:
        raise ProtocolError(f"{name} must contain finite JSON values") from exc
    if len(encoded.encode("utf-8")) > maximum:
        raise ProtocolError(f"{name} exceeds {maximum} UTF-8 bytes")
    return encoded


def _parse_streams(value: object) -> tuple[StreamSpec, ...]:
    if not isinstance(value, list) or not 1 <= len(value) <= 3:
        raise ProtocolError("HELLO streams must contain one to three declarations")
    specs: list[StreamSpec] = []
    for item in value:
        allowed = {
            "id", "sensor", "axes", "unit", "clock_id", "timestamp_unit",
            "timestamp_kind", "raw_signed_mask",
        }
        if not isinstance(item, dict) or set(item) != allowed:
            raise ProtocolError("stream declaration has unsupported or missing fields")
        axes = item["axes"]
        if not isinstance(axes, list) or any(not isinstance(axis, str) for axis in axes):
            raise ProtocolError("stream axes must be an array of names")
        if item["timestamp_unit"] != "ns":
            raise ProtocolError("v1 supports integer nanosecond source timestamps")
        try:
            spec = StreamSpec(
                item["id"],
                _text(item["sensor"], "stream sensor", 32),
                tuple(axes),
                _text(item["unit"], "stream unit", 64),
                _text(item["clock_id"], "stream clock_id", 128),
                item["raw_signed_mask"],
                item["timestamp_kind"],
            )
        except (TypeError, ValueError) as exc:
            raise ProtocolError(f"invalid stream declaration: {exc}") from exc
        specs.append(spec)
    if len({spec.stream_id for spec in specs}) != len(specs):
        raise ProtocolError("stream IDs must be unique")
    if len({spec.sensor for spec in specs}) != len(specs):
        raise ProtocolError("sensor stream declarations must be unique")
    return tuple(specs)


def _parse_config(
    value: object, name: str, *, effective: bool
) -> dict[str, tuple[object, str | None, str]]:
    if not isinstance(value, list):
        raise ProtocolError(f"{name} must be an array")
    settings: dict[str, tuple[object, str | None, str]] = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != {"name", "value", "unit", "status"}:
            raise ProtocolError(f"{name} entries have unsupported or missing fields")
        key = _text(item["name"], f"{name} name", 128)
        _reject_sensitive_names(key, name)
        unit_value = item["unit"]
        if unit_value is not None and not isinstance(unit_value, str):
            raise ProtocolError(f"{name} unit must be a string or null")
        status = item["status"]
        if status not in ("observed", "simulated", "unknown"):
            raise ProtocolError(f"{name} status is invalid")
        scalar = item["value"]
        if scalar is not None and (
            isinstance(scalar, bool) or not isinstance(scalar, (str, int, float))
        ):
            raise ProtocolError(f"{name} value must be a string, number or null")
        if isinstance(scalar, float) and not math.isfinite(scalar):
            raise ProtocolError(f"{name} values must be finite")
        if effective and status == "unknown" and scalar is not None:
            raise ProtocolError(f"unknown {name} value must be null")
        if effective and status != "unknown" and scalar is None:
            raise ProtocolError(f"{name} status requires a value")
        if key in settings:
            raise ProtocolError(f"{name} setting names must be unique")
        settings[key] = (scalar, unit_value, status)
    return settings


class CollectorFramedProvider:
    """Listen for one outbound Collector session and yield Analyzer ProviderBatch values.

    C3 accepts one connection. Reconnect policy, bounded retransmit queues and
    long-running status are intentionally left to C4. The receiver never sends
    hardware configuration writes; WELCOME only accepts transport parameters.
    """

    def __init__(
        self,
        host: str,
        port: int,
        *,
        accept_timeout_s: float = 300.0,
        reconnect_wait_s: float = 30.0,
        read_timeout_s: float = 2.0,
        max_samples_per_stream: int = _WELCOME_MAX_SAMPLES,
        stop_event=None,
        listener_factory: Callable[..., socket.socket] = socket.socket,
    ) -> None:
        if not isinstance(host, str) or not host.strip():
            raise ValueError("listen host must not be empty")
        if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
            raise ValueError("listen port must be between 0 and 65535")
        if not math.isfinite(accept_timeout_s) or accept_timeout_s <= 0:
            raise ValueError("accept timeout must be finite and positive")
        if not math.isfinite(read_timeout_s) or read_timeout_s <= 0:
            raise ValueError("read timeout must be finite and positive")
        if not math.isfinite(reconnect_wait_s) or reconnect_wait_s <= 0:
            raise ValueError("reconnect wait must be finite and positive")
        if (
            isinstance(max_samples_per_stream, bool)
            or not isinstance(max_samples_per_stream, int)
            or not 1 <= max_samples_per_stream <= _WELCOME_MAX_SAMPLES
        ):
            raise ValueError("max samples per stream must be between 1 and 256")
        self.host = host
        self.port = port
        self.accept_timeout_s = accept_timeout_s
        self.reconnect_wait_s = reconnect_wait_s
        self.read_timeout_s = read_timeout_s
        self.max_samples_per_stream = max_samples_per_stream
        self.stop_event = stop_event
        self._listener_factory = listener_factory
        self._listener: socket.socket | None = None
        self._peer: socket.socket | None = None
        self._running = False
        self._ended = False
        self._expected_frame_sequence = 0
        self._batch_sequence = 0
        self._last_sample_sequences: dict[int, int] = {}
        self._last_timestamps_ns: dict[int, int] = {}
        self._specs: tuple[StreamSpec, ...] = ()
        self._device_id = "pending"
        self._source_kind: RecordingKind = "unspecified"
        self._source_declaration: str | None = None
        self._source_verification_basis: str | None = None
        self._source_classification_basis: str | None = None
        self._software_version = "unknown"
        self._device_metadata: dict[str, object] = {}
        self._requested_settings: dict[str, tuple[object, str | None, str]] = {}
        self._effective_settings: dict[str, tuple[object, str | None, str]] = {}
        self._recording_metadata: tuple[tuple[str, str], ...] = ()
        self._session_signature: str | None = None
        self._collector_instance_id: str | None = None
        self._reconnect_reason = "Collector reconnected after transport interruption"
        self._reconnected = False
        self._collector_capabilities: tuple[str, ...] = ()
        self._send_lock = threading.Lock()
        self._frame_reader: FrameReader | None = None
        self._command_condition = threading.Condition()
        self._command_sequence = 0
        self._pending_commands: dict[int, dict[str, object]] = {}
        self._last_acknowledged_frame_sequence: int | None = None
        self._frames_received = 0
        self._duplicate_frames = 0
        self._missing_frame_count = 0
        self._duplicate_samples = 0
        self._missing_sample_count = 0
        self._invalid_frames = 0
        self._non_monotonic_timestamps = 0
        self._collector_process_restarts = 0

    @property
    def diagnostics(self) -> dict[str, object]:
        return {
            "frames_received": self._frames_received,
            "duplicate_frames": self._duplicate_frames,
            "missing_frames": self._missing_frame_count,
            "duplicate_samples": self._duplicate_samples,
            "missing_samples": self._missing_sample_count,
            "invalid_frames": self._invalid_frames,
            "non_monotonic_timestamps": self._non_monotonic_timestamps,
            "collector_process_restarts": self._collector_process_restarts,
            "collector_instance_id_current": self._collector_instance_id or "unknown",
        }

    @property
    def source(self) -> str:
        if self._device_id == "pending":
            return f"collector-listen://{self.host}:{self.port}"
        return f"collector-tcp://{self.host}:{self.port}/{self._device_id}"

    @property
    def source_kind(self) -> RecordingKind:
        return self._source_kind

    @property
    def source_declaration(self) -> str | None:
        return self._source_declaration

    @property
    def source_verification_basis(self) -> str | None:
        return self._source_verification_basis

    @property
    def source_classification_basis(self) -> str | None:
        return self._source_classification_basis

    @property
    def recording_metadata(self) -> tuple[tuple[str, str], ...]:
        return self._recording_metadata

    def _open_listener(self) -> socket.socket:
        listener = self._listener_factory(
            socket.AF_INET6 if ":" in self.host else socket.AF_INET, socket.SOCK_STREAM
        )
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((self.host, self.port))
            listener.listen(1)
            listener.settimeout(self.accept_timeout_s)
        except Exception:
            listener.close()
            raise
        self._listener = listener
        self.port = listener.getsockname()[1]
        return listener

    def start(self, requested: CaptureConfiguration) -> CaptureConfiguration:
        if self._running:
            raise RuntimeError("Collector receiver is already running")
        self._running = True
        try:
            self._open_listener()
            self._accept_session(reconnect=False, timeout_s=self.accept_timeout_s)
            settings = []
            for name in dict.fromkeys((*self._requested_settings, *self._effective_settings)):
                requested_value, requested_unit, _ = self._requested_settings.get(
                    name, (None, None, "unknown")
                )
                effective_value, effective_unit, status = self._effective_settings.get(
                    name, (None, requested_unit, "unknown")
                )
                unit = effective_unit or requested_unit
                settings.append(
                    ConfigurationSetting(name, requested_value, effective_value, unit, status)
                )
            return CaptureConfiguration(tuple(settings))
        except Exception:
            self.stop()
            raise

    def _accept_session(self, *, reconnect: bool, timeout_s: float) -> None:
        if self._listener is None:
            raise RuntimeError("Collector listener is closed")
        deadline = time.monotonic() + timeout_s
        while True:
            if self.stop_event is not None and self.stop_event.is_set():
                raise InterruptedError("Collector listener stopped while awaiting a peer")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Collector reconnect accept timed out" if reconnect else "Collector accept timed out")
            self._listener.settimeout(min(0.25, remaining))
            try:
                peer, _address = self._listener.accept()
                break
            except TimeoutError:
                continue
        self._peer = peer
        peer.settimeout(self.read_timeout_s)
        self._frame_reader = FrameReader()
        previous_instance_id = self._collector_instance_id
        try:
            hello_frame = self._frame_reader.read(peer)
            if (
                hello_frame is None
                or hello_frame.message_type != FrameType.HELLO
                or hello_frame.sequence != 0
            ):
                raise ProtocolError("expected HELLO frame sequence 0")
            data = decode_control(hello_frame.payload)
            self._accept_hello(data)
            signature_document = dict(data)
            signature_metadata = dict(data["device_metadata"])
            signature_metadata.pop("collector_instance_id", None)
            signature_document["device_metadata"] = signature_metadata
            signature = json.dumps(
                signature_document, sort_keys=True, ensure_ascii=False, separators=(",", ":")
            )
            if self._session_signature is not None and signature != self._session_signature:
                raise ProtocolError("reconnected Collector identity or stream configuration changed")
            self._session_signature = signature
            if (
                reconnect
                and previous_instance_id is not None
                and self._collector_instance_id is not None
                and previous_instance_id != self._collector_instance_id
            ):
                self._last_sample_sequences.clear()
                self._last_timestamps_ns.clear()
                self._collector_process_restarts += 1
                self._reconnect_reason = (
                    "Collector process restarted; sensor sample sequence epoch reset"
                )
            else:
                self._reconnect_reason = "Collector reconnected after transport interruption"
            self._expected_frame_sequence = 0
            self._last_acknowledged_frame_sequence = None
            self._ended = False
            if reconnect:
                self._reconnected = True
            welcome = {
                "protocol_version": 1,
                "accepted_stream_ids": [spec.stream_id for spec in self._specs],
                "max_samples_per_stream": self.max_samples_per_stream,
                "configuration_disposition": "reported_only_no_hardware_write",
            }
            if self._collector_capabilities:
                welcome["collector_capabilities"] = list(self._collector_capabilities)
            with self._send_lock:
                send_frame(peer, FrameType.WELCOME, 0, encode_control(welcome))
        except (OSError, ProtocolError, TypeError, ValueError):
            self._collector_instance_id = previous_instance_id
            try:
                send_frame(peer, FrameType.ERROR, 0, encode_control({"message": "invalid Collector HELLO"}))
            except OSError:
                pass
            peer.close()
            self._peer = None
            raise

    def _accept_hello(self, value: dict[str, object]) -> None:
        expected = {
            "protocol_version",
            "device_id",
            "software_version",
            "source_kind",
            "source_declaration",
            "source_verification_basis",
            "streams",
            "requested_configuration",
            "effective_configuration",
            "device_metadata",
        }
        if set(value) != expected or value["protocol_version"] != 1:
            raise ProtocolError("HELLO has unsupported or missing fields/version")
        self._device_id = _text(value["device_id"], "device_id", 128)
        if any(not char.isprintable() or char in "/\\" for char in self._device_id):
            raise ProtocolError("device_id contains unsupported characters")
        self._software_version = _text(value["software_version"], "software_version", 64)
        source_kind = value["source_kind"]
        if source_kind not in ("simulated", "measured", "unspecified"):
            raise ProtocolError("HELLO source_kind is invalid")
        declaration = value["source_declaration"]
        verification = value["source_verification_basis"]
        if declaration is not None:
            declaration = _text(declaration, "source_declaration", 1024)
        if verification is not None:
            verification = _text(verification, "source_verification_basis", 1024)
        if source_kind == "measured" and not (declaration and verification):
            raise ProtocolError("measured source requires a declaration and verification basis")
        self._source_kind = source_kind  # type: ignore[assignment]
        self._source_declaration = declaration
        self._source_verification_basis = verification
        self._source_classification_basis = (
            "Collector HELLO peer declaration; TCP v1 does not authenticate the peer"
        )
        self._specs = _parse_streams(value["streams"])
        self._requested_settings = _parse_config(
            value["requested_configuration"], "requested_configuration", effective=False
        )
        self._effective_settings = _parse_config(
            value["effective_configuration"], "effective_configuration", effective=True
        )
        if source_kind == "simulated" and any(
            status == "observed" and scalar is not None
            for scalar, _unit, status in self._effective_settings.values()
        ):
            raise ProtocolError("simulated source configuration cannot be marked observed")
        device_metadata = value["device_metadata"]
        if not isinstance(device_metadata, dict):
            raise ProtocolError("device_metadata must be an object")
        _reject_sensitive_tree(device_metadata, "device_metadata")
        _json_size(device_metadata, "device_metadata")
        instance_id = device_metadata.get("collector_instance_id")
        if instance_id is not None:
            self._collector_instance_id = _text(
                instance_id, "collector_instance_id", 64
            )
        else:
            self._collector_instance_id = None
        capabilities = device_metadata.get("_collector_protocol_capabilities", [])
        if (
            not isinstance(capabilities, list)
            or any(
                not isinstance(item, str)
                or item not in ("batch_ack_v1", "remote_control_v1")
                for item in capabilities
            )
            or len(capabilities) != len(set(capabilities))
        ):
            raise ProtocolError("Collector protocol capabilities are invalid")
        self._collector_capabilities = tuple(sorted(capabilities))
        self._device_metadata = {
            key: item
            for key, item in device_metadata.items()
            if key != "_collector_protocol_capabilities"
        }
        self._recording_metadata = (
            ("collector_protocol", "v1"),
            ("collector_device_id", self._device_id),
            ("collector_instance_id", self._collector_instance_id or "unknown"),
            ("collector_software_version", self._software_version),
            ("collector_peer_authenticated", "false"),
            (
                "collector_streams",
                _json_size(
                    [
                        {
                            "id": spec.stream_id,
                            "sensor": spec.sensor,
                            "axes": spec.axes,
                            "unit": spec.unit,
                            "clock_id": spec.clock_id,
                            "timestamp_unit": "ns",
                            "timestamp_kind": spec.timestamp_kind,
                            "raw_signed_mask": spec.raw_signed_mask,
                        }
                        for spec in self._specs
                    ],
                    "streams",
                ),
            ),
            ("collector_device_metadata", _json_size(self._device_metadata, "device_metadata")),
            ("collector_protocol_capabilities", ",".join(self._collector_capabilities)),
            (
                "collector_requested_configuration",
                _json_size(value["requested_configuration"], "requested_configuration"),
            ),
            (
                "collector_effective_configuration",
                _json_size(value["effective_configuration"], "effective_configuration"),
            ),
        )

    def read_batch(self, max_samples: int = 256) -> ProviderBatch | None:
        if not self._running:
            raise RuntimeError("Collector receiver has not been started")
        if isinstance(max_samples, bool) or not isinstance(max_samples, int) or max_samples <= 0:
            raise ValueError("max_samples must be positive")
        if self._reconnected:
            self._reconnected = False
            batch = ProviderBatch(
                self._batch_sequence,
                gaps=(ProviderGap("stream", self._reconnect_reason),),
            )
            self._batch_sequence += 1
            return batch
        if self._ended:
            return None
        if self._peer is None:
            raise RuntimeError("Collector receiver has no active peer")
        if self._frame_reader is None:
            raise RuntimeError("Collector frame reader is not initialized")
        while True:
            try:
                frame = self._frame_reader.read(self._peer)
            except ProtocolError:
                self._invalid_frames += 1
                raise
            if frame is None or frame.message_type != FrameType.COMMAND_RESULT:
                break
            try:
                self._receive_command_result(frame)
            except ProtocolError:
                self._invalid_frames += 1
                raise
        if frame is None:
            if self._peer is not None:
                try:
                    self._peer.close()
                finally:
                    self._peer = None
            self._frame_reader = None
            self._accept_session(reconnect=True, timeout_s=self.reconnect_wait_s)
            batch = ProviderBatch(
                self._batch_sequence,
                gaps=(ProviderGap("stream", self._reconnect_reason),),
            )
            self._batch_sequence += 1
            self._reconnected = False
            return batch
        if frame.message_type == FrameType.COMMAND_RESULT:
            self._invalid_frames += 1
            raise ProtocolError("remote command result dispatch did not advance the frame reader")
        if frame.message_type == FrameType.END:
            if frame.sequence < self._expected_frame_sequence:
                self._invalid_frames += 1
                raise ProtocolError("END frame sequence is duplicated or stale")
            try:
                end_message = decode_control(frame.payload)
            except ProtocolError:
                self._invalid_frames += 1
                raise
            if set(end_message) != {"reason"} or end_message["reason"] != "collector_stopped":
                self._invalid_frames += 1
                raise ProtocolError("END payload has unsupported or missing fields")
            gaps = ()
            if frame.sequence > self._expected_frame_sequence:
                gaps = (
                    ProviderGap(
                        "stream",
                        "Collector frame sequence discontinuity before END",
                        missing_batches=frame.sequence - self._expected_frame_sequence,
                    ),
                )
            self._ended = True
            if self._peer is not None:
                self._peer.close()
                self._peer = None
            if self._listener is not None:
                self._listener.close()
                self._listener = None
            if gaps:
                batch = ProviderBatch(self._batch_sequence, gaps=gaps)
                self._batch_sequence += 1
                return batch
            return None
        if frame.message_type == FrameType.ERROR:
            try:
                data = decode_control(frame.payload)
            except ProtocolError:
                self._invalid_frames += 1
                raise
            raise ProtocolError(
                "Collector reported error: " + str(data.get("message", "unknown error"))
            )
        if frame.message_type != FrameType.SAMPLES:
            self._invalid_frames += 1
            raise ProtocolError(f"unexpected Collector frame type {frame.message_type.name}")
        if frame.sequence < self._expected_frame_sequence:
            self._duplicate_frames += 1
            acknowledgement_allowed = frame.sequence == self._last_acknowledged_frame_sequence
            batch = ProviderBatch(
                self._batch_sequence,
                gaps=(ProviderGap("stream", "duplicate Collector frame ignored"),),
                clock_metadata=(
                    ("wire_frame_sequence", str(frame.sequence)),
                    ("wire_ack_allowed", str(acknowledgement_allowed).lower()),
                ),
            )
            self._batch_sequence += 1
            return batch
        frame_gap = None
        if frame.sequence > self._expected_frame_sequence:
            self._missing_frame_count += frame.sequence - self._expected_frame_sequence
            frame_gap = ProviderGap(
                "stream",
                "Collector frame sequence discontinuity",
                missing_batches=frame.sequence - self._expected_frame_sequence,
            )
        self._expected_frame_sequence = frame.sequence + 1
        self._frames_received += 1
        try:
            decoded = decode_samples(frame.payload, self._specs)
        except ProtocolError:
            self._invalid_frames += 1
            raise
        per_stream_limit = min(max_samples, self.max_samples_per_stream)
        if any(len(block.samples) > per_stream_limit for block in decoded.blocks):
            self._invalid_frames += 1
            raise ProtocolError("sample block exceeds the negotiated per-stream limit or caller limit")
        spec_by_id = {spec.stream_id: spec for spec in self._specs}
        physical_by_sensor: dict[str, list[tuple[int, int, tuple[float, ...]]]] = {}
        raw_samples: list[ProviderRawSample] = []
        gaps: list[ProviderGap] = [frame_gap] if frame_gap else []
        for gap in decoded.gaps:
            spec = spec_by_id.get(gap.stream_id)
            gaps.append(
                ProviderGap(
                    spec.sensor if spec else "stream",
                    gap.reason,
                    gap.timestamp_ns / 1e9 if gap.timestamp_ns is not None else None,
                    gap.timestamp_ns / 1e9 if gap.timestamp_ns is not None else None,
                )
            )
        for block in decoded.blocks:
            spec = spec_by_id[block.stream_id]
            rows = physical_by_sensor.setdefault(spec.sensor, [])
            for record in block.samples:
                previous_sequence = self._last_sample_sequences.get(spec.stream_id)
                previous_time = self._last_timestamps_ns.get(spec.stream_id)
                if previous_sequence is not None and record.sequence <= previous_sequence:
                    self._duplicate_samples += 1
                    gaps.append(
                        ProviderGap(spec.sensor, "duplicate or non-increasing sensor sequence")
                    )
                    continue
                if previous_sequence is not None and record.sequence > previous_sequence + 1:
                    self._missing_sample_count += record.sequence - previous_sequence - 1
                    gaps.append(
                        ProviderGap(
                            spec.sensor,
                            "sensor sample sequence discontinuity",
                            missing_samples=record.sequence - previous_sequence - 1,
                        )
                    )
                if previous_time is not None and record.timestamp_ns <= previous_time:
                    self._non_monotonic_timestamps += 1
                    gaps.append(
                        ProviderGap(spec.sensor, "non-monotonic or duplicate sensor timestamp")
                    )
                    self._last_sample_sequences[spec.stream_id] = record.sequence
                    continue
                self._last_sample_sequences[spec.stream_id] = record.sequence
                self._last_timestamps_ns[spec.stream_id] = record.timestamp_ns
                raw_samples.append(
                    ProviderRawSample(
                        spec.sensor,
                        record.sequence,
                        record.timestamp_ns,
                        spec.clock_id,
                        tuple(zip(spec.axes, record.raw_values, strict=True)),
                    )
                )
                if any(value is None for value in record.physical_values):
                    gaps.append(
                        ProviderGap(
                            spec.sensor,
                            "one or more physical values unavailable; raw sample retained",
                            record.timestamp_ns / 1e9,
                            record.timestamp_ns / 1e9,
                        )
                    )
                    continue
                rows.append(
                    (
                        record.sequence,
                        record.timestamp_ns,
                        tuple(float(value) for value in record.physical_values),
                    )
                )
        acc = self._sensor_axis(
            physical_by_sensor.get("acceleration", []), self._unit("acceleration")
        )
        gyro = self._sensor_axis(
            physical_by_sensor.get("angular_velocity", []), self._unit("angular_velocity")
        )
        temp_rows = physical_by_sensor.get("temperature", [])
        temperature = None
        if temp_rows:
            temperature = TemperatureBatch(
                np.asarray([row[1] / 1e9 for row in temp_rows], dtype=np.float64),
                np.asarray([row[2][0] for row in temp_rows], dtype=np.float64),
                next(spec.clock_id for spec in self._specs if spec.sensor == "temperature"),
            )
        clocks = tuple((f"stream_{spec.stream_id}_clock", spec.clock_id) for spec in self._specs)
        batch = ProviderBatch(
            self._batch_sequence,
            acceleration=acc,
            angular_velocity=gyro,
            temperature=temperature,
            gaps=tuple(gaps),
            acceleration_clock=next(
                (s.clock_id for s in self._specs if s.sensor == "acceleration"), None
            ),
            angular_velocity_clock=next(
                (s.clock_id for s in self._specs if s.sensor == "angular_velocity"), None
            ),
            clock_metadata=clocks + (
                ("wire_frame_sequence", str(frame.sequence)),
                ("wire_ack_allowed", "true"),
            ),
            raw_samples=tuple(raw_samples),
        )
        self._batch_sequence += 1
        return batch

    def _receive_command_result(self, frame) -> None:
        if "remote_control_v1" not in self._collector_capabilities:
            raise ProtocolError("Collector sent a command result without negotiating remote control")
        if frame.sequence < 0:
            raise ProtocolError("remote command result sequence is invalid")
        response = decode_control(frame.payload)
        if set(response) != {"command_id", "action", "status", "result"}:
            raise ProtocolError("remote command result has unsupported or missing fields")
        if (
            not isinstance(response["command_id"], str)
            or response["action"] not in ("start", "stop", "status", "device_info")
            or response["status"] not in ("ok", "error")
            or not isinstance(response["result"], dict)
        ):
            raise ProtocolError("remote command result is invalid")
        with self._command_condition:
            pending = self._pending_commands.get(frame.sequence)
            if pending is None or pending["command_id"] != response["command_id"]:
                raise ProtocolError("remote command result does not match a pending command")
            pending["response"] = response
            self._command_condition.notify_all()

    def send_command(self, action: str, *, timeout_s: float = 5.0) -> dict[str, object]:
        """Request one of the four non-configuration remote Collector actions."""
        if action not in ("start", "stop", "status", "device_info"):
            raise ValueError("remote action must be start, stop, status or device_info")
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("remote command timeout must be finite and positive")
        if "remote_control_v1" not in self._collector_capabilities:
            raise RuntimeError("Collector did not negotiate remote control")
        if self._peer is None:
            raise RuntimeError("Collector has no active peer")
        sequence = self._command_sequence
        self._command_sequence += 1
        command_id = uuid.uuid4().hex
        pending: dict[str, object] = {"command_id": command_id}
        with self._command_condition:
            self._pending_commands[sequence] = pending
        try:
            with self._send_lock:
                send_frame(
                    self._peer,
                    FrameType.COMMAND,
                    sequence,
                    encode_control({"command_id": command_id, "action": action}),
                )
            deadline = time.monotonic() + timeout_s
            with self._command_condition:
                while "response" not in pending:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(f"Collector remote {action} command timed out")
                    self._command_condition.wait(remaining)
                response = pending["response"]
            if response["status"] != "ok":
                raise RuntimeError(f"Collector remote {action} command was rejected")
            return response["result"]
        finally:
            with self._command_condition:
                self._pending_commands.pop(sequence, None)

    def acknowledge(self, batch: ProviderBatch) -> None:
        """Confirm a decoded frame after the caller accepted it into its capture writer."""
        if "batch_ack_v1" not in self._collector_capabilities:
            return
        frame_sequence = dict(batch.clock_metadata).get("wire_frame_sequence")
        if frame_sequence is None:
            return
        if dict(batch.clock_metadata).get("wire_ack_allowed", "true") != "true":
            return
        if self._peer is None:
            raise OSError("Collector disconnected before the batch could be acknowledged")
        with self._send_lock:
            send_frame(self._peer, FrameType.ACK, int(frame_sequence), encode_control({"status": "accepted"}))
        self._last_acknowledged_frame_sequence = int(frame_sequence)

    def _unit(self, sensor: str) -> str:
        return next((spec.unit for spec in self._specs if spec.sensor == sensor), "")

    @staticmethod
    def _sensor_axis(
        rows: list[tuple[int, int, tuple[float, ...]]], unit: str
    ) -> SensorAxis | None:
        if not rows:
            return None
        return SensorAxis(
            np.asarray([row[1] / 1e9 for row in rows], dtype=np.float64),
            *(np.asarray([row[2][index] for row in rows], dtype=np.float64) for index in range(3)),
            unit,
        )

    def stop(self) -> None:
        self._running = False
        if self._peer is not None:
            try:
                self._peer.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._peer.close()
            self._peer = None
        if self._listener is not None:
            self._listener.close()
            self._listener = None
