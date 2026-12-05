# M4 TCP continuous capture validation (final review follow-up)

- Implementation commit: `541c17e395cda3faef12748620a1119392219332`.
- Focused command: `.venv/bin/python -m pytest -q tests/test_tcp_provider.py tests/test_streaming.py` — **17 passed**, exit 0.
- Full regression: `.venv/bin/python -m pytest -q` — **155 passed**, exit 0.
- Lint: `.venv/bin/ruff check src tests` — **passed**, exit 0.
- MAEF registry: `/tmp/maef-0.2.2-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` — **VALID**, 43 requirements, 0 issues, process exit 0. Raw output: [`m4-tcp-requirement-check-r45.json`](m4-tcp-requirement-check-r45.json).
- Added coverage for normal EOF in the middle of a JSON record: the incomplete batch is explicitly discarded as a stream gap, reconnect follows, and the next valid record is retained. Existing reset, reconnect, timeout, strict parser, source/provenance, bounded hashing, explicit unbounded opt-in and interrupted-file tests remain passing.
- No physical device, hardware configuration, or real sensor capture was used. TCP source is `unspecified`; fake source remains `simulated`.
- M4 still needs the event pre/post buffer and live GUI capture workflow. Physical ODR/scale/bandwidth/FIFO, long-duration throughput and real disconnect acceptance remain deferred to separately authorized device access.
