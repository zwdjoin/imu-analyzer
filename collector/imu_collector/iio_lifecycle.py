"""Fail-closed IIO buffer planning and ownership-scoped lifecycle management.

This module never runs implicitly from device discovery. ``plan_dict`` is
read-only. ``apply`` requires the exact SHA-256 of the displayed plan and
changes only scan ``*_en``, buffer ``length``, ``watermark`` and ``enable``.
Sampling-frequency, scale, offset, driver and HAL private interfaces are never
written. Physical use still requires a separately reviewed operator plan.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from .discovery import inspect_device
from .iio_buffer import (
    IioBufferProvider,
    IioScanLayout,
)

_HAL_NAME = "sensor_hal_daemon"
_HAL_PROPERTY = f"init.svc.{_HAL_NAME}"
_DEVICE_NAME = re.compile(r"^iio:device[0-9]+$")
_MAX_DEVICES = 4
_MAX_CHANNELS = 128
_MAX_BUFFER_LENGTH = 1_000_000


class IioLifecycleError(RuntimeError):
    """A read-only plan or guarded IIO lifecycle operation failed."""


class IioStopRequested(IioLifecycleError):
    """The caller requested a cooperative stop during setup."""


def _check_stop_requested(stop_requested: Callable[[], bool]) -> None:
    if stop_requested():
        raise IioStopRequested("SIGTERM requested during IIO setup")


class IioPlanError(IioLifecycleError):
    """A requested experiment cannot be planned safely."""


class IioPlanMismatchError(IioLifecycleError):
    """The supplied plan digest or current device state does not match."""


class IioOwnershipError(IioLifecycleError):
    """Device identity, buffer state, HAL state, or process ownership is unsafe."""


class IioHalError(IioLifecycleError):
    """Android init HAL state is unknown or could not be changed safely."""


class IioLifecycleRecoveryError(IioLifecycleError):
    """The operation failed and one or more rollback steps also failed."""

    def __init__(self, primary_error: BaseException, recovery_errors: list[str]) -> None:
        self.primary_error = primary_error
        self.recovery_errors = tuple(recovery_errors)
        super().__init__(
            f"IIO operation failed ({primary_error}); recovery also failed: "
            + "; ".join(recovery_errors)
        )


@dataclass(frozen=True)
class IioFdOwner:
    pid: int
    comm: str
    fd: str
    target: str
    executable: str | None = None

    @property
    def is_sensor_hal(self) -> bool:
        return self.comm == _HAL_NAME or (
            self.executable is not None and Path(self.executable).name == _HAL_NAME
        )


@dataclass(frozen=True)
class IioFdProbeResult:
    complete: bool
    owners: tuple[IioFdOwner, ...] = ()
    error: str | None = None


class LifecycleOps(Protocol):
    """Injectable filesystem, process-ownership and device-open operations."""

    def read_text(self, path: Path) -> str: ...

    def write_text(self, path: Path, value: str) -> None: ...

    def is_writable(self, path: Path) -> bool: ...

    def device_identity(self, path: Path) -> dict[str, str]: ...

    def probe_device_fds(self, devnode: Path) -> IioFdProbeResult: ...

    def open_device(self, devnode: Path): ...


class HalController(Protocol):
    def state(self) -> str: ...

    def stop_if_active(self) -> bool: ...

    def restore(self, was_active: bool) -> list[str]: ...


def _sysfs_entry_present(path: Path) -> bool:
    """Distinguish an absent entry from a broken link or unreadable path."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def resolve_iio_identity(path: Path) -> dict[str, str]:
    """Read one physical owner from the explicit device link or sysfs ancestry."""
    try:
        canonical = path.resolve(strict=True)
        name = (canonical / "name").read_text(encoding="ascii").strip()
        if not name or canonical.name != path.name or "mirror" in str(canonical).casefold():
            raise IioOwnershipError(f"incomplete or unsafe IIO sensor identity at {path}")

        link = canonical / "device"
        explicit = link.resolve(strict=True) if _sysfs_entry_present(link) else None
        # The first device boundary wins. An unbound I2C client must not
        # inherit the adapter/controller driver from farther up the tree.
        ancestor = next(
            (
                parent
                for parent in canonical.parents
                if parent == explicit
                or _sysfs_entry_present(parent / "driver")
                or _sysfs_entry_present(parent / "subsystem")
                or re.fullmatch(r"[0-9]+-[0-9a-fA-F]{4}", parent.name)
            ),
            None,
        )
        if explicit is not None and ancestor is not None and explicit != ancestor:
            raise IioOwnershipError(f"ambiguous IIO parent at {path}: {explicit} vs {ancestor}")
        parent = explicit or ancestor
        if parent is None or parent == canonical or not parent.is_dir():
            raise IioOwnershipError(f"no physical IIO parent identified at {path}")
        driver_link = parent / "driver"
        driver = driver_link.resolve(strict=True)
        if not driver_link.is_symlink() or not driver.is_dir() or driver == parent:
            raise IioOwnershipError(f"invalid IIO parent driver at {path}: {driver}")
        return {"name": name, "parent": str(parent), "driver": driver.name}
    except IioOwnershipError:
        raise
    except (OSError, RuntimeError, UnicodeError) as exc:
        raise IioOwnershipError(
            f"cannot resolve IIO sensor/parent/driver at {path}: {exc}"
        ) from exc


class LocalIioLifecycleOps:
    """Python-standard-library Linux implementation, replaceable in tests."""

    def read_text(self, path: Path) -> str:
        return Path(path).read_text(encoding="ascii").strip()

    def write_text(self, path: Path, value: str) -> None:
        # sysfs attributes accept one value per open; keep the write surface small.
        with Path(path).open("w", encoding="ascii") as stream:
            stream.write(value)

    def is_writable(self, path: Path) -> bool:
        return os.access(path, os.W_OK)

    def device_identity(self, path: Path) -> dict[str, str]:
        return resolve_iio_identity(path)

    def probe_device_fds(self, devnode: Path) -> IioFdProbeResult:
        try:
            target_stat = os.stat(devnode)
        except OSError as exc:
            return IioFdProbeResult(False, error=f"cannot stat {devnode}: {exc}")
        if not stat.S_ISCHR(target_stat.st_mode):
            return IioFdProbeResult(False, error=f"{devnode} is not a character device")
        target_rdev = target_stat.st_rdev
        owners: list[IioFdOwner] = []
        try:
            processes = list(Path("/proc").iterdir())
        except OSError as exc:
            return IioFdProbeResult(False, error=f"cannot enumerate /proc: {exc}")
        for process in processes:
            if not process.name.isdecimal():
                continue
            fd_dir = process / "fd"
            try:
                descriptors = list(fd_dir.iterdir())
            except FileNotFoundError:
                # The process exited while the snapshot was being taken.
                continue
            except PermissionError as exc:
                return IioFdProbeResult(False, tuple(owners), f"cannot inspect {fd_dir}: {exc}")
            except OSError as exc:
                return IioFdProbeResult(False, tuple(owners), f"cannot inspect {fd_dir}: {exc}")
            try:
                comm = (process / "comm").read_text(encoding="utf-8").strip()
            except FileNotFoundError:
                continue
            except OSError as exc:
                return IioFdProbeResult(
                    False, tuple(owners), f"cannot read {process / 'comm'}: {exc}"
                )
            for descriptor in descriptors:
                try:
                    info = os.stat(descriptor)
                    target = os.readlink(descriptor)
                except FileNotFoundError:
                    # A descriptor closed during enumeration is no longer owned.
                    continue
                except PermissionError as exc:
                    return IioFdProbeResult(
                        False, tuple(owners), f"cannot inspect {descriptor}: {exc}"
                    )
                except OSError as exc:
                    return IioFdProbeResult(
                        False, tuple(owners), f"cannot inspect {descriptor}: {exc}"
                    )
                if stat.S_ISCHR(info.st_mode) and info.st_rdev == target_rdev:
                    try:
                        executable = os.readlink(process / "exe")
                    except FileNotFoundError:
                        continue
                    except OSError as exc:
                        return IioFdProbeResult(
                            False,
                            tuple(owners),
                            f"cannot verify executable for {process.name}: {exc}",
                        )
                    owners.append(
                        IioFdOwner(int(process.name), comm, descriptor.name, target, executable)
                    )
        return IioFdProbeResult(True, tuple(owners))

    def open_device(self, devnode: Path):
        import os

        fd = os.open(str(devnode), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        try:
            return os.fdopen(fd, "rb", buffering=0)
        except BaseException:
            os.close(fd)
            raise


class AndroidInitOps(Protocol):
    def getprop(self, key: str, timeout_s: float) -> str: ...

    def setprop(self, key: str, value: str, timeout_s: float) -> None: ...


class SubprocessAndroidInitOps:
    """Fixed argv-only Android property access; never invokes a shell or kill."""

    def getprop(self, key: str, timeout_s: float) -> str:
        result = subprocess.run(
            ["getprop", key],
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        return result.stdout.strip()

    def setprop(self, key: str, value: str, timeout_s: float) -> None:
        subprocess.run(
            ["setprop", key, value],
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )


class AndroidInitHalController:
    """Manage only ``sensor_hal_daemon`` and restore only its original active state."""

    def __init__(
        self,
        ops: AndroidInitOps | None = None,
        *,
        timeout_s: float = 8.0,
        poll_interval_s: float = 0.1,
        monotonic=time.monotonic,
        sleep=time.sleep,
    ) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")
        if not math.isfinite(poll_interval_s) or poll_interval_s <= 0:
            raise ValueError("poll_interval_s must be finite and positive")
        self.ops = ops or SubprocessAndroidInitOps()
        self.timeout_s = timeout_s
        self.poll_interval_s = poll_interval_s
        self._monotonic = monotonic
        self._sleep = sleep

    def state(self) -> str:
        try:
            value = self.ops.getprop(_HAL_PROPERTY, self.timeout_s).strip().casefold()
        except (OSError, subprocess.SubprocessError, TimeoutError) as exc:
            raise IioHalError(f"cannot read Android init state for {_HAL_NAME}: {exc}") from exc
        if value == "running":
            return "active"
        if value == "stopped":
            return "inactive"
        raise IioHalError(f"Android init state for {_HAL_NAME} is unknown: {value!r}")

    def _wait_for(self, expected: str) -> None:
        deadline = self._monotonic() + self.timeout_s
        last_state = "unknown"
        while self._monotonic() < deadline:
            last_state = self.state()
            if last_state == expected:
                return
            self._sleep(min(self.poll_interval_s, max(0.0, deadline - self._monotonic())))
        raise IioHalError(f"timed out waiting for {_HAL_NAME} state={expected}; last={last_state}")

    def stop_if_active(self) -> bool:
        current = self.state()
        if current == "inactive":
            return False
        try:
            self.ops.setprop("ctl.stop", _HAL_NAME, self.timeout_s)
        except (OSError, subprocess.SubprocessError, TimeoutError) as exc:
            raise IioHalError(f"could not request {_HAL_NAME} stop: {exc}") from exc
        self._wait_for("inactive")
        return True

    def restore(self, was_active: bool) -> list[str]:
        try:
            current = self.state()
            if was_active:
                if current == "active":
                    return []
                self.ops.setprop("ctl.start", _HAL_NAME, self.timeout_s)
                self._wait_for("active")
                return []
            if current != "inactive":
                # Never stop a service that this run did not start.
                return [f"{_HAL_NAME} was originally inactive but is now {current}; left unchanged"]
            return []
        except (IioHalError, OSError, subprocess.SubprocessError, TimeoutError) as exc:
            return [f"could not restore {_HAL_NAME}: {exc}"]


_SYSTEMD_UNIT = f"{_HAL_NAME}.service"
_SYSTEMD_CGROUP = f"/system.slice/{_SYSTEMD_UNIT}"


class SystemdHalController:
    """Attest the fixed system service against its Linux process identity."""

    def __init__(self, *, timeout_s: float = 8.0, proc_root: Path = Path("/proc")) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")
        self.timeout_s = timeout_s
        self.proc_root = proc_root
        self.pids: tuple[int, ...] = ()
        self.state_error: str | None = None
        self._stop_attempted = False
        self._stop_uncertain = False

    @staticmethod
    def _run(argv: list[str], deadline: float) -> subprocess.CompletedProcess[str]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("HAL operation deadline exceeded")
        return subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=remaining,
            env={**os.environ, "LC_ALL": "C"},
            check=False,
        )

    def _systemctl(self, action: str, deadline: float) -> subprocess.CompletedProcess[str]:
        return self._run(
            ["systemctl", "--system", "--no-ask-password", action, _SYSTEMD_UNIT], deadline
        )

    def _read_pids(self, deadline: float) -> tuple[int, ...]:
        result = self._run(["pidof", _HAL_NAME], deadline)
        fields = result.stdout.split()
        if result.returncode == 1 and not fields and not result.stderr.strip():
            return ()
        if result.returncode != 0 or not fields or len(fields) > 128:
            raise IioHalError(
                f"pidof failed or returned an invalid list (exit {result.returncode})"
            )
        if any(not re.fullmatch(r"[1-9][0-9]{0,9}", field) for field in fields):
            raise IioHalError("pidof returned invalid PID data")
        pids = tuple(sorted({int(field) for field in fields}))
        for pid in pids:
            entries = [
                line.split(":", 2)
                for line in (self.proc_root / str(pid) / "cgroup")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            legacy = [
                entry[2] for entry in entries if len(entry) == 3 and entry[1] == "name=systemd"
            ]
            paths = legacy or [
                entry[2] for entry in entries if entry[:2] == ["0", ""] and len(entry) == 3
            ]
            if len(paths) != 1 or not (
                paths[0] == _SYSTEMD_CGROUP or paths[0].startswith(_SYSTEMD_CGROUP + "/")
            ):
                raise IioHalError(f"HAL PID {pid} is outside the expected {_SYSTEMD_UNIT} cgroup")
        return pids

    def _state(self, deadline: float) -> str:
        self.pids = ()
        self.state_error = None
        try:
            result = self._systemctl("is-active", deadline)
            state = result.stdout.strip()
            if (result.returncode, state) not in ((0, "active"), (3, "inactive")):
                raise IioHalError(
                    f"systemctl is-active returned {state!r} (exit {result.returncode})"
                )
            pids = self._read_pids(deadline)
            if bool(pids) != (state == "active"):
                raise IioHalError(f"systemctl reports {state} but pidof returned {pids!r}")
            if time.monotonic() >= deadline:
                raise TimeoutError("HAL state verification deadline exceeded")
            self.pids = pids
            return state
        except (IioHalError, OSError, subprocess.SubprocessError, UnicodeError) as exc:
            self.state_error = str(exc)
            return "unknown"

    def state(self) -> str:
        return self._state(time.monotonic() + self.timeout_s)

    def _transition(self, action: str, expected: str, deadline: float) -> None:
        try:
            result = self._systemctl(action, deadline)
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            if action == "stop" and isinstance(
                exc, (FileNotFoundError, PermissionError, TimeoutError)
            ):
                # No client was dispatched, unlike subprocess.TimeoutExpired.
                self._stop_attempted = False
                self._stop_uncertain = False
            raise IioHalError(f"systemctl {action} {_SYSTEMD_UNIT} failed: {exc}") from exc
        if result.returncode != 0:
            raise IioHalError(
                f"systemctl {action} {_SYSTEMD_UNIT} failed (exit {result.returncode})"
            )
        observed = self._state(deadline)
        if observed != expected:
            raise IioHalError(
                f"systemctl {action} did not confirm {expected}: {observed} ({self.state_error})"
            )

    def stop_if_active(self) -> bool:
        deadline = time.monotonic() + self.timeout_s
        previous_pids = self.pids
        current = self._state(deadline)
        if current == "inactive":
            return False
        if current != "active":
            raise IioHalError(f"cannot stop {_SYSTEMD_UNIT}: {self.state_error}")
        if previous_pids and previous_pids != self.pids:
            raise IioHalError(f"{_SYSTEMD_UNIT} PIDs changed before stop")
        self._stop_attempted = True
        self._stop_uncertain = True
        self._transition("stop", "inactive", deadline)
        self._stop_uncertain = False
        return True

    def restore(self, was_active: bool) -> list[str]:
        deadline = time.monotonic() + self.timeout_s
        current = self._state(deadline)
        # When our stop might still be queued, let a transient deactivating or
        # inconsistent snapshot settle. No start is issued on unknown state.
        while was_active and self._stop_uncertain and current == "unknown":
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.1, remaining))
            current = self._state(deadline)
        try:
            if current == "unknown":
                raise IioHalError(self.state_error)
            if not was_active:
                if current != "inactive":
                    raise IioHalError("originally inactive service is now active")
            elif current == "inactive" or self._stop_uncertain:
                if not self._stop_attempted:
                    raise IioHalError("service changed state before any stop request")
                # A timed-out systemctl stop can leave a manager job pending.
                # A synchronous start can replace it, and must verify its result.
                self._transition("start", "active", deadline)
            self._stop_uncertain = False
            self._stop_attempted = False
            return []
        except IioHalError as exc:
            return [f"could not restore {_SYSTEMD_UNIT}: {exc}"]


def select_hal_controller(*, timeout_s: float, proc_root: Path = Path("/proc")) -> HalController:
    try:
        init = (proc_root / "1" / "comm").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as exc:
        raise IioHalError(f"cannot identify PID 1 service manager: {exc}") from exc
    if not init:
        raise IioHalError("cannot identify PID 1 service manager: empty comm")
    if init == "systemd":
        return SystemdHalController(timeout_s=timeout_s, proc_root=proc_root)
    return AndroidInitHalController(timeout_s=timeout_s)


def _write_phase(path: Path) -> int:
    if path.parent.name == "scan_elements":
        return 0
    return {"length": 1, "watermark": 2, "enable": 3}[path.name]


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def _safe_int(value: object, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise IioPlanError(f"{name} must be an integer")
    try:
        result = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError) as exc:
        raise IioPlanError(f"{name} must be an integer") from exc
    if str(result) != str(value).strip() or not minimum <= result <= maximum:
        raise IioPlanError(f"{name} must be between {minimum} and {maximum}")
    return result


def _safe_frequency(value: object, name: str) -> float:
    if isinstance(value, bool):
        raise IioPlanError(f"{name} must be a finite positive frequency")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise IioPlanError(f"{name} must be a finite positive frequency") from exc
    if not math.isfinite(result) or result <= 0:
        raise IioPlanError(f"{name} must be a finite positive frequency")
    return result


def _frequencies_equal(left: float, right: float) -> bool:
    return math.isclose(left, right, rel_tol=1e-6, abs_tol=1e-6)


class IioBufferLifecycle:
    """Read-only plan and explicit, digest-guarded multi-device buffer sessions.

    Plan schema (all device and attribute paths are discovered inputs, not fixed
    hardware indices)::

        {"schema_version": 1, "sysfs_root": "/sys/bus/iio/devices",
         "devices": [{"path": ".../iio:deviceN", "device_name": "...",
           "expected_driver": "...", "expected_parent": "...",
           "channels": ["in_accel_x", "...", "in_timestamp"],
           "length": 256, "watermark": 16, "timestamp_unit": "ns",
           "clock_id": "CLOCK_MONOTONIC", "units": {"in_accel_x":"m/s^2"},
           "scale_offset_paths": {"in_accel_x":{"scale":"...", "offset":"..."}},
           "rate_attributes": ["sampling_frequency", "sampling_frequency_available"]}]}

    ``units`` and scale paths must cover every requested non-timestamp channel.
    Different IIO devices are independent sessions; no synchronization is inferred.
    """

    def __init__(self, plan: dict[str, Any], *, ops: LifecycleOps, hal: HalController) -> None:
        self._request = self._validate_request(plan)
        self.ops = ops
        self.hal = hal
        self._snapshot: dict[str, Any] | None = None
        self._digest: str | None = None
        self._opened: list[tuple[Path, Any, IioBufferProvider | None]] = []
        self._written: list[tuple[Path, str, str, str]] = []
        self._enabled_paths: set[Path] = set()
        self._hal_was_active: bool | None = None
        self._hal_quiesced = False
        self._applied = False
        self._recovery_errors: tuple[str, ...] | None = None

    @staticmethod
    def _validate_request(plan: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(plan, dict) or plan.get("schema_version") != 1:
            raise IioPlanError("plan schema_version must be 1")
        root = plan.get("sysfs_root", "/sys/bus/iio/devices")
        if not isinstance(root, str) or not Path(root).is_absolute():
            raise IioPlanError("sysfs_root must be an absolute path")
        devices = plan.get("devices")
        if not isinstance(devices, list) or not 1 <= len(devices) <= _MAX_DEVICES:
            raise IioPlanError(f"devices must contain 1 to {_MAX_DEVICES} independent sessions")
        normalized = []
        seen_paths = set()
        for index, item in enumerate(devices):
            if not isinstance(item, dict):
                raise IioPlanError(f"devices[{index}] must be an object")
            path = item.get("path")
            name = item.get("device_name")
            driver = item.get("expected_driver")
            parent = item.get("expected_parent")
            if not all(isinstance(v, str) and v.strip() for v in (path, name, driver, parent)):
                raise IioPlanError(
                    f"devices[{index}] requires path, device_name, expected_driver and expected_parent"
                )
            lexical = Path(path)
            if (
                not lexical.is_absolute()
                or lexical.parent != Path(root)
                or not _DEVICE_NAME.fullmatch(lexical.name)
            ):
                raise IioPlanError(f"devices[{index}].path must be a direct IIO sysfs child")
            if "mirror" in f"{path} {name}".casefold():
                raise IioOwnershipError("refusing IIO mirror device")
            if path in seen_paths:
                raise IioPlanError("each IIO path can appear only once")
            seen_paths.add(path)
            channels = item.get("channels")
            if not isinstance(channels, list) or not channels or len(channels) > _MAX_CHANNELS:
                raise IioPlanError(f"devices[{index}].channels must be a non-empty list")
            if any(
                not isinstance(channel, str) or not channel.startswith("in_")
                for channel in channels
            ):
                raise IioPlanError(f"devices[{index}].channels contains an invalid scan channel")
            if len(set(channels)) != len(channels) or "in_timestamp" not in channels:
                raise IioPlanError("channels must be unique and include in_timestamp")
            for sensor_prefix in ("in_accel_", "in_anglvel_", "in_gyro_"):
                axes = {c[len(sensor_prefix) :] for c in channels if c.startswith(sensor_prefix)}
                if axes and axes != {"x", "y", "z"}:
                    raise IioPlanError(f"requested {sensor_prefix} channels must include XYZ")
            if not any(
                c.startswith(("in_accel_", "in_anglvel_", "in_gyro_", "in_temp")) for c in channels
            ):
                raise IioPlanError("channels must include ACC, GYRO, or TEMP")
            length = _safe_int(item.get("length"), "buffer length", 1, _MAX_BUFFER_LENGTH)
            watermark = _safe_int(item.get("watermark"), "buffer watermark", 1, length)
            unit = item.get("timestamp_unit")
            clock_id = item.get("clock_id")
            if unit not in ("ns", "s") or not isinstance(clock_id, str) or not clock_id.strip():
                raise IioPlanError("timestamp_unit and clock_id must be explicitly provided")
            units = item.get("units")
            transforms = item.get("scale_offset_paths")
            if not isinstance(units, dict) or not isinstance(transforms, dict):
                raise IioPlanError("units and scale_offset_paths must be mappings")
            for channel in channels:
                if channel == "in_timestamp":
                    continue
                if not isinstance(units.get(channel), str) or not units[channel].strip():
                    raise IioPlanError(f"missing physical unit for {channel}")
                if channel.startswith("in_temp") and units[channel] != "degC":
                    raise IioPlanError("temperature output unit must be degC")
                paths = transforms.get(channel)
                if not isinstance(paths, dict) or not isinstance(paths.get("scale"), str):
                    raise IioPlanError(f"missing readable scale path for {channel}")
                if paths.get("offset") is not None and not isinstance(paths.get("offset"), str):
                    raise IioPlanError(f"offset path for {channel} must be a path or null")
            rate_attributes = item.get("rate_attributes", [])
            if not isinstance(rate_attributes, list) or any(
                not isinstance(value, str) or not value for value in rate_attributes
            ):
                raise IioPlanError("rate_attributes must be a list of relative attribute names")
            if any("/" in value or value in (".", "..") for value in rate_attributes):
                raise IioPlanError("rate_attributes must be file names under the selected device")
            requested_frequency = item.get("requested_frequency_hz")
            if requested_frequency is not None:
                requested_frequency = _safe_frequency(requested_frequency, "requested_frequency_hz")
                for key in ("sampling_frequency_path", "sampling_frequency_available_path"):
                    value = item.get(key)
                    if (
                        not isinstance(value, str)
                        or not value
                        or "/" in value
                        or value in (".", "..")
                    ):
                        raise IioPlanError(
                            f"{key} is required as a relative attribute when a sample rate is requested"
                        )
            for key in ("sampling_frequency_path", "sampling_frequency_available_path"):
                value = item.get(key)
                if value is not None and (
                    not isinstance(value, str) or not value or "/" in value or value in (".", "..")
                ):
                    raise IioPlanError(f"{key} must be a relative sysfs attribute name")
            normalized.append(
                {
                    **item,
                    "path": str(lexical),
                    "length": length,
                    "watermark": watermark,
                    "requested_frequency_hz": requested_frequency,
                }
            )
        return {"schema_version": 1, "sysfs_root": root, "devices": normalized}

    @property
    def plan_sha256(self) -> str:
        self.plan_dict()
        assert self._digest is not None
        return self._digest

    def plan_dict(self) -> dict[str, Any]:
        """Return a cached read-only plan including observed state and exact writes."""
        if self._snapshot is None:
            snapshot = self._build_snapshot()
            self._snapshot = snapshot
            self._digest = hashlib.sha256(_canonical_json(snapshot)).hexdigest()
        return json.loads(json.dumps(self._snapshot))

    def _build_snapshot(self) -> dict[str, Any]:
        try:
            hal_state = self.hal.state()
        except Exception as exc:
            raise IioOwnershipError(f"HAL state is unknown: {exc}") from exc
        if hal_state not in ("active", "inactive"):
            detail = (
                self.hal.state_error if isinstance(self.hal, SystemdHalController) else hal_state
            )
            raise IioOwnershipError(f"HAL state is unknown: {detail}")
        hal_snapshot = {"service": _HAL_NAME, "initial_state": hal_state}
        systemd_pids = None
        if isinstance(self.hal, SystemdHalController):
            systemd_pids = self.hal.pids
            hal_snapshot.update(
                service=_SYSTEMD_UNIT,
                backend="systemd",
                pids=systemd_pids,
                timeout_s=self.hal.timeout_s,
            )
        planned_devices = []
        for request in self._request["devices"]:
            device_path = Path(request["path"])
            try:
                identity = self.ops.device_identity(device_path)
            except Exception as exc:
                raise IioOwnershipError(
                    f"cannot verify IIO identity at {device_path}: {exc}"
                ) from exc
            expected = {
                "name": request["device_name"],
                "driver": request["expected_driver"],
                "parent": request["expected_parent"],
            }
            if identity != expected:
                raise IioOwnershipError(
                    f"IIO identity at {device_path} differs from request: {identity!r}"
                )
            attrs = self._read_device_attributes(device_path, request)
            if attrs["identity"] != expected:
                raise IioOwnershipError(f"IIO identity changed while planning at {device_path}")
            if attrs["buffer_controls"]["enable"] != "0":
                raise IioOwnershipError(
                    f"initial buffer state at {device_path} must be disabled; "
                    f"found {attrs['buffer_controls']['enable']!r}"
                )
            devnode = Path("/dev") / device_path.name
            probe = self.ops.probe_device_fds(devnode)
            if not isinstance(probe, IioFdProbeResult) or not probe.complete:
                raise IioOwnershipError(
                    f"IIO fd ownership probe incomplete for {devnode}: "
                    f"{getattr(probe, 'error', None) or 'no complete result'}"
                )
            non_hal = [
                owner
                for owner in probe.owners
                if not owner.is_sensor_hal
                or (systemd_pids is not None and owner.pid not in systemd_pids)
            ]
            if non_hal:
                raise IioOwnershipError(
                    f"non-HAL process already has {devnode} open: "
                    + ", ".join(f"{o.comm}[{o.pid}] fd={o.fd}" for o in non_hal)
                )
            if probe.owners and hal_state != "active":
                raise IioOwnershipError(
                    f"{devnode} has {_HAL_NAME} file descriptors while HAL reports inactive"
                )
            planned_devices.append(
                {
                    "path": str(device_path),
                    "device_name": identity["name"],
                    "driver": identity["driver"],
                    "parent": identity["parent"],
                    "devnode": str(devnode),
                    "initial_fd_probe": asdict(probe),
                    "attributes": attrs,
                    "requested_frequency_hz": attrs["requested_frequency_hz"],
                    "effective_frequency_hz": attrs["effective_frequency_hz"],
                    "sampling_frequency_available": attrs["sampling_frequency_available"],
                    "rate_eligible": attrs["rate_eligible"],
                }
            )
        return {
            "schema_version": 1,
            "hal": hal_snapshot,
            "devices": planned_devices,
            "write_policy": {
                "allowed": [
                    "scan_elements/*_en",
                    "buffer/length",
                    "buffer/watermark",
                    "buffer/enable",
                ],
                "forbidden": ["sampling_frequency", "scale", "offset", "driver", "device_tree"],
                "configuration_order": ["scan_elements", "length", "watermark"],
                "buffer_enable_order": "last",
                "restore_order": "reverse; disable owned buffers before restoring HAL",
            },
        }

    def _read_device_attributes(self, device_path: Path, request: dict[str, Any]) -> dict[str, Any]:
        scan_dir = device_path / "scan_elements"
        try:
            enable_files = sorted(scan_dir.glob("*_en"))
        except OSError as exc:
            raise IioPlanError(f"cannot enumerate scan_elements at {scan_dir}: {exc}") from exc
        if not enable_files:
            raise IioPlanError(f"no scan element controls at {scan_dir}")
        desired_channels = set(request["channels"])
        scan_elements = {}
        write_candidates = {}
        for enable_path in enable_files:
            channel = enable_path.name[:-3]
            index_path = scan_dir / f"{channel}_index"
            type_path = scan_dir / f"{channel}_type"
            current_en = self._read_required(enable_path)
            if current_en not in ("0", "1"):
                raise IioPlanError(f"{enable_path} must contain 0 or 1")
            index = self._read_required(index_path)
            scan_type = self._read_required(type_path)
            desired_en = "1" if channel in desired_channels else "0"
            scan_elements[channel] = {"en": current_en, "index": index, "type": scan_type}
            if current_en != desired_en:
                self._require_writable(enable_path)
                write_candidates[str(enable_path)] = {"before": current_en, "after": desired_en}
        missing = desired_channels - set(scan_elements)
        if missing:
            raise IioPlanError(
                "requested scan channels are unavailable: " + ", ".join(sorted(missing))
            )
        scale_offset = {}
        for channel, paths in request["scale_offset_paths"].items():
            scale_path = Path(paths["scale"])
            self._require_device_attribute_path(device_path, scale_path)
            scale_text = self._read_required(scale_path)
            scale = self._finite_float(scale_text, f"scale for {channel}")
            offset_path_value = paths.get("offset")
            offset = 0.0
            if offset_path_value:
                offset_path = Path(offset_path_value)
                self._require_device_attribute_path(device_path, offset_path)
                offset = self._finite_float(
                    self._read_required(offset_path), f"offset for {channel}"
                )
            if scale == 0:
                raise IioPlanError(f"scale for {channel} must not be zero")
            scale_offset[channel] = {"scale": scale_text, "offset": offset}
        rate_values = {}
        for attribute in request.get("rate_attributes", []):
            rate_values[attribute] = self._read_required(device_path / attribute)
        requested_frequency = request.get("requested_frequency_hz")
        effective_frequency = None
        available_frequencies = None
        if request.get("sampling_frequency_path"):
            effective_text = self._read_required(device_path / request["sampling_frequency_path"])
            effective_frequency = _safe_frequency(effective_text, "effective_frequency_hz")
            rate_values[request["sampling_frequency_path"]] = effective_text
        if request.get("sampling_frequency_available_path"):
            available_frequencies = self._read_required(
                device_path / request["sampling_frequency_available_path"]
            )
            rate_values[request["sampling_frequency_available_path"]] = available_frequencies
        expected_effective = request.get("effective_frequency_hz")
        if expected_effective is not None and effective_frequency is not None:
            expected_effective = _safe_frequency(
                expected_effective, "expected effective_frequency_hz"
            )
            if not _frequencies_equal(expected_effective, effective_frequency):
                raise IioPlanError(
                    f"effective sampling frequency changed: expected {expected_effective}, got {effective_frequency}"
                )
        expected_available = request.get("sampling_frequency_available")
        if expected_available is not None and expected_available != available_frequencies:
            raise IioPlanError("sampling_frequency_available changed since configuration was read")
        rate_eligible = None
        if requested_frequency is not None:
            rate_eligible = effective_frequency is not None and _frequencies_equal(
                requested_frequency, effective_frequency
            )
            if available_frequencies is not None:
                candidates = []
                for token in re.split(r"[\s,]+", available_frequencies.strip()):
                    if token:
                        try:
                            candidates.append(
                                _safe_frequency(token, "available sampling frequency")
                            )
                        except IioPlanError:
                            rate_eligible = False
                rate_eligible = bool(
                    rate_eligible
                    and any(_frequencies_equal(requested_frequency, value) for value in candidates)
                )
            else:
                rate_eligible = False
        buffer_dir = device_path / "buffer"
        control_values = {}
        for key in ("enable", "length", "watermark"):
            path = buffer_dir / key
            value = self._read_required(path)
            control_values[key] = value
            if key != "enable" and self._numeric(value, f"buffer {key}") < 0:
                raise IioPlanError(f"buffer {key} must not be negative")
        self._require_writable(buffer_dir / "length")
        self._require_writable(buffer_dir / "watermark")
        self._require_writable(buffer_dir / "enable")
        for channel in desired_channels:
            if channel == "in_timestamp":
                continue
            if channel not in scale_offset:
                raise IioPlanError(f"no observed scale/offset provided for {channel}")
        units = request["units"]
        device_info = inspect_device(device_path)
        timestamp_clock_attribute = device_info.attributes.get("current_timestamp_clock")
        if not timestamp_clock_attribute:
            raise IioPlanError(
                f"timestamp clock is not exposed at {device_path}; cannot attest hardware timestamp domain"
            )
        resolved_clock_id = self._resolve_clock_id(request["clock_id"], timestamp_clock_attribute)
        layout = IioScanLayout.from_device_info(
            device_info,
            timestamp_unit=request["timestamp_unit"],
            clock_id=resolved_clock_id,
            enabled_channel_names=desired_channels,
        )
        for channel, expected_unit in units.items():
            decoded = next((value for value in layout.channels if value.name == channel), None)
            if decoded is not None and decoded.unit != expected_unit:
                raise IioPlanError(
                    f"requested unit for {channel} ({expected_unit}) differs from observed unit ({decoded.unit})"
                )
        before_length = control_values["length"]
        before_watermark = control_values["watermark"]
        write_candidates[str(buffer_dir / "length")] = {
            "before": before_length,
            "after": str(request["length"]),
        }
        write_candidates[str(buffer_dir / "watermark")] = {
            "before": before_watermark,
            "after": str(request["watermark"]),
        }
        if "length" in write_candidates and write_candidates[str(buffer_dir / "length")][
            "before"
        ] == str(request["length"]):
            del write_candidates[str(buffer_dir / "length")]
        if write_candidates.get(str(buffer_dir / "watermark"), {}).get("before") == str(
            request["watermark"]
        ):
            del write_candidates[str(buffer_dir / "watermark")]
        write_candidates[str(buffer_dir / "enable")] = {
            "before": control_values["enable"],
            "after": "1",
        }
        return {
            "identity": dict(self.ops.device_identity(device_path)),
            "scan_elements": scan_elements,
            "layout": {
                "frame_size": layout.frame_size,
                "timestamp_unit": layout.timestamp_unit,
                "clock_id": layout.clock_id,
                "timestamp_clock_attribute": timestamp_clock_attribute,
                "channels": [asdict(channel) for channel in layout.channels],
            },
            "scale_offset_observed": scale_offset,
            "rate_attributes_read_only": rate_values,
            "requested_frequency_hz": requested_frequency,
            "effective_frequency_hz": effective_frequency,
            "sampling_frequency_available": available_frequencies,
            "rate_eligible": rate_eligible,
            "buffer_controls": control_values,
            "buffer_request": {"length": request["length"], "watermark": request["watermark"]},
            "write_plan": [
                {"path": path, **values}
                for path, values in sorted(
                    write_candidates.items(),
                    key=lambda entry: (_write_phase(Path(entry[0])), entry[0]),
                )
                if values["before"] != values["after"]
            ],
        }

    @staticmethod
    def _numeric(value: str, name: str) -> float:
        try:
            result = float(value)
        except (ValueError, TypeError, OverflowError) as exc:
            raise IioPlanError(f"{name} is not numeric") from exc
        if not math.isfinite(result):
            raise IioPlanError(f"{name} is not finite")
        return result

    @staticmethod
    def _resolve_clock_id(requested: str, observed: str) -> str:
        aliases = {
            "monotonic": "CLOCK_MONOTONIC",
            "monotonic_raw": "CLOCK_MONOTONIC_RAW",
            "boottime": "CLOCK_BOOTTIME",
            "realtime": "CLOCK_REALTIME",
        }
        observed_value = observed.strip()
        normalized = aliases.get(observed_value.casefold(), observed_value)
        if requested != normalized:
            raise IioPlanError(
                f"requested timestamp clock {requested!r} differs from current_timestamp_clock "
                f"{observed_value!r} ({normalized})"
            )
        return normalized

    @staticmethod
    def _check_rate_eligibility(plan: dict[str, Any]) -> None:
        ineligible = [
            item["path"]
            for item in plan["devices"]
            if item.get("requested_frequency_hz") is not None
            and item.get("rate_eligible") is not True
        ]
        if ineligible:
            raise IioPlanError(
                "requested ODR is not available and effective at "
                + ", ".join(ineligible)
                + "; this lifecycle never writes sampling_frequency"
            )

    @classmethod
    def _finite_float(cls, value: str, name: str) -> float:
        return cls._numeric(value, name)

    def _read_required(self, path: Path) -> str:
        try:
            value = self.ops.read_text(path).strip()
        except (OSError, UnicodeError, ValueError) as exc:
            raise IioPlanError(f"cannot read required attribute {path}: {exc}") from exc
        if not value:
            raise IioPlanError(f"required attribute {path} is empty")
        return value

    @staticmethod
    def _require_device_attribute_path(device_path: Path, attribute_path: Path) -> None:
        if not attribute_path.is_absolute():
            raise IioPlanError(f"attribute path must be absolute: {attribute_path}")
        try:
            attribute_path.relative_to(device_path)
        except ValueError as exc:
            raise IioPlanError(
                f"attribute path escapes selected IIO device: {attribute_path}"
            ) from exc

    def _require_writable(self, path: Path) -> None:
        try:
            writable = self.ops.is_writable(path)
        except OSError as exc:
            raise IioPlanError(f"cannot check write access for {path}: {exc}") from exc
        if writable is not True:
            raise IioPlanError(f"required control is not writable by this process: {path}")

    def apply(
        self,
        expected_sha256: str,
        journal_callback,
        *,
        stop_requested: Callable[[], bool] = lambda: False,
    ) -> list[tuple[str, int, IioBufferProvider]]:
        """Apply exactly the displayed plan after digest confirmation.

        This method can write sysfs if called against a physical plan. A separate
        operator authorization is required before invoking it on real hardware.
        """
        if self._applied or self._recovery_errors is not None:
            raise IioLifecycleError("lifecycle may be applied only once")
        plan = self.plan_dict()
        actual_digest = self.plan_sha256
        if not isinstance(expected_sha256, str) or expected_sha256 != actual_digest:
            raise IioPlanMismatchError("explicit plan SHA-256 does not match the displayed plan")
        self._check_rate_eligibility(plan)
        # Re-read immediately before any side effect; abort on any state drift.
        fresh = self._build_snapshot()
        if hashlib.sha256(_canonical_json(fresh)).hexdigest() != actual_digest:
            raise IioPlanMismatchError("device/HAL/FD state changed since the read-only plan")
        was_active = plan["hal"]["initial_state"] == "active"
        try:
            journal_callback(
                {
                    "event": "hal_stop_before",
                    "service": plan["hal"]["service"],
                    "was_active": was_active,
                }
            )
            _check_stop_requested(stop_requested)
            self._hal_was_active = was_active
            stopped = was_active and self.hal.stop_if_active()
            if stopped != self._hal_was_active:
                raise IioPlanMismatchError("HAL state changed between planning and apply")
            journal_callback(
                {"event": "hal_stop_after", "service": _HAL_NAME, "stopped_by_run": stopped}
            )
            if self.hal.state() != "inactive":
                raise IioOwnershipError("Sensor HAL did not reach inactive state")
            self._hal_quiesced = True
            _check_stop_requested(stop_requested)
            self._verify_no_open_devices()
            self._verify_snapshot_controls(plan)
            self._perform_writes(plan, journal_callback, stop_requested)
            for request in self._request["devices"]:
                device_path = Path(request["path"])
                devnode = Path("/dev") / device_path.name
                self._require_empty_probe(devnode)
                layout = self._layout_for_request(request, device_path)
                _check_stop_requested(stop_requested)
                stream = self.ops.open_device(devnode)
                self._opened.append((device_path, stream, None))  # provider filled below
                _check_stop_requested(stop_requested)
                provider = IioBufferProvider(
                    stream,
                    layout,
                    source=f"iio:{devnode}",
                    owns_stream=True,
                    frames_per_batch=int(request.get("frames_per_batch", 64)),
                    expected_frequency_hz=request.get("requested_frequency_hz"),
                )
                self._opened[-1] = (device_path, stream, provider)
            self._applied = True
            return [
                (str(path), int(stream.fileno()), provider)
                for path, stream, provider in self._opened
            ]
        except BaseException as exc:
            recovery_errors = self.restore(journal_callback)
            if recovery_errors:
                raise IioLifecycleRecoveryError(exc, recovery_errors) from exc
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            if isinstance(exc, IioLifecycleError):
                raise
            raise IioLifecycleError(f"IIO apply failed: {exc}") from exc

    def _layout_for_request(self, request: dict[str, Any], device_path: Path) -> IioScanLayout:
        device_info = inspect_device(device_path)
        timestamp_clock_attribute = device_info.attributes.get("current_timestamp_clock")
        if not timestamp_clock_attribute:
            raise IioPlanError("timestamp clock disappeared before opening IIO buffer")
        return IioScanLayout.from_device_info(
            device_info,
            timestamp_unit=request["timestamp_unit"],
            clock_id=self._resolve_clock_id(request["clock_id"], timestamp_clock_attribute),
            enabled_channel_names=set(request["channels"]),
        )

    def _verify_snapshot_controls(self, plan: dict[str, Any]) -> None:
        for planned, request in zip(plan["devices"], self._request["devices"]):
            device_path = Path(request["path"])
            current = self._read_device_attributes(device_path, request)
            expected = planned["attributes"]
            for key in (
                "identity",
                "scan_elements",
                "layout",
                "scale_offset_observed",
                "rate_attributes_read_only",
                "requested_frequency_hz",
                "effective_frequency_hz",
                "sampling_frequency_available",
                "rate_eligible",
                "buffer_controls",
            ):
                actual = current["identity"] if key == "identity" else current[key]
                if actual != expected[key]:
                    raise IioPlanMismatchError(f"{device_path} {key} changed since planning")

    def _verify_no_open_devices(self) -> None:
        for request in self._request["devices"]:
            self._require_empty_probe(Path("/dev") / Path(request["path"]).name)

    def _require_empty_probe(self, devnode: Path) -> None:
        probe = self.ops.probe_device_fds(devnode)
        if not isinstance(probe, IioFdProbeResult) or not probe.complete:
            raise IioOwnershipError(
                f"cannot confirm exclusive access to {devnode}: "
                f"{getattr(probe, 'error', None) or 'fd probe incomplete'}"
            )
        if probe.owners:
            raise IioOwnershipError(
                f"another process has {devnode} open: "
                + ", ".join(f"{o.comm}[{o.pid}] fd={o.fd}" for o in probe.owners)
            )

    def _perform_writes(
        self, plan: dict[str, Any], journal_callback, stop_requested: Callable[[], bool]
    ) -> None:
        writes = [
            (Path(device["path"]), item)
            for device in plan["devices"]
            for item in device["attributes"]["write_plan"]
        ]
        # Plan all writes from the confirmed snapshot. Configure all devices
        # before enabling any buffer, with an explicit order between controls.
        writes.sort(key=lambda entry: _write_phase(Path(entry[1]["path"])))
        for device_path, item in writes:
            if _write_phase(Path(item["path"])) < 3:
                self._write_one(device_path, item, journal_callback, stop_requested)

        for device, request in zip(plan["devices"], self._request["devices"]):
            device_path = Path(request["path"])
            observed = self._read_device_attributes(device_path, request)
            expected = device["attributes"]
            if (
                observed["identity"] != expected["identity"]
                or observed["layout"] != expected["layout"]
                or observed["buffer_controls"]["enable"] != "0"
                or any(_write_phase(Path(item["path"])) < 3 for item in observed["write_plan"])
            ):
                raise IioLifecycleError(f"configured IIO controls did not verify at {device_path}")

        for device_path, item in writes:
            if _write_phase(Path(item["path"])) == 3:
                self._write_one(device_path, item, journal_callback, stop_requested)

    def _write_one(
        self,
        device_path: Path,
        item: dict[str, str],
        journal_callback,
        stop_requested: Callable[[], bool],
    ) -> None:
        path = Path(item["path"])
        before, after = item["before"], item["after"]
        if before == after:
            return
        observed = self._read_required(path)
        if observed != before:
            raise IioPlanMismatchError(
                f"control changed before write at {path}: expected {before!r}, got {observed!r}"
            )
        _check_stop_requested(stop_requested)
        self._journal(journal_callback, "before_write", path, before, after)
        # Track the attempted write before calling the OS. A short or failed
        # sysfs write may have changed the value before raising.
        self._written.append((device_path, str(path), before, after))
        if path.name == "enable" and path.parent.name == "buffer" and after == "1":
            self._enabled_paths.add(path)
        self.ops.write_text(path, after)
        self._journal(journal_callback, "after_write", path, before, after)
        observed = self._read_required(path)
        if observed != after:
            raise IioLifecycleError(
                f"write verification failed for {path}: expected {after}, got {observed}"
            )

    @staticmethod
    def _journal(callback, event: str, path: Path, before: str, after: str) -> None:
        callback({"event": event, "path": str(path), "before": before, "after": after})

    def restore(self, journal_callback=lambda _event: None) -> list[str]:
        """Attempt recovery once and retain the outcome for subsequent callers."""
        if self._recovery_errors is None:
            self._recovery_errors = tuple(self._rollback(journal_callback))
        return list(self._recovery_errors)

    def _rollback(self, journal_callback) -> list[str]:
        errors: list[str] = []
        still_open = []
        failed_devices: set[Path] = set()
        for device_path, stream, provider in reversed(self._opened):
            try:
                if provider is None:
                    stream.close()
                else:
                    provider.stop()
            except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - isolate other devices
                errors.append(f"close provider for {device_path}: {type(exc).__name__}: {exc}")
                still_open.append((device_path, stream, provider))
                failed_devices.add(device_path)
        self._opened = list(reversed(still_open))

        if self._hal_quiesced and self._snapshot is not None:
            for device in self._snapshot["devices"]:
                path = Path(device["path"])
                if path in failed_devices:
                    continue
                try:
                    if self.ops.device_identity(path) != device["attributes"]["identity"]:
                        raise IioOwnershipError("IIO device identity changed")
                    self._require_empty_probe(Path(device["devnode"]))
                except Exception as exc:  # noqa: BLE001 - isolate an unverifiable device
                    errors.append(f"verify safe recovery at {path}: {exc}")
                    failed_devices.add(path)

        for device_path, path_text, _before, after in reversed(self._written):
            if device_path in failed_devices:
                continue
            path = Path(path_text)
            if path.name == "enable" and path.parent.name == "buffer" and after == "1":
                try:
                    current = self._read_required(path)
                    if current == "1":
                        self._journal(journal_callback, "before_restore", path, current, "0")
                        self.ops.write_text(path, "0")
                        self._journal(journal_callback, "after_restore", path, current, "0")
                        if self._read_required(path) != "0":
                            raise IioLifecycleError("buffer did not disable")
                    elif current != "0":
                        raise IioLifecycleError(f"unexpected buffer enable readback {current!r}")
                    self._enabled_paths.discard(path)
                except (OSError, IioLifecycleError) as exc:
                    errors.append(f"disable buffer {path}: {exc}")
                    failed_devices.add(device_path)
        touched = {device for device, *_ in self._written}
        for device_path in sorted(touched - failed_devices):
            enable = device_path / "buffer" / "enable"
            try:
                if self._read_required(enable) != "0":
                    raise IioLifecycleError("buffer not verified disabled")
            except (OSError, IioLifecycleError) as exc:
                errors.append(f"verify disabled {enable}: {exc}")
                failed_devices.add(device_path)
        for device_path, path_text, before, after in reversed(self._written):
            path = Path(path_text)
            if device_path in failed_devices:
                continue
            if path.name == "enable" and path.parent.name == "buffer":
                continue
            try:
                current = self._read_required(path)
                if current == before:
                    continue
                if current != after:
                    raise IioLifecycleError(
                        f"refusing to overwrite unexpected {path} value {current!r}"
                    )
                self._journal(journal_callback, "before_restore", path, current, before)
                self.ops.write_text(path, before)
                self._journal(journal_callback, "after_restore", path, current, before)
                if self._read_required(path) != before:
                    raise IioLifecycleError(f"restore verification failed for {path}")
            except (OSError, IioLifecycleError) as exc:
                errors.append(f"restore {path}: {exc}")
                failed_devices.add(device_path)

        # Drivers can change another control as a side effect of a write. Check
        # the initial configuration and FD ownership before restoring the HAL.
        if self._hal_quiesced and self._snapshot is not None:
            for device in self._snapshot["devices"]:
                path = Path(device["path"])
                if path in failed_devices:
                    continue
                attrs = device["attributes"]
                try:
                    if self.ops.device_identity(path) != attrs["identity"]:
                        raise IioOwnershipError("IIO device identity changed")
                    self._require_empty_probe(Path(device["devnode"]))
                except Exception as exc:  # noqa: BLE001 - block HAL when ownership is uncertain
                    errors.append(f"verify released {path}: {exc}")
                baseline = {
                    path / "buffer" / key: value for key, value in attrs["buffer_controls"].items()
                }
                baseline.update(
                    (path / "scan_elements" / f"{name}_en", element["en"])
                    for name, element in attrs["scan_elements"].items()
                )
                for control, original in baseline.items():
                    try:
                        if self._read_required(control) != original:
                            raise IioLifecycleError(f"expected original value {original!r}")
                    except (OSError, IioLifecycleError) as exc:
                        errors.append(f"verify restored {control}: {exc}")

        # Never restart HAL while any collector-owned buffer may remain enabled.
        if self._hal_was_active is not None:
            if self._opened or self._enabled_paths or errors:
                errors.append(
                    "did not restart Sensor HAL because IIO resources or settings did not restore"
                )
            else:
                try:
                    errors.extend(self.hal.restore(self._hal_was_active))
                except Exception as exc:  # noqa: BLE001 - preserve HAL recovery diagnostics
                    errors.append(f"could not restore Sensor HAL: {exc}")
        return errors
