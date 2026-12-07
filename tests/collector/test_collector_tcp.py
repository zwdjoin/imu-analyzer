from __future__ import annotations

import io
import json
import socket
import struct
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from imu_collector.iio_buffer import (
    IioBatch,
    IioBufferProvider,
    IioGap,
    IioSample,
    IioScanLayout,
)
from imu_collector.reliable_stream import (
    CollectorRuntimeControl,
    ReliableCollectorSender,
    run_iio_provider_to_tcp,
)
from imu_collector.tcp_client import CollectorTcpClient

from imu_analyzer.providers import (
    CaptureConfiguration,
    CollectorFramedProvider,
    ConfigurationSetting,
)
from imu_analyzer.streaming import CaptureInterruptedError, StreamingCsvWriter, capture_stream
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
        request_acknowledgements=False,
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

    def test_host_write_failure_does_not_ack_batch_and_records_interrupted_capture(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=0.2
        )
        output = Path(self._temp_dir.name) / "disk-full.csv"
        capture_result: dict[str, object] = {}

        def capture() -> None:
            try:
                capture_result["result"] = capture_stream(provider, output, max_batches=1)
            except CaptureInterruptedError as exc:
                capture_result["error"] = exc

        capture_thread = threading.Thread(target=capture, daemon=True)

        def client_factory() -> CollectorTcpClient:
            return CollectorTcpClient(
                "127.0.0.1", port, device_id="virtual-asm330", streams=_streams(),
                source_kind="simulated", source_declaration="disk-failure fixture",
                request_acknowledgements=True, connect_timeout_s=0.2, socket_timeout_s=0.3,
            )

        sender = ReliableCollectorSender(
            client_factory, client_factory(), max_reconnect_attempts=1,
            reconnect_initial_s=0.001, reconnect_max_s=0.001,
        )
        capture_thread.start()
        self._wait_for_listener(provider)
        try:
            with patch.object(StreamingCsvWriter, "flush", side_effect=OSError("simulated disk full")):
                sender.start()
                self.assertTrue(sender.submit(_iio_batch()))
                status = sender.finish(timeout_s=2)
            capture_thread.join(timeout=3)
            self.assertFalse(capture_thread.is_alive())
            self.assertIsInstance(capture_result.get("error"), CaptureInterruptedError)
            self.assertEqual(status["batches_sent"], 0)
            self.assertEqual(status["abandoned_batches"], 1)
            sidecar = json.loads(output.with_suffix(".csv.json").read_text())
            self.assertEqual(sidecar["metadata"]["capture_status"], "interrupted")
            self.assertIn("simulated disk full", sidecar["metadata"]["capture_error"])
        finally:
            provider.stop()
            capture_thread.join(timeout=2)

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
            duplicate_batch = provider.read_batch()
            self.assertTrue(any("duplicate Collector frame" in gap.reason for gap in duplicate_batch.gaps))
            self.assertEqual(provider.diagnostics["duplicate_frames"], 1)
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
            self.assertEqual(provider.diagnostics["invalid_frames"], 1)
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
            self.assertEqual(provider.diagnostics["invalid_frames"], 1)
        finally:
            client.close()
            provider.stop()
            worker.join(timeout=2)

    def test_invalid_end_control_and_unexpected_frame_increment_invalid_counter(self) -> None:
        invalid_frames = (
            (FrameType.END, encode_control({"reason": "unsupported"})),
            (FrameType.ACK, b""),
        )
        for message_type, payload in invalid_frames:
            with self.subTest(message_type=message_type.name):
                port = _free_port()
                provider = CollectorFramedProvider(
                    "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1
                )
                worker, result = self._start_provider(provider)
                client = _client(port)
                try:
                    self._wait_for_listener(provider)
                    client.connect()
                    worker.join(timeout=2)
                    self.assertNotIn("error", result)
                    send_frame(client._socket, message_type, 0, payload)
                    with self.assertRaises(ProtocolError):
                        provider.read_batch()
                    self.assertEqual(provider.diagnostics["invalid_frames"], 1)
                finally:
                    client.close(send_end=False)
                    provider.stop()
                    worker.join(timeout=2)

    def test_unexpected_disconnect_waits_a_bounded_time_for_reconnect(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1, reconnect_wait_s=0.05
        )
        worker, result = self._start_provider(provider)
        client = _client(port)
        try:
            self._wait_for_listener(provider)
            client.connect()
            worker.join(timeout=2)
            self.assertNotIn("error", result)
            client.close(send_end=False)
            with self.assertRaisesRegex(TimeoutError, "reconnect accept timed out"):
                provider.read_batch()
        finally:
            client.close()
            provider.stop()
            worker.join(timeout=2)

    def test_receiver_accepts_same_collector_after_disconnect(self) -> None:
        port = _free_port()
        provider = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1, reconnect_wait_s=2
        )
        worker, result = self._start_provider(provider)
        first = _client(port)
        second = _client(port)
        reconnect_result: dict[str, object] = {}
        try:
            self._wait_for_listener(provider)
            first.connect()
            worker.join(timeout=2)
            self.assertNotIn("error", result)
            first.send_batch(_iio_batch())
            received = provider.read_batch()
            self.assertEqual(len(received.raw_samples), 4)
            first.close(send_end=False)

            def wait_for_reconnect() -> None:
                try:
                    reconnect_result["batch"] = provider.read_batch()
                except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
                    reconnect_result["error"] = exc

            reconnect_worker = threading.Thread(target=wait_for_reconnect, daemon=True)
            reconnect_worker.start()
            deadline = time.monotonic() + 1
            while provider._peer is not None and time.monotonic() < deadline:
                time.sleep(0.005)
            second.connect()
            reconnect_worker.join(timeout=2)
            self.assertFalse(reconnect_worker.is_alive())
            self.assertNotIn("error", reconnect_result)
            self.assertTrue(any("reconnected after transport interruption" in gap.reason for gap in reconnect_result["batch"].gaps))
            second.send_batch(
                IioBatch(
                    2,
                    1,
                    (
                        IioSample("acceleration", 2, 1_020_000_000, "acc-clock", {"x": 1, "y": 2, "z": 3}, {"x": 1.0, "y": 2.0, "z": 3.0}, "m/s^2"),
                        IioSample("angular_velocity", 1, 1_015_000_000, "gyro-clock", {"x": 1, "y": 2, "z": 3}, {"x": 0.1, "y": 0.2, "z": 0.3}, "rad/s"),
                        IioSample("temperature", 1, 1_018_000_000, "temp-clock", {"value": -4}, {"value": 24.6}, "degC"),
                    ),
                    (),
                )
            )
            resumed = provider.read_batch()
            self.assertEqual(len(resumed.raw_samples), 3)
            self.assertEqual(resumed.raw_samples[0].sequence, 2)
            second.close()
            self.assertIsNone(provider.read_batch())
        finally:
            first.close()
            second.close()
            provider.stop()
            worker.join(timeout=2)

    def test_virtual_iio_buffer_flows_through_reliable_sender_into_analyzer(self) -> None:
        layout = IioScanLayout.from_scan_elements(
            {
                "in_accel_x": {"en": 1, "index": 0, "type": "le:s16/16>>0"},
                "in_accel_y": {"en": 1, "index": 1, "type": "le:s16/16>>0"},
                "in_accel_z": {"en": 1, "index": 2, "type": "le:s16/16>>0"},
                "in_anglvel_x": {"en": 1, "index": 3, "type": "le:s16/16>>0"},
                "in_anglvel_y": {"en": 1, "index": 4, "type": "le:s16/16>>0"},
                "in_anglvel_z": {"en": 1, "index": 5, "type": "le:s16/16>>0"},
                "in_temp": {"en": 1, "index": 6, "type": "le:s16/16>>0"},
                "in_timestamp": {"en": 1, "index": 7, "type": "le:u64/64>>0"},
            },
            timestamp_unit="ns",
            clock_id="virtual:CLOCK_MONOTONIC",
            scale_offset={
                **{f"in_accel_{axis}": (0.01, 0.0) for axis in "xyz"},
                **{f"in_anglvel_{axis}": (0.001, 0.0) for axis in "xyz"},
                "in_temp": (0.1, 25.0),
            },
            units={
                **{f"in_accel_{axis}": "m/s^2" for axis in "xyz"},
                **{f"in_anglvel_{axis}": "rad/s" for axis in "xyz"},
                "in_temp": "degC",
            },
        )
        scans = bytearray()
        for timestamp in (1_000_000_000, 1_010_000_000):
            frame = bytearray(layout.frame_size)
            struct.pack_into("<7h", frame, 0, 100, -200, 300, 10, 20, -30, 250)
            struct.pack_into("<Q", frame, 16, timestamp)
            scans.extend(frame)
        virtual_provider = IioBufferProvider(
            io.BytesIO(bytes(scans)), layout, source="virtual-iio:c4-fixture", frames_per_batch=2
        )
        port = _free_port()
        receiver = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=1
        )
        capture_result: dict[str, object] = {}
        output = Path(self._temp_dir.name) / "virtual-iio-c4.csv"

        def capture() -> None:
            try:
                capture_result["result"] = capture_stream(receiver, output, max_batches=1)
            except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
                capture_result["error"] = exc

        capture_thread = threading.Thread(target=capture, daemon=True)
        capture_thread.start()
        self._wait_for_listener(receiver)
        virtual_streams = tuple(
            StreamSpec(spec.stream_id, spec.sensor, spec.axes, spec.unit,
                       "virtual:CLOCK_MONOTONIC", spec.raw_signed_mask)
            for spec in _streams()
        )

        def client_factory() -> CollectorTcpClient:
            return CollectorTcpClient(
                "127.0.0.1", port, device_id="virtual-asm330", streams=virtual_streams,
                source_kind="simulated", source_declaration="deterministic software fixture",
                request_acknowledgements=True,
                effective_configuration=[
                    {"name": "acc_odr_hz", "value": 104, "unit": "Hz", "status": "simulated"}
                ],
            )

        sender = ReliableCollectorSender(client_factory, client_factory())
        try:
            status = run_iio_provider_to_tcp(
                virtual_provider, sender, duration_s=1, poll_interval_s=0.001
            )
            capture_thread.join(timeout=3)
            self.assertFalse(capture_thread.is_alive())
            self.assertNotIn("error", capture_result)
            self.assertEqual(status["source_kind"], "simulated")
            self.assertEqual(status["batches_sent"], 1)
            self.assertEqual(status["samples_sent"], {
                "acceleration": 2, "angular_velocity": 2, "temperature": 2
            })
            self.assertEqual(capture_result["result"].batch_count, 1)
            self.assertEqual(capture_result["result"].acceleration_samples, 2)
            self.assertEqual(capture_result["result"].angular_velocity_samples, 2)
            sidecar = json.loads(output.with_suffix(".csv.json").read_text())
            self.assertEqual(sidecar["recording_kind"], "simulated")
            self.assertEqual(sidecar["metadata"]["collector_protocol_capabilities"], "batch_ack_v1")
            diagnostics = json.loads(sidecar["metadata"]["provider_diagnostics"])
            self.assertEqual(diagnostics["frames_received"], 1)
            self.assertEqual(diagnostics["missing_frames"], 0)
            capture_log = output.with_suffix(".csv.capture.jsonl").read_text()
            self.assertIn('"timestamp_ns":1000000000', capture_log)
            self.assertIn('"clock":"virtual:CLOCK_MONOTONIC"', capture_log)
        finally:
            receiver.stop()
            capture_thread.join(timeout=2)

    def test_sender_recovers_after_analyzer_server_restart(self) -> None:
        port = _free_port()
        first_receiver = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=0.2
        )
        second_receiver = None
        first_output = Path(self._temp_dir.name) / "before-restart.csv"
        second_output = Path(self._temp_dir.name) / "after-restart.csv"
        first_result: dict[str, object] = {}
        second_result: dict[str, object] = {}

        def capture(provider, destination, result) -> None:
            try:
                result["capture"] = capture_stream(provider, destination, max_batches=1)
            except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
                result["error"] = exc

        first_thread = threading.Thread(
            target=capture, args=(first_receiver, first_output, first_result), daemon=True
        )
        first_thread.start()
        self._wait_for_listener(first_receiver)

        def client_factory() -> CollectorTcpClient:
            return CollectorTcpClient(
                "127.0.0.1", port, device_id="virtual-asm330", streams=_streams(),
                source_kind="simulated", source_declaration="server-restart test fixture",
                request_acknowledgements=True, connect_timeout_s=0.1, socket_timeout_s=0.2,
            )

        sender = ReliableCollectorSender(
            client_factory,
            client_factory(),
            reconnect_initial_s=0.05,
            reconnect_max_s=0.1,
            jitter=lambda: 0.5,
        )
        second_batch = IioBatch(
            2,
            1,
            (
                IioSample("acceleration", 2, 1_020_000_000, "acc-clock", {"x": 2, "y": 3, "z": 4}, {"x": 2.0, "y": 3.0, "z": 4.0}, "m/s^2"),
                IioSample("angular_velocity", 1, 1_015_000_000, "gyro-clock", {"x": 2, "y": 3, "z": 4}, {"x": 0.2, "y": 0.3, "z": 0.4}, "rad/s"),
            ),
            (),
        )
        sender.start()
        try:
            self.assertTrue(sender.submit(_iio_batch()))
            first_thread.join(timeout=3)
            self.assertFalse(first_thread.is_alive())
            self.assertNotIn("error", first_result)
            first_receiver.stop()

            second_receiver = CollectorFramedProvider(
                "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=0.2
            )
            second_thread = threading.Thread(
                target=capture, args=(second_receiver, second_output, second_result), daemon=True
            )
            second_thread.start()
            self._wait_for_listener(second_receiver)
            self.assertTrue(sender.submit(second_batch))
            second_thread.join(timeout=3)
            self.assertFalse(second_thread.is_alive())
            self.assertNotIn("error", second_result)
            status = sender.finish(timeout_s=3)
            self.assertEqual(status["state"], "stopped")
            self.assertEqual(status["batches_sent"], 2)
            self.assertGreaterEqual(status["reconnect_attempts"], 1)
            self.assertGreaterEqual(status["reconnect_successes"], 1)
            self.assertTrue(first_output.exists())
            self.assertTrue(second_output.exists())
            self.assertEqual(first_result["capture"].acceleration_samples, 2)
            self.assertEqual(second_result["capture"].acceleration_samples, 1)
        finally:
            first_receiver.stop()
            if second_receiver is not None:
                second_receiver.stop()
            sender.finish(timeout_s=3)
            first_thread.join(timeout=2)

    def test_collector_process_restart_resets_sensor_sequence_epoch_with_gap(self) -> None:
        port = _free_port()
        receiver = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, reconnect_wait_s=3, read_timeout_s=0.2
        )
        destination = Path(self._temp_dir.name) / "collector-process-restart.csv"
        result: dict[str, object] = {}

        def capture() -> None:
            try:
                result["capture"] = capture_stream(receiver, destination, max_batches=3)
            except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
                result["error"] = exc

        def make_client(instance_id: str) -> CollectorTcpClient:
            return CollectorTcpClient(
                "127.0.0.1", port, device_id="virtual-asm330", streams=_streams(),
                source_kind="simulated", source_declaration="process restart fixture",
                request_acknowledgements=True,
                device_metadata={"provider": "virtual-iio", "collector_instance_id": instance_id},
                connect_timeout_s=1, socket_timeout_s=1,
            )

        capture_thread = threading.Thread(target=capture, daemon=True)
        capture_thread.start()
        self._wait_for_listener(receiver)
        first = make_client("process-epoch-one")
        second = make_client("process-epoch-two")
        restarted_batch = IioBatch(
            0,
            1,
            (
                IioSample("acceleration", 0, 1_020_000_000, "acc-clock", {"x": 1, "y": 2, "z": 3}, {"x": 1.0, "y": 2.0, "z": 3.0}, "m/s^2"),
                IioSample("angular_velocity", 0, 1_020_000_000, "gyro-clock", {"x": 1, "y": 2, "z": 3}, {"x": 0.1, "y": 0.2, "z": 0.3}, "rad/s"),
                IioSample("temperature", 0, 1_020_000_000, "temp-clock", {"value": 1}, {"value": 25.0}, "degC"),
            ),
            (),
        )
        try:
            first.connect()
            first.send_batch(_iio_batch())
            first.close(send_end=False)
            second.connect()
            second.send_batch(restarted_batch)
            second.close(send_end=False)
            capture_thread.join(timeout=4)
            self.assertFalse(capture_thread.is_alive())
            self.assertNotIn("error", result)
            self.assertEqual(result["capture"].batch_count, 3)
            self.assertEqual(result["capture"].acceleration_samples, 3)
            self.assertEqual(receiver.diagnostics["collector_process_restarts"], 1)
            sidecar = json.loads(destination.with_suffix(".csv.json").read_text())
            diagnostics = json.loads(sidecar["metadata"]["provider_diagnostics"])
            self.assertEqual(diagnostics["collector_instance_id_current"], "process-epoch-two")
            self.assertEqual(diagnostics["collector_process_restarts"], 1)
            capture_log = destination.with_suffix(".csv.capture.jsonl").read_text()
            self.assertIn("sensor sample sequence epoch reset", capture_log)
        finally:
            first.close(send_end=False)
            second.close(send_end=False)
            receiver.stop()
            capture_thread.join(timeout=2)

    def test_remote_control_only_exposes_lifecycle_status_and_device_info(self) -> None:
        port = _free_port()
        receiver = CollectorFramedProvider(
            "127.0.0.1", port, accept_timeout_s=3, read_timeout_s=0.2
        )
        output = Path(self._temp_dir.name) / "remote-control.csv"
        capture_result: dict[str, object] = {}

        def capture() -> None:
            try:
                capture_result["capture"] = capture_stream(receiver, output, max_batches=2)
            except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
                capture_result["error"] = exc

        capture_thread = threading.Thread(target=capture, daemon=True)
        capture_thread.start()
        self._wait_for_listener(receiver)
        control = CollectorRuntimeControl(
            {"device_id": "virtual-asm330", "provider": "simulated"}
        )

        def client_factory() -> CollectorTcpClient:
            return CollectorTcpClient(
                "127.0.0.1", port, device_id="virtual-asm330", streams=_streams(),
                source_kind="simulated", source_declaration="remote-control fixture",
                request_acknowledgements=True, command_handler=control.handle,
                connect_timeout_s=1, socket_timeout_s=1,
            )

        sender = ReliableCollectorSender(client_factory, client_factory())
        try:
            sender.start()
            sender.submit(_iio_batch())
            deadline = time.monotonic() + 2
            while "remote_control_v1" not in receiver._collector_capabilities and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertIn("remote_control_v1", receiver._collector_capabilities)
            self.assertEqual(receiver.send_command("status", timeout_s=2)["capture_state"], "running")
            info = receiver.send_command("device_info", timeout_s=2)
            self.assertEqual(info, {"device_id": "virtual-asm330", "provider": "simulated"})
            stopped = receiver.send_command("stop", timeout_s=2)
            self.assertEqual(stopped["capture_state"], "stopped")
            self.assertFalse(control.active)
            with self.assertRaisesRegex(ValueError, "remote action"):
                receiver.send_command("configure", timeout_s=1)
            started = receiver.send_command("start", timeout_s=2)
            self.assertEqual(started["capture_state"], "running")
            self.assertTrue(control.active)
            sender.submit(
                IioBatch(
                    2,
                    1,
                    (
                        IioSample("acceleration", 2, 1_020_000_000, "acc-clock", {"x": 2, "y": 3, "z": 4}, {"x": 2.0, "y": 3.0, "z": 4.0}, "m/s^2"),
                        IioSample("angular_velocity", 1, 1_015_000_000, "gyro-clock", {"x": 2, "y": 3, "z": 4}, {"x": 0.2, "y": 0.3, "z": 0.4}, "rad/s"),
                    ),
                    (),
                )
            )
            capture_thread.join(timeout=3)
            self.assertFalse(capture_thread.is_alive())
            self.assertEqual(capture_result["capture"].batch_count, 2)
            self.assertEqual(sender.finish(timeout_s=2)["batches_sent"], 2)
        finally:
            receiver.stop()
            sender.finish(timeout_s=2)
            capture_thread.join(timeout=2)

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
