# M4-HW01 execution evidence

Recorded 2026-12-06 Asia/Shanghai. This is software-fixture evidence only.

## Environment access check

- Current runtime is a Cloud x86_64 container, kernel `6.18.64`; this is not the user-described Android LXC target.
- `/home/nio/IMU_ENVIRONMENT_REPORT.md` is absent.
- `/sys/bus/iio/devices`, `/dev/iio:device*`, `/dev/bus/usb` and `adb` are unavailable; `tbox-8538` does not resolve in this runtime.
- No target IIO/sysfs/HAL node was read; no sensor service was contacted or changed; no hardware data file was produced.

## Software checks

Command:

```sh
.venv/bin/pytest -q tests/test_sysfs_provider.py tests/test_providers.py tests/test_streaming.py
```

Result: exit code 0; 29 passed.

MAEF requirement check:

```sh
/tmp/maef-0.2.3-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md
```

Result: `VALID`; process exit code 0. This validates registry structure only and does not establish requirement acceptance.

MAEF recovery:

```sh
/tmp/maef-0.2.3-venv/bin/maef progress recover --project . --summary
```

Result: revision 61, `NEEDS_REVALIDATION`, exit code 1. Historical evidence was preserved; the old invalidation behavior associated with Issue #74 was not bypassed.

## Scope

Fixtures verify explicit-path, read-only sysfs polling behavior, raw and converted values, requested/effective setting trace, host observation timing, gap reporting instead of fabricated data, unspecified source classification, and integration with the existing capture file formats. They do not verify device mapping, actual ODR, sensor clocks, physical units, hardware timing, missed samples, HAL access, or any collision/vibration performance.
