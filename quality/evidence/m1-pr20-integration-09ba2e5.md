# PR #20 M1 TXT diagnostic integration

- PR: https://github.com/zwdjoin/imu-analyzer/pull/20
- Final head: `09ba2e5d589329c23128ff7898e5b5bbc21ed19a`.
- Squash merge: `ffa8146f20e165fca1f763df762b034ba9680fdc`.
- GitHub Actions run `47497508889`: Python 3.11 and 3.12 both SUCCESS.
- Independent read-only review: `/root/m1_acceptance_review` reviewed implementation commit `c1337b74250e8d8548109065b6ab82353eb55466`, no blockers. PR review record: https://github.com/zwdjoin/imu-analyzer/pull/20#issuecomment-7434649267. This is not a GitHub account approval.
- Local validation on the implementation commit: targeted `tests/test_data_core.py` 21 passed; full suite 89 passed; Ruff and diff check passed; MAEF requirements VALID.
- `.txt` and `.TXT` now return a clear unsupported-format diagnostic and require the documented CSV schema. No TXT schema was added. REQ-IMU-004 remains IMPLEMENTED pending separate formal requirement acceptance.
