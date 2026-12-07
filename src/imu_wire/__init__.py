"""Dependency-free versioned Collector wire protocol shared with the zipapp."""

from .protocol import (
    Frame,
    FrameType,
    GapRecord,
    ProtocolError,
    SampleBlock,
    SamplePayload,
    SampleRecord,
    StreamSpec,
    decode_control,
    decode_frame,
    decode_samples,
    encode_control,
    encode_frame,
    encode_samples,
    recv_frame,
    send_frame,
)

__all__ = [
    "Frame",
    "FrameType",
    "GapRecord",
    "ProtocolError",
    "SampleBlock",
    "SamplePayload",
    "SampleRecord",
    "StreamSpec",
    "decode_control",
    "decode_frame",
    "decode_samples",
    "encode_control",
    "encode_frame",
    "encode_samples",
    "recv_frame",
    "send_frame",
]
