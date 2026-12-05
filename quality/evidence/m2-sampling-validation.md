# M2 sampling task validation

- Requirement: REQ-IMU-017
- Initial implementation: PR #10, merge `7a967d6dab4ac23bc0d094cd863f9ab992ca909f`.
- Post-merge review found the anti-alias filter used irregular samples as if their index spacing were uniform.
- Corrective implementation: commit `e28e73d78bf8609e964cca418dc1c05750b81e77`, included in PR #14 after PR #11's pull-request event failed to create a CI run.
- The correction projects jittered timestamps onto nearest median-rate sample indices before filtering, then interpolates to the requested output grid.
- Post-correction local validation on the same source state: 5 sampling tests, 24 full-suite tests, Ruff and `git diff --check` all passed.
- PR #14 CI on the combined sampling correction/filtering head is pending; do not claim final integration acceptance until it passes.
