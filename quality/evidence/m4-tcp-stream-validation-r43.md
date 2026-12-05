# M4 TCP continuous capture validation (review fixes)

- Implementation commit: `b3aaf1e755b547e7983f69146df7a0d5cf3ccff5`.
- Scope: TCP transport reset recovery; fixed-size capture-log hashing; explicit open-ended CLI opt-in; nonblank measured provenance validation.
- Focused command: `.venv/bin/python -m pytest -q tests/test_tcp_provider.py tests/test_streaming.py` — **16 passed**, exit 0.
- Full regression command: `.venv/bin/python -m pytest -q` — **154 passed**, exit 0.
- Lint command: `.venv/bin/ruff check src tests` — **passed**, exit 0.
- Requirement command: `/tmp/maef-0.2.2-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` — **VALID**, 43 requirements, 0 issues, process exit 0. Machine output: [`m4-tcp-requirement-check-r43.json`](m4-tcp-requirement-check-r43.json).
- `git diff --check` — passed before commit.
- The added large-log regression test checks finalization without `Path.read_bytes`; the TCP reset test proves a reset is surfaced as a gap and the next read reconnects. An initial local run of the new large-log test exposed a missing test-module `Path` import; fixed before the frozen 16/154 passing runs. This was a test-authoring error, not a product failure.
- Validation uses local loopback and deterministic fixtures only. TCP provenance is `unspecified`; fake source is `simulated`. No physical hardware/configuration/real capture result is claimed.
- Remaining software work: event pre/post buffer and live GUI capture. Real Linux driver/device behavior, measured ODR/scale/bandwidth/FIFO, sustained-stream completeness and physical reconnect remain unverified.
