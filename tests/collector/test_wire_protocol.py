from __future__ import annotations

import socket
import threading
import unittest

from imu_wire.protocol import (
    HEADER,
    FrameReader,
    FrameType,
    GapRecord,
    ProtocolError,
    SampleBlock,
    SampleRecord,
    StreamSpec,
    decode_control,
    decode_frame,
    decode_samples,
    encode_control,
    encode_frame,
    encode_samples,
    recv_frame,
)


class WireProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.acc = StreamSpec(1, "acceleration", ("x", "y", "z"), "m/s^2", "CLOCK_MONOTONIC", 7)
        self.gyro = StreamSpec(
            2, "angular_velocity", ("x", "y", "z"), "rad/s", "CLOCK_MONOTONIC", 7
        )
        self.temp = StreamSpec(3, "temperature", ("value",), "degC", "CLOCK_MONOTONIC", 1)
        self.specs = (self.acc, self.gyro, self.temp)

    def test_frame_round_trip_and_socket_fragmentation(self) -> None:
        encoded = encode_frame(FrameType.HELLO, 0, encode_control({"device_id": "fixture"}))
        decoded = decode_frame(encoded)
        self.assertEqual(decoded.message_type, FrameType.HELLO)
        self.assertEqual(decode_control(decoded.payload), {"device_id": "fixture"})
        left, right = socket.socketpair()

        def fragmented_send() -> None:
            try:
                for cursor in range(0, len(encoded), 3):
                    left.sendall(encoded[cursor : cursor + 3])
            finally:
                left.close()

        worker = threading.Thread(target=fragmented_send)
        worker.start()
        try:
            received = recv_frame(right)
        finally:
            right.close()
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(received, decoded)

    def test_clean_eof_differs_from_partial_frame_eof(self) -> None:
        left, right = socket.socketpair()
        left.close()
        try:
            self.assertIsNone(recv_frame(right))
        finally:
            right.close()
        left, right = socket.socketpair()
        left.sendall(b"IMU")
        left.close()
        try:
            with self.assertRaisesRegex(ProtocolError, "inside a frame"):
                recv_frame(right)
        finally:
            right.close()

    def test_incremental_frame_reader_preserves_partial_bytes_after_timeout(self) -> None:
        left, right = socket.socketpair()
        right.settimeout(0.02)
        encoded = encode_frame(FrameType.HELLO, 0, encode_control({"id": "fixture"}))
        reader = FrameReader()

        def delayed_tail() -> None:
            left.sendall(encoded[:7])
            threading.Event().wait(0.06)
            left.sendall(encoded[7:])

        worker = threading.Thread(target=delayed_tail)
        worker.start()
        try:
            with self.assertRaises(TimeoutError):
                reader.read(right)
            right.settimeout(1)
            self.assertEqual(reader.read(right), decode_frame(encoded))
        finally:
            left.close()
            right.close()
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())

    def test_frame_rejects_incompatible_version_crc_and_trailing_bytes(self) -> None:
        payload = b"{}"
        valid = encode_frame(FrameType.HELLO, 0, payload)
        bad_version = bytearray(valid)
        bad_version[4] = 2
        with self.assertRaisesRegex(ProtocolError, "version"):
            decode_frame(bytes(bad_version))
        bad_crc = bytearray(valid)
        bad_crc[-1] ^= 1
        with self.assertRaisesRegex(ProtocolError, "CRC32"):
            decode_frame(bytes(bad_crc))
        with self.assertRaisesRegex(ProtocolError, "length"):
            decode_frame(valid + b"x")
        too_large = HEADER.pack(b"IMUC", 1, int(FrameType.SAMPLES), 0, 1_048_577, 0, 0)
        with self.assertRaisesRegex(ProtocolError, "exceeds"):
            decode_frame(too_large)

    def test_control_json_rejects_duplicates_nonfinite_and_oversize(self) -> None:
        with self.assertRaisesRegex(ProtocolError, "duplicate"):
            decode_control(b'{"a":1,"a":2}')
        with self.assertRaisesRegex(ProtocolError, "non-finite"):
            decode_control(b'{"a":NaN}')
        with self.assertRaisesRegex(ProtocolError, "65536"):
            decode_control(b" " * 65_537)
        with self.assertRaises(ProtocolError):
            encode_control({"value": float("inf")})

    def test_binary_samples_keep_separate_stream_clocks_raw_and_validity(self) -> None:
        blocks = (
            SampleBlock(
                1,
                (
                    SampleRecord(0, 10_000_001, (-1, 2, 3), (1.25, None, 3.5)),
                    SampleRecord(1, 20_000_001, (-2, 4, 6), (2.5, 4.0, 6.0)),
                ),
            ),
            SampleBlock(2, (SampleRecord(0, 11_000_000, (11, 12, 13), (0.1, 0.2, 0.3)),)),
            SampleBlock(3, (SampleRecord(0, 13_000_000, (-4,), (-2.0,)),)),
        )
        gaps = (
            GapRecord(1, 2, None, "invalid scan sample"),
            GapRecord(0, 9, None, "missing frame"),
        )
        payload = encode_samples(blocks, gaps, self.specs)
        decoded = decode_samples(payload, self.specs)
        self.assertEqual(decoded, type(decoded)(blocks, gaps))
        self.assertEqual(decoded.blocks[0].samples[0].raw_values, (-1, 2, 3))
        self.assertIsNone(decoded.blocks[0].samples[0].physical_values[1])
        self.assertEqual(decoded.blocks[1].samples[0].timestamp_ns, 11_000_000)
        self.assertEqual(decoded.gaps[0].reason, "invalid scan sample")

    def test_binary_samples_support_gap_only_batch_and_unsigned_raw(self) -> None:
        spec = StreamSpec(1, "temperature", ("value",), "degC", "clock", 0)
        blocks = (SampleBlock(1, (SampleRecord(0, 5, ((1 << 64) - 1,), (22.0,)),)),)
        encoded = encode_samples(blocks, (), (spec,))
        self.assertEqual(
            decode_samples(encoded, (spec,)).blocks[0].samples[0].raw_values[0], (1 << 64) - 1
        )
        gap_payload = encode_samples((), (GapRecord(1, 1, 6, "no physical scale"),), (spec,))
        self.assertEqual(decode_samples(gap_payload, (spec,)).gaps[0].timestamp_ns, 6)

    def test_sample_payload_rejects_bad_sequences_masks_and_raw_ranges(self) -> None:
        with self.assertRaises(ProtocolError):
            encode_samples(
                (SampleBlock(1, (SampleRecord(-1, 0, (0, 0, 0), (1.0, 2.0, 3.0)),)),),
                (),
                self.specs,
            )
        with self.assertRaises(ProtocolError):
            encode_samples(
                (SampleBlock(1, (SampleRecord(0, 0, (1 << 63, 0, 0), (1.0, 2.0, 3.0)),)),),
                (),
                self.specs,
            )
        malformed = (
            encode_samples(
                (SampleBlock(1, (SampleRecord(0, 0, (0, 0, 0), (1.0, 2.0, 3.0)),)),), (), self.specs
            )
            + b"x"
        )
        with self.assertRaisesRegex(ProtocolError, "trailing"):
            decode_samples(malformed, self.specs)

    def test_stream_spec_rejects_invalid_temperature_unit(self) -> None:
        with self.assertRaisesRegex(ProtocolError, "degC"):
            StreamSpec(3, "temperature", ("value",), "C", "clock")


if __name__ == "__main__":
    unittest.main()
