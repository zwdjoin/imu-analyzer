"""Bounded, versioned TCP framing shared by the standalone Collector and Analyzer."""

from __future__ import annotations

import json
import math
import socket
import struct
import zlib
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

MAGIC = b"IMUC"
VERSION = 1
MAX_FRAME_BYTES = 1_048_576
MAX_CONTROL_BYTES = 65_536
MAX_SAMPLES_PER_STREAM = 256
MAX_GAPS_PER_FRAME = 256
MAX_GAP_REASON_BYTES = 256
HEADER = struct.Struct("!4sBBHIQI")
_PAYLOAD_PREFIX = struct.Struct("!BBH")
_BLOCK_HEADER = struct.Struct("!BBH")
_SAMPLE_HEADER = struct.Struct("!QqB7x")
_AXIS_VALUE = struct.Struct("!Qd")
_GAP_HEADER = struct.Struct("!BBHQqH")


class ProtocolError(ValueError):
    """Malformed, incompatible, or oversized Collector protocol data."""


class FrameType(IntEnum):
    HELLO = 1
    WELCOME = 2
    SAMPLES = 3
    ERROR = 4
    END = 5
    ACK = 6
    COMMAND = 7
    COMMAND_RESULT = 8


@dataclass(frozen=True, slots=True)
class Frame:
    message_type: FrameType
    sequence: int
    payload: bytes


@dataclass(frozen=True, slots=True)
class StreamSpec:
    stream_id: int
    sensor: str
    axes: tuple[str, ...]
    unit: str
    clock_id: str
    raw_signed_mask: int = 0
    timestamp_kind: str = "sensor"

    def __post_init__(self) -> None:
        expected = {
            "acceleration": ("x", "y", "z"),
            "angular_velocity": ("x", "y", "z"),
            "temperature": ("value",),
        }
        if (
            not isinstance(self.stream_id, int)
            or isinstance(self.stream_id, bool)
            or not 1 <= self.stream_id <= 255
        ):
            raise ProtocolError("stream id must be an integer in [1, 255]")
        if self.sensor not in expected or self.axes != expected[self.sensor]:
            raise ProtocolError("stream sensor and axes do not match the v1 contract")
        if not self.unit.strip() or not self.clock_id.strip():
            raise ProtocolError("stream unit and source clock must be non-empty")
        if self.timestamp_kind not in ("sensor", "host_observation"):
            raise ProtocolError("timestamp_kind must be sensor or host_observation")
        if self.sensor == "temperature" and self.unit != "degC":
            raise ProtocolError("temperature stream unit must be degC")
        if (
            not isinstance(self.raw_signed_mask, int)
            or isinstance(self.raw_signed_mask, bool)
            or self.raw_signed_mask < 0
            or self.raw_signed_mask >= (1 << len(self.axes))
        ):
            raise ProtocolError("raw_signed_mask has bits outside the stream axes")


@dataclass(frozen=True, slots=True)
class SampleRecord:
    sequence: int
    timestamp_ns: int
    raw_values: tuple[int, ...]
    physical_values: tuple[float | None, ...]


@dataclass(frozen=True, slots=True)
class SampleBlock:
    stream_id: int
    samples: tuple[SampleRecord, ...]


@dataclass(frozen=True, slots=True)
class GapRecord:
    stream_id: int
    sequence: int
    timestamp_ns: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class SamplePayload:
    blocks: tuple[SampleBlock, ...]
    gaps: tuple[GapRecord, ...]


def encode_control(value: dict[str, Any]) -> bytes:
    try:
        payload = json.dumps(
            value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise ProtocolError(f"control message is not finite UTF-8 JSON: {exc}") from exc
    if len(payload) > MAX_CONTROL_BYTES:
        raise ProtocolError("control JSON exceeds 65536 bytes")
    return payload


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ProtocolError(f"non-finite JSON number {value!r} is not allowed")


def decode_control(payload: bytes) -> dict[str, object]:
    if len(payload) > MAX_CONTROL_BYTES:
        raise ProtocolError("control JSON exceeds 65536 bytes")
    try:
        value = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ProtocolError(f"invalid control JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ProtocolError("control JSON root must be an object")
    return value


def encode_frame(message_type: FrameType, sequence: int, payload: bytes = b"") -> bytes:
    try:
        kind = FrameType(message_type)
    except (ValueError, TypeError) as exc:
        raise ProtocolError("unsupported frame type") from exc
    if not isinstance(sequence, int) or isinstance(sequence, bool) or not 0 <= sequence < (1 << 64):
        raise ProtocolError("frame sequence must be an unsigned 64-bit integer")
    if not isinstance(payload, bytes) or len(payload) > MAX_FRAME_BYTES:
        raise ProtocolError(f"frame payload must be bytes no larger than {MAX_FRAME_BYTES}")
    checksum = zlib.crc32(payload) & 0xFFFFFFFF
    return HEADER.pack(MAGIC, VERSION, int(kind), 0, len(payload), sequence, checksum) + payload


def decode_frame(data: bytes) -> Frame:
    if len(data) < HEADER.size:
        raise ProtocolError("incomplete frame header")
    magic, version, message_type, flags, payload_length, sequence, checksum = HEADER.unpack_from(
        data
    )
    if magic != MAGIC:
        raise ProtocolError("invalid frame magic")
    if version != VERSION:
        raise ProtocolError(f"unsupported protocol version {version}")
    if flags != 0:
        raise ProtocolError("unsupported frame flags")
    if payload_length > MAX_FRAME_BYTES:
        raise ProtocolError(f"frame payload exceeds {MAX_FRAME_BYTES} bytes")
    if len(data) != HEADER.size + payload_length:
        raise ProtocolError("frame length does not match payload length")
    payload = data[HEADER.size :]
    if zlib.crc32(payload) & 0xFFFFFFFF != checksum:
        raise ProtocolError("frame CRC32 mismatch")
    try:
        kind = FrameType(message_type)
    except ValueError as exc:
        raise ProtocolError(f"unsupported frame type {message_type}") from exc
    return Frame(kind, sequence, payload)


def _recv_exact(
    peer: socket.socket, length: int, *, allow_initial_eof: bool = False
) -> bytes | None:
    data = bytearray()
    while len(data) < length:
        chunk = peer.recv(length - len(data))
        if not chunk:
            if not data and allow_initial_eof:
                return None
            raise ProtocolError("TCP stream ended inside a frame")
        data.extend(chunk)
    return bytes(data)


def recv_frame(peer: socket.socket) -> Frame | None:
    header = _recv_exact(peer, HEADER.size, allow_initial_eof=True)
    if header is None:
        return None
    header_fields = HEADER.unpack(header)
    magic, version, flags, payload_length = (
        header_fields[0],
        header_fields[1],
        header_fields[3],
        header_fields[4],
    )
    if magic != MAGIC:
        raise ProtocolError("invalid frame magic")
    if version != VERSION:
        raise ProtocolError(f"unsupported protocol version {version}")
    if flags != 0:
        raise ProtocolError("unsupported frame flags")
    if payload_length > MAX_FRAME_BYTES:
        raise ProtocolError(f"frame payload exceeds {MAX_FRAME_BYTES} bytes")
    payload = _recv_exact(peer, payload_length)
    assert payload is not None
    return decode_frame(header + payload)


class FrameReader:
    """Incremental bounded reader that preserves partial frames across timeouts."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self._expected_length: int | None = None

    def read(self, peer: socket.socket) -> Frame | None:
        while True:
            if self._expected_length is None and len(self._buffer) >= HEADER.size:
                header = bytes(self._buffer[: HEADER.size])
                magic, version, _kind, flags, payload_length, _sequence, _checksum = HEADER.unpack(
                    header
                )
                if magic != MAGIC:
                    raise ProtocolError("invalid frame magic")
                if version != VERSION:
                    raise ProtocolError(f"unsupported protocol version {version}")
                if flags != 0:
                    raise ProtocolError("unsupported frame flags")
                if payload_length > MAX_FRAME_BYTES:
                    raise ProtocolError(f"frame payload exceeds {MAX_FRAME_BYTES} bytes")
                self._expected_length = HEADER.size + payload_length
            if self._expected_length is not None and len(self._buffer) >= self._expected_length:
                encoded = bytes(self._buffer[: self._expected_length])
                del self._buffer[: self._expected_length]
                self._expected_length = None
                return decode_frame(encoded)
            needed = (
                HEADER.size - len(self._buffer)
                if self._expected_length is None
                else self._expected_length - len(self._buffer)
            )
            chunk = peer.recv(needed)
            if not chunk:
                if not self._buffer:
                    return None
                raise ProtocolError("TCP stream ended inside a frame")
            self._buffer.extend(chunk)


def send_frame(
    peer: socket.socket, message_type: FrameType, sequence: int, payload: bytes = b""
) -> None:
    peer.sendall(encode_frame(message_type, sequence, payload))


def _raw_word(value: int, signed: bool) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ProtocolError("raw sample must be an integer")
    if signed:
        if not -(1 << 63) <= value < (1 << 63):
            raise ProtocolError("signed raw sample does not fit 64 bits")
        return value & 0xFFFFFFFFFFFFFFFF
    if not 0 <= value < (1 << 64):
        raise ProtocolError("unsigned raw sample does not fit 64 bits")
    return value


def encode_samples(
    blocks: tuple[SampleBlock, ...], gaps: tuple[GapRecord, ...], specs: tuple[StreamSpec, ...]
) -> bytes:
    spec_by_id = {spec.stream_id: spec for spec in specs}
    if len(spec_by_id) != len(specs):
        raise ProtocolError("stream IDs must be unique")
    if len(blocks) > len(specs) or (not blocks and not gaps) or len(gaps) > MAX_GAPS_PER_FRAME:
        raise ProtocolError("sample frame requires records and at most 256 gaps")
    seen_blocks: set[int] = set()
    payload = bytearray(_PAYLOAD_PREFIX.pack(1, len(blocks), len(gaps)))
    for block in blocks:
        spec = spec_by_id.get(block.stream_id)
        if spec is None or block.stream_id in seen_blocks:
            raise ProtocolError("sample block has an unknown or duplicate stream ID")
        seen_blocks.add(block.stream_id)
        if not 1 <= len(block.samples) <= MAX_SAMPLES_PER_STREAM:
            raise ProtocolError("sample block must contain 1 to 256 samples")
        payload.extend(_BLOCK_HEADER.pack(block.stream_id, len(spec.axes), len(block.samples)))
        for sample in block.samples:
            if (
                not isinstance(sample.sequence, int)
                or isinstance(sample.sequence, bool)
                or not 0 <= sample.sequence < (1 << 64)
                or not isinstance(sample.timestamp_ns, int)
                or isinstance(sample.timestamp_ns, bool)
                or not -(1 << 63) <= sample.timestamp_ns < (1 << 63)
                or len(sample.raw_values) != len(spec.axes)
                or len(sample.physical_values) != len(spec.axes)
            ):
                raise ProtocolError("sample sequence, timestamp or axis count is invalid")
            mask = 0
            for index, value in enumerate(sample.physical_values):
                if value is not None:
                    if (
                        isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or not math.isfinite(value)
                    ):
                        raise ProtocolError("physical sample values must be finite or absent")
                    mask |= 1 << index
            payload.extend(_SAMPLE_HEADER.pack(sample.sequence, sample.timestamp_ns, mask))
            for index, (raw, physical) in enumerate(
                zip(sample.raw_values, sample.physical_values, strict=True)
            ):
                signed = bool(spec.raw_signed_mask & (1 << index))
                raw_word = _raw_word(raw, signed)
                payload.extend(
                    _AXIS_VALUE.pack(raw_word, float(physical) if physical is not None else 0.0)
                )
    for gap in gaps:
        spec_id = gap.stream_id
        if spec_id != 0 and spec_id not in spec_by_id:
            raise ProtocolError("gap references an unknown stream ID")
        if (
            not isinstance(gap.sequence, int)
            or isinstance(gap.sequence, bool)
            or not 0 <= gap.sequence < (1 << 64)
        ):
            raise ProtocolError("gap sequence must be an unsigned 64-bit integer")
        if gap.timestamp_ns is not None and (
            not isinstance(gap.timestamp_ns, int)
            or isinstance(gap.timestamp_ns, bool)
            or not -(1 << 63) <= gap.timestamp_ns < (1 << 63)
        ):
            raise ProtocolError("gap timestamp must be signed 64-bit nanoseconds")
        reason = gap.reason.encode("utf-8")
        if not reason or len(reason) > MAX_GAP_REASON_BYTES:
            raise ProtocolError("gap reason must contain 1 to 256 UTF-8 bytes")
        flags = 1 if gap.timestamp_ns is not None else 0
        payload.extend(
            _GAP_HEADER.pack(spec_id, flags, 0, gap.sequence, gap.timestamp_ns or 0, len(reason))
        )
        payload.extend(reason)
    if len(payload) > MAX_FRAME_BYTES:
        raise ProtocolError("sample payload exceeds maximum frame size")
    return bytes(payload)


def decode_samples(payload: bytes, specs: tuple[StreamSpec, ...]) -> SamplePayload:
    spec_by_id = {spec.stream_id: spec for spec in specs}
    if len(spec_by_id) != len(specs):
        raise ProtocolError("stream IDs must be unique")
    if len(payload) < _PAYLOAD_PREFIX.size:
        raise ProtocolError("incomplete sample payload prefix")
    schema, block_count, gap_count = _PAYLOAD_PREFIX.unpack_from(payload)
    if (
        schema != 1
        or block_count > len(specs)
        or gap_count > MAX_GAPS_PER_FRAME
        or (not block_count and not gap_count)
    ):
        raise ProtocolError("invalid sample payload schema or record count")
    cursor = _PAYLOAD_PREFIX.size
    blocks: list[SampleBlock] = []
    seen_blocks: set[int] = set()
    for _ in range(block_count):
        if cursor + _BLOCK_HEADER.size > len(payload):
            raise ProtocolError("incomplete sample block header")
        stream_id, axis_count, sample_count = _BLOCK_HEADER.unpack_from(payload, cursor)
        cursor += _BLOCK_HEADER.size
        spec = spec_by_id.get(stream_id)
        if spec is None or stream_id in seen_blocks or axis_count != len(spec.axes):
            raise ProtocolError("sample block stream or axis declaration is invalid")
        if not 1 <= sample_count <= MAX_SAMPLES_PER_STREAM:
            raise ProtocolError("sample block count must be 1 to 256")
        seen_blocks.add(stream_id)
        records: list[SampleRecord] = []
        for _ in range(sample_count):
            size = _SAMPLE_HEADER.size + axis_count * _AXIS_VALUE.size
            if cursor + size > len(payload):
                raise ProtocolError("incomplete sample record")
            sequence, timestamp_ns, mask = _SAMPLE_HEADER.unpack_from(payload, cursor)
            cursor += _SAMPLE_HEADER.size
            if mask >= (1 << axis_count):
                raise ProtocolError("sample validity mask has unknown axes")
            raw_values: list[int] = []
            physical_values: list[float | None] = []
            for index in range(axis_count):
                raw_word, physical = _AXIS_VALUE.unpack_from(payload, cursor)
                cursor += _AXIS_VALUE.size
                signed = bool(spec.raw_signed_mask & (1 << index))
                raw = raw_word - (1 << 64) if signed and raw_word & (1 << 63) else raw_word
                valid = bool(mask & (1 << index))
                if valid and not math.isfinite(physical):
                    raise ProtocolError("sample contains a non-finite physical value")
                raw_values.append(raw)
                physical_values.append(physical if valid else None)
            records.append(
                SampleRecord(sequence, timestamp_ns, tuple(raw_values), tuple(physical_values))
            )
        blocks.append(SampleBlock(stream_id, tuple(records)))
    gaps: list[GapRecord] = []
    for _ in range(gap_count):
        if cursor + _GAP_HEADER.size > len(payload):
            raise ProtocolError("incomplete gap header")
        stream_id, flags, reserved, sequence, timestamp_ns, reason_length = _GAP_HEADER.unpack_from(
            payload, cursor
        )
        cursor += _GAP_HEADER.size
        if stream_id != 0 and stream_id not in spec_by_id:
            raise ProtocolError("gap references an unknown stream")
        if flags & ~1 or reserved or not 1 <= reason_length <= MAX_GAP_REASON_BYTES:
            raise ProtocolError("gap flags or reason length is invalid")
        if cursor + reason_length > len(payload):
            raise ProtocolError("incomplete gap reason")
        try:
            reason = payload[cursor : cursor + reason_length].decode("utf-8")
        except UnicodeError as exc:
            raise ProtocolError("gap reason is not UTF-8") from exc
        cursor += reason_length
        gaps.append(GapRecord(stream_id, sequence, timestamp_ns if flags & 1 else None, reason))
    if cursor != len(payload):
        raise ProtocolError("sample payload contains trailing bytes")
    return SamplePayload(tuple(blocks), tuple(gaps))
