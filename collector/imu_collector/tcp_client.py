"""Versioned stdlib TCP sender for IIO batches (no configuration writes)."""

import logging
import math
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from imu_wire.protocol import (
    FrameReader,
    FrameType,
    GapRecord,
    ProtocolError,
    SampleBlock,
    SampleRecord,
    StreamSpec,
    decode_control,
    decode_samples,
    encode_control,
    encode_samples,
    recv_frame,
    send_frame,
)

from . import __version__
from .iio_buffer import IioBatch, IioSample

_LOG = logging.getLogger("imu_collector.tcp")
_SENSOR_IDS = {"acceleration": 1, "angular_velocity": 2, "temperature": 3}
_SECRET_MARKERS = ("password", "passwd", "secret", "token", "credential", "private_key")


@dataclass(frozen=True)
class CollectorWelcome:
    accepted_stream_ids: tuple[int, ...]
    max_samples_per_stream: int
    collector_capabilities: tuple[str, ...] = ()


def _stream_document(spec: StreamSpec) -> dict[str, object]:
    return {
        "id": spec.stream_id,
        "sensor": spec.sensor,
        "axes": list(spec.axes),
        "unit": spec.unit,
        "clock_id": spec.clock_id,
        "timestamp_unit": "ns",
        "timestamp_kind": spec.timestamp_kind,
        "raw_signed_mask": spec.raw_signed_mask,
    }


def _configuration(value: object, name: str) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise TypeError(f"{name} must be an array")
    result = []
    names: set[str] = set()
    for item in value:
        if (
            not isinstance(item, dict)
            or "name" not in item
            or set(item) - {"name", "value", "unit", "status"}
        ):
            raise ValueError(f"{name} entries require name and allow value, unit and status")
        key = item.get("name")
        if not isinstance(key, str) or not key.strip() or key in names:
            raise ValueError(f"{name} names must be non-empty and unique")
        if any(marker in key.casefold() for marker in _SECRET_MARKERS):
            raise ValueError(f"{name} may not contain credential-like field names")
        names.add(key)
        unit = item.get("unit")
        if unit is not None and not isinstance(unit, str):
            raise ValueError(f"{name} unit must be a string or null")
        status = item.get("status", "unknown")
        if status not in ("observed", "simulated", "unknown"):
            raise ValueError(f"{name} status must be observed, simulated or unknown")
        scalar = item.get("value")
        if scalar is not None and (
            isinstance(scalar, (dict, list, bool)) or not isinstance(scalar, (int, float, str))
        ):
            raise ValueError(f"{name} value must be a string, number or null")
        result.append({"name": key, "value": scalar, "unit": unit, "status": status})
    return result


def _reject_sensitive_names(value: object, name: str = "device_metadata") -> None:
    pending = [(value, 0)]
    while pending:
        current, depth = pending.pop()
        if depth > 32:
            raise ValueError(f"{name} nesting exceeds 32 levels")
        if isinstance(current, dict):
            for key, child in current.items():
                if not isinstance(key, str) or not key.strip() or len(key) > 128:
                    raise ValueError(
                        f"{name} keys must be non-empty strings of at most 128 characters"
                    )
                if any(marker in key.casefold() for marker in _SECRET_MARKERS):
                    raise ValueError(f"{name} may not contain credential-like field names")
                pending.append((child, depth + 1))
        elif isinstance(current, list):
            pending.extend((child, depth + 1) for child in current)


class CollectorTcpClient:
    """Connect outbound to an Analyzer listener and send framed IIO sample batches.

    The server may negotiate accepted stream IDs and a batch cap. Sampling settings
    remain declarations only; no message in this protocol can write device config.
    """

    def __init__(
        self,
        host: str,
        port: int,
        *,
        device_id: str,
        streams: tuple[StreamSpec, ...],
        source_kind: str = "unspecified",
        source_declaration: str | None = None,
        source_verification_basis: str | None = None,
        requested_configuration: list[dict[str, object]] | None = None,
        effective_configuration: list[dict[str, object]] | None = None,
        device_metadata: dict[str, Any] | None = None,
        connect_timeout_s: float = 3.0,
        socket_timeout_s: float = 3.0,
        request_acknowledgements: bool = True,
        command_handler: Callable[[str], dict[str, object]] | None = None,
        connector=socket.create_connection,
    ) -> None:
        if not isinstance(host, str) or not host.strip():
            raise ValueError("server host must not be empty")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise ValueError("server port must be between 1 and 65535")
        if (
            not isinstance(device_id, str)
            or not device_id.strip()
            or len(device_id) > 128
            or any(not char.isprintable() or char in "/\\" for char in device_id)
        ):
            raise ValueError("device_id must contain 1 to 128 characters")
        if source_kind not in ("simulated", "measured", "unspecified"):
            raise ValueError("source_kind must be simulated, measured or unspecified")
        if source_kind == "measured" and not (
            source_declaration
            and source_declaration.strip()
            and source_verification_basis
            and source_verification_basis.strip()
        ):
            raise ValueError("measured source requires a declaration and verification basis")
        if not streams or len(streams) > 3:
            raise ValueError("one to three sensor streams must be declared")
        if len({stream.stream_id for stream in streams}) != len(streams):
            raise ValueError("stream IDs must be unique")
        if len({stream.sensor for stream in streams}) != len(streams):
            raise ValueError("sensor streams must be unique")
        if not math.isfinite(connect_timeout_s) or connect_timeout_s <= 0:
            raise ValueError("connect timeout must be finite and positive")
        if not math.isfinite(socket_timeout_s) or socket_timeout_s <= 0:
            raise ValueError("socket timeout must be finite and positive")
        if not isinstance(request_acknowledgements, bool):
            raise TypeError("request_acknowledgements must be boolean")
        self.host = host
        self.port = port
        self.device_id = device_id
        self.streams = streams
        self.source_kind = source_kind
        self.source_declaration = source_declaration
        self.source_verification_basis = source_verification_basis
        self.requested_configuration = _configuration(
            requested_configuration or [], "requested_configuration"
        )
        self.effective_configuration = _configuration(
            effective_configuration or [], "effective_configuration"
        )
        if source_kind == "simulated" and any(
            item["status"] == "observed" and item["value"] is not None
            for item in self.effective_configuration
        ):
            raise ValueError("simulated source configuration cannot be marked observed")
        if not isinstance(device_metadata or {}, dict):
            raise TypeError("device_metadata must be an object")
        self.device_metadata = dict(device_metadata or {})
        if request_acknowledgements:
            capabilities = self.device_metadata.setdefault(
                "_collector_protocol_capabilities", ["batch_ack_v1"]
            )
            if not isinstance(capabilities, list) or any(not isinstance(item, str) for item in capabilities):
                raise ValueError("reserved Collector protocol capabilities metadata is malformed")
            if "batch_ack_v1" not in capabilities:
                capabilities.append("batch_ack_v1")
        if command_handler is not None:
            capabilities = self.device_metadata.setdefault(
                "_collector_protocol_capabilities", []
            )
            if not isinstance(capabilities, list) or any(not isinstance(item, str) for item in capabilities):
                raise ValueError("reserved Collector protocol capabilities metadata is malformed")
            if "remote_control_v1" not in capabilities:
                capabilities.append("remote_control_v1")
        self.request_acknowledgements = request_acknowledgements
        self.acknowledgements_enabled = False
        self.command_handler = command_handler
        _reject_sensitive_names(self.device_metadata)
        if len(encode_control(self.device_metadata)) > 32_768:
            raise ValueError("device_metadata exceeds 32768 bytes")
        self.connect_timeout_s = connect_timeout_s
        self.socket_timeout_s = socket_timeout_s
        self._connector = connector
        self._socket: socket.socket | None = None
        self._ack_reader: FrameReader | None = None
        self._frame_sequence = 0
        self.welcome: CollectorWelcome | None = None
        self._send_lock = threading.Lock()
        self._ack_condition = threading.Condition()
        self._pending_acks: dict[int, object] = {}
        self._reader_error: BaseException | None = None
        self._reader_stop = threading.Event()
        self._reader_thread: threading.Thread | None = None
        self._last_command_sequence = -1

    def connect(self) -> CollectorWelcome:
        if self._socket is not None:
            raise RuntimeError("Collector TCP client is already connected")
        peer = self._connector((self.host, self.port), self.connect_timeout_s)
        self._socket = peer
        try:
            peer.settimeout(self.socket_timeout_s)
            hello = {
                "protocol_version": 1,
                "device_id": self.device_id,
                "software_version": __version__,
                "source_kind": self.source_kind,
                "source_declaration": self.source_declaration,
                "source_verification_basis": self.source_verification_basis,
                "streams": [_stream_document(spec) for spec in self.streams],
                "requested_configuration": self.requested_configuration,
                "effective_configuration": self.effective_configuration,
                "device_metadata": self.device_metadata,
            }
            send_frame(peer, FrameType.HELLO, 0, encode_control(hello))
            response = recv_frame(peer)
            if response is None:
                raise ProtocolError("Analyzer closed connection before negotiation")
            if response.message_type == FrameType.ERROR:
                raise ProtocolError(
                    "Analyzer rejected handshake: "
                    + str(decode_control(response.payload).get("message", "unknown error"))
                )
            if response.message_type != FrameType.WELCOME or response.sequence != 0:
                raise ProtocolError("expected WELCOME frame sequence 0")
            data = decode_control(response.payload)
            base_fields = {
                "protocol_version",
                "accepted_stream_ids",
                "max_samples_per_stream",
                "configuration_disposition",
            }
            allowed_fields = base_fields | {"collector_capabilities"}
            if set(data) not in (base_fields, allowed_fields):
                raise ProtocolError("WELCOME has unsupported or missing fields")
            capabilities = data.get("collector_capabilities", [])
            if (
                not isinstance(capabilities, list)
                or any(
                    not isinstance(item, str)
                    or item not in ("batch_ack_v1", "remote_control_v1")
                    for item in capabilities
                )
                or len(capabilities) != len(set(capabilities))
            ):
                raise ProtocolError("WELCOME collector capabilities are invalid")
            ids = data["accepted_stream_ids"]
            maximum = data["max_samples_per_stream"]
            if (
                data["protocol_version"] != 1
                or not isinstance(ids, list)
                or any(not isinstance(value, int) or isinstance(value, bool) for value in ids)
                or len(ids) != len(set(ids))
                or set(ids) != {spec.stream_id for spec in self.streams}
                or not isinstance(maximum, int)
                or isinstance(maximum, bool)
                or not 1 <= maximum <= 256
                or data["configuration_disposition"] != "reported_only_no_hardware_write"
            ):
                raise ProtocolError(
                    "WELCOME negotiation is invalid or requests unsupported configuration"
                )
            self.welcome = CollectorWelcome(tuple(ids), maximum, tuple(capabilities))
            self.acknowledgements_enabled = "batch_ack_v1" in capabilities
            self._ack_reader = FrameReader()
            self._reader_error = None
            self._reader_stop.clear()
            self._last_command_sequence = -1
            if capabilities:
                self._reader_thread = threading.Thread(
                    target=self._read_loop, args=(peer,), name="imu-collector-receiver", daemon=True
                )
                self._reader_thread.start()
            _LOG.info(
                "connected to Analyzer %s:%d; device=%s", self.host, self.port, self.device_id
            )
            return self.welcome
        except Exception:
            self.close(send_end=False)
            raise

    def send_batch(self, batch: IioBatch) -> None:
        self.send_payload(self.encode_batch(batch))

    def encode_batch(self, batch: IioBatch) -> bytes:
        """Encode one bounded provider batch before enqueueing it for network send."""
        if not isinstance(batch, IioBatch):
            raise TypeError("encode_batch requires an IioBatch")
        by_sensor = {spec.sensor: spec for spec in self.streams}
        grouped: dict[int, list[IioSample]] = {spec.stream_id: [] for spec in self.streams}
        for sample in batch.samples:
            spec = by_sensor.get(sample.sensor)
            if spec is None or sample.sensor_clock != spec.clock_id:
                raise ValueError(f"IIO sample does not match declared stream {sample.sensor!r}")
            grouped[spec.stream_id].append(sample)
        blocks = []
        for spec in self.streams:
            samples = grouped[spec.stream_id]
            if not samples:
                continue
            if len(samples) > 256:
                raise ValueError("IIO batch exceeds the protocol per-stream maximum")
            records = tuple(
                SampleRecord(
                    sequence=item.sequence,
                    timestamp_ns=item.sensor_timestamp_ns,
                    raw_values=tuple(item.raw[axis] for axis in spec.axes),
                    physical_values=tuple(item.physical.get(axis) for axis in spec.axes),
                )
                for item in samples
            )
            blocks.append(SampleBlock(spec.stream_id, records))
        gaps = []
        for gap in batch.gaps:
            spec = by_sensor.get(gap.sensor)
            gaps.append(
                GapRecord(
                    spec.stream_id if spec else 0,
                    gap.sequence,
                    gap.sensor_timestamp_ns,
                    gap.reason,
                )
            )
        return encode_samples(tuple(blocks), tuple(gaps), self.streams)

    def send_payload(self, payload: bytes) -> None:
        if self._socket is None or self.welcome is None:
            raise RuntimeError("Collector TCP client is not connected")
        if not isinstance(payload, bytes):
            raise TypeError("send_payload requires encoded bytes")
        if len(payload) > 1_048_576:
            raise ValueError("IIO batch exceeds the protocol frame byte maximum")
        # The peer applies the negotiated per-stream cap; avoid sending a frame
        # that the peer is guaranteed to reject.
        for block in decode_samples(payload, self.streams).blocks:
            if len(block.samples) > self.welcome.max_samples_per_stream:
                raise ValueError("IIO batch exceeds negotiated per-stream sample limit")
        with self._send_lock:
            send_frame(self._socket, FrameType.SAMPLES, self._frame_sequence, payload)
        sequence = self._frame_sequence
        self._frame_sequence += 1
        if self.acknowledgements_enabled:
            deadline = time.monotonic() + self.socket_timeout_s
            with self._ack_condition:
                while sequence not in self._pending_acks:
                    if self._reader_error is not None:
                        raise OSError(f"Analyzer connection ended: {self._reader_error}")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Analyzer did not acknowledge the sample batch in time")
                    self._ack_condition.wait(remaining)
                acknowledgement = self._pending_acks.pop(sequence)
            if acknowledgement != {"status": "accepted"}:
                raise ProtocolError("Analyzer batch acknowledgement is invalid")

    def _read_loop(self, peer: socket.socket) -> None:
        reader = FrameReader()
        try:
            while not self._reader_stop.is_set():
                try:
                    frame = reader.read(peer)
                except TimeoutError:
                    continue
                if frame is None:
                    raise OSError("Analyzer closed the TCP session")
                if frame.message_type == FrameType.ACK and self.acknowledgements_enabled:
                    acknowledgement = decode_control(frame.payload)
                    with self._ack_condition:
                        self._pending_acks[frame.sequence] = acknowledgement
                        self._ack_condition.notify_all()
                    continue
                if frame.message_type == FrameType.COMMAND and self.command_handler is not None:
                    if frame.sequence <= self._last_command_sequence:
                        raise ProtocolError("duplicate or out-of-order remote command sequence")
                    command = decode_control(frame.payload)
                    if set(command) != {"command_id", "action"}:
                        raise ProtocolError("remote command has unsupported or missing fields")
                    command_id, action = command["command_id"], command["action"]
                    if (
                        not isinstance(command_id, str)
                        or not command_id
                        or len(command_id) > 64
                        or action not in ("start", "stop", "status", "device_info")
                    ):
                        raise ProtocolError("remote command is invalid")
                    self._last_command_sequence = frame.sequence
                    try:
                        result = self.command_handler(action)
                        response = {
                            "command_id": command_id,
                            "action": action,
                            "status": "ok",
                            "result": result,
                        }
                    except (OSError, RuntimeError, TypeError, ValueError):
                        response = {
                            "command_id": command_id,
                            "action": action,
                            "status": "error",
                            "result": {},
                        }
                    with self._send_lock:
                        send_frame(
                            peer,
                            FrameType.COMMAND_RESULT,
                            frame.sequence,
                            encode_control(response),
                        )
                    continue
                raise ProtocolError(f"unexpected Analyzer frame type {frame.message_type.name}")
        except (OSError, ProtocolError, TypeError, ValueError) as exc:
            with self._ack_condition:
                self._reader_error = exc
                self._ack_condition.notify_all()

    def close(self, *, send_end: bool = True) -> None:
        peer, self._socket = self._socket, None
        self.welcome = None
        self.acknowledgements_enabled = False
        self._ack_reader = None
        self._reader_stop.set()
        if peer is None:
            return
        if send_end:
            try:
                with self._send_lock:
                    send_frame(
                        peer,
                        FrameType.END,
                        self._frame_sequence,
                        encode_control({"reason": "collector_stopped"}),
                    )
            except OSError:
                pass
        try:
            peer.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        peer.close()
        thread, self._reader_thread = self._reader_thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close(send_end=exc_type is None)
