"""Python 3.10-only Collector client test; the simulated peer uses stdlib only."""

from __future__ import annotations

import contextlib
import io
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from imu_collector.cli import main
from imu_collector.iio_buffer import IioBatch, IioSample
from imu_collector.tcp_client import CollectorTcpClient

from imu_wire.protocol import (
    FrameType,
    StreamSpec,
    decode_control,
    decode_samples,
    encode_control,
    recv_frame,
    send_frame,
)


class CollectorClientStdlibTests(unittest.TestCase):
    def setUp(self) -> None:
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        self.streams = (
            StreamSpec(1, "acceleration", ("x", "y", "z"), "m/s^2", "acc-clock", 7),
            StreamSpec(2, "angular_velocity", ("x", "y", "z"), "rad/s", "gyro-clock", 7),
        )

    def tearDown(self) -> None:
        self.listener.close()

    def test_outbound_handshake_sample_frame_and_end(self) -> None:
        received: dict[str, object] = {}
        failure: list[BaseException] = []

        def peer() -> None:
            try:
                connection, _address = self.listener.accept()
                with connection:
                    hello = recv_frame(connection)
                    self.assertEqual(hello.message_type, FrameType.HELLO)
                    received["hello"] = decode_control(hello.payload)
                    send_frame(
                        connection,
                        FrameType.WELCOME,
                        0,
                        encode_control(
                            {
                                "protocol_version": 1,
                                "accepted_stream_ids": [1, 2],
                                "max_samples_per_stream": 4,
                                "configuration_disposition": "reported_only_no_hardware_write",
                            }
                        ),
                    )
                    sample_frame = recv_frame(connection)
                    received["samples"] = decode_samples(sample_frame.payload, self.streams)
                    received["end"] = recv_frame(connection)
            except Exception as exc:  # noqa: BLE001 - forward worker failures to owning test thread
                failure.append(exc)

        worker = threading.Thread(target=peer, daemon=True)
        worker.start()
        client = CollectorTcpClient(
            "127.0.0.1",
            self.port,
            device_id="fixture",
            streams=self.streams,
            source_kind="simulated",
            source_declaration="stdlib fixture",
            requested_configuration=[{"name": "odr", "value": 104, "unit": "Hz"}],
            effective_configuration=[
                {"name": "odr", "value": 104, "unit": "Hz", "status": "simulated"}
            ],
        )
        try:
            client.connect()
            client.send_batch(
                IioBatch(
                    first_scan_sequence=0,
                    scan_count=1,
                    samples=(
                        IioSample(
                            "acceleration",
                            7,
                            2_000_000_000,
                            "acc-clock",
                            {"x": -1, "y": 2, "z": 3},
                            {"x": 1.0, "y": 2.0, "z": 3.0},
                            "m/s^2",
                        ),
                    ),
                    gaps=(),
                )
            )
        finally:
            client.close()
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failure, [])
        hello = received["hello"]
        self.assertEqual(hello["source_kind"], "simulated")
        self.assertEqual(hello["requested_configuration"][0]["status"], "unknown")
        samples = received["samples"]
        self.assertEqual(samples.blocks[0].stream_id, 1)
        self.assertEqual(samples.blocks[0].samples[0].timestamp_ns, 2_000_000_000)
        self.assertEqual(samples.blocks[0].samples[0].raw_values, (-1, 2, 3))
        self.assertEqual(received["end"].message_type, FrameType.END)

    def test_credential_like_nested_metadata_is_rejected_before_connect(self) -> None:
        with self.assertRaisesRegex(ValueError, "credential-like"):
            CollectorTcpClient(
                "127.0.0.1",
                self.port,
                device_id="fixture",
                streams=self.streams,
                device_metadata={"identity": {"access_token": "must-not-be-logged"}},
            )

    def test_stream_cli_sends_simulated_sysfs_samples_with_host_observation_clock(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        root = base / "sys" / "bus" / "iio" / "devices"
        root.mkdir(parents=True)
        devices = {}
        for index, sensor, prefix, frequency in (
            (8, "acceleration", "in_accel", "104"),
            (12, "angular_velocity", "in_anglvel", "104"),
        ):
            device = root / f"iio:device{index}"
            device.mkdir()
            (device / "name").write_text(f"virtual-{sensor}", encoding="ascii")
            (device / f"{prefix}_scale").write_text("0.5", encoding="ascii")
            (device / f"{prefix}_offset").write_text("0", encoding="ascii")
            (device / f"{prefix}_sampling_frequency").write_text(frequency, encoding="ascii")
            for axis, raw in zip("xyz", (-2, 3, 4)):
                (device / f"{prefix}_{axis}_raw").write_text(str(raw), encoding="ascii")
            devices[sensor] = str(device)
        config_path = base / "stream.json"
        config_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "sysfs_root": str(root),
                    "poll_interval_s": 0.001,
                    "duration_s": 1,
                    "max_samples_per_sensor": 3,
                    "primary_device_paths": devices,
                    "server_host": "127.0.0.1",
                    "server_port": self.port,
                    "device_id": "virtual-sysfs",
                    "source_kind": "simulated",
                }
            ),
            encoding="utf-8",
        )
        received = {"samples": []}
        failure: list[BaseException] = []

        def analyzer() -> None:
            try:
                connection, _address = self.listener.accept()
                with connection:
                    hello = recv_frame(connection)
                    declaration = decode_control(hello.payload)
                    received["hello"] = declaration
                    negotiated = tuple(
                        StreamSpec(
                            item["id"], item["sensor"], tuple(item["axes"]), item["unit"],
                            item["clock_id"], item["raw_signed_mask"], item["timestamp_kind"],
                        )
                        for item in declaration["streams"]
                    )
                    send_frame(
                        connection,
                        FrameType.WELCOME,
                        0,
                        encode_control(
                            {
                                "protocol_version": 1,
                                "accepted_stream_ids": [spec.stream_id for spec in negotiated],
                                "max_samples_per_stream": 16,
                                "configuration_disposition": "reported_only_no_hardware_write",
                            }
                        ),
                    )
                    while True:
                        frame = recv_frame(connection)
                        if frame.message_type == FrameType.END:
                            received["end"] = frame
                            break
                        received["samples"].append(decode_samples(frame.payload, negotiated))
            except Exception as exc:  # noqa: BLE001 - forward worker failures to owning test thread
                failure.append(exc)

        worker = threading.Thread(target=analyzer, daemon=True)
        worker.start()
        with contextlib.redirect_stdout(io.StringIO()):
            status = main(["stream", "--config", str(config_path)])
        worker.join(timeout=2)
        self.assertEqual(status, 0)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failure, [])
        hello = received["hello"]
        self.assertEqual(hello["source_kind"], "simulated")
        self.assertEqual(hello["device_metadata"]["collector_build_commit"], "source-tree")
        self.assertTrue(
            all(item["timestamp_kind"] == "host_observation" for item in hello["streams"])
        )
        self.assertGreaterEqual(len(received["samples"]), 1)
        first_sample = received["samples"][0].blocks[0].samples[0]
        self.assertEqual(first_sample.raw_values, (-2, 3, 4))
        self.assertEqual(received["end"].message_type, FrameType.END)


if __name__ == "__main__":
    unittest.main()
