# Local Validation Edition 0.1 — MAEF / requirements evidence

- Code implementation: `7a2c9ff9e4e40cf7303e48510dbf061e5e90cd83` on `feat/local-validation-edition-0.1`.
- Approved requirement: `REQ-IMU-044`; state `IMPLEMENTED`, product acceptance remains `NOT_ASSESSED`.
- MAEF requirement check: `/tmp/maef-0.2.3-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md`; status `VALID`, reported exit code `0`, 44 requirements, no issues; process exit `0`. This is a formatting/reference check, not product acceptance.
- MAEF progress: revision 66 recorded with `/tmp/maef-0.2.3-venv/bin/maef progress record`; `progress check --project .` reports `VALID`, exit `0`, 5 changes / 27 tasks / 131 test records. Formal acceptance is `NOT_ASSESSED` and the local-validation task remains `IN_PROGRESS` pending PR/CI/review/integration.
- MAEF recovery: `/tmp/maef-0.2.3-venv/bin/maef progress recover --project . --summary` reports `NEEDS_REVALIDATION`, exit `1`, revision 66, head `7a2c9ff9e4e40cf7303e48510dbf061e5e90cd83`, `ready_to_resume=false`. Stale historical evidence is retained. GitHub Issue #74 remains OPEN: https://github.com/zwdjoin/maef/issues/74 (`[P2] Separate allowed scope paths from stale evidence invalidation`).
- Installed CLI is MAEF 0.2.3. Its upstream `main` currently reports version 0.3.0 at `8d3d1b4b4c671004c9bc34764cc290c68589db5e`; no `v0.3.0` release was found. The installed native skill `maef:maef-native-development` was available and read for this task. No MAEF source was modified.
- M1 Windows/macOS acceptance and REQ-IMU-013 real calibration remain deferred; no device/TBOX or real recording was accessed. M5/M6 remain not started.
