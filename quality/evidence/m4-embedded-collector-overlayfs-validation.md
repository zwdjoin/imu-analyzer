# Collector recording publication on OverlayFS

Date: 2026-12-07
Requirement: `REQ-IMU-045` (existing requirement; no new identifier)
Implementation commit tested: `f5ce773b0f139c79f72585f9de3ebbd9568af402`

## Reported target failure

The user ran the filesystem probe on the target TBOX: `tempfile.mkstemp`, `fsync`, and `os.replace` succeeded, while `os.link` failed with `PermissionError(13, EACCES)`. This is the reported real-device evidence that triggered the change. Codex did not access the TBOX and has not run a post-fix real-device capture.

## Change

`collector/imu_collector/recording.py::write_recording()` now publishes each completed same-directory temporary file with an exclusive atomic rename. Linux uses libc `renameat2` with `RENAME_NOREPLACE`; macOS and Windows use their exclusive rename equivalents. Unsupported platforms fail closed. It does not call `os.link()` or `os.replace()`.

The data file is fsynced and hashed before publication. It is atomically published without replacing an existing name, then its directory entry is fsynced before the sidecar is published the same way. The sidecar remains the final completion marker and records the SHA-256 of the data. Failures clean up only temporary or final files whose inode identity belongs to this attempt. An abrupt process exit after publishing data can leave an orphan data file and hidden temporary sidecar; no sidecar means incomplete, and a later attempt refuses to overwrite the orphan. Unknown partial files are not automatically removed because they may belong to another active capture.

No IIO collection, device configuration, HAL, or TCP protocol code changed.

## Software validation

All final test runs below used commit `f5ce773b0f139c79f72585f9de3ebbd9568af402`.

| Runtime | Command scope | Result | Raw output |
| --- | --- | --- | --- |
| Python 3.10.15 | Collector standard-library suite plus recording/C1 suite (including C1/C2/C3/C4 compatible modules) | 66 tests passed | `m4-embedded-collector-overlayfs-py310.log` |
| Python 3.11.18 | Full project suite, offscreen Qt | 274 passed, 29 subtests passed | `m4-embedded-collector-overlayfs-py311.log` |
| Python 3.12.14 | Full project suite, offscreen Qt | 274 passed, 29 subtests passed | `m4-embedded-collector-overlayfs-py312.log` |
| Project Ruff lint | `ruff check src tests collector scripts` | Passed | `m4-embedded-collector-overlayfs-ruff.log` |
| Changed production file format | `ruff format --check collector/imu_collector/recording.py` | Passed | `m4-embedded-collector-overlayfs-format.log` |
| MAEF requirement registry | `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` | VALID, exit 0 | `m4-embedded-collector-overlayfs-requirement-check-rev84.json` |
| MAEF progress before this update | `maef progress check --project /workspace/imu-analyzer` | VALID, exit 0 at revision 84; four existing tasks remain incomplete | `m4-embedded-collector-overlayfs-progress-check-rev84.json` |
| MAEF progress after this update | `maef progress check --project /workspace/imu-analyzer` | VALID, exit 0 at revision 85; the same four tasks remain incomplete | `m4-embedded-collector-overlayfs-progress-check-rev85.json` |
| Standalone deployment package | `.venv/bin/python scripts/build_imu_collector.py --output /tmp/imu-collector-overlayfs.pyz`; Python 3.10.15 `-S` version/help/capture-help smoke | Passed. Zipapp build identity `12bdab2472b140557e86b00cac825c01c4e7f59c`; 42,432 bytes; SHA-256 `9942787a7bb98e1ac855c85edf82e09a8f69f1c04293ecbecbe0dc0928137545` | `m4-embedded-collector-overlayfs-zipapp.log` |
| MAEF progress after package evidence | `maef progress check --project /workspace/imu-analyzer` | VALID, exit 0 at revision 86; task remains in progress for final PR/CI/review and TBOX retest | `m4-embedded-collector-overlayfs-progress-check-rev86.json` |

The Analyzer package declares Python `>=3.11`; therefore its full test suite is not a supported Python 3.10 target. Python 3.10 validation covers the independent Collector-compatible test set. The CI workflow runs Python 3.11/3.12 and requires Ruff lint. A repository-wide Ruff formatter check reports 44 pre-existing files needing formatting; they were not mass-formatted as part of this fix.

New regression cases cover JSON and CSV recording with `os.link` forced to fail, existing data and sidecar preservation, data and metadata write failures, sidecar publication failure, simultaneous writers racing for the same destination, abrupt process exit between data and sidecar publication, refusal to promote/overwrite an orphan, and SHA-256 equality between file, returned result, and sidecar.

The above are software tests on the development host and simulated filesystem conditions. They do not demonstrate that the real TBOX OverlayFS accepted the new rename syscall.

SHA-256 of retained raw outputs:

| Artifact | SHA-256 |
| --- | --- |
| Python 3.10.15 log | `53ef410121a053f2e7924b5de8e0f963a7d158291b14cadda2a6fabfb7656466` |
| Python 3.11.18 log | `f48197efbb99b9cef64f3fc06f8e94eb830d24bfbd2d672b675ceec5ada7b4f3` |
| Python 3.12.14 log | `21ac3bcbb520796fd24a57cdf9addb592998a8e1c6916ee12be1aa1d0c5d0d79` |
| Ruff lint log | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| Focused Ruff format log | `fd2299c9f1c6dc869070883e281051bfe93aacf66c1a3b0069f45b4aa410ca50` |
| MAEF requirement check output | `853cee6b99d8e9282eca00fbdc5a779fd93f949926b7dd9a8ccdfc09e61dc5ad` |
| MAEF progress check output | `b44da0d6a0e234eb81eebb872f8caef0a492bdea88df2274520cb489292562a9` |
| MAEF progress revision 85 check output | `6289f668acd4c929e1b39d74e372d6683edfa6aef4de977b76add60aae55e2b0` |
| Zipapp build/runtime smoke output | `68bfa75ac285dd1e9cca549de23fb225a7fbfb3298537665bb8954073ceaceeb` |
| MAEF progress revision 86 check output | `48137aec69d7c1106f089de9cd6f21fc38dbfb6a2c40660316efa77672002541` |

## Remaining validation

After the functional PR is merged, the operator should copy the rebuilt zipapp from the deployment instructions to TBOX and capture to fresh, nonexistent JSON and CSV output names. Confirm each command exits successfully, both data and `.metadata.json` exist, the sidecar hash equals `sha256sum` of the data file, and a second attempt with the same name is refused without changing either file. This is the required post-fix OverlayFS check; it remains pending. Do not reuse or delete an orphan from an interrupted capture without inspecting it.
