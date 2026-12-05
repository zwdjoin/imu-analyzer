from __future__ import annotations

import json
import socket
import struct
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from imu_analyzer.cli import run
from imu_analyzer.csv_io import load_csv
from imu_analyzer.providers import (
    CaptureConfiguration,
    ConfigurationSetting,
    ProviderBatch,
    TcpJsonProvider,
)


def _batch(sequence: int, start: float) -> dict[str, object]:
    times = [start, start + 0.01]
    return {
        "sequence": sequence,
        "acceleration": {
            "timestamps_s": times,
            "x": [1.0, 2.0],
            "y": [3.0, 4.0],
            "z": [5.0, 6.0],
            "unit": "g",
            "clock": "acc-clock",
        },
        "angular_velocity": {
            "timestamps_s": [start + 0.002],
            "x": [0.1],
            "y": [0.2],
            "z": [0.3],
            "unit": "deg/s",
            "clock": "gyro-clock",
        },
        "temperature": {
            "timestamps_s": [start + 0.004],
            "temperature_c": [21.5],
            "clock": "temp-clock",
        },
        "clock_metadata": {"tick_hz": "1e9"},
    }


@contextmanager
def _tcp_server(responses: list[bytes], *, idle_after_accept: float = 0.0) -> Iterator[tuple[int, list[str]]]:
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(3)
    errors: list[str] = []

    def serve() -> None:
        try:
            for response in responses:
                connection, _ = listener.accept()
                with connection:
                    if idle_after_accept:
                        threading.Event().wait(idle_after_accept)
                    if response:
                        connection.sendall(response)
        except OSError as exc:  # surfaced after join in the test
            errors.append(str(exc))

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    try:
        yield listener.getsockname()[1], errors
    finally:
        listener.close()
        worker.join(timeout=4)
        if worker.is_alive():
            errors.append("server thread did not stop")


def _line(data: dict[str, object]) -> bytes:
    return json.dumps(data, allow_nan=False, separators=(",", ":")).encode() + b"\n"


def test_tcp_json_provider_reads_independent_sensor_clocks_and_unknown_config():
    with _tcp_server([_line(_batch(0, 1.0))]) as (port, errors):
        provider = TcpJsonProvider("127.0.0.1", port, read_timeout_s=0.5, reconnect_attempts=0)
        effective = provider.start(CaptureConfiguration((
            ConfigurationSetting("odr_hz", 833, None, "Hz"),
        )))
        try:
            assert provider.source_kind == "unspecified"
            assert effective.settings[0].effective is None
            assert effective.settings[0].effective_status == "unknown"
            batch = provider.read_batch()
            assert isinstance(batch, ProviderBatch)
            assert batch.sequence == 0
            assert batch.acceleration.unit == "g"
            assert batch.angular_velocity.unit == "deg/s"
            assert batch.temperature.source_clock == "temp-clock"
            assert dict(batch.clock_metadata)["remote_sequence"] == "0"
            assert provider.read_batch().gaps[0].reason.startswith("TCP connection closed")
        finally:
            provider.stop()
    assert errors == []


def test_tcp_provider_reconnects_and_reports_remote_batch_gap():
    with _tcp_server([_line(_batch(4, 0.0)), _line(_batch(6, 0.02))]) as (port, errors):
        provider = TcpJsonProvider(
            "127.0.0.1", port, read_timeout_s=0.5, reconnect_attempts=2, retry_delay_s=0
        )
        provider.start(CaptureConfiguration())
        try:
            first = provider.read_batch()
            disconnect = provider.read_batch()
            resumed = provider.read_batch()
            assert first.sequence == 0
            assert disconnect.sequence == 1
            assert disconnect.gaps[0].missing_batches is None
            assert resumed.sequence == 2
            remote_gap = next(gap for gap in resumed.gaps if gap.reason.startswith("remote batch"))
            assert remote_gap.missing_batches == 1
            assert remote_gap.missing_samples is None
            assert dict(resumed.clock_metadata)["connection_epoch"] == "2"
        finally:
            provider.stop()
    assert errors == []


def test_tcp_provider_reconnects_after_reset_and_reports_transport_gap():
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(3)
    errors: list[str] = []

    def serve() -> None:
        try:
            peer, _ = listener.accept()
            peer.sendall(_line(_batch(0, 1.0)))
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            peer.close()
            peer, _ = listener.accept()
            with peer:
                peer.sendall(_line(_batch(1, 1.02)))
        except OSError as exc:
            errors.append(str(exc))

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    provider = TcpJsonProvider(
        "127.0.0.1", listener.getsockname()[1], reconnect_attempts=1, retry_delay_s=0
    )
    provider.start(CaptureConfiguration())
    try:
        assert provider.read_batch().sequence == 0
        disconnected = provider.read_batch()
        assert disconnected.gaps[0].reason.startswith("TCP transport disconnected")
        resumed = provider.read_batch()
        assert resumed.sequence == 2
        assert dict(resumed.clock_metadata)["connection_epoch"] == "2"
    finally:
        provider.stop()
        listener.close()
        worker.join(timeout=4)
    assert not worker.is_alive()
    assert errors == []


def test_tcp_provider_reconnects_after_eof_mid_json_and_reports_discarded_batch():
    with _tcp_server([b'{"sequence":', _line(_batch(0, 1.0))]) as (port, errors):
        provider = TcpJsonProvider(
            "127.0.0.1", port, reconnect_attempts=1, retry_delay_s=0
        )
        provider.start(CaptureConfiguration())
        try:
            incomplete = provider.read_batch()
            assert incomplete.gaps[0].reason.startswith("TCP EOF interrupted")
            resumed = provider.read_batch()
            assert resumed.sequence == 1
            assert resumed.acceleration.sample_count == 2
            assert dict(resumed.clock_metadata)["connection_epoch"] == "2"
        finally:
            provider.stop()
    assert errors == []


def test_tcp_provider_reports_read_timeout_without_ending_stream():
    with _tcp_server([b""], idle_after_accept=0.15) as (port, errors):
        provider = TcpJsonProvider("127.0.0.1", port, read_timeout_s=0.03, reconnect_attempts=0)
        provider.start(CaptureConfiguration())
        try:
            with pytest.raises(TimeoutError, match="read timed out"):
                provider.read_batch()
        finally:
            provider.stop()
    assert errors == []


def test_tcp_provider_rejects_oversize_malformed_and_excess_sample_lines():
    payload = _line(_batch(0, 0.0))
    with _tcp_server([payload]) as (port, errors):
        provider = TcpJsonProvider("127.0.0.1", port, max_line_bytes=128)
        provider.start(CaptureConfiguration())
        try:
            with pytest.raises(ValueError, match="exceeds"):
                provider.read_batch()
        finally:
            provider.stop()

    with _tcp_server([b"{bad json}\n"]) as (port, errors):
        provider = TcpJsonProvider("127.0.0.1", port)
        provider.start(CaptureConfiguration())
        try:
            with pytest.raises(ValueError, match="invalid TCP JSON"):
                provider.read_batch()
        finally:
            provider.stop()

    with _tcp_server([payload]) as (port, errors):
        provider = TcpJsonProvider("127.0.0.1", port)
        provider.start(CaptureConfiguration())
        try:
            with pytest.raises(ValueError, match="between 1 and 1 samples"):
                provider.read_batch(max_samples=1)
        finally:
            provider.stop()
    assert errors == []


def test_tcp_provider_rejects_duplicate_keys_and_remote_sequence_reset():
    duplicate = b'{"sequence":0,"sequence":1,"gaps":[]}\n'
    with _tcp_server([duplicate]) as (port, errors):
        provider = TcpJsonProvider("127.0.0.1", port)
        provider.start(CaptureConfiguration())
        try:
            with pytest.raises(ValueError, match="duplicate JSON field"):
                provider.read_batch()
        finally:
            provider.stop()

    with _tcp_server([_line(_batch(2, 0.0)), _line(_batch(0, 0.02))]) as (port, errors):
        provider = TcpJsonProvider(
            "127.0.0.1", port, retry_delay_s=0, reconnect_attempts=1
        )
        provider.start(CaptureConfiguration())
        try:
            provider.read_batch()
            provider.read_batch()
            with pytest.raises(ValueError, match="remote batch sequence must increase"):
                provider.read_batch()
        finally:
            provider.stop()
    assert errors == []


def test_capture_tcp_cli_writes_existing_recording_format(tmp_path, capsys):
    with _tcp_server([_line(_batch(0, 3.0))]) as (port, errors):
        output = tmp_path / "tcp-capture.csv"
        result = run([
            "capture-tcp", "127.0.0.1", str(port), str(output),
            "--max-batches", "1", "--read-timeout", "0.5",
        ])
    assert result == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["recording_kind"] == "unspecified"
    assert summary["batches"] == 1
    recording = load_csv(output)
    assert recording.source_kind == "unspecified"
    assert recording.acceleration.unit == "g"
    assert recording.angular_velocity.unit == "deg/s"
    assert dict(recording.metadata)["capture_status"] == "complete"
    assert errors == []


def test_capture_tcp_cli_requires_an_explicit_open_ended_capture_choice(tmp_path, capsys):
    result = run(["capture-tcp", "127.0.0.1", "9100", str(tmp_path / "unbounded.csv")])
    assert result == 2
    assert "pass --unbounded" in capsys.readouterr().err
