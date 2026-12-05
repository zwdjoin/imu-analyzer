# M1 residual validation

- Implementation commit: `99ea1f324661345a87dcb9566b327f2a3a214b0b`.
- Integration: PR #9, squash merge `a2a1e4f90e00006fb38ea1b4166d032e74b89d1d`.
- CI run `47484289186`: Python 3.11 and 3.12 passed for exact PR head.
- Local: targeted GUI/data tests (3), epoch/long-range slider regression (1), full `tests/test_data_core.py` (21) passed; Ruff and diff check passed.
- TXT input was checked through the existing strict CSV schema and remains diagnosed rather than silently misparsed.
- These results address Linux product defects; Windows/macOS real-device acceptance remains deferred.
