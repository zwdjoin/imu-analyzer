# M2 software acceptance audit — MAEF evidence

- Project main at audit: `dc86960e43195a6f090b910e95952c955300ed87` (PR #22 merged).
- Installed CLI: `maef 0.1.0` from the existing `/workspace/.imu-analyzer-tools/maef-6b4f7ce-venv`.
- Requirement command: `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` — `VALID`, 43 requirements, 0 issues, process exit 0. Full machine output is in `m2-software-acceptance-requirement-check.json`. The checker validates registry shape and field presence only; it does not authenticate acceptance or evidence.
- Progress before checkpoint: revision 29, `VALID` / exit 0, 19 tasks / 55 tests, execution `INCOMPLETE` only for deferred M1 platform acceptance, acceptance `NOT_ASSESSED`.
- Remote recovery command: `maef progress recover --project . --remote --pr 22 --evidence-path .maef/progress.json --evidence-path quality/evidence` — `NEEDS_REVALIDATION`, process exit 1; 53 stale test records and 17 stale task records. No history, state, test or framework source was altered to hide this result.
- Upstream issue: https://github.com/zwdjoin/maef/issues/64 — OPEN; reproduces recovery blocked by superseded historical test evidence.
- PR #22: https://github.com/zwdjoin/imu-analyzer/pull/22, merged `dc86960e43195a6f090b910e95952c955300ed87`; head `8449616657e5d9dcf373aedae622a9ee731a488a`; CI run `47500050701`, Python 3.11 and 3.12 SUCCESS. PR conversation records independent technical review with no P1/P2 blockers; formal GitHub Reviews list is empty.
- MAEF progress checkpoint updated through `maef progress record` from revision 29 to 30. The record retained all 2 changes, 19 tasks and 55 test records; checkpoint directs the next session to the acceptance report and preserves all blockers. `maef progress check --project .` after record: VALID / exit 0; execution INCOMPLETE; acceptance NOT_ASSESSED.
- No product test suite was re-run for this documentation/acceptance audit; existing requirement-specific tests and exact PR CI evidence were reused. No product code changed.
- Formal status of REQ-IMU-013..018 remains IMPLEMENTED pending project acceptance authority confirmation; M3–M6 remain unauthorized.
