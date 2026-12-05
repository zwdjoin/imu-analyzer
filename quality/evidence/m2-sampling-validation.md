# M2 sampling task validation

- Requirement: REQ-IMU-017
- Initial implementation: PR #10, merge `7a967d6dab4ac23bc0d094cd863f9ab992ca909f`.
- Post-merge review found the anti-alias filter used irregular samples as if their index spacing were uniform.
- Corrective implementation: commit `e28e73d78bf8609e964cca418dc1c05750b81e77`, PR #11 (open), identical-tree CI evaluation PR #13 (CI event not observed yet).
- Before correction: 4 sampling tests and 23 full-suite tests passed on PR #10.
- After correction: `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_sampling.py` passed (5); full suite passed (24); Ruff passed; `git diff --check` passed on commit e28e73d.
- CI: no check run has been created for PR #11 or #13 as of this record. The feature is not marked accepted until CI evidence is available.
