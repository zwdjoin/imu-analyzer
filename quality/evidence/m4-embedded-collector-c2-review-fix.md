# C2 independent review finding and fix

Review target: `94fc489eda63a3d92b71ed6c5c18010d25f72755`  
Fix commit: `d18e2794e5e150ed5c3af5438e583530ecca4990`  
Reviewer: independent read-only reviewer `/root/review_m4_hw01`  
Review status on the fix commit: independently re-reviewed; no remaining blockers.

## Blocking finding

The reader treated every falsy `stream.read()` result as EOF. Python unbuffered `FileIO.read()` on a nonblocking descriptor returns `None` when no bytes are ready. At the reviewed commit, a temporary empty interval could therefore look like end-of-stream, and a partially read scan could be mishandled.

## Fix

`IioBufferProvider.read_batch()` now treats `None` as would-block, keeps any partial scan bytes and reports `TimeoutError` if no complete scan is available. Empty `b""` remains EOF. Added a custom None-returning stream regression and an actual local nonblocking pipe test that exercises unbuffered `FileIO`, a temporary empty interval, a partial scan, and completion after the remaining bytes arrive. The pipe test opens no device or sysfs path.

The reviewer also noted that `open_readonly()` accepts an injected, caller-constructed `BufferOwnershipReport` without authenticating its provenance. The generic `inspect_buffer_state()` never produces a safe report: owner/exclusive/HAL fields stay unknown and the generic path fails closed. No CLI/config path creates a positive ownership report. Treat that parameter as a trust boundary for a future platform-specific adapter; this code does not claim generic Linux can establish ownership.

## Revalidation on fix commit

| Check | Result |
|---|---|
| Python 3.10.15 C2 unittest | 20 passed, exit 0 |
| Python 3.11.18 full suite | 223 passed and 9 subtests, exit 0 |
| CI-equivalent Collector subset | 37 passed and 9 subtests, exit 0 |
| Ruff and format | pass, exit 0 |

Raw test output is stored under `quality/evidence/m4-embedded-collector-c2-*-d18e279.log`. It uses temporary fixtures and a local pipe only. No TBOX, `/sys/bus/iio/devices`, `/dev/iio:*`, HAL or sensor was accessed. The independent reviewer re-reviewed the exact fixed SHA and reported no remaining blockers; the caller-constructed ownership report remains only the documented caller-trust boundary.
