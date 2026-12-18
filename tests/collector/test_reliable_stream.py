"""Python 3.10-safe tests for bounded Collector delivery primitives."""

from __future__ import annotations

import os
import tracemalloc
import unittest

from imu_collector.iio_buffer import IioBatch, IioSample
from imu_collector.reliable_stream import BoundedBatchQueue, ReliableCollectorSender


def _batch(sequence: int = 0) -> IioBatch:
    return IioBatch(
        sequence,
        1,
        (
            IioSample(
                "acceleration",
                sequence,
                1_000_000_000 + sequence,
                "virtual-clock",
                {"x": 1, "y": 2, "z": 3},
                {"x": 1.0, "y": 2.0, "z": 3.0},
                "m/s^2",
            ),
        ),
        (),
    )


class BoundedBatchQueueTests(unittest.TestCase):
    def test_overflow_drops_newest_complete_batch_and_counts_samples(self) -> None:
        queue = BoundedBatchQueue(max_batches=1, max_bytes=64)
        self.assertTrue(queue.put(b"first", _batch(0)))
        self.assertFalse(queue.put(b"second", _batch(1)))
        self.assertEqual(queue.snapshot()["queue_depth_batches"], 1)
        self.assertEqual(queue.snapshot()["queue_bytes"], 5)
        self.assertEqual(queue.snapshot()["overflow_batches"], 1)
        self.assertEqual(queue.snapshot()["dropped_samples"], {"acceleration": 1})
        item = queue.get(timeout_s=0)
        self.assertEqual(item.payload, b"first")

    def test_byte_limit_and_close_reject_new_batches(self) -> None:
        queue = BoundedBatchQueue(max_batches=2, max_bytes=4)
        self.assertFalse(queue.put(b"oversized", _batch()))
        queue.close()
        self.assertFalse(queue.put(b"x", _batch()))
        self.assertTrue(queue.closed_and_empty)
        self.assertEqual(queue.snapshot()["overflow_batches"], 1)


class ReliableSenderTests(unittest.TestCase):
    class _Encoder:
        def encode_batch(self, batch: IioBatch) -> bytes:
            return f"{batch.first_scan_sequence}".encode()

    class _Client:
        def __init__(self, should_fail: bool = False) -> None:
            self.should_fail = should_fail
            self.payloads: list[bytes] = []
            self.closed = False

        def connect(self) -> None:
            if self.should_fail:
                raise OSError("simulated connection failure")

        def send_payload(self, payload: bytes) -> None:
            self.payloads.append(payload)

        def close(self, *, send_end: bool = True) -> None:
            self.closed = True

    def test_retries_connection_with_bounded_attempts_then_sends(self) -> None:
        clients = [self._Client(True), self._Client(False)]
        created: list[ReliableSenderTests._Client] = []

        def factory():
            client = clients.pop(0)
            created.append(client)
            return client

        delays: list[float] = []
        sender = ReliableCollectorSender(
            factory,
            self._Encoder(),  # type: ignore[arg-type]
            max_reconnect_attempts=1,
            reconnect_initial_s=0.1,
            reconnect_max_s=0.1,
            jitter=lambda: 0.5,
            sleep=delays.append,
        )
        sender.start()
        sender.submit(_batch())
        status = sender.finish(timeout_s=2)
        self.assertEqual(status["state"], "stopped")
        self.assertEqual(status["reconnect_attempts"], 1)
        self.assertEqual(status["reconnect_successes"], 1)
        self.assertEqual(created[1].payloads, [b"0"])
        self.assertTrue(created[0].closed)
        self.assertEqual(delays, [0.1])

    def test_exhausted_retries_report_failure_and_do_not_claim_delivery(self) -> None:
        clients: list[ReliableSenderTests._Client] = []

        def factory():
            client = self._Client(True)
            clients.append(client)
            return client

        sender = ReliableCollectorSender(
            factory,
            self._Encoder(),  # type: ignore[arg-type]
            max_reconnect_attempts=1,
            reconnect_initial_s=0.001,
            reconnect_max_s=0.001,
            jitter=lambda: 0.5,
            sleep=lambda _delay: None,
        )
        sender.start()
        sender.submit(_batch())
        status = sender.finish(timeout_s=2)
        self.assertEqual(status["state"], "failed")
        self.assertEqual(status["batches_sent"], 0)
        self.assertIn("simulated connection failure", status["last_error"])
        self.assertEqual(status["abandoned_batches"], 1)
        self.assertEqual(status["abandoned_samples"], {"acceleration": 1})
        self.assertTrue(all(client.closed for client in clients))

    def test_unlimited_reconnect_waits_with_capped_backoff_until_server_returns(self) -> None:
        clients: list[ReliableSenderTests._Client] = []
        delays: list[float] = []

        def factory():
            client = self._Client(should_fail=len(clients) < 3)
            clients.append(client)
            return client

        sender = ReliableCollectorSender(
            factory,
            self._Encoder(),  # type: ignore[arg-type]
            max_reconnect_attempts=0,
            reconnect_initial_s=0.01,
            reconnect_max_s=0.02,
            jitter=lambda: 0.5,
            sleep=delays.append,
        )
        sender.start()
        sender.submit(_batch())
        status = sender.finish(timeout_s=2)
        self.assertEqual(status["state"], "stopped")
        self.assertEqual(status["reconnect_attempts"], 3)
        self.assertEqual(status["batches_sent"], 1)
        self.assertTrue(delays)
        self.assertLessEqual(max(delays), 0.02)

    def test_sustained_load_keeps_queue_memory_bounded_and_reports_overflow(self) -> None:
        class SlowClient(self._Client):
            def connect(self) -> None:
                pass

            def send_payload(self, payload: bytes) -> None:
                import time

                time.sleep(0.001)

        class FixedEncoder:
            def encode_batch(self, batch: IioBatch) -> bytes:
                return b"x" * 128

        start_fds = len(os.listdir("/proc/self/fd")) if os.path.isdir("/proc/self/fd") else None
        clients: list[SlowClient] = []

        def factory():
            client = SlowClient()
            clients.append(client)
            return client

        sender = ReliableCollectorSender(
            factory,
            FixedEncoder(),  # type: ignore[arg-type]
            max_batches=4,
            max_bytes=512,
        )
        tracemalloc.start()
        try:
            sender.start()
            for sequence in range(2000):
                sender.submit(_batch(sequence))
            status = sender.finish(timeout_s=5)
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        end_fds = len(os.listdir("/proc/self/fd")) if start_fds is not None else None
        self.assertEqual(status["state"], "stopped")
        self.assertLessEqual(status["queue_max_batches"], 4)
        self.assertLessEqual(status["queue_max_bytes"], 512)
        self.assertLessEqual(status["queue_peak_batches"], 4)
        self.assertLessEqual(status["queue_peak_bytes"], 512)
        self.assertGreater(status["overflow_batches"], 0)
        self.assertEqual(status["batches_queued"] + status["overflow_batches"], 2000)
        self.assertEqual(status["batches_sent"], status["batches_queued"])
        self.assertLessEqual(peak, 8 * 1024 * 1024)
        if start_fds is not None:
            self.assertLessEqual(end_fds, start_fds + 1)


if __name__ == "__main__":
    unittest.main()
