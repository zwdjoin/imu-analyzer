"""Five-second simulated Collector-to-Analyzer loopback soak (Python 3.11)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import tracemalloc
from pathlib import Path

from imu_analyzer.providers import CollectorFramedProvider
from imu_analyzer.streaming import capture_stream
from imu_collector.iio_buffer import IioBatch, IioSample
from imu_collector.reliable_stream import ReliableCollectorSender
from imu_collector.tcp_client import CollectorTcpClient
from imu_wire.protocol import StreamSpec


class RepeatingVirtualProvider:
    source = "virtual-iio:c4-soak"
    source_kind = "simulated"

    def __init__(self) -> None:
        self.sequence = 0
        self.started = False

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.started = False

    def read_batch(self, _maximum: int) -> IioBatch:
        index = self.sequence
        self.sequence += 1
        timestamp = 1_000_000_000 + index * 20_000_000
        return IioBatch(
            index,
            1,
            (
                IioSample(
                    "acceleration",
                    index,
                    timestamp,
                    "virtual-acc",
                    {"x": index, "y": 0, "z": 1},
                    {"x": float(index), "y": 0.0, "z": 1.0},
                    "m/s^2",
                ),
                IioSample(
                    "angular_velocity",
                    index,
                    timestamp + 1_000_000,
                    "virtual-gyro",
                    {"x": index, "y": 0, "z": 1},
                    {"x": float(index), "y": 0.0, "z": 1.0},
                    "rad/s",
                ),
                IioSample(
                    "temperature",
                    index,
                    timestamp + 2_000_000,
                    "virtual-temp",
                    {"value": index},
                    {"value": 25.0},
                    "degC",
                ),
            ),
            (),
        )


STREAMS = (
    StreamSpec(1, "acceleration", ("x", "y", "z"), "m/s^2", "virtual-acc", 7),
    StreamSpec(2, "angular_velocity", ("x", "y", "z"), "rad/s", "virtual-gyro", 7),
    StreamSpec(3, "temperature", ("value",), "degC", "virtual-temp", 1),
)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="imu-c4-soak-") as temporary:
        root = Path(temporary)
        receiver = CollectorFramedProvider(
            "127.0.0.1", 0, accept_timeout_s=3, read_timeout_s=1
        )
        capture_result: dict[str, object] = {}
        destination = root / "soak.csv"

        def receive() -> None:
            capture_result["run"] = capture_stream(
                receiver, destination, duration_s=6
            )

        capture_thread = threading.Thread(target=receive, daemon=True)
        capture_thread.start()
        deadline = time.monotonic() + 2
        while receiver._listener is None and time.monotonic() < deadline:
            time.sleep(0.005)
        if receiver._listener is None:
            raise RuntimeError("Analyzer listener failed to start")

        def make_client() -> CollectorTcpClient:
            return CollectorTcpClient(
                "127.0.0.1",
                receiver.port,
                device_id="virtual-soak",
                streams=STREAMS,
                source_kind="simulated",
                source_declaration="five second synthetic soak",
                request_acknowledgements=True,
                device_metadata={
                    "provider": "virtual-iio",
                    "collector_instance_id": "soak-run",
                },
                connect_timeout_s=1,
                socket_timeout_s=1,
            )

        sender = ReliableCollectorSender(
            make_client, make_client(), max_batches=128, max_bytes=1024 * 1024
        )
        provider = RepeatingVirtualProvider()
        provider.start()
        fds_before = (
            len(os.listdir("/proc/self/fd"))
            if os.path.isdir("/proc/self/fd")
            else None
        )
        tracemalloc.start()
        started = time.monotonic()
        sender.start()
        submitted = 0
        while time.monotonic() - started < 5:
            sender.submit(provider.read_batch(1))
            submitted += 1
            time.sleep(0.02)
        provider.stop()
        sender_status = sender.finish(timeout_s=5)
        elapsed = time.monotonic() - started
        capture_thread.join(timeout=3)
        if capture_thread.is_alive():
            receiver.stop()
            raise RuntimeError("Analyzer capture did not stop")
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        fds_after = (
            len(os.listdir("/proc/self/fd"))
            if fds_before is not None
            else None
        )
        metadata = json.loads(destination.with_suffix(".csv.json").read_text())
        diagnostics = json.loads(metadata["metadata"]["provider_diagnostics"])
        run = capture_result["run"]
        print(
            json.dumps(
                {
                    "duration_s": round(elapsed, 3),
                    "source_kind": "simulated",
                    "submitted_batches": submitted,
                    "collector_batches_sent": sender_status["batches_sent"],
                    "collector_samples_sent": sender_status["samples_sent"],
                    "receiver_batches_saved": run.batch_count,
                    "receiver_acceleration_samples": run.acceleration_samples,
                    "receiver_angular_velocity_samples": run.angular_velocity_samples,
                    "receiver_temperature_samples": run.temperature_samples,
                    "queue_peak_batches": sender_status["queue_peak_batches"],
                    "queue_limit_batches": sender_status["queue_max_batches"],
                    "queue_peak_bytes": sender_status["queue_peak_bytes"],
                    "queue_limit_bytes": sender_status["queue_max_bytes"],
                    "tracemalloc_peak_bytes": peak,
                    "tracemalloc_current_bytes": current,
                    "open_fds_before": fds_before,
                    "open_fds_after": fds_after,
                    "sender_overflow_batches": sender_status["overflow_batches"],
                    "sender_abandoned_batches": sender_status["abandoned_batches"],
                    "receiver_diagnostics": diagnostics,
                    "sender_state": sender_status["state"],
                    "capture_csv_bytes": destination.stat().st_size,
                    "source": "simulated only; no TBOX or physical IIO access",
                },
                sort_keys=True,
            )
        )
        receiver.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
