# M1 review findings and verification

- Independent reviewer: `/root/m1_acceptance_review`, read-only review of merged M1 tree; exact current fix PR review will follow after CI.
- Finding: changing a non-first plot's selection did not update the selected interval used for Peak/RMS statistics. Fixed by synchronizing all three `LinearRegionItem`s.
- Finding: short positive simulator durations could produce zero ACC samples and crash the IMPACT scenario with `IndexError`. Fixed by rejecting durations/sample rates that yield no samples for either sensor; CLI returns status 2 with a diagnostic and writes no output file.
- Targeted regression: 3 passed.
- Full suite: 19 passed (`.venv/bin/pytest -q`).
- Lint: `.venv/bin/ruff check src tests` passed.
- Platform limitation: Windows/macOS desktop and native dialogs remain unverified.
