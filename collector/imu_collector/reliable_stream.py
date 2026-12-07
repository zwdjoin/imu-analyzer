"""Bounded asynchronous TCP send queue with finite reconnect backoff."""

from __future__ import annotations

import logging
import math
import random
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from imu_wire.protocol import ProtocolError

from .iio_buffer import IioBatch, IioBufferProvider
from .tcp_client import CollectorTcpClient

_LOG = logging.getLogger("imu_collector.transport")


@dataclass(frozen=True)
class _QueuedFrame:
    payload: bytes
    sample_counts: tuple[tuple[str, int], ...]
    gap_count: int


class BoundedBatchQueue:
    """A FIFO limited by both frame count and encoded payload bytes.

    Overflow drops the newest complete batch. It never mutates or fabricates a
    sample; monotonically increasing sensor sequences let the receiver expose
    the missing range when later batches arrive.
    """

    def __init__(self, max_batches: int, max_bytes: int) -> None:
        if isinstance(max_batches, bool) or not isinstance(max_batches, int) or max_batches < 1:
            raise ValueError("max_batches must be a positive integer")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
            raise ValueError("max_bytes must be a positive integer")
        self.max_batches = max_batches
        self.max_bytes = max_bytes
        self._items: deque[_QueuedFrame] = deque()
        self._bytes = 0
        self._closed = False
        self._condition = threading.Condition()
        self.peak_batches = 0
        self.peak_bytes = 0
        self.overflow_batches = 0
        self.dropped_bytes = 0
        self.dropped_samples: dict[str, int] = {}
        self.dropped_gaps = 0
        self.abandoned_batches = 0
        self.abandoned_bytes = 0
        self.abandoned_samples: dict[str, int] = {}
        self.abandoned_gaps = 0

    @staticmethod
    def _count_samples(target: dict[str, int], item: _QueuedFrame) -> None:
        for sensor, count in item.sample_counts:
            target[sensor] = target.get(sensor, 0) + count

    def _record_abandoned(self, item: _QueuedFrame) -> None:
        self.abandoned_batches += 1
        self.abandoned_bytes += len(item.payload)
        self.abandoned_gaps += item.gap_count
        self._count_samples(self.abandoned_samples, item)

    def abandon(self, active: _QueuedFrame | None = None) -> None:
        """Count all unsent data when transport is stopped or irrecoverable."""
        with self._condition:
            if active is not None:
                self._record_abandoned(active)
            while self._items:
                item = self._items.popleft()
                self._bytes -= len(item.payload)
                self._record_abandoned(item)

    def put(self, payload: bytes, batch: IioBatch) -> bool:
        if not isinstance(payload, bytes) or not isinstance(batch, IioBatch):
            raise TypeError("queue accepts encoded IioBatch payloads")
        counts: dict[str, int] = {}
        for sample in batch.samples:
            counts[sample.sensor] = counts.get(sample.sensor, 0) + 1
        item = _QueuedFrame(payload, tuple(sorted(counts.items())), len(batch.gaps))
        with self._condition:
            if self._closed:
                return False
            if len(self._items) >= self.max_batches or self._bytes + len(payload) > self.max_bytes:
                self.overflow_batches += 1
                self.dropped_bytes += len(payload)
                self.dropped_gaps += item.gap_count
                self._count_samples(self.dropped_samples, item)
                return False
            self._items.append(item)
            self._bytes += len(payload)
            self.peak_batches = max(self.peak_batches, len(self._items))
            self.peak_bytes = max(self.peak_bytes, self._bytes)
            self._condition.notify()
            return True

    def get(self, timeout_s: float = 0.25) -> _QueuedFrame | None:
        deadline = time.monotonic() + timeout_s
        with self._condition:
            while not self._items and not self._closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(remaining)
            if not self._items:
                return None
            item = self._items.popleft()
            self._bytes -= len(item.payload)
            return item

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._condition.notify_all()

    @property
    def closed_and_empty(self) -> bool:
        with self._condition:
            return self._closed and not self._items

    def snapshot(self) -> dict[str, object]:
        with self._condition:
            return {
                "queue_depth_batches": len(self._items),
                "queue_bytes": self._bytes,
                "queue_max_batches": self.max_batches,
                "queue_max_bytes": self.max_bytes,
                "queue_peak_batches": self.peak_batches,
                "queue_peak_bytes": self.peak_bytes,
                "overflow_batches": self.overflow_batches,
                "dropped_bytes": self.dropped_bytes,
                "dropped_samples": dict(self.dropped_samples),
                "dropped_gaps": self.dropped_gaps,
                "abandoned_batches": self.abandoned_batches,
                "abandoned_bytes": self.abandoned_bytes,
                "abandoned_samples": dict(self.abandoned_samples),
                "abandoned_gaps": self.abandoned_gaps,
            }


class CollectorRuntimeControl:
    """Apply only local start/stop/status/device_info commands; never write hardware."""

    def __init__(self, device_info: dict[str, object]) -> None:
        if not isinstance(device_info, dict):
            raise TypeError("device_info must be an object")
        self._device_info = dict(device_info)
        self._active = threading.Event()
        self._active.set()
        self._started_at = time.monotonic()

    @property
    def active(self) -> bool:
        return self._active.is_set()

    def handle(self, action: str) -> dict[str, object]:
        if action == "start":
            self._active.set()
            return self.status()
        if action == "stop":
            self._active.clear()
            return self.status()
        if action == "status":
            return self.status()
        if action == "device_info":
            return dict(self._device_info)
        raise ValueError("remote action is not supported")

    def status(self) -> dict[str, object]:
        return {
            "capture_state": "running" if self.active else "stopped",
            "uptime_s": max(0.0, time.monotonic() - self._started_at),
        }


class ReliableCollectorSender:
    """Drain a bounded queue, reconnecting with a finite exponential backoff."""

    def __init__(
        self,
        client_factory: Callable[[], CollectorTcpClient],
        encoder: CollectorTcpClient,
        *,
        max_batches: int = 128,
        max_bytes: int = 4 * 1024 * 1024,
        max_reconnect_attempts: int = 0,
        reconnect_initial_s: float = 0.25,
        reconnect_max_s: float = 5.0,
        jitter: Callable[[], float] = random.random,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if (
            isinstance(max_reconnect_attempts, bool)
            or not isinstance(max_reconnect_attempts, int)
            or not 0 <= max_reconnect_attempts <= 20
        ):
            raise ValueError("max_reconnect_attempts must be 0 (unlimited) or between 1 and 20")
        if (
            isinstance(reconnect_initial_s, bool)
            or not isinstance(reconnect_initial_s, (int, float))
            or not math.isfinite(reconnect_initial_s)
            or isinstance(reconnect_max_s, bool)
            or not isinstance(reconnect_max_s, (int, float))
            or not math.isfinite(reconnect_max_s)
            or reconnect_initial_s <= 0
            or reconnect_max_s < reconnect_initial_s
        ):
            raise ValueError("reconnect delays must be positive and max must be >= initial")
        if not callable(client_factory) or not callable(getattr(encoder, "encode_batch", None)):
            raise TypeError("sender requires a client factory and batch encoder")
        self.client_factory = client_factory
        self.encoder = encoder
        self.queue = BoundedBatchQueue(max_batches, max_bytes)
        self.max_reconnect_attempts = max_reconnect_attempts
        self.reconnect_initial_s = reconnect_initial_s
        self.reconnect_max_s = reconnect_max_s
        self._jitter = jitter
        self._sleep = sleep if sleep is not time.sleep else None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._client: CollectorTcpClient | None = None
        self._lock = threading.Lock()
        self._started = False
        self._finished = False
        self._state = "idle"
        self._last_error: str | None = None
        self._started_at = time.monotonic()
        self._reconnect_attempts = 0
        self._reconnect_successes = 0
        self._batches_queued = 0
        self._batches_sent = 0
        self._samples_sent: dict[str, int] = {}
        self._gaps_sent = 0
        self._bytes_sent = 0
        self._frames_sent = 0
        self._disconnects = 0

    def start(self) -> None:
        with self._lock:
            if self._started:
                raise RuntimeError("Collector sender is already started")
            self._started = True
            self._state = "connecting"
            self._thread = threading.Thread(target=self._run, name="imu-collector-tcp", daemon=True)
            self._thread.start()

    def submit(self, batch: IioBatch) -> bool:
        if not self._started or self._finished:
            raise RuntimeError("Collector sender is not accepting batches")
        payload = self.encoder.encode_batch(batch)
        accepted = self.queue.put(payload, batch)
        with self._lock:
            if accepted:
                self._batches_queued += 1
        if not accepted:
            overflow_count = self.queue.snapshot()["overflow_batches"]
            if overflow_count == 1 or overflow_count & (overflow_count - 1) == 0:
                _LOG.warning("Collector send queue overflowed %s times", overflow_count)
        return accepted

    def _connect(self, reconnect: bool) -> bool:
        client = self.client_factory()
        with self._lock:
            self._client = client
            self._state = "connecting"
        _LOG.info("connecting to Analyzer")
        try:
            client.connect()
        except Exception:
            client.close(send_end=False)
            raise
        with self._lock:
            self._state = "connected"
            if reconnect:
                self._reconnect_successes += 1
        _LOG.info("connected to Analyzer%s", " after reconnect" if reconnect else "")
        return True

    def _send(self, item: _QueuedFrame) -> bool:
        reconnects = 0
        while True:
            if self._stop_event.is_set():
                return False
            try:
                if self._client is None or self._state != "connected":
                    self._connect(reconnects > 0)
                assert self._client is not None
                self._client.send_payload(item.payload)
                with self._lock:
                    self._batches_sent += 1
                    self._frames_sent += 1
                    self._bytes_sent += len(item.payload)
                    for sensor, count in item.sample_counts:
                        self._samples_sent[sensor] = self._samples_sent.get(sensor, 0) + count
                    self._gaps_sent += item.gap_count
                return True
            except (OSError, TimeoutError) as exc:
                with self._lock:
                    self._last_error = f"{type(exc).__name__}: {exc}"
                    self._disconnects += 1
                _LOG.warning("Analyzer connection lost: %s", type(exc).__name__)
                if self._client is not None:
                    self._client.close(send_end=False)
                    self._client = None
                with self._lock:
                    self._state = "reconnecting"
                if self.max_reconnect_attempts and reconnects >= self.max_reconnect_attempts:
                    with self._lock:
                        self._state = "failed"
                    return False
                reconnects += 1
                with self._lock:
                    self._reconnect_attempts += 1
                delay = min(
                    self.reconnect_initial_s * (2 ** (reconnects - 1)), self.reconnect_max_s
                )
                delay *= 0.75 + 0.5 * min(1.0, max(0.0, self._jitter()))
                if self._sleep is None:
                    self._stop_event.wait(delay)
                else:
                    self._sleep(delay)
            except (ProtocolError, ValueError, RuntimeError) as exc:
                with self._lock:
                    self._last_error = f"{type(exc).__name__}: {exc}"
                if self._client is not None:
                    self._client.close(send_end=False)
                    self._client = None
                with self._lock:
                    self._state = "failed"
                return False

    def _run(self) -> None:
        while True:
            item = self.queue.get()
            if item is None:
                if self.queue.closed_and_empty:
                    break
                continue
            if not self._send(item):
                if not self._stop_event.is_set():
                    with self._lock:
                        self._last_error = self._last_error or "TCP send failed after retry limit"
                self.queue.abandon(item)
                self.queue.close()
                break
        try:
            if self._client is not None and self._state != "failed":
                self._client.close(send_end=True)
                self._client = None
        finally:
            if self._state != "failed":
                with self._lock:
                    self._state = "stopped"

    def finish(self, timeout_s: float = 15.0) -> dict[str, object]:
        if not self._started:
            return self.snapshot()
        self._finished = True
        self.queue.close()
        if self._thread is not None:
            self._thread.join(timeout_s)
            if self._thread.is_alive():
                self._stop_event.set()
                with self._lock:
                    self._state = "failed"
                    self._last_error = self._last_error or "TCP sender did not stop before timeout"
                if self._client is not None:
                    self._client.close(send_end=False)
                    self._client = None
                self._thread.join(1.0)
        return self.snapshot()

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            state = self._state
            connected = state == "connected"
            result = {
                "state": state,
                "connected": connected,
                "uptime_s": max(0.0, time.monotonic() - self._started_at),
                "reconnect_attempts": self._reconnect_attempts,
                "reconnect_successes": self._reconnect_successes,
                "batches_queued": self._batches_queued,
                "batches_sent": self._batches_sent,
                "samples_sent": dict(self._samples_sent),
                "gaps_sent": self._gaps_sent,
                "frames_sent": self._frames_sent,
                "bytes_sent": self._bytes_sent,
                "disconnects": self._disconnects,
                "last_error": self._last_error,
            }
        result.update(self.queue.snapshot())
        return result

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.finish()


def run_iio_provider_to_tcp(
    provider: IioBufferProvider,
    sender: ReliableCollectorSender,
    *,
    duration_s: float,
    max_frames_per_batch: int = 64,
    poll_interval_s: float = 0.02,
    stop_event: threading.Event | None = None,
) -> dict[str, object]:
    """Run a C2 provider through the C3/C4 network path.

    Physical providers must be opened via the fail-closed ownership API before
    calling this function. Tests use VirtualIioProvider and synthetic frames.
    """
    if (
        isinstance(duration_s, bool)
        or not isinstance(duration_s, (int, float))
        or not math.isfinite(duration_s)
        or duration_s <= 0
        or isinstance(poll_interval_s, bool)
        or not isinstance(poll_interval_s, (int, float))
        or not math.isfinite(poll_interval_s)
        or poll_interval_s <= 0
    ):
        raise ValueError("duration and poll interval must be positive")
    if isinstance(max_frames_per_batch, bool) or not isinstance(max_frames_per_batch, int) or max_frames_per_batch <= 0:
        raise ValueError("max_frames_per_batch must be a positive integer")
    if stop_event is None:
        stop_event = threading.Event()
    started = time.monotonic()
    end_at = started + duration_s
    batches_read = 0
    samples_read: dict[str, int] = {}
    gaps_read = 0
    started_provider = False
    try:
        provider.start()
        started_provider = True
        sender.start()
        while time.monotonic() < end_at and not stop_event.is_set():
            try:
                batch = provider.read_batch(max_frames_per_batch)
            except TimeoutError:
                stop_event.wait(poll_interval_s)
                continue
            if batch is None:
                break
            batches_read += 1
            gaps_read += len(batch.gaps)
            for sample in batch.samples:
                samples_read[sample.sensor] = samples_read.get(sample.sensor, 0) + 1
            sender.submit(batch)
    finally:
        try:
            if started_provider:
                provider.stop()
        finally:
            # Provider read/stop failures must not leak the sender thread/socket.
            status = sender.finish()
    status.update({
        "batches_read": batches_read,
        "samples_read": samples_read,
        "gaps_read": gaps_read,
        "elapsed_s": max(0.0, time.monotonic() - started),
        "provider_source": provider.source,
        "source_kind": provider.source_kind,
    })
    return status
