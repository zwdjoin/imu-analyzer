# Embedded Collector CI initialization fix

PR: #39 (`feat/m4-embedded-collector-c2`)
Initial head: `ab19bceb4646e495addd57b72052a7f3319c67c8`
Failed workflow run: `47749336175` (Python 3.11/3.12)

## Observed failure

GitHub check annotations reported pytest internal errors in the new Collector step because `pytest-qt` auto-loaded and imported Qt before the workflow's later `Install Qt runtime` step. The hosted runner lacked `libEGL.so.1`. The Collector tests themselves did not begin. This was a CI test-runner initialization issue, not a Collector assertion failure.

The run log download endpoint returned HTTP 403; the diagnostic was recovered from the GitHub check-run annotations API. Exact messages: `ImportError: libEGL.so.1: cannot open shared object file: No such file or directory` and process exit code 3.

## Fix

The Collector tests use only `unittest.TestCase` and the Python standard library. The CI step now runs `python -m unittest discover` separately for C1 and C2, so it does not load pytest-qt or depend on GUI runtime packages. The actual commands were executed locally through `uv run`:

- C1: 17 tests passed.
- C2: 20 tests passed.
- Both commands exited 0; raw output is in `m4-embedded-collector-c2-uv-unittest-d18e279.log` (SHA-256 `b00f0bd941da5f5b0561cad9ea4e40a98fbf55f95d97cd151a7e989683390dc9`).

The updated workflow passed on PR head `19e2fc98fd3919f1e8f65d1eba373e16623b3a6f` in Actions run `47750215668`; both Python 3.11 and 3.12 jobs and the Collector test step succeeded. The exact-run API summary is `m4-embedded-collector-c2-ci-47750215668.json`. The original failed run remains preserved and is not represented as a product test failure. A later documentation-only change still needs its own exact-head CI confirmation.
