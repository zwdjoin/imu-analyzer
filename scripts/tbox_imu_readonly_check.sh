#!/bin/sh
# One-shot, read-only TBOX runtime and IIO metadata report for copy/paste.
set -eu

collector=${1:-./imu-collector.pyz}
python=${PYTHON:-python3.10}
iio_root=${IMU_IIO_SYSFS_ROOT:-/sys/bus/iio/devices}

printf '%s\n' '=== TBOX runtime ==='
uname -a
"$python" - "$collector" <<'PY'
import hashlib
import os
import platform
import sys

path = sys.argv[1]
print("python_version:", sys.version.replace("\n", " "))
print("machine:", platform.machine())
print("libc:", platform.libc_ver())
print("collector_path:", os.path.abspath(path))
try:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    print("collector_sha256:", digest.hexdigest())
except OSError as exc:
    print("collector_sha256_error:", exc)
    raise SystemExit(2)
PY

printf '\n%s\n' '=== Collector build ==='
"$python" "$collector" version

printf '\n%s\n' '=== Read-only IIO discovery (metadata and access checks only) ==='
"$python" "$collector" discover --root "$iio_root" --json

printf '\n%s\n' '=== End of report; no raw samples or buffer controls were read ==='
