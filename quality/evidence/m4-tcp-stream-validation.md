# M4 TCP continuous capture validation

- Implementation commit: `c2cff07f43b18513f30b7830b5bbe1ccf10ba64a`.
- Scope: bounded TCP JSON provider; reconnect and gap reporting; CLI continuous capture; incremental CSV/sidecar and per-batch JSONL; provenance and cancellation-safe writer behavior. No real IIO device, hardware configuration write, physical capture, or measured dataset was used.
- Targeted command: `.venv/bin/python -m pytest -q tests/test_tcp_provider.py tests/test_streaming.py` — **12 passed**, exit 0.
- Full regression command: `.venv/bin/python -m pytest -q` — **150 passed**, exit 0.
- Lint command: `.venv/bin/ruff check src tests` — **passed**, exit 0.
- Requirement command: `/tmp/maef-0.2.2-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` — **VALID**, 43 requirements, 0 issues, process exit 0. Machine output: [`m4-tcp-requirement-check.json`](m4-tcp-requirement-check.json).
- `git diff --check` — passed before the implementation commit.
- TCP protocol and capture tests use a local loopback server and deterministic batches. TCP source remains `unspecified`; fake data remains `simulated`. These results establish software behavior only.
- Remaining M4 software work: bounded event pre/post buffer and live GUI workflow. Remaining REQ-025/026/028 acceptance: actual Linux device/driver, physical stream, effective ODR/scale/bandwidth/FIFO, sustained-rate completeness and real disconnect behavior. No such results are claimed here.
