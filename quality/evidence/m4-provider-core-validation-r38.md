# M4 provider core validation (MAEF revision 38 input)

Implementation commit: `da2750343990b8fa5be217fec528656c61882c8a` on `feat/m4-provider-core`. This is software-only; no physical IIO device, hardware configuration, TCP peer, or real IMU capture was accessed.

## Delivered software slice

- Pull-based `Provider` lifecycle, sequenced `ProviderBatch`, independent ACC/GYRO/temperature time axes, requested/effective configuration status, and `RecordingAssembler` into the existing `ImuRecording`/CSV/sidecar model.
- Deterministic fake provider and injected virtual-IIO scan decoder. Virtual IIO never discovers or opens system devices and never writes sysfs.
- Provenance distinguishes `simulated`, `measured`, and `unspecified`; explicit measured claims require a declaration and verification basis and remain marked unaudited. Report build identity is unknown when it cannot be established.
- Review fixes preserve batch integrity: per-sensor unit/clock identity changes are rejected; sequence gaps count missing batches without inventing missing samples; clock metadata is kept per batch.

## Verification at the implementation commit

- `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q`: **138 passed in 3.76 s**.
- `.venv/bin/ruff check src tests`: passed.
- `git diff --check`: passed.
- `/tmp/maef-0.2.2-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md`: **VALID**, 43 requirements, 0 issues, process exit 0. Raw JSON: `m4-provider-core-requirement-check-r38.json`.
- Independent read-only review of provider code at `8a866a4bb6d70a1d499f407cc4b9f6ca6238cdae` confirmed the three reported integrity fixes; no blocker remained. The subsequent commit `da27503` changed requirements/handover text only.

## MAEF recovery and remaining limits

- MAEF upstream 0.2.2 is commit `21d5518355ee00856278799b97cc71cd9b126a6e`. PR #69 closed Issue #64 and changed recovery to distinguish current required evidence from superseded historical evidence.
- Before refreshing the affected M3/M4 task records, official 0.2.2 recovery at this implementation commit reported revision 37 `NEEDS_REVALIDATION` / exit 1, 63 stale tests and 21 stale tasks; the three M3 tasks and M4 provider task are affected by paths changed in this batch. The 17 unrelated stale M1/M2 tasks remain preserved.
- PR #30 is open and has not yet passed its final-head CI/review or integration.
- No live `/dev/iio` adapter, TCP stream, streaming GUI, reconnect loop, continuous bounded recorder, or pre/post event buffer is delivered in this slice. Real device/configuration/collection validation remains unavailable and separately authorized. REQ-026–028 original real-stream/hardware criteria remain unchanged; REQ-029 and M5/M6 remain unauthorized.
