# C5 plan digest and live output preflight

- Issue: [#52](https://github.com/zwdjoin/imu-analyzer/issues/52)
- Implementation source commit: `a3b17a867901335cb0f353af9417b2a7a4b4577b`
- Scope: separate stable operator-approved capture settings and the existing lifecycle/hardware snapshot from transient output-directory preflight values.
- Behavior: `plan-iio-buffer` still displays the live free-space, writability, and output/sidecar existence checks. Those `output_preflight` values no longer participate in `plan_sha256`. The execute path rebuilds the plan, rejects any current preflight blocker, creates/checks the output directory, then rechecks actual free space against `max_output_bytes` before checking cancellation or entering `lifecycle.apply`.
- Stable digest coverage: operation/schema, lifecycle snapshot, capture duration/sample/output-size/batch/output path/TCP/queue settings. Existing tests ensure output path and capture limits still change the digest.
- Regression cases: safe free-space drift preserves the digest and passes both fresh preflights; below-limit space rejects before lifecycle apply; output or metadata sidecar appearing after approval rejects before lifecycle apply; free-space values remain visible in plan output.
- Synthetic Collector regression on exact source commit: `PYTHONPATH=collector .venv/bin/python -m pytest -q tests/collector` — 137 passed, 23 subtests. Log SHA-256: `9299c7dd278f67dcb5cd695cb9a81ce3ae34e1a4553875014b6113ef5a7ba486`.
- Targeted Ruff passed; log SHA-256: `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18`. Ruff format check passed; log SHA-256: `eee76f865de5a9f2456950f710ae5d5f9b5bd0ea02aa54f614c5eed6642a0bfd`.
- MAEF requirement check: VALID, exit 0, 45 requirements; JSON SHA-256: `d0038f4a13876677a983f4fd07d911addabc18bc16b854924a5c4d1099ecdb53`.
- The separate repository-wide Ruff command reports one pre-existing import-sort issue in untouched `quality/evidence/m4-embedded-collector-c4-soak.py`; no unrelated file was changed or formatted.
- Python 3.10 was not installed in this workspace. No claim of Python 3.10 execution or target TBOX validation is made; CI and the collector's Python 3.10 compatibility still need review on the final PR head.
- Hardware boundary: no TBOX access, sysfs write, HAL/Buffer operation, real IIO open, or hardware capture occurred. The five-round TBOX evidence is the operator report already attached to Issue #52; this patch is validated only with synthetic fixtures.
- No requirement status was raised; REQ-IMU-045 remains APPROVED and hardware acceptance remains outstanding.
