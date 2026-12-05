# M1 signal core revalidation

- MAEF task: `M1-SIGNAL-CORE`; prior stale VERIFYING lease was officially recovered by MAEF main 6b4f7ce to BLOCKED, then transitioned BLOCKED -> READY -> LEASED with a new fencing token 3 -> RUNNING.
- Revalidated source tree: `5195340e2b0a03aaf0d105a6f7397119a4ff920f`; commit content is identical to the working tree used for the immediately preceding test run (the changes were committed without modifying files afterward).
- Command: `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q`; result: 39 passed, exit code 0. Includes the existing M1 data/model, simulator, CSV, CLI, selection/playback tests plus current M2 tests.
- Command: `.venv/bin/ruff check src tests`; result: all checks passed, exit code 0.
- M1 product implementation remains from the existing main history; no M1 feature was reimplemented. This revalidation addresses stale local evidence only and does not replace M1 Linux acceptance or the deferred Windows/macOS acceptance.
