from __future__ import annotations

import json
import socket
import threading
import time
import unittest
from pathlib import Path

from imu_collector.iio_buffer import IioBatch, IioGap, IioSample
from imu_collector.tcp_client import CollectorTcpClient

from imu_analyzer.providers import (
    CaptureConfiguration,
    CollectorFramedProvider,
    ConfigurationSetting,
)
from imu_analyzer.streaming import capture_stream
from imu_wire.protocol import (
    FrameType,
    ProtocolError,
    SampleBlock,
    SampleRecord,
    StreamSpec,
    decode_control,
    encode_control,
    encode_samples,
    recv_frame,
    send_frame,
)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _streams() -> tuple[StreamSpec, ...]:
    return (
        StreamSpec(1, "acceleration", ("x", "y", "z"), "m/s^2", "acc-clock", 7),
        StreamSpec(2, "angular_velocity", ("x", "y", "z"), "rad/s", "gyro-clock", 7),
        StreamSpec(3, "temperature", ("value",), "degC", "temp-clock", 1),
    )


def _iio_batch() -> IioBatch:
    return IioBatch(
        first_scan_sequence=0,
        scan_count=2,
        samples=(
            IioSample(
                "acceleration",
                0,
                1_000_000_000,
                "acc-clock",
                {"x": -1, "y": 2, "z": 3},
                {"x": 1.0, "y": 2.0, "z": 3.0},
                "m/s^2",
            ),
            IioSample(
                "acceleration",
                1,
                1_010_000_000,
                "acc-clock",
                {"x": -2, "y": 4, "z": 6},
                {"x": 1.5, "y": 2.5, "z": 3.5},
                "m/s^2",
            ),
            IioSample(
                "angular_velocity",
                0,
                1_005_000_000,
                "gyro-clock",
                {"x": 10, "y": 11, "z": 12},
                {"x": 0.1, "y": 0.2, "z": 0.3},
                "rad/s",
            ),
            IioSample(
                "temperature",
                0,
                1_008_000_000,
                "temp-clock",
                {"value": -5},
                {"value": 24.5},
                "degC",
            ),
        ),
        gaps=(IioGap("acceleration", 2, 1_020_000_000, "virtual invalid scan"),),
    )


def _client(port: int) -> CollectorTcpClient:
    return CollectorTcpClient(
        "127.0.0.1",
        port,
        device_id="virtual-asm330",
        streams=_streams(),
        source_kind="simulated",
        source_declaration="deterministic software fixture",
        requested_configuration=[{"name": "acc_odr_hz", "value": 104, "unit": "Hz"}],
        effective_configuration=[
            {"name": "acc_odr_hz", "value": 104, "unit": "Hz", "status": "simulated"}
        ],
        device_metadata={"driver": "virtual-iio", "bus": "fixture"},
    )


class CollectorTcpIntegrationTests(unittest.TestCase):
    def _start_provider(self, provider: CollectorFramedProvider):
        result: dict[str, object] = {}

        def start() -> None:
            try:
                result["configuration"] = provider.start(CaptureConfiguration())
            except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                result["error"] = exc

        worker = threading.Thread(target=start, daemon=True)
        worker.start()
        return worker, result

    def _wait_for_listener(self, provider: CollectorFramedProvider) -> None:
        deadline = time.monotonic() + 2
        while provider._listener is None and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertIsNotNone(provider._listener, "Collector listener did not become ready")

    def test_client_and_server_preserve_clocks_raw_values_config_and_gaps(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider("127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1)
        worker, result = self._start_provider(provider)
        client = _client(port)
        try:
            self._wait_for_listener(provider)
            client.connect()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertNotIn("error", result)
            config = result["configuration"]
            self.assertIsInstance(config, CaptureConfiguration)
            self.assertEqual(
                config.settings[0], ConfigurationSetting("acc_odr_hz", 104, 104, "Hz", "simulated")
            )
            client.send_batch(_iio_batch())
            client.close()
            batch = provider.read_batch()
            self.assertEqual(batch.sequence, 0)
            self.assertEqual(batch.acceleration.sample_count, 2)
            self.assertEqual(batch.angular_velocity.sample_count, 1)
            self.assertEqual(batch.temperature.temperature_c.tolist(), [24.5])
            self.assertEqual(batch.acceleration_clock, "acc-clock")
            self.assertEqual(batch.angular_velocity_clock, "gyro-clock")
            self.assertEqual(batch.raw_samples[0].raw_values, (("x", -1), ("y", 2), ("z", 3)))
            self.assertEqual(batch.raw_samples[0].timestamp_ns, 1_000_000_000)
            self.assertTrue(any(gap.reason == "virtual invalid scan" for gap in batch.gaps))
            self.assertIsNone(provider.read_batch())
        finally:
            client.close()
            provider.stop()
            worker.join(timeout=2)

    def test_capture_stream_reuses_csv_sidecar_and_capture_log_with_raw_trace(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider("127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1)
        output = Path(self._temp_dir.name) / "collector.csv"
        worker_result: dict[str, object] = {}

        def capture() -> None:
            try:
                worker_result["result"] = capture_stream(provider, output, max_batches=1)
            except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                worker_result["error"] = exc

        worker = threading.Thread(target=capture, daemon=True)
        worker.start()
        self._wait_for_listener(provider)
        client = _client(port)
        try:
            client.connect()
            client.send_batch(_iio_batch())
            client.close()
            worker.join(timeout=4)
            self.assertFalse(worker.is_alive())
            self.assertNotIn("error", worker_result)
            self.assertEqual(worker_result["result"].batch_count, 1)
            metadata = json.loads(output.with_suffix(".csv.json").read_text())
            self.assertEqual(metadata["recording_kind"], "simulated")
            self.assertEqual(metadata["metadata"]["collector_device_id"], "virtual-asm330")
            self.assertEqual(metadata["metadata"]["collector_peer_authenticated"], "false")
            capture_log = output.with_suffix(".csv.capture.jsonl").read_text()
            self.assertIn('"raw_samples":[', capture_log)
            self.assertIn('"timestamp_ns":1000000000', capture_log)
            self.assertIn('"raw":{"x":-1,"y":2,"z":3}', capture_log)
        finally:
            client.close()
            provider.stop()
            worker.join(timeout=2)

    def test_server_detects_missing_frame_and_rejects_duplicate_sequence(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider("127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1)
        worker, _result = self._start_provider(provider)
        client = _client(port)
        try:
            self._wait_for_listener(provider)
            client.connect()
            worker.join(timeout=2)
            client.send_batch(_iio_batch())
            batch = provider.read_batch()
            self.assertFalse(any("frame sequence" in gap.reason for gap in batch.gaps))
            # Inject frame two after frame zero to exercise discontinuity accounting.
            payload = encode_samples(
                (SampleBlock(1, (SampleRecord(2, 1_030_000_000, (1, 2, 3), (1.0, 2.0, 3.0)),)),),
                (),
                _streams(),
            )
            send_frame(client._socket, FrameType.SAMPLES, 2, payload)
            gap_batch = provider.read_batch()
            self.assertTrue(any(gap.missing_batches == 1 for gap in gap_batch.gaps))
            send_frame(client._socket, FrameType.SAMPLES, 2, payload)
            with self.assertRaisesRegex(ValueError, "duplicate or out-of-order"):
                provider.read_batch()
        finally:
            client.close()
            provider.stop()
            worker.join(timeout=2)

    def test_server_enforces_negotiated_per_stream_sample_limit(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1, max_samples_per_stream=1
        )
        worker, result = self._start_provider(provider)
        client = _client(port)
        try:
            self._wait_for_listener(provider)
            client.connect()
            worker.join(timeout=2)
            self.assertNotIn("error", result)
            payload = encode_samples(
                (
                    SampleBlock(
                        1,
                        (
                            SampleRecord(0, 1_000_000_000, (1, 2, 3), (1.0, 2.0, 3.0)),
                            SampleRecord(1, 1_010_000_000, (2, 3, 4), (2.0, 3.0, 4.0)),
                        ),
                    ),
                ),
                (),
                _streams(),
            )
            send_frame(client._socket, FrameType.SAMPLES, 0, payload)
            with self.assertRaisesRegex(ProtocolError, "negotiated per-stream limit"):
                provider.read_batch()
        finally:
            client.close()
            provider.stop()
            worker.join(timeout=2)

    def test_server_enforces_caller_per_stream_sample_limit(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1, max_samples_per_stream=2
        )
        worker, result = self._start_provider(provider)
        client = _client(port)
        try:
            self._wait_for_listener(provider)
            client.connect()
            worker.join(timeout=2)
            self.assertNotIn("error", result)
            payload = encode_samples(
                (
                    SampleBlock(
                        1,
                        (
                            SampleRecord(0, 1_000_000_000, (1, 2, 3), (1.0, 2.0, 3.0)),
                            SampleRecord(1, 1_010_000_000, (2, 3, 4), (2.0, 3.0, 4.0)),
                        ),
                    ),
                ),
                (),
                _streams(),
            )
            send_frame(client._socket, FrameType.SAMPLES, 0, payload)
            with self.assertRaisesRegex(ProtocolError, "caller limit"):
                provider.read_batch(max_samples=1)
        finally:
            client.close()
            provider.stop()
            worker.join(timeout=2)

    def test_unexpected_disconnect_is_reported_as_protocol_error(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider("127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1)
        worker, result = self._start_provider(provider)
        client = _client(port)
        try:
            self._wait_for_listener(provider)
            client.connect()
            worker.join(timeout=2)
            self.assertNotIn("error", result)
            client.close(send_end=False)
            with self.assertRaisesRegex(ProtocolError, "without an END frame"):
                provider.read_batch()
        finally:
            client.close()
            provider.stop()
            worker.join(timeout=2)

    def test_hello_rejects_measured_claim_without_verification_basis(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider("127.0.0.1", port, accept_timeout_s=3)
        worker, result = self._start_provider(provider)
        deadline = time.monotonic() + 2
        peer = None
        while peer is None and time.monotonic() < deadline:
            try:
                peer = socket.create_connection(("127.0.0.1", port), timeout=0.1)
            except ConnectionRefusedError:
                time.sleep(0.01)
        self.assertIsNotNone(peer, "Collector listener did not become ready")
        try:
            hello = {
                "protocol_version": 1,
                "device_id": "fixture",
                "software_version": "test",
                "source_kind": "measured",
                "source_declaration": "device capture",
                "source_verification_basis": None,
                "streams": [
                    {
                        "id": spec.stream_id,
                        "sensor": spec.sensor,
                        "axes": list(spec.axes),
                        "unit": spec.unit,
                        "clock_id": spec.clock_id,
                        "timestamp_unit": "ns",
                        "timestamp_kind": spec.timestamp_kind,
                        "raw_signed_mask": spec.raw_signed_mask,
                    }
                    for spec in _streams()
                ],
                "requested_configuration": [],
                "effective_configuration": [],
                "device_metadata": {},
            }
            send_frame(peer, FrameType.HELLO, 0, encode_control(hello))
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertRegex(str(result.get("error")), "verification basis")
            rejected = recv_frame(peer)
            self.assertEqual(rejected.message_type, FrameType.ERROR)
            self.assertEqual(decode_control(rejected.payload)["message"], "invalid Collector HELLO")
            self.assertIsNone(recv_frame(peer))
        finally:
            peer.close()
            provider.stop()
            worker.join(timeout=2)

    def setUp(self) -> None:
        import tempfile

        self._temp_dir = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self._temp_dir.cleanup()


if __name__ == "__main__":
    unittest.main()
