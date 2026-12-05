# M2 sampling task validation

- Requirement: REQ-IMU-017
- Initial implementation: PR #10, merge `7a967d6dab4ac23bc0d094cd863f9ab992ca909f`.
- Post-merge review found the anti-alias filter used irregular samples as if their index spacing were uniform.
- First correction: commit `e28e73d78bf8609e964cca418dc1c05750b81e77`, later review found it still mapped a complete regular grid back to potentially repeated/skipped source indices.
- Latest correction: commit `5a44ad274c3fcdfe42ecce96a977387326a97532` interpolates every source channel onto the complete uniform median-rate grid, filters there, and uses that grid's timestamps for output interpolation.
- Regression includes alternating 0.4 ms / 1.6 ms intervals (with maximum gap below the guard) to expose cumulative index drift; other tests cover sinusoidal jitter, uniform-grid interpolation, raw preservation, DC and alias attenuation.
- Latest local validation: sampling/filtering targeted tests 14 passed; full suite 41 passed; Ruff and `git diff --check` passed on code tree `5a44ad2`.
- CI on latest correction head and independent review are pending; PR #14 is open, so no final integration acceptance is claimed.
