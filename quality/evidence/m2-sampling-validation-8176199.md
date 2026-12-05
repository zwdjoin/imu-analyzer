# M2 sampling validation

- Requirement: REQ-IMU-017
- Initial implementation: PR #10, merge `7a967d6dab4ac23bc0d094cd863f9ab992ca909f`.
- Post-merge review found the anti-alias filter used irregular samples as if their index spacing were uniform.
- First correction: commit `e28e73d78bf8609e964cca418dc1c05750b81e77`, later review found it still mapped a complete regular grid back to potentially repeated/skipped source indices.
- Latest correction: commit `5a44ad274c3fcdfe42ecce96a977387326a97532` interpolates every source channel onto the complete uniform median-rate grid, filters there, and uses that grid's timestamps for output interpolation.
- Regression includes alternating 0.4 ms / 1.6 ms intervals (with maximum gap below the guard) to expose cumulative index drift; other tests cover sinusoidal jitter, uniform-grid interpolation, raw preservation, DC and alias attenuation.
- Latest local validation on PR #14 head `8176199da571da356e39c43ece37b2561200043b`: sampling/filtering targeted tests 15 passed; full suite 42 passed; Ruff and `git diff --check` passed.
- CI run `47487873546` on exact head passed Python 3.11 and 3.12. Independent review of this head found no blocking issue; see `m2-pr14-review-8176199.md`.
- PR #14 remains open; integration and formal REQ-IMU-017 acceptance are not claimed.
