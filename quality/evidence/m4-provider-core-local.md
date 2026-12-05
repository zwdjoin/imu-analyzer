# M4 Provider Core Local Evidence

Recorded: 2026-12-05. Scope: software-only provider/recording provenance slice for REQ-IMU-024 and REQ-IMU-025. No real IIO device, TCP peer, hardware configuration write, or physical sensor was accessed.

## Implemented slice

- `Provider` defines start/read/stop and independent `ProviderBatch` objects for ACC, GYRO and temperature. Each sensor retains its own timestamp vector and unit. Missing groups stay missing; sequence discontinuities become explicit gap metadata and samples are never filled.
- `CaptureConfiguration` keeps requested and effective values separate, with effective status `observed`, `simulated` or `unknown`. Fake provider settings are marked simulated; the injectable virtual-IIO decoder leaves effective device settings unknown.
- `IioBufferProvider` decodes an injected binary scan stream with explicit channel offsets, scalar format, scale and offset. It rejects invalid/overlapping layouts, truncated frames and non-increasing timestamps. It does not discover devices, open `/dev/iio:*`, or write sysfs.
- `RecordingAssembler` reuses `ImuRecording`; CSV sample columns remain unchanged. Sidecar v2 adds provenance, independent temperature samples, clock/configuration details and gaps. Legacy sidecar/source behavior remains readable; non-simulator legacy imports remain unspecified.
- `measured` requires explicit declaration and verification-basis fields. Reports state that this declaration has not been independently audited. Fake and virtual-IIO providers are always simulated.
- Recording fingerprint v2 covers explicit source classification/declaration and optional temperature clock/data. Analysis reports carry package version, source revision, and a build commit only when supplied by the build environment or a clean source tree; unavailable build commits are unknown.

## Verification

- `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q`: **135 passed in 3.69s**. This full run covered provider code, M1–M3 regressions, CSV/sidecar, event CLI/GUI and report serialization. It preceded only the final equivalent `zip`→`itertools.pairwise` cleanup in the IIO layout overlap check.
- After that cleanup, `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_providers.py`: **9 passed**; `.venv/bin/ruff check src tests`: passed; `git diff --check`: passed.
- `/tmp/maef-0.2.1-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md`: **VALID**, 43 requirements, 0 issues, exit 0. Exact output is `m4-provider-core-requirement-check.json`.
- MAEF official recovery using isolated 0.2.1 at the clean PR #29 merge baseline: `NEEDS_REVALIDATION`, exit 1, revision 36, 59 stale tests, 17 stale tasks, `ready_to_resume=false`. Exact summary is `m4-recovery-r36.json`. Historical records remain intact; this does not block independent M4 software work.

## Limitations

This is provider/data-model plumbing, not a deployable Linux hardware adapter. No IIO sysfs discovery, device-specific scan-layout discovery, TCP transport, reconnect workflow, live GUI, bounded ring buffer, or measured recording exists in this slice. The decoder's virtual layout tests verify software byte decoding only; they do not verify actual ASM330/IIO driver layout, ODR, scale, bandwidth, FIFO, clocks, loss rates, or capture reliability.
