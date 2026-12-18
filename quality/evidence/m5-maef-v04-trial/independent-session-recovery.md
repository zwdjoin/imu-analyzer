# Independent-session recovery and MAEF 0.3.29 check

## Product recovery

- Independently checked the live IMU Analyzer `main` at `bd1d49253a6850f4beca5acb66407ed3410abbfc`, not the stale local work branch. PR #55 head `3db62e1409566196e518e40918d289f189e019d0` is merged at that SHA. Its Python 3.11/3.12 CI run `50236890800` and merge push run `50237116193` succeeded. PR #55’s GitHub formal review list was empty; its review-followup file documents technical review separately.
- REQ-IMU-030 is approved and M5-A/M5-B software is implemented and integrated by PR #55. Formal product acceptance remains NOT_ASSESSED; no human-verified measured set or real-world performance evidence exists. M4 hardware acceptance remains open; no hardware was accessed. M5-A/M5-B delivery does not mean all M5 is accepted; other M5 requirements are not authorized.
- This recovery required no user-provided historical details after the explicit implementation authorization. No MAEF or product history was bulk-restored.

## Fixed candidate and isolation

- Candidate source: `zwdjoin/maef`, `develop/v0.4-optimization`, commit `769783e379f06f546958e797255659c69088f005`, package version 0.3.29. Installed in `/tmp/maef-v04329-769783e-venv`; product snapshot and skill copy were separately isolated. The formal project config remains MAEF 0.3.16, 45 requirements, progress revision 100; its tracked files were not modified.
- Project audit passed and requirement check passed on the recovered product snapshot. Skill source and isolated installed copy were file-verified (SHA-256 `1ea183eaff3222d44b9a0d90b4b5abc41f4e6a391d341ec6faebbe947c91995a`). Explicit file read was verified; host discovery/native Skill loading remains UNKNOWN. Model identity, token counters, and CPU/memory/I/O resource measurements remain UNKNOWN.

## Progress-check INVALID cause

- On the main-only product snapshot, MAEF 0.3.29 `progress check` returned `INVALID`, exit 1, at revision 100: 66 of 67 distinct ledger-referenced commit objects were unavailable in the shallow evidence view. The parsed ledger contained 35 tasks and 245 test records.
- Read-only inspection found 53 published GitHub PR head refs. Fetching those refs into the isolated local object database made the same check return `VALID_WITH_HISTORICAL_WARNINGS`, exit 0, with four historical commit-object warnings. The exact original and rerun JSON outputs remain task-local `/tmp/maef-check.json` and `/tmp/maef-check-after-prrefs.json`; the current worktree records their factual summary without copying the candidate ledger/config into the product branch.
- The observed cause is missing historical Git objects/ref visibility in the initial snapshot. The ledger parsed and remained unchanged; the result does not demonstrate a candidate framework defect. Four residual warnings remain as historical evidence gaps. No prior result was rewritten, no state was fabricated, and no gate was bypassed.
- Candidate `progress recover` returned `NEEDS_REVALIDATION` / exit 1 with historical unresolved test/task records and checkpoint freshness unknown because no matching live PR state was available to that local CLI. This was retained as a historical recovery result, not treated as a current product failure or repaired through bulk backfill.

## Session boundaries and resources

- One primary agent performed this session; no user history supplement was needed. No real TBOX, IIO, HAL, vehicle, GUI, UIM, MAEF main, formal MAEF installation, or MAEF PR was touched.
- Available command-level evidence: focused `tests/test_dataset.py tests/test_req_imu_030_demo.py` ran 17 tests successfully in 3.87 s; manual Demo command completed in about 3.3 s. These are command durations, not total engineering effort or machine resource usage. Active work time, native token use, CPU, memory, and I/O totals are UNKNOWN.
- No reproducible MAEF defect was found. Historical source files retain their original snapshots; this record is the current-session recovery account.
